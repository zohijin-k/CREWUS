"""Judgment contract phase7-staff-v7: v6 with three check_condition answers corrected.

Wiring tests drive the real Deep Agents tool loop with a scripted chat model; they verify the contract, never
model quality (status wiring_only).
"""
import json
import unittest
from pathlib import Path

from crewus import judgment6 as V6
from crewus import judgment7 as V
from crewus.decision import decide
from tests.test_phase6_judgment import CHECK_FIVE, CHECK_THREE, ONLY_FIVE, WHEN_THREE, StorageTests as V6Storage, coached, judged, quiet, scripted

ROOT = Path(__file__).resolve().parents[1]
AFTER_TWENTY = 'Stay quiet early in a set. Only handle changes after either team has reached 20 points.'
NO_NUMBER = 'Act when the opponent strings consecutive points.'
READS = {'get_observation': 1, 'get_coach_context': 1}


def session_for(context, *calls):
    _obs, _coach, sheet, _prefs, guidance = V6.scope_v6(context)
    session = {'tool_calls': {}}
    tool = V.condition_tools({'context': context, 'sheet': sheet, 'guidance': guidance, 'session': session, 'out': {'refused_tool_calls': 0}})[0]
    session['answers'] = [json.loads(tool(**c)) for c in calls]
    return session


