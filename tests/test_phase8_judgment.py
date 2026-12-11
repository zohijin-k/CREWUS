"""Judgment contract phase8-staff-v8: v7 plus one last tool-free request when no judgment was submitted.

Wiring tests drive the real Deep Agents loop with a scripted chat model; they verify the contract, never model
quality (status wiring_only).
"""
import json
import unittest
from pathlib import Path

from crewus import judgment7 as V7
from crewus import judgment8 as V
from crewus.decision import decide
from tests.test_phase6_judgment import CHECK_FIVE, CHECK_THREE, ONLY_FIVE, WHEN_THREE, coached, judged, quiet, scripted

ROOT = Path(__file__).resolve().parents[1]


def attempts(r):
    return [a['strategy'] for a in r['model_attempts']]


class FinalSubmissionTests(unittest.TestCase):
    def test_a_tool_submission_is_used_as_before_and_no_final_request_is_made(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE8_V8, model_instance=scripted(CHECK_FIVE, quiet()))
        self.assertEqual((r['model_status'], r['decision'], attempts(r)), ('wiring_only', 'silence', ['tool']))
        self.assertEqual(r['judgment']['contract'], V.PHASE8_V8)

    def test_plain_text_twice_then_the_final_request_returns_the_structure(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE8_V8, model_instance=scripted(CHECK_FIVE, 'Nothing is needed.', 'As I said, nothing.', json.dumps(quiet())))
        self.assertEqual(attempts(r), ['tool', 'reminder', 'final_submission'])
        self.assertEqual((r['model_status'], r['decision'], r['validation_errors']), ('wiring_only', 'silence', []))
        self.assertIn({'stage': 'final_submission'}, r['trace'])
        self.assertEqual(r['judgment']['condition_checks'][0]['bearing'], 'against')

    def test_the_final_reply_is_verified_like_any_other_and_the_server_does_not_pick(self):
        wrong = json.dumps(judged())            # action although its own check was against a task
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE8_V8, model_instance=scripted(CHECK_FIVE, 'text', 'text', wrong, 'still text', 'text', wrong))
        self.assertEqual((r['model_status'], r['decision'], r['judgment']), ('invalid', 'hold', None))
        self.assertIn('own_check_result_not_followed', r['validation_errors'])
        self.assertEqual(r['raw_decision']['decision'], 'action')
        self.assertEqual(attempts(r), ['tool', 'reminder', 'final_submission', 'review', 'reminder', 'final_submission'])

    def test_a_handled_issue_with_no_tool_submission_ends_in_silence(self):
        closed = json.dumps(quiet(against_action_refs=[], fact_refs=['F1'], reason='The issue in F1 is already handled.'))
        r = decide(coached(WHEN_THREE, issue_state='resolved'), prompt_version=V.PHASE8_V8, model_instance=scripted(CHECK_THREE, 'Done.', 'Done.', closed))
        self.assertEqual((r['model_status'], r['decision'], r['validation_errors']), ('wiring_only', 'silence', []))

    def test_the_final_request_restates_what_was_read_and_checked_and_suggests_nothing(self):
        session = {'check_answers': [{'call': dict(CHECK_FIVE), 'answer': {'condition_true': False}}]}
        text = V.final_submission_text({'observation': {'verified_facts': [{'ref': 'F1'}]}, 'coach': {'guidance': [{'ref': 'G2', 'text': ONLY_FIVE}]}, 'session': session, 'note': ''})
        self.assertIn('"ref": "F1"', text)
        self.assertIn(ONLY_FIVE, text)
        self.assertIn('"condition_true": false', text)
        for word in ('silence', 'hold', 'action'):
            self.assertNotIn(word, text.replace(ONLY_FIVE, ''))
        self.assertIn('none were made', V.final_submission_text({'observation': {}, 'coach': {}, 'session': {}, 'note': ''}))

    def test_without_a_final_reply_the_run_is_a_safe_hold(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V.PHASE8_V8, model_instance=scripted(CHECK_FIVE, 'text', 'text', 'not json at all'))
        self.assertEqual((r['model_status'], r['decision']), ('invalid', 'hold'))
        self.assertTrue({'structured_response_missing'} & set(r['validation_errors']) or any(e.startswith('final_submission_failed') for e in r['validation_errors']))

    def test_v7_is_unchanged_no_final_request(self):
        r = decide(coached(ONLY_FIVE), prompt_version=V7.PHASE7_V7, model_instance=scripted(CHECK_FIVE, 'text', 'text', json.dumps(quiet())))
        self.assertEqual((r['model_status'], attempts(r)), ('invalid', ['tool', 'reminder']))
        self.assertEqual(r['validation_errors'], ['structured_response_missing'])

    def test_guards_and_remote_gate_unchanged_and_no_case_text_in_the_contract(self):
        r = decide(coached(WHEN_THREE, issue_state='resolved'), prompt_version=V.PHASE8_V8, model_instance=scripted(judged()), use_pregate=True)
        self.assertEqual((r['model_status'], r['server_guard']['guard']), ('server_guard', 'lifecycle_closed'))
        r = decide(coached(WHEN_THREE, content_kind='consented'), mode='groq', prompt_version=V.PHASE8_V8)
        self.assertEqual((r['model_status'], r['validation_errors']), ('blocked', ['cloud_consent_not_established']))
        source = (ROOT / 'crewus/judgment8.py').read_text(encoding='utf-8')
        for name in ('phase5_fresh_cases.json', 'hackathon_judgment_cases.json', 'hackathon_judgment_cases_c.json', 'hackathon_judgment_cases_d.json'):
            for case in json.loads((ROOT / 'evals' / name).read_text(encoding='utf-8'))['cases']:
                self.assertNotIn(case['id'], source)
        self.assertEqual(V.PROMPT_P8, V7.PROMPT_P7)


if __name__ == '__main__':
    unittest.main()
