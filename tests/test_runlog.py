"""Execution records are assembled from real run results; nothing in them is written by hand."""
import json
import unittest

from crewus import crew_agent as C
from crewus import judgment6 as V6
from crewus import runlog
from crewus.decision import decide
from tests.test_hackathon_prep import Fixture, READS
from tests.test_phase6_judgment import CHECK_FIVE, ONLY_FIVE, coached, judged, quiet, scripted
from langchain_core.messages import AIMessage
from crewus.agent import ScriptedModel

EVENT = {'kind': 'score_display_change', 'media_ms': 5000}
DIRECTOR = {'actor_id': 'director', 'role': 'director'}


class JudgmentRecordTests(unittest.TestCase):
    def test_agent_silence_records_what_was_read_checked_and_applied(self):
        ctx = coached(ONLY_FIVE)
        r = decide(ctx, prompt_version=V6.PHASE6_V6, model_instance=scripted(CHECK_FIVE, quiet()))
        rec = runlog.judgment_record(r, ctx, input_event=EVENT, actor=DIRECTOR, path='agent_only', case='x')
        self.assertTrue(rec['run_id'].startswith('run-'))
        self.assertEqual((rec['judgment']['state'], rec['judgment']['state_ko'], rec['judgment']['decided_by']), ('SILENT', '침묵', 'agent'))
        self.assertEqual(rec['data_read'], ['get_observation', 'get_coach_context'])
        self.assertEqual([t['tool'] for t in rec['tool_calls']], ['get_observation', 'get_coach_context', 'check_condition', 'StaffJudgment'])
        check = rec['references']['condition_checks'][0]
        self.assertEqual((check['args']['value'], check['answer']['value_now'], check['answer']['condition_true']), (5, 4, False))
        self.assertEqual([(g['ref'], g['bearing']) for g in rec['applied_guidance']], [('G2', 'against')])
        self.assertEqual((rec['output'], rec['approval'], rec['delivery']), (None, None, None))
        self.assertEqual((rec['contract'], rec['tracing']['langsmith'], rec['api_cost_usd']), (V6.PHASE6_V6, False, 0))
        json.dumps(rec)

    def test_a_server_guard_is_never_recorded_as_an_agent_decision(self):
        ctx = coached(ONLY_FIVE, evidence_status='missing')
        r = decide(ctx, prompt_version=V6.PHASE6_V6, model_instance=scripted(judged()), use_pregate=True)
        rec = runlog.judgment_record(r, ctx, input_event=EVENT, actor=DIRECTOR, path='service')
        self.assertEqual((rec['judgment']['state'], rec['judgment']['decided_by'], rec['tool_calls']), ('DEFER', 'server_guard:evidence_not_usable', []))
        self.assertIsNone(rec['judgment']['agent_output_valid'])

    def test_an_output_that_failed_verification_is_a_safe_hold_and_keeps_the_models_label(self):
        ctx = coached(ONLY_FIVE)
        insists = judged(supports_action_refs=['G1'])
        r = decide(ctx, prompt_version=V6.PHASE6_V6, model_instance=scripted(CHECK_FIVE, insists, insists))
        rec = runlog.judgment_record(r, ctx, input_event=EVENT, actor=DIRECTOR, path='agent_only')
        self.assertEqual((rec['judgment']['state'], rec['judgment']['decided_by'], rec['judgment']['decision']), ('DEFER', 'safe_hold:agent_output_not_valid', 'action'))
        self.assertTrue(rec['judgment']['review_turn'])
        self.assertIn('own_check_result_not_followed', rec['judgment']['validation_errors'])
        self.assertIsNone(rec['output'])


    def test_service_record_takes_guidance_and_checks_from_the_stored_judgment_when_the_trace_is_reduced(self):
        ctx = coached(ONLY_FIVE)
        r = decide(ctx, prompt_version=V6.PHASE6_V6, model_instance=scripted(CHECK_FIVE, quiet()))
        stored_check = {'ref': 'G2', 'quantity': 'opponent_points_in_a_row_now', 'comparison': '>=', 'value': 5, 'value_now': 4, 'met': False,
                        'guidance_says': 'task_only_when_true', 'bearing': 'against', 'fact_ref': 'F4'}
        reduced = {**r, 'trace': [{k: v for k, v in t.items() if k in ('tool', 'id', 'tool_result')} for t in r['trace']], 'raw_decision': {'decision': 'silence'},
                   'judgment': {**(r.get('judgment') or {}), 'guidance': [{'ref': 'G2', 'kind': 'intervention_preference', 'text': ONLY_FIVE, 'bearing': 'against'}],
                                'condition_checks': [stored_check]}}
        rec = runlog.judgment_record(reduced, ctx, input_event=EVENT, actor=DIRECTOR, path='service')
        self.assertEqual([(g['ref'], g['bearing']) for g in rec['applied_guidance']], [('G2', 'against')])
        self.assertEqual(rec['references']['condition_checks'], [{'stored_check': stored_check, 'note': 'as recomputed by the engine when the judgment was stored'}])


class PrepRecordTests(Fixture):
    def test_prep_record_shows_the_director_item_its_check_and_the_selection(self):
        s = self.scope('prep_a_reception_first')
        good = {'director_sets_focus_refs': ['K3'], 'director_not_applicable_refs': [], 'focus_ref': 'M1', 'basis_refs': ['G1'], 'guidance_refs': ['K1'],
                'reason': 'The reception-first philosophy in K3 and the approved goal G1 point at M1.'}
        calls = [AIMessage(content='', tool_calls=[{'name': 'get_player_record', 'args': {}, 'id': 'r1'}]),
                 AIMessage(content='', tool_calls=[{'name': 'get_team_guidance', 'args': {}, 'id': 'r2'}]),
                 AIMessage(content='', tool_calls=[{'name': 'check_player_condition', 'args': {'guidance_ref': 'K3', 'about': 'reception', 'condition': 'got_worse'}, 'id': 'c1'}]),
                 AIMessage(content='', tool_calls=[{'name': 'PlayerPrep', 'args': good, 'id': 'd1'}])]
        run = C.decide_prep(s, model_instance=ScriptedModel(responses=calls + [AIMessage(content='done')] * 3), contract=C.PREP_V2)
        run['scope'] = s
        run['input_event'] = {'kind': 'player_prep_due'}
        rec = runlog.prep_record({'record': run, 'wall_at': 1.0, 'origin': 'demo_replay', 'work': None})
        self.assertEqual((rec['kind'], rec['judgment']['state'], rec['judgment']['decided_by'], rec['contract']), ('player_preparation', 'INTERVENE', 'agent', C.PREP_V2))
        self.assertEqual(rec['references']['director_sets_focus_refs'], ['K3'])
        self.assertIn('TRUE for this player', rec['references']['condition_checks'][0]['answer']['result'])
        self.assertEqual([(g['ref'], g.get('role')) for g in rec['applied_guidance']], [('K3', 'sets_focus'), ('K1', None)])
        self.assertEqual(rec['judgment']['focus_metric'], 'reception_positive_rate')
        self.assertEqual(run['tool_calls'], {**READS, 'check_player_condition': 1})


if __name__ == '__main__':
    unittest.main()