class ToolAnswerTests(unittest.TestCase):
    def test_on_a_handled_issue_no_condition_supports_a_task(self):
        s = session_for(coached(WHEN_THREE, issue_state='resolved'), CHECK_THREE)
        answer = s['answers'][0]
        self.assertNotIn('SUPPORTS', answer['result'])
        self.assertIn('already handled', answer['result'])
        self.assertNotIn('condition_true', answer)
        self.assertEqual(s['checks'][0]['bearing'], 'closed')
        # the same call on the open issue is evaluated as in v6
        self.assertIn('SUPPORTS a task now', session_for(coached(WHEN_THREE), CHECK_THREE)['answers'][0]['result'])

    def test_a_threshold_the_item_does_not_state_is_not_evaluated(self):
        wrong = {'guidance_ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 2, 'guidance_says': 'task_only_when_true'}
        right = {'guidance_ref': 'G2', 'quantity': 'highest_total_score', 'comparison': '>=', 'value': 20, 'guidance_says': 'task_only_when_true'}
        s = session_for(coached(AFTER_TWENTY), wrong, right)
        self.assertIn('does not state the number 2', s['answers'][0]['error'])
        self.assertIn('[20]', s['answers'][0]['error'])
        self.assertEqual([c['value'] for c in s['checks']], [20])
        self.assertEqual([c['value'] for c in s['refused_checks']], [2])
        self.assertEqual(s['checks'][0]['bearing'], 'against')

    def test_spelled_out_numbers_count_and_items_without_a_number_are_not_restricted(self):
        self.assertTrue(V.threshold_ok(ONLY_FIVE, 5))
        self.assertFalse(V.threshold_ok(ONLY_FIVE, 4))
        self.assertTrue(V.threshold_ok('상대가 4점 이상 연속 득점할 때만 과제를 만든다.', 4))
        self.assertFalse(V.threshold_ok('상대가 4점 이상 연속 득점할 때만 과제를 만든다.', 3))
        self.assertTrue(V.threshold_ok(NO_NUMBER, 2))
        two = {'guidance_ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 2, 'guidance_says': 'task_when_true'}
        self.assertIn('SUPPORTS a task now', session_for(coached(NO_NUMBER), two)['answers'][0]['result'])

    def test_every_evaluated_answer_restates_the_reading_in_both_directions(self):
        only = session_for(coached(ONLY_FIVE), CHECK_FIVE)['answers'][0]['your_reading']
        self.assertIn('allows a task only when', only)
        self.assertIn('is against a task', only)
        forbids = session_for(coached(ONLY_FIVE), {**CHECK_FIVE, 'guidance_says': 'no_task_when_true'})['answers'][0]['your_reading']
        self.assertIn('forbids a task while', forbids)
        self.assertIn('says nothing', forbids)

    def test_unverified_evidence_answer_tells_the_agent_to_submit(self):
        answer = session_for(coached(WHEN_THREE, evidence_status='missing', evidence=[]), CHECK_THREE)['answers'][0]
        self.assertIn('Cannot be checked', answer['result'])
        self.assertIn('submit StaffJudgment', answer['result'])


class VerifierAndWiringTests(unittest.TestCase):
    def test_tool_loop_on_an_open_issue_matches_v6_and_records_the_contract(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE7_V7, model_instance=scripted(CHECK_FIVE, quiet()))
        self.assertEqual((r['model_status'], r['decision'], r['validation_errors']), ('wiring_only', 'silence', []))
        self.assertEqual((r['judgment']['contract'], r['judgment']['against_action_refs']), (V.PHASE7_V7, ['G2']))
        self.assertEqual(r['judgment']['condition_checks'][0]['bearing'], 'against')

    def test_a_handled_issue_ends_in_silence_without_a_review_turn(self):
        r = decide(coached(WHEN_THREE, issue_state='resolved'), prompt_version=V.PHASE7_V7,
                   model_instance=scripted(CHECK_THREE, quiet(against_action_refs=[], fact_refs=['F1'], reason='The issue in F1 is already handled.')))
        self.assertEqual((r['model_status'], r['decision'], r['review_attempted'], r['validation_errors']), ('wiring_only', 'silence', False, []))

    def test_action_on_a_handled_issue_is_still_a_finding_and_the_server_does_not_pick(self):
        r = decide(coached(WHEN_THREE, issue_state='resolved'), prompt_version=V.PHASE7_V7, model_instance=scripted(CHECK_THREE, judged(), judged()))
        self.assertEqual((r['model_status'], r['decision'], r['judgment']), ('invalid', 'hold', None))
        self.assertIn('action_for_closed_or_duplicate_issue', r['validation_errors'])
        self.assertEqual(r['raw_decision']['decision'], 'action')

    def test_refused_threshold_then_the_stated_one_inside_one_tool_loop(self):
        wrong = {'guidance_ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 2, 'guidance_says': 'task_only_when_true'}
        right = {'guidance_ref': 'G2', 'quantity': 'highest_total_score', 'comparison': '>=', 'value': 20, 'guidance_says': 'task_only_when_true'}
        r = decide(coached(AFTER_TWENTY), prompt_version=V.PHASE7_V7, model_instance=scripted(wrong, right, quiet()))
        self.assertEqual((r['model_status'], r['decision'], r['review_attempted']), ('wiring_only', 'silence', False))
        self.assertEqual([c['value'] for c in r['judgment']['condition_checks']], [20])
        # a judgment that never checked with the stated number is not accepted
        r = decide(coached(AFTER_TWENTY), prompt_version=V.PHASE7_V7, model_instance=scripted(wrong, judged(), judged()))
        self.assertEqual(r['model_status'], 'invalid')
        self.assertIn('score_condition_not_checked', r['validation_errors'])

    def test_server_guards_and_the_remote_gate_are_unchanged(self):
        r = decide(coached(WHEN_THREE, issue_state='resolved'), prompt_version=V.PHASE7_V7, model_instance=scripted(judged()), use_pregate=True)
        self.assertEqual((r['model_status'], r['decision'], r['server_guard']['guard']), ('server_guard', 'silence', 'lifecycle_closed'))
        r = decide(coached(WHEN_THREE, content_kind='consented'), mode='groq', prompt_version=V.PHASE7_V7)
        self.assertEqual((r['model_status'], r['validation_errors']), ('blocked', ['cloud_consent_not_established']))

    def test_contract_source_names_no_case_and_changes_no_prompt(self):
        source = (ROOT / 'crewus/judgment7.py').read_text(encoding='utf-8')
        for name in ('phase5_fresh_cases.json', 'hackathon_judgment_cases.json', 'hackathon_judgment_cases_c.json'):
            for case in json.loads((ROOT / 'evals' / name).read_text(encoding='utf-8'))['cases']:
                self.assertNotIn(case['id'], source)
        self.assertEqual(V.PROMPT_P7, V6.PROMPT_P6)


class StorageTests(V6Storage):
    """A v7 judgment is stored under the v6 rules plus one: a stored check must use a number its guidance item states."""

    def result(self, issue, *turns):
        c = self.w.context(self.d, issue)
        r = decide(c, prompt_version=V.PHASE7_V7, model_instance=scripted(*turns))
        r['context_hash'] = c['context_hash']
        return r, c

    def test_a_stored_check_with_a_number_the_item_does_not_state_is_refused(self):
        issue = self.issue()
        ref = self.guidance_ref(self.w.context(self.d, issue))
        r, _c = self.result(issue, {**CHECK_FIVE, 'guidance_ref': ref}, quiet(against_action_refs=[ref]))
        self.assertEqual(r['judgment']['contract'], V.PHASE7_V7)
        self.assertTrue(self.w.apply_decision(self.d, issue, r)['applied'])
        other = self.issue(source='t')
        r2, _c = self.result(other, {**CHECK_FIVE, 'guidance_ref': ref}, quiet(against_action_refs=[ref]))
        check = {**r2['judgment']['condition_checks'][0], 'value': 6}     # six is not written in the item; the engine's answer for 6 is the same
        forged = {**r2, 'judgment': {**r2['judgment'], 'condition_checks': [check]}}
        self.assertEqual(self.w.apply_decision(self.d, other, forged)['validation_errors'], ['condition check uses a number the guidance does not state'])


del V6Storage   # imported only as a base class: the v6 storage tests are not run a second time from this module


if __name__ == '__main__':
    unittest.main()
