"""Phase 5 judgment contract (phase5-staff-v5): citeable guidance, schema errors answered inside the tool loop,
one review turn on an integrity finding, guards reported apart.

Wiring tests drive the real Deep Agents tool loop with a scripted chat model; they verify the contract and the
guards, never model quality (status wiring_only).
"""
import json
import unittest

from langchain_core.messages import AIMessage

from crewus import judgment as J
from crewus import judgment5 as V
from crewus.agent import ScriptedModel
from crewus.decision import decide
from tests.test_phase4_judgment import ctx, sequence

READS = {'get_observation': 1, 'get_coach_context': 1}


def judged(**changes):
    base = {'fact_refs': ['F4'], 'supports_action_refs': ['G2'], 'against_action_refs': [],
            'reason': 'The opponent run in F4 is what this coach asks staff to review.', 'importance': 'high', 'decision': 'action',
            'staff_roles': ['video_analyst'], 'draft': 'Prepare the clip timeline of this opponent run for the staff review.'}
    base.update(changes)
    return base


def quiet(kind='silence', **changes):
    base = {'fact_refs': ['F1'], 'supports_action_refs': [], 'against_action_refs': [], 'reason': 'Nothing new to do.', 'importance': 'low',
            'decision': kind, 'staff_roles': [], 'draft': ''}
    base.update(changes)
    return base


def submit(args, call_id):
    return AIMessage(content='', tool_calls=[{'name': 'StaffJudgment', 'args': args, 'id': call_id}])


def scripted(*turns):
    """Reads, then the given model turns in order (a dict is a StaffJudgment submission, a str is plain text)."""
    calls = [AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': 'r1'}]),
             AIMessage(content='', tool_calls=[{'name': 'get_coach_context', 'args': {}, 'id': 'r2'}])]
    for i, t in enumerate(turns):
        calls.append(submit(t, f'd{i}') if isinstance(t, dict) else AIMessage(content=t))
    return ScriptedModel(responses=calls + [AIMessage(content='done')] * 3)


def no_standing(**changes):
    return ctx(coach_preferences=[], **changes)


class GuidanceScopeTests(unittest.TestCase):
    def test_every_written_guidance_item_has_a_ref_even_without_standing_preferences(self):
        _obs, coach, _sheet, prefs, guidance = V.scope_v5(no_standing())
        self.assertEqual(prefs, {})
        self.assertEqual([(g['ref'], g['kind']) for g in guidance], [('G1', 'focus'), ('G2', 'intervention_preference')])
        self.assertEqual(coach['guidance'], guidance)
        # The Phase 4 failure: with no standing preference, citing the coach's intervention preference was a schema error.
        with self.assertRaises(Exception):
            J.judgment_schema(['F4'], []).model_validate({'fact_refs': ['F4'], 'reason': 'x', 'coach_relation': 'calls_for_action', 'importance': 'high',
                                                          'decision': 'action', 'staff_roles': [], 'applied_preference_refs': ['P1'], 'draft': 'x'})
        self.assertEqual(V.verify_judgment(no_standing(), judged(), READS)['errors'], [])

    def test_lessons_and_one_time_instruction_keep_their_own_refs(self):
        c = ctx(observation_notes='Statistics only for this one.')
        guidance = V.scope_v5(c)[4]
        self.assertEqual([(g['ref'], g['kind']) for g in guidance],
                         [('G1', 'focus'), ('G2', 'intervention_preference'), ('P1', 'revision_lesson'), ('N1', 'one_time_instruction')])
        check = V.verify_judgment(c, judged(supports_action_refs=['G2', 'P1']), READS)
        self.assertEqual((check['errors'], check['pref_ids']), ([], ['pref-1']))

    def test_single_point_is_not_stated_as_a_run(self):
        by = {f['key']: f for f in J.fact_sheet(ctx(score_sequence=sequence('HAHA')))}
        self.assertIn('No scoring run in progress: the last 1 point went to the OPPONENT', by['score_runs']['statement'])
        self.assertNotIn('in a row', by['score_runs']['statement'])
        self.assertIn('연속 득점이 아님', by['score_runs']['ko'])


