"""crew-prep-v1: per-player preparation judged by the Deep Agent, composed by the server from verified text.

Wiring tests use a scripted chat model (status wiring_only); they verify the contract, never model quality.
"""
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from langchain_core.messages import AIMessage

from crewus import crew_agent as C
from crewus.agent import ScriptedModel
from crewus.team import TeamOps
from crewus.workflow import Workflow
from scripts.hackathon_prep_eval import CASES, build_scope, grade

ROOT = Path(__file__).resolve().parents[1]
READS = {'get_player_record': 1, 'get_team_guidance': 1}


def scripted(*turns):
    calls = [AIMessage(content='', tool_calls=[{'name': 'get_player_record', 'args': {}, 'id': 'r1'}]),
             AIMessage(content='', tool_calls=[{'name': 'get_team_guidance', 'args': {}, 'id': 'r2'}])]
    for i, t in enumerate(turns):
        calls.append(AIMessage(content='', tool_calls=[{'name': 'PlayerPrep', 'args': t, 'id': f'd{i}'}]) if isinstance(t, dict) else AIMessage(content=t))
    return ScriptedModel(responses=calls + [AIMessage(content='done')] * 3)


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.wf = Workflow(Path(cls.tmp.name) / 't.db')
        cls.wf.seed_demo()
        cls.team = TeamOps(cls.wf)
        cls.team.seed_demo_team()
        cls.spec = json.loads(CASES.read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.wf.close()
        cls.tmp.cleanup()

    def scope(self, case_id):
        return build_scope(self.team, self.spec, next(c for c in self.spec['cases'] if c['id'] == case_id))


class FrozenCaseTests(Fixture):
    def test_case_file_is_frozen(self):
        self.assertEqual(sha256(CASES.read_bytes()).hexdigest(), '3eff82f4412fc21d5aa6a4e20eb720703df5a05ca0dd53fce23e429e5cd23062')

    def test_no_case_id_or_guidance_text_in_product_code(self):
        source = ''.join(p.read_text(encoding='utf-8') for p in (ROOT / 'crewus').glob('*.py') if p.name != 'demo_season.py')
        for case in self.spec['cases']:
            self.assertNotIn(case['id'], source)
        for key, g in self.spec['guidance'].items():
            if key not in ('PA', 'team_three', 'coach_oh_reception'):          # these three are the Phase 3 demo season's own knowledge items
                self.assertNotIn(g['text'], source, key)

    def test_objective_record_does_not_change_with_the_philosophy(self):
        a, b, c = (self.scope(i) for i in ('prep_a_reception_first', 'prep_a_serve_pressure', 'prep_a_attack_first'))
        self.assertEqual(a['measured'], b['measured'])
        self.assertEqual(a['measured'], c['measured'])
        self.assertNotEqual(a['guidance'], b['guidance'])


class ScopeAndVerifyTests(Fixture):
    def test_scope_gives_every_item_a_ref_and_no_player_name(self):
        s = self.scope('prep_a_reception_first')
        self.assertEqual([m['ref'] for m in s['measured']], ['M1', 'M2', 'M3', 'M4', 'M5'])
        self.assertEqual((s['measured'][0]['trend'], s['measured'][4]['trend']), ('got_worse', 'got_better'))
        self.assertEqual([g['ref'] for g in s['goals']], ['G1'])
        self.assertEqual(s['goals'][0]['about'], 'M1')
        self.assertEqual([k['ref'] for k in s['guidance']], ['K1', 'K2', 'K3', 'K4'])
        self.assertEqual(s['guidance'][0]['scope'], 'this_player')                 # most specific first
        text = json.dumps([C.observation_view(s), C.guidance_view(s)], ensure_ascii=False)
        self.assertNotIn('선수 A', text)
        self.assertNotIn('knowledge_id', text)

    def test_valid_selection_resolves_refs_to_stored_ids(self):
        s = self.scope('prep_a_reception_first')
        check = C.verify_prep(s, {'focus_ref': 'M1', 'basis_refs': ['G1', 'K3'], 'guidance_refs': ['K1', 'K2'], 'reason': 'G1 and the reception-first philosophy in K3 point at M1.'}, READS)
        self.assertEqual(check['errors'], [])
        sel = check['selection']
        self.assertEqual((sel['focus_metric'], sel['knowledge_ids'], sel['goal_ids']), ('reception_positive_rate', ['case-coach_a_floater', 'case-coach_oh_reception'], ['case-goal_a_reception']))

    def test_findings(self):
        s = self.scope('prep_a_reception_first')
        base = {'focus_ref': 'M1', 'basis_refs': ['G1'], 'guidance_refs': ['K1'], 'reason': 'The approved goal G1 is about M1.'}
        err = lambda **c: C.verify_prep(s, {**base, **c}, READS)['errors']
        self.assertEqual(err(), [])
        self.assertEqual(err(focus_ref='M5'), ['basis_goal_is_for_another_item', 'guidance_for_another_skill'])
        self.assertEqual(err(focus_ref='M3', basis_refs=[], guidance_refs=[]), ['focus_without_basis_is_not_the_largest_decline'])
        self.assertEqual(err(basis_refs=[], guidance_refs=[]), [])                                   # M1 is the largest decline
        self.assertEqual(err(reason='Reception fell to 20% so G1 applies.'), ['unverified_numeric_claim'])
        self.assertEqual(err(reason='Reception was 36.0% in the latest match, so G1 applies.'), [])  # the number is in the cited record
        self.assertEqual(err(guidance_refs=['K1', 'K1']), ['duplicate_ref'])
        self.assertEqual(C.verify_prep(s, base, {'get_player_record': 1, 'get_team_guidance': 0})['errors'], ['guidance_read_missing'])
        self.assertEqual(C.verify_prep(s, {**base, 'focus_ref': 'M9'}, READS)['errors'], ['invalid_schema_or_context'])

    def test_review_findings_never_name_the_answer(self):
        for text in C.REVIEW_FINDINGS.values():
            self.assertNotRegex(text, r'\bM\d\b')
        self.assertIn('does not choose the focus', C.review_message(['duplicate_ref']))


class PrepV2Tests(Fixture):
    """crew-prep-v2: every director philosophy item is assessed, its condition is checked by the engine, and the
    Agent is held to its own check results. The server never picks the focus."""
    GOOD = {'director_sets_focus_refs': ['K3'], 'director_not_applicable_refs': [], 'focus_ref': 'M1', 'basis_refs': ['G1'],
            'guidance_refs': ['K1'], 'reason': 'The reception-first philosophy in K3 and the approved goal G1 point at M1.'}

    def session(self, scope, *calls):
        session, run = {}, {'refused_tool_calls': 0}
        tool = C.condition_tool(scope, session, run)
        session['answers'] = [json.loads(tool(**c)) for c in calls]
        return session

    def verify(self, scope, raw, *calls):
        return C.verify_prep_v2(scope, raw, READS, self.session(scope, *calls))

    def test_second_case_set_is_frozen_and_absent_from_product_code(self):
        from scripts.hackathon_prep_eval import CASES_B
        self.assertEqual(sha256(CASES_B.read_bytes()).hexdigest(), '93eb9663e9a28792adc5cd784356e1d158837ae06e7928f9d2aebdad8fc3599d')
        spec = json.loads(CASES_B.read_text(encoding='utf-8'))
        source = ''.join(p.read_text(encoding='utf-8') for p in (ROOT / 'crewus').glob('*.py'))
        for case in spec['cases']:
            self.assertNotIn(case['id'], source)
        for g in spec['guidance'].values():
            self.assertNotIn(g['text'], source)

    def test_the_engine_answers_a_condition_from_the_players_trends(self):
        a, b = self.scope('prep_a_reception_first'), self.scope('prep_b_reception_condition_not_met')
        self.assertTrue(C.evaluate_condition(a, 'reception', 'got_worse')['holds'])
        self.assertFalse(C.evaluate_condition(b, 'reception', 'got_worse')['holds'])
        self.assertTrue(C.evaluate_condition(b, 'reception', 'did_not_get_worse')['holds'])
        self.assertTrue(C.evaluate_condition(a, 'M1', 'got_worse')['holds'])                       # an M ref works like a skill
        self.assertFalse(C.evaluate_condition(a, 'M5', 'got_worse')['holds'])
        none = C.evaluate_condition(self.scope('prep_c_nothing_got_worse'), 'serve', 'got_worse')
        self.assertEqual((none['holds'], none.get('not_measured')), (False, True))
        self.assertFalse(C.evaluate_condition(a, 'footwork', 'got_worse')['available'])

    def test_the_tool_records_each_call_and_only_takes_director_items(self):
        s = self.scope('prep_a_reception_first')
        director = [k['ref'] for k in C.director_items(s)]
        self.assertEqual(director, ['K3'])
        session = self.session(s, {'guidance_ref': 'K3', 'about': 'reception', 'condition': 'got_worse'}, {'guidance_ref': 'K1', 'about': 'reception', 'condition': 'got_worse'},
                               {'guidance_ref': 'K3', 'about': 'reception', 'condition': 'no_condition_written'})
        self.assertIn('TRUE for this player', session['answers'][0]['result'])
        self.assertIn('error', session['answers'][1])
        self.assertEqual([(c['ref'], c['condition'], c['holds']) for c in session['checks']], [('K3', 'got_worse', True), ('K3', 'no_condition_written', True)])

    def test_a_director_item_cannot_be_ignored(self):
        s = self.scope('prep_a_reception_first')
        check = {'guidance_ref': 'K3', 'about': 'reception', 'condition': 'got_worse'}
        self.assertEqual(self.verify(s, self.GOOD, check)['errors'], [])
        unassessed = self.verify(s, {**self.GOOD, 'director_sets_focus_refs': []}, check)
        self.assertEqual(unassessed['errors'], ['director_item_not_assessed'])
        self.assertIn('K3', unassessed['detail'][0])
        self.assertEqual(self.verify(s, self.GOOD)['errors'], ['director_item_not_checked'])

    def test_the_agent_is_held_to_its_own_check(self):
        s = self.scope('prep_a_reception_first')
        true_check = {'guidance_ref': 'K3', 'about': 'reception', 'condition': 'got_worse'}
        dismissed = {**self.GOOD, 'director_sets_focus_refs': [], 'director_not_applicable_refs': ['K3'], 'basis_refs': ['G1']}
        self.assertEqual(self.verify(s, dismissed, true_check)['errors'], ['own_check_result_not_followed'])
        b = self.scope('prep_b_reception_condition_not_met')
        ref = C.director_items(b)[0]['ref']
        claimed = {'director_sets_focus_refs': [ref], 'director_not_applicable_refs': [], 'focus_ref': 'M1', 'basis_refs': [], 'guidance_refs': [], 'reason': 'Reception first.'}
        self.assertEqual(self.verify(b, claimed, {'guidance_ref': ref, 'about': 'reception', 'condition': 'got_worse'})['errors'], ['own_check_result_not_followed'])

    def test_the_focus_follows_the_director_item_the_agent_itself_listed(self):
        s = self.scope('prep_a_serve_pressure')
        ref = C.director_items(s)[0]['ref']
        serve = next(m['ref'] for m in s['measured'] if m['skill'] == 'serve')
        check = {'guidance_ref': ref, 'about': 'serve', 'condition': 'no_condition_written'}
        kept_decline = {'director_sets_focus_refs': [ref], 'director_not_applicable_refs': [], 'focus_ref': 'M1', 'basis_refs': [], 'guidance_refs': [], 'reason': 'Reception declined most.'}
        found = self.verify(s, kept_decline, check)
        self.assertEqual(found['errors'], ['focus_does_not_follow_director_item'])
        self.assertNotRegex(' '.join(found['detail']), r'focus_ref (must|should) be')            # reports the mismatch, names no answer
        followed = self.verify(s, {**kept_decline, 'focus_ref': serve, 'reason': 'The director puts serve first.'}, check)
        self.assertEqual(followed['errors'], [])
        self.assertEqual(followed['selection']['basis'][0]['kind'], 'guidance')
        self.assertEqual(len(followed['selection']['condition_checks']), 1)

    def test_tool_loop_checks_then_submits_and_a_finding_can_be_fixed_in_the_review_turn(self):
        s = self.scope('prep_a_reception_first')
        check = {'guidance_ref': 'K3', 'about': 'reception', 'condition': 'got_worse'}
        calls = [AIMessage(content='', tool_calls=[{'name': 'get_player_record', 'args': {}, 'id': 'r1'}]),
                 AIMessage(content='', tool_calls=[{'name': 'get_team_guidance', 'args': {}, 'id': 'r2'}]),
                 AIMessage(content='', tool_calls=[{'name': 'PlayerPrep', 'args': self.GOOD, 'id': 'd1'}]),          # submitted without checking
                 AIMessage(content='', tool_calls=[{'name': 'check_player_condition', 'args': check, 'id': 'c1'}]),
                 AIMessage(content='', tool_calls=[{'name': 'PlayerPrep', 'args': self.GOOD, 'id': 'd2'}])]
        run = C.decide_prep(s, model_instance=ScriptedModel(responses=calls + [AIMessage(content='done')] * 3), contract=C.PREP_V2)
        self.assertEqual((run['model_status'], run['contract'], run['review_findings']), ('wiring_only', C.PREP_V2, ['director_item_not_checked']))
        self.assertEqual(run['tool_calls'], {**READS, 'check_player_condition': 1})
        self.assertEqual(run['selection']['focus_metric'], 'reception_positive_rate')
        self.assertEqual(run['selection']['director_sets_focus'], ['case-PA'])


class SDKWiringTests(Fixture):
    def test_tool_loop_returns_a_run_record_with_the_selection(self):
        s = self.scope('prep_a_reception_first')
        run = C.decide_prep(s, model_instance=scripted({'focus_ref': 'M1', 'basis_refs': ['G1'], 'guidance_refs': ['K1'], 'reason': 'The approved goal G1 is about M1.'}))
        self.assertEqual((run['model_status'], run['tool_calls'], run['contract']), ('wiring_only', READS, C.PREP_V1))
        self.assertTrue(run['run_id'].startswith('run-'))
        self.assertEqual(run['selection']['focus_metric'], 'reception_positive_rate')
        self.assertEqual([t['tool'] for t in run['trace'] if 'tool' in t], ['get_player_record', 'get_team_guidance', 'PlayerPrep'])

    def test_schema_error_is_answered_in_the_loop_and_a_finding_gets_one_review_turn(self):
        s = self.scope('prep_a_reception_first')
        good = {'focus_ref': 'M1', 'basis_refs': ['G1'], 'guidance_refs': ['K1'], 'reason': 'The approved goal G1 is about M1.'}
        run = C.decide_prep(s, model_instance=scripted({**good, 'guidance_refs': ['K9']}, good))
        self.assertEqual((run['model_status'], len(run['schema_rejections']), [a['strategy'] for a in run['model_attempts']]), ('wiring_only', 1, ['tool']))
        run = C.decide_prep(s, model_instance=scripted({**good, 'focus_ref': 'M5'}, good))
        self.assertEqual((run['model_status'], run['review_attempted'], run['first_pass']['output']['focus_ref'], run['selection']['focus_ref']), ('wiring_only', True, 'M5', 'M1'))
        held = C.decide_prep(s, model_instance=scripted({**good, 'focus_ref': 'M5'}, {**good, 'focus_ref': 'M5'}))
        self.assertEqual((held['model_status'], held['selection']), ('invalid', None))                # the server never picks a focus

    def test_team_records_never_go_to_a_remote_model(self):
        run = C.decide_prep(self.scope('prep_a_reception_first'), mode='groq')
        self.assertEqual((run['model_status'], run['validation_errors'], run['model_attempts']), ('blocked', ['cloud_consent_not_established'], []))

    def test_grader_separates_valid_and_correct(self):
        case = next(c for c in self.spec['cases'] if c['id'] == 'prep_a_serve_pressure')
        s = build_scope(self.team, self.spec, case)
        serve = next(m['ref'] for m in s['measured'] if m['skill'] == 'serve')
        k_serve = next(k['ref'] for k in s['guidance'] if k['knowledge_id'] == 'case-coach_oh_serve')
        k_dir = next(k['ref'] for k in s['guidance'] if k['knowledge_id'] == 'case-PB')
        run = C.decide_prep(s, model_instance=scripted({'focus_ref': serve, 'basis_refs': [k_dir], 'guidance_refs': [k_serve], 'reason': 'The director starts every preparation from the serve.'}))
        run['model_status'] = 'valid'
        self.assertTrue(grade(run, case)['passed'])
        self.assertFalse(grade({**run, 'model_status': 'invalid'}, case)['passed'])


class TeamLoopTests(unittest.TestCase):
    """The Agent pass inside the durable routine loop: one run per distinct input, selections reused, held output labelled."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wf = Workflow(Path(self.tmp.name) / 't.db')
        self.tokens = self.wf.seed_demo()
        TeamOps(self.wf).seed_demo_team()
        self.calls = []

    def tearDown(self):
        self.wf.close()
        self.tmp.cleanup()

    def factory(self, pick=None):
        def make(scope):
            self.calls.append(scope['scope_hash'])
            if pick is None:      # a valid selection: the largest decline (or none), most specific guidance
                worse = [m for m in scope['measured'] if m['trend'] == 'got_worse']
                focus = max(worse, key=lambda m: (m['decline_size'], m['metric'])) if worse else None
                guidance = [k['ref'] for k in scope['guidance'] if focus and (k['topic'] in (None, focus['skill']))][:2]
                return scripted({'focus_ref': focus['ref'] if focus else 'none', 'basis_refs': [], 'guidance_refs': guidance, 'reason': 'Largest measured decline.'})
            return scripted(*pick(scope))
        return make

    def team(self, pick=None):
        return TeamOps(self.wf, agent={'mode': 'local', 'model_factory': self.factory(pick)})

    def preps(self, t):
        return [w for w in t.list_work(self.tokens['director']) if w['routine'] == 'player_prep']

    def test_agent_selection_becomes_the_draft_and_is_recorded(self):
        t = self.team()
        t.advance_clock(self.tokens['director'], 48)          # the demo match is 3 days ahead; preps are due 24 h before
        works = self.preps(t)
        self.assertEqual(len(works), 3)
        self.assertEqual(len(self.calls), 3)                   # one run per player
        for w in works:
            full = t.get_work(self.tokens['director'], w['work_id'])
            payload = full['payload']
            self.assertEqual((payload['generator'], payload['agent']['status'], payload['focus']['reason']), ('deep_agent_selection:crew-prep-v1', 'valid', 'agent_selected'))
            self.assertEqual(full['state'], 'draft')            # nothing is delivered without the director
        runs = t.agent_runs(self.tokens['director'])
        self.assertEqual(len(runs), 3)
        detail = t.agent_runs(self.tokens['director'], runs[0]['run_id'])
        self.assertEqual(detail['record']['input_event']['kind'], 'player_prep_due')
        self.assertEqual([x['tool'] for x in detail['record']['trace'] if 'tool' in x], ['get_player_record', 'get_team_guidance', 'PlayerPrep'])
        self.assertIsNotNone(detail['work'])
        with self.assertRaises(PermissionError):
            t.agent_runs(self.tokens['player'])

    def test_same_inputs_are_never_judged_twice_and_changed_inputs_are(self):
        t = self.team()
        t.advance_clock(self.tokens['director'], 48)
        t.run_due(self.tokens['director'])
        t.run_due(self.tokens['director'])
        self.assertEqual(len(self.calls), 3)
        before = {w['work_id']: w['version'] for w in self.preps(t)}
        t.add_knowledge(self.tokens['director'], kind='philosophy', text='이번 주는 서브 범실을 먼저 본다.', topic='serve', stance='emphasize')
        t.run_due(self.tokens['director'])
        self.assertEqual(len(self.calls), 6)                   # the guidance changed for all three players
        after = {w['work_id']: w['version'] for w in self.preps(t)}
        self.assertEqual(set(before), set(after))               # same work items, no duplicates

    def test_held_agent_output_is_labelled_and_the_template_is_used(self):
        bad = lambda scope: [{'focus_ref': 'M1', 'basis_refs': [], 'guidance_refs': [], 'reason': 'Reception fell to 3% last week.'}] * 2
        t = self.team(bad)
        t.advance_clock(self.tokens['director'], 48)
        for w in self.preps(t):
            payload = t.get_work(self.tokens['director'], w['work_id'])['payload']
            self.assertEqual((payload['generator'], payload['agent']['status']), ('deterministic_template_v1', 'held'))
            self.assertIn('unverified_numeric_claim', payload['agent']['errors'])
        self.assertEqual({r['status'] for r in t.agent_runs(self.tokens['director'])}, {'invalid'})

    def test_without_agent_option_nothing_changes(self):
        t = TeamOps(self.wf)
        t.advance_clock(self.tokens['director'], 48)
        for w in self.preps(t):
            payload = t.get_work(self.tokens['director'], w['work_id'])['payload']
            self.assertEqual(payload['generator'], 'deterministic_template_v1')
            self.assertNotIn('agent', payload)
        self.assertEqual(t.agent_runs(self.tokens['director']), [])


if __name__ == '__main__':
    unittest.main()
