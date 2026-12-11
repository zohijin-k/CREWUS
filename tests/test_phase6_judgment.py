"""Judgment contract phase6-staff-v6: the engine evaluates the director's written score conditions through the
check_condition tool, and the verifier holds the Agent to its own check results.

Wiring tests drive the real Deep Agents tool loop with a scripted chat model; they verify the contract and the
guards, never model quality (status wiring_only).
"""
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from langchain_core.messages import AIMessage

from crewus import judgment as J
from crewus import judgment6 as V
from crewus.agent import ScriptedModel
from crewus.decision import decide
from crewus.domain import ScoreEvent, digest
from crewus.workflow import Workflow
from tests.test_phase4_judgment import ctx, sequence

ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / 'docs/evaluation/sample-evidence.mp4'
ONLY_FIVE = 'Open a task only when the opponent scores five or more points in a row.'
WHEN_THREE = 'Prepare a staff review when the opponent scores three or more points in a row.'
CHECK_FIVE = {'guidance_ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 5, 'guidance_says': 'task_only_when_true'}
CHECK_THREE = {'guidance_ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 3, 'guidance_says': 'task_when_true'}


def coached(preference, **changes):
    """The default observation (the opponent scored 4 in a row and leads by 2) under one written preference."""
    return ctx(coach_profile={'focus': 'serve reception', 'version': 3, 'intervention_preference': preference}, coach_preferences=[], **changes)


def judged(**changes):
    base = {'fact_refs': ['F4'], 'supports_action_refs': ['G2'], 'against_action_refs': [],
            'reason': 'The opponent run in F4 is what this coach asks staff to review.', 'importance': 'high', 'decision': 'action',
            'staff_roles': ['video_analyst'], 'draft': 'Prepare the clip timeline of this opponent run for the staff review.'}
    base.update(changes)
    return base


def quiet(kind='silence', **changes):
    base = {'fact_refs': ['F4'], 'supports_action_refs': [], 'against_action_refs': ['G2'], 'reason': 'The written condition for a task is not met.',
            'importance': 'low', 'decision': kind, 'staff_roles': [], 'draft': ''}
    base.update(changes)
    return base


def session_for(context, *calls):
    """Run check_condition calls through the real tool factory and return the session they leave behind."""
    _obs, _coach, sheet, _prefs, guidance = V.scope_v6(context)
    session = {'tool_calls': {}}
    tool = V.condition_tools({'context': context, 'sheet': sheet, 'guidance': guidance, 'session': session, 'out': {'refused_tool_calls': 0}})[0]
    session['answers'] = [json.loads(tool(**c)) for c in calls]
    return session


def verify(context, raw, *calls):
    return V.verify_judgment(context, raw, {'get_observation': 1, 'get_coach_context': 1}, session_for(context, *calls))


def scripted(*turns):
    """Reads, then the given turns in order: a dict with 'quantity' is a check_condition call, any other dict is a
    StaffJudgment submission, a str is plain text."""
    calls = [AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': 'r1'}]),
             AIMessage(content='', tool_calls=[{'name': 'get_coach_context', 'args': {}, 'id': 'r2'}])]
    for i, t in enumerate(turns):
        if isinstance(t, str):
            calls.append(AIMessage(content=t))
        else:
            calls.append(AIMessage(content='', tool_calls=[{'name': 'check_condition' if 'quantity' in t else 'StaffJudgment', 'args': t, 'id': f't{i}'}]))
    return ScriptedModel(responses=calls + [AIMessage(content='done')] * 3)


class ConditionEngineTests(unittest.TestCase):
    def test_quantities_come_from_the_engine_envelopes_and_describe_the_current_situation(self):
        values, refs, why = V.quantities(J.fact_sheet(ctx()))
        self.assertIsNone(why)
        self.assertEqual((values['opponent_points_in_a_row_now'], values['our_points_in_a_row_now'], values['points_in_a_row_now_by_either_team']), (4, 0, 4))
        self.assertEqual((values['opponent_lead_in_points'], values['our_lead_in_points']), (2, 0))
        self.assertEqual((values['our_total_score'], values['opponent_total_score'], values['highest_total_score']), (2, 4, 4))
        self.assertEqual((refs['opponent_points_in_a_row_now'], refs['opponent_lead_in_points']), ('F4', 'F3'))

    def test_a_run_that_has_ended_is_not_the_current_run(self):
        # The opponent scored four in a row earlier; our team scored the last point. "Longest so far" stays 4.
        sheet = J.fact_sheet(ctx(score_sequence=sequence('AAAAH')))
        self.assertIn('opponent 4', next(f['statement'] for f in sheet if f['key'] == 'score_runs'))
        self.assertEqual(V.quantities(sheet)[0]['opponent_points_in_a_row_now'], 0)
        self.assertEqual(V.evaluate(sheet, 'opponent_points_in_a_row_now', '>=', 4, 'task_only_when_true')['bearing'], 'against')

    def test_bearing_follows_what_the_guidance_says_when_its_condition_is_true(self):
        sheet = J.fact_sheet(ctx())
        run = lambda n, says: V.evaluate(sheet, 'opponent_points_in_a_row_now', '>=', n, says)['bearing']
        self.assertEqual([run(3, 'task_when_true'), run(5, 'task_when_true')], ['supports', 'neutral'])
        self.assertEqual([run(3, 'task_only_when_true'), run(5, 'task_only_when_true')], ['permits', 'against'])
        self.assertEqual([run(3, 'no_task_when_true'), run(5, 'no_task_when_true')], ['against', 'neutral'])
        self.assertEqual(V.evaluate(sheet, 'our_lead_in_points', '>=', 5, 'no_task_when_true')['value_now'], 0)

    def test_nothing_is_evaluated_on_unverified_evidence_or_without_our_side(self):
        for change in ({'evidence_status': 'missing'}, {'evidence_status': 'conflicting'}, {'our_side': 'unknown'}):
            check = V.evaluate(J.fact_sheet(ctx(**change)), 'opponent_points_in_a_row_now', '>=', 2, 'task_when_true')
            self.assertEqual((check['available'], check['bearing']), (False, 'unavailable'), change)

    def test_the_tool_answers_in_terms_of_the_guidance_item_and_records_every_call(self):
        session = session_for(coached(ONLY_FIVE), CHECK_FIVE, {**CHECK_FIVE, 'guidance_ref': 'P9'}, {**CHECK_FIVE, 'quantity': 'no_score_condition'})
        first, unknown, none = session['answers']
        self.assertEqual((first['value_now'], first['condition_true'], first['from_fact']), (4, False, 'F4'))
        self.assertIn('AGAINST a task now', first['result'])
        self.assertIn('unknown guidance_ref', unknown['error'])
        self.assertIn('no condition on the score', none['result'])
        self.assertEqual([c['bearing'] for c in session['checks']], ['against', 'not_a_condition'])
        self.assertEqual(session['tool_calls'], {'check_condition': 3})

    def test_the_model_sees_ended_runs_labelled_as_history(self):
        observation = V.scope_v6(ctx())[0]
        runs = next(f['statement'] for f in observation['verified_facts'] if f['fact'] == 'score_runs')
        self.assertIn('runs that have ended; not the current situation', runs)
        self.assertNotIn('Longest runs so far', runs)


class VerifierTests(unittest.TestCase):
    def test_a_written_number_must_be_checked_before_the_judgment_is_accepted(self):
        self.assertEqual(V.needs_check(V.scope_v6(coached(ONLY_FIVE))[4]), ['G2'])
        self.assertEqual(V.needs_check(V.scope_v6(ctx())[4]), [])                       # no number written: nothing to check
        unchecked = verify(coached(ONLY_FIVE), quiet())
        self.assertEqual(unchecked['errors'], ['score_condition_not_checked'])
        self.assertIn('G2', unchecked['review_detail'][0])
        self.assertEqual(verify(coached(ONLY_FIVE), quiet(), CHECK_FIVE)['errors'], [])
        self.assertEqual(verify(coached(ONLY_FIVE), quiet(), {**CHECK_FIVE, 'quantity': 'no_score_condition'})['errors'], [])

    def test_the_agent_is_held_to_its_own_check_results(self):
        # Its check said AGAINST; it left the item out and acted on the focus. The v5 failure, now a finding.
        ignored = verify(coached(ONLY_FIVE), judged(supports_action_refs=['G1']), CHECK_FIVE)
        self.assertIn('own_check_result_not_followed', ignored['errors'])
        self.assertIn('action_supported_only_by_focus', ignored['errors'])
        listed = verify(coached(ONLY_FIVE), judged(supports_action_refs=['G1'], against_action_refs=['G2']), CHECK_FIVE)
        self.assertIn('action_contradicts_own_assessment', listed['errors'])
        false_support = verify(coached(ONLY_FIVE), judged(), {**CHECK_FIVE, 'guidance_says': 'task_when_true'})
        self.assertEqual(false_support['errors'], ['own_check_result_not_followed'])
        true_as_against = verify(coached(WHEN_THREE), quiet(), CHECK_THREE)
        self.assertEqual(true_as_against['errors'], ['own_check_result_not_followed'])
        self.assertEqual(verify(coached(WHEN_THREE), judged(), CHECK_THREE)['errors'], [])

    def test_two_conditions_on_one_item_are_left_to_the_agent(self):
        either = 'A current run of three or more points by either team, or a lead of four or more points.'
        lead = lambda n: {'guidance_ref': 'G2', 'quantity': 'opponent_lead_in_points', 'comparison': '>=', 'value': n, 'guidance_says': 'task_when_true'}
        # One true, one false: the server cannot know whether the coach wrote "and" or "or", so nothing is enforced.
        self.assertEqual(V.derived_bearings(session_for(coached(either), CHECK_THREE, lead(4))['checks']), {})
        self.assertEqual(verify(coached(either), judged(), CHECK_THREE, lead(4))['errors'], [])
        self.assertEqual(verify(coached(either), quiet(), CHECK_THREE, lead(4))['errors'], [])
        # Both agree: enforced like a single check.
        self.assertEqual(V.derived_bearings(session_for(coached(either), CHECK_THREE, lead(2))['checks']), {'G2': 'supports'})
        self.assertEqual(V.derived_bearings(session_for(coached(either), {**CHECK_THREE, 'value': 5}, lead(4))['checks']), {'G2': 'neutral'})
        self.assertEqual(verify(coached(either), judged(), {**CHECK_THREE, 'value': 5}, lead(4))['errors'], ['own_check_result_not_followed'])

    def test_silence_is_not_accepted_for_an_open_issue_with_unverified_evidence(self):
        missing = coached(WHEN_THREE, evidence_status='missing')
        self.assertEqual(verify(missing, quiet(fact_refs=['F2'], against_action_refs=[]))['errors'], ['quiet_while_evidence_unverified'])
        self.assertEqual(verify(missing, quiet('hold', fact_refs=['F2'], against_action_refs=[]))['errors'], [])
        closed = coached(WHEN_THREE, issue_state='resolved', evidence_status='missing')
        self.assertEqual(verify(closed, quiet(fact_refs=['F1'], against_action_refs=[]))['errors'], [])

    def test_the_coachs_own_numbers_are_not_claims_about_the_match(self):
        korean = coached('상대가 5점 이상 연속 득점할 때만 과제를 만든다.')
        restated = quiet(reason='G2 allows a task only when the opponent scores 5 or more in a row, which is not the case in F4.')
        self.assertEqual(verify(korean, restated, CHECK_FIVE)['errors'], [])
        # For an action every specific claim is still checked: the run in F4 is 4, not 6.
        false_claim = judged(reason='The opponent scored 6 in a row in F4.')
        self.assertEqual(verify(coached(WHEN_THREE), false_claim, CHECK_THREE)['errors'], ['unverified_numeric_claim'])

    def test_review_message_names_the_item_not_the_decision(self):
        check = verify(coached(ONLY_FIVE), judged(supports_action_refs=['G1']), CHECK_FIVE)
        text = V.review_message(check['errors'], check)
        self.assertIn('G2: your check_condition result was AGAINST a task', text)
        self.assertIn('The server does not choose the decision', text)
        for word in ('should be silence', 'must be silence', 'choose silence', 'decision must be'):
            self.assertNotIn(word, text)


class SDKWiringTests(unittest.TestCase):
    def test_tool_loop_checks_the_condition_then_judges_and_the_checks_are_recorded(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE6_V6, model_instance=scripted(CHECK_FIVE, quiet()))
        self.assertEqual((r['model_status'], r['decision'], r['validation_errors']), ('wiring_only', 'silence', []))
        self.assertEqual(r['tool_calls'], {'get_observation': 1, 'get_coach_context': 1, 'check_condition': 1})
        j = r['judgment']
        self.assertEqual((j['contract'], j['against_action_refs']), (V.PHASE6_V6, ['G2']))
        self.assertEqual(j['condition_checks'], [{'ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 5,
                                                  'guidance_says': 'task_only_when_true', 'value_now': 4, 'met': False, 'bearing': 'against', 'fact_ref': 'F4'}])
        answer = json.loads(next(t['result'] for t in r['trace'] if t.get('tool_result') == 'check_condition'))
        self.assertEqual((answer['value_now'], answer['condition_true']), (4, False))

    def test_ignoring_its_own_check_gets_one_review_turn_and_both_passes_are_recorded(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE6_V6, model_instance=scripted(CHECK_FIVE, judged(supports_action_refs=['G1']), quiet()))
        self.assertEqual((r['model_status'], r['decision'], r['review_attempted']), ('wiring_only', 'silence', True))
        self.assertEqual(r['first_pass']['decision'], 'action')
        self.assertIn('own_check_result_not_followed', r['first_pass']['errors'])
        self.assertEqual([a['strategy'] for a in r['model_attempts']], ['tool', 'review'])

    def test_an_unchecked_condition_can_be_checked_during_the_review_turn(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE6_V6, model_instance=scripted(quiet(), CHECK_FIVE, quiet()))
        self.assertEqual((r['model_status'], r['decision'], r['review_findings']), ('wiring_only', 'silence', ['score_condition_not_checked']))
        self.assertEqual(r['tool_calls']['check_condition'], 1)

    def test_review_never_replaces_the_decision_and_plain_text_gets_one_reminder(self):
        insists = decide(coached(ONLY_FIVE), prompt_version=V.PHASE6_V6,
                         model_instance=scripted(CHECK_FIVE, judged(supports_action_refs=['G1']), judged(supports_action_refs=['G1'])))
        self.assertEqual((insists['model_status'], insists['decision'], insists['judgment']), ('invalid', 'hold', None))
        self.assertEqual(insists['raw_decision']['decision'], 'action')
        reminded = decide(coached(ONLY_FIVE), prompt_version=V.PHASE6_V6,
                          model_instance=scripted(CHECK_FIVE, judged(supports_action_refs=['G1']), 'I see.', quiet()))
        self.assertEqual((reminded['model_status'], reminded['decision'], [a['strategy'] for a in reminded['model_attempts']]),
                         ('wiring_only', 'silence', ['tool', 'review', 'reminder']))

    def test_server_guards_and_the_remote_gate_are_unchanged(self):
        r = decide(coached(WHEN_THREE, issue_state='resolved'), prompt_version=V.PHASE6_V6, model_instance=scripted(judged()), use_pregate=True)
        self.assertEqual((r['model_status'], r['decision'], r['server_guard']['guard']), ('server_guard', 'silence', 'lifecycle_closed'))
        r = decide(coached(WHEN_THREE, content_kind='consented'), mode='groq', prompt_version=V.PHASE6_V6)
        self.assertEqual((r['model_status'], r['validation_errors']), ('blocked', ['cloud_consent_not_established']))

    def test_contract_source_names_no_case_and_no_decision_for_a_situation(self):
        source = (ROOT / 'crewus/judgment6.py').read_text(encoding='utf-8')
        for path in ('evals/hackathon_judgment_cases.json', 'evals/phase5_fresh_cases.json'):
            for case in json.loads((ROOT / path).read_text(encoding='utf-8'))['cases']:
                self.assertNotIn(case['id'], source)
                for text in list(case['coach'].values()) + [p['text'] for p in case.get('preferences', [])]:
                    if len(text) > 20:
                        self.assertNotIn(text, source)


class StorageTests(unittest.TestCase):
    """The stored judgment is recomputed: checks the engine would answer differently are refused."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.w = Workflow(self.root / 'wf.sqlite', allow_test_decisions=True)
        self.d = self.w.seed_demo()['director']
        self.w.update_profile(self.d, {'intervention_preference': ONLY_FIVE}, 'test')

    def tearDown(self):
        self.w.close()
        self.tmp.cleanup()

    def issue(self, scorers='HAAAA', source='s'):
        path = self.root / source
        path.mkdir(exist_ok=True)
        events, evidence, home, away = [], [], 0, 0
        for i, c in enumerate('_' + scorers):
            if c != '_':
                home, away = (home + 1, away) if c == 'H' else (home, away + 1)
            ev = ScoreEvent('demo-team', 'm', source, 'replay', 'synthetic', 1000 + i * 1000, home, away, 0.9, digest(['demo-team', source, i]))
            clip = path / f'e{i}.mp4'
            clip.write_bytes(CLIP.read_bytes() + bytes([i]))
            events.append(ev.to_dict())
            evidence.append({'evidence_id': ev.evidence_id, 'first_ms': ev.timestamp_ms - 100, 'last_ms': ev.timestamp_ms + 100, 'file': clip.name,
                             'sha256': sha256(clip.read_bytes()).hexdigest()})
        return self.w.ingest({'events': events, 'evidence': evidence, 'unknown_observations': []}, self.d, artifact_dir=path, our_side='home')['issue_id']

    def result(self, issue, *turns):
        c = self.w.context(self.d, issue)
        r = decide(c, prompt_version=V.PHASE6_V6, model_instance=scripted(*turns))
        r['context_hash'] = c['context_hash']
        return r, c

    def guidance_ref(self, context):
        return next(g['ref'] for g in V.scope_v6(context)[4] if g['text'] == ONLY_FIVE)

    def test_silence_with_its_condition_check_is_stored_and_shown(self):
        issue = self.issue()
        ref = self.guidance_ref(self.w.context(self.d, issue))
        r, _c = self.result(issue, {**CHECK_FIVE, 'guidance_ref': ref}, quiet(against_action_refs=[ref]))
        self.assertEqual((r['model_status'], r['validation_errors']), ('wiring_only', []))
        applied = self.w.apply_decision(self.d, issue, r)
        self.assertTrue(applied['applied'], applied)
        got = self.w.get_issue(self.d, issue)
        self.assertEqual((got['state'], got['decisions'][-1]['judgment']['coach_relation']), ('silent', 'calls_for_no_action'))

    def test_forged_or_missing_checks_are_refused(self):
        issue = self.issue()
        ref = self.guidance_ref(self.w.context(self.d, issue))
        r, _c = self.result(issue, {**CHECK_FIVE, 'guidance_ref': ref}, quiet(against_action_refs=[ref]))
        forged = {**r, 'judgment': {**r['judgment'], 'condition_checks': [{**r['judgment']['condition_checks'][0], 'value_now': 9, 'bearing': 'permits'}]}}
        self.assertEqual(self.w.apply_decision(self.d, issue, forged)['validation_errors'], ['condition check does not match independent analysis'])
        dropped = {**r, 'judgment': {**r['judgment'], 'condition_checks': []}}
        self.assertEqual(self.w.apply_decision(self.d, issue, dropped)['validation_errors'], ['a written score condition was not checked'])


if __name__ == '__main__':
    unittest.main()