class ConsistencyTests(unittest.TestCase):
    def errors(self, raw, c=None):
        return V.verify_judgment(c or ctx(), raw, READS)['errors']

    def test_hold_needs_an_unverified_fact(self):
        self.assertEqual(self.errors(quiet('hold')), ['hold_without_unverified_fact'])
        for status in ('missing', 'conflicting', 'unknown'):
            self.assertEqual(self.errors(quiet('hold', fact_refs=['F2', 'F3']), ctx(evidence_status=status)), [])   # may cite the withheld-facts row

    def test_action_against_the_models_own_lists_is_a_finding(self):
        self.assertEqual(self.errors(judged(against_action_refs=['P1'])), ['action_contradicts_own_assessment'])
        self.assertEqual(self.errors(judged(supports_action_refs=[])), ['action_without_supporting_guidance'])
        self.assertEqual(self.errors(judged(supports_action_refs=['G2'], against_action_refs=['G2'])),
                         ['guidance_ref_in_both_lists', 'action_contradicts_own_assessment'])

    def test_one_time_instruction_outranks_standing_text_in_both_directions(self):
        c = ctx(observation_notes='Open a staff review for this one even though I usually wait.')
        self.assertEqual(self.errors(judged(supports_action_refs=['N1'], against_action_refs=['P1']), c), [])
        self.assertEqual(self.errors(judged(supports_action_refs=['G2'], against_action_refs=['N1']), c), ['action_contradicts_own_assessment'])

    def test_silence_against_the_models_own_lists_is_a_finding(self):
        self.assertEqual(self.errors(quiet(supports_action_refs=['G2'])), ['silence_contradicts_own_assessment'])
        self.assertEqual(self.errors(quiet(supports_action_refs=['G2'], against_action_refs=['P1'])), [])
        self.assertEqual(self.errors(quiet(supports_action_refs=['G2']), ctx(issue_state='resolved')), [])       # closed issue: nothing to do

    def test_action_on_unverified_evidence_is_a_finding_and_a_withheld_row_cannot_back_it(self):
        errs = self.errors(judged(fact_refs=['F3']), ctx(evidence_status='conflicting'))
        self.assertIn('action_without_valid_evidence', errs)
        self.assertIn('action_without_fact_ref', errs)

    def test_review_message_reports_findings_without_naming_a_decision_to_take(self):
        for code, text in V.REVIEW_FINDINGS.items():
            self.assertNotRegex(text, r'(?i)\b(choose|must be|should be|change (it|the decision) to)\s+(action|silence|hold)\b', code)
        message = V.review_message(['hold_without_unverified_fact'])
        self.assertIn('does not choose the decision', message)


class GroundingTests(unittest.TestCase):
    def check(self, raw, c=None):
        return V.verify_judgment(c or ctx(), raw, READS)

    def test_guidance_refs_are_references_not_numbers(self):
        self.assertEqual(self.check(judged(reason='G2 asks for a review of the run in F4; P1 routes it to staff.'))['errors'], [])
        self.assertEqual(self.check(judged(reason='G9 asks for a review of the run in F4.'))['errors'], ['unverified_numeric_claim'])   # not a ref that exists

    def test_a_verbatim_quote_of_the_coach_is_not_a_claim_about_the_match(self):
        c = ctx(coach_profile={'focus': 'serve reception', 'version': 3, 'intervention_preference': 'Prepare a staff review when the opponent scores two or more points in a row.'})
        quoted = quiet('hold', fact_refs=['F2', 'F3'], reason='The condition (the opponent scores two or more points in a row) cannot be verified.')
        self.assertEqual(self.check(quoted, {**c, 'evidence_status': 'missing'})['errors'], [])
        # The same number in the model's own words is still a claim and is still checked against the cited facts.
        claimed = judged(reason='The opponent scored two in a row.')
        self.assertEqual(self.check(claimed, c)['errors'], ['unverified_numeric_claim'])
        self.assertEqual(self.check(judged(reason='The opponent scored 9 straight points.'), c)['errors'], ['unverified_numeric_claim'])

    def test_a_count_spelled_out_in_a_cited_fact_is_grounded(self):
        c = ctx(evidence_status='conflicting')
        self.assertEqual(self.check(quiet('hold', fact_refs=['F2'], reason='Two readings disagree, so the evidence is not usable.'), c)['errors'], [])
        self.assertEqual(self.check(quiet('hold', fact_refs=['F1'], reason='Two readings disagree, so the evidence is not usable.'), c)['errors'],
                         ['unverified_numeric_claim'])                                                             # fact not cited


