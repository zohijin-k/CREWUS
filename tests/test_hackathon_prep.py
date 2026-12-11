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


if __name__ == '__main__':
    unittest.main()