class SDKWiringTests(unittest.TestCase):
    def test_tool_loop_returns_judgment_with_guidance_bearings(self):
        r = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(judged(supports_action_refs=['G2', 'P1'])))
        self.assertEqual((r['model_status'], r['decision'], r['tool_calls']), ('wiring_only', 'action', READS))
        self.assertEqual((r['coach_focus'], r['staff_roles'], r['applied_preference_ids']), ('serve reception', ['video_analyst'], ['pref-1']))
        j = r['judgment']
        self.assertEqual((j['contract'], j['coach_relation'], j['supports_action_refs'], j['against_action_refs']), (V.PHASE5_V5, 'calls_for_action', ['G2', 'P1'], []))
        self.assertEqual([(g['ref'], g['bearing']) for g in j['guidance']], [('G2', 'supports'), ('P1', 'supports')])
        self.assertEqual((r['review_attempted'], r['schema_rejections'], [a['strategy'] for a in r['model_attempts']]), (False, [], ['tool']))
        read = json.loads(next(t['result'] for t in r['trace'] if t.get('tool_result') == 'get_coach_context'))
        self.assertEqual([g['ref'] for g in read['guidance']], ['G1', 'G2', 'P1'])
        self.assertNotIn('standing_preferences', read)

    def test_schema_error_is_answered_inside_the_loop_and_the_rejected_attempt_is_kept(self):
        wrong = judged(supports_action_refs=['P7'])                      # a ref that does not exist
        r = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(wrong, judged()))
        self.assertEqual((r['model_status'], r['decision']), ('wiring_only', 'action'))
        self.assertEqual(len(r['schema_rejections']), 1)
        self.assertEqual(r['schema_rejections'][0]['args']['supports_action_refs'], ['P7'])
        self.assertIn('supports_action_refs', r['schema_rejections'][0]['error'])
        self.assertEqual([a['strategy'] for a in r['model_attempts']], ['tool'])          # same conversation, no context-free fallback call
        self.assertEqual(r['tool_calls'], READS)                                          # nothing was read again

    def test_repeated_schema_errors_end_in_a_held_output_not_a_degenerate_decision(self):
        wrong = judged(supports_action_refs=['P7'])
        r = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(*[wrong] * (V.MAX_SCHEMA_REJECTIONS + 1), judged()))
        self.assertEqual((r['model_status'], r['decision'], r['raw_decision'], r['judgment']), ('invalid', 'hold', None, None))
        self.assertIn('schema_rejection_budget_exhausted', r['validation_errors'])
        self.assertEqual(len(r['schema_rejections']), V.MAX_SCHEMA_REJECTIONS + 1)

    def test_contradiction_gets_one_review_turn_and_both_passes_are_recorded(self):
        r = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(quiet('hold'), judged()))
        self.assertEqual((r['model_status'], r['decision'], r['review_attempted'], r['review_findings']),
                         ('wiring_only', 'action', True, ['hold_without_unverified_fact']))
        self.assertEqual(r['first_pass'], {'decision': 'hold', 'errors': ['hold_without_unverified_fact']})
        self.assertEqual((r['first_raw_decision']['decision'], r['raw_decision']['decision']), ('hold', 'action'))
        self.assertEqual([a['strategy'] for a in r['model_attempts']], ['tool', 'review'])
        self.assertEqual(r['tool_calls'], READS)

    def test_review_never_replaces_the_decision(self):
        same = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(quiet('hold'), quiet('hold')))       # the model insists
        self.assertEqual((same['model_status'], same['validation_errors'], same['decision'], same['judgment']),
                         ('invalid', ['hold_without_unverified_fact'], 'hold', None))
        self.assertEqual(same['raw_decision']['decision'], 'hold')
        silent = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(quiet('hold'), 'I stand by my answer.'))
        self.assertEqual(silent['model_status'], 'invalid')
        self.assertIn('review_without_resubmission', silent['validation_errors'])
        self.assertEqual(silent['raw_decision']['decision'], 'hold')                       # the first pass stays on record, unchanged
        off = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted(judged(reason='The opponent scored 9 straight points.'), judged()))
        self.assertEqual((off['first_pass']['errors'], off['model_status']), (['unverified_numeric_claim'], 'wiring_only'))

    def test_plain_text_answer_gets_one_reminder_in_the_same_conversation(self):
        r = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted('The opponent run needs a review.', judged()))
        self.assertEqual((r['model_status'], r['decision'], [a['strategy'] for a in r['model_attempts']]), ('wiring_only', 'action', ['tool', 'reminder']))
        none = decide(ctx(), prompt_version=V.PHASE5_V5, model_instance=scripted('No.', 'Still no.'))
        self.assertEqual((none['model_status'], none['decision'], none['raw_decision']), ('invalid', 'hold', None))
        self.assertIn('structured_response_missing', none['validation_errors'])

    def test_server_guards_run_first_on_the_service_path_and_are_not_agent_decisions(self):
        r = decide(ctx(issue_state='resolved'), prompt_version=V.PHASE5_V5, model_instance=scripted(judged()), use_pregate=True)
        self.assertEqual((r['model_status'], r['decision'], r['server_guard']['guard'], r['tool_calls']), ('server_guard', 'silence', 'lifecycle_closed', {'get_observation': 0, 'get_coach_context': 0}))
        r = decide(ctx(evidence_status='missing'), prompt_version=V.PHASE5_V5, model_instance=scripted(judged()), use_pregate=True)
        self.assertEqual((r['model_status'], r['decision'], r['server_guard']['guard']), ('server_guard', 'hold', 'evidence_not_usable'))

    def test_remote_never_receives_real_source_data(self):
        r = decide(ctx(content_kind='consented'), mode='groq', prompt_version=V.PHASE5_V5)
        self.assertEqual((r['model_status'], r['validation_errors']), ('blocked', ['cloud_consent_not_established']))


if __name__ == '__main__':
    unittest.main()
