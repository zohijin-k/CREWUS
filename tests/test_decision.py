import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import tempfile, json, io
from contextlib import redirect_stdout
from crewus.decision import decide, verify, provider_block_reason, _provider, _scope, _is_quota_error, _base_result
from langchain_core.messages import AIMessage
from crewus.agent import ScriptedModel


def context(**changes):
    base = {'team_id':'team-a','event_id':'ev-a','issue_id':'issue-a','issue_state':'new','evidence_status':'confirmed',
      'coach_profile':{'focus':'blocking','version':3},'evidence':[{'evidence_id':'clip-actual','team_id':'team-a','home':16,'away':8}],
      'analytics':{'last_display_score':[16,8],'rotation':None,'rally_count':None},'content_kind':'synthetic','context_hash':'server-hash'}
    base.update(changes);return base


def action(**changes):
    base={'decision':'action','reason':'Score display alone cannot establish technique.','draft':'Review additional blocking footage against the score display.','evidence_refs':['E1'],'stats_refs':['S1'],'coach_focus':'blocking'}
    base.update(changes);return base


def no_action(kind):
    return {'decision':kind,'reason':'No further action.','draft':'','evidence_refs':[],'stats_refs':[],'coach_focus':''}


class IntegrityTests(unittest.TestCase):
    def test_exact_ids_and_trusted_stat_keys(self):
        errors, refs, stats=verify(context(),action())
        self.assertEqual((errors,refs,stats),([],['clip-actual'],['last_display_score']))
    def test_fabricated_evidence_ref(self):
        self.assertIn('unknown_evidence_ref',verify(context(),action(evidence_refs=['invented']))[0])
    def test_fabricated_stat_ref(self):
        self.assertIn('unknown_stats_ref',verify(context(),action(stats_refs=['rotation']))[0])
    def test_fabricated_text_number(self):
        self.assertIn('unverified_numeric_claim',verify(context(),action(reason='Score 25 to 5.'))[0])
    def test_fabricated_player(self):
        self.assertIn('unverified_player_identity',verify(context(),action(draft='Player Alex blocked effectively.'))[0])
    def test_false_delivery_claim(self):
        self.assertIn('false_execution_claim',verify(context(),action(draft='Message sent to athlete.'))[0])
    def test_score_clip_does_not_show_technique(self):
        result=action(draft='Verify the synthetic replay footage showing blocking technique.')
        self.assertIn('unsupported_score_only_technique_claim',verify(context(),result)[0])
    def test_score_cannot_prove_technique(self):
        self.assertIn('unsupported_score_only_technique_claim',verify(context(),action(reason='The score display proves blocking technique.'))[0])
    def test_later_unrelated_negation_does_not_erase_technique_claim(self):
        result=action(draft='Existing footage shows blocking technique but cannot prove rally outcome.')
        self.assertIn('unsupported_score_only_technique_claim',verify(context(),result)[0])
    def test_additional_evidence_request_is_not_current_technique_claim(self):
        result=action(draft='Request additional footage showing blocking technique; score display alone cannot show technique.')
        self.assertEqual(verify(context(),result)[0],[])
    def test_objective_score_review_without_technique_claim(self):
        c=context(coach_profile={'focus':'score trend review','version':1})
        result=action(draft='Review score display clips for score trend review.',coach_focus='score trend review')
        self.assertEqual(verify(c,result)[0],[])
    def test_cross_team(self):
        self.assertIn('invalid_schema_or_context',verify(context(evidence=[{'evidence_id':'foreign','team_id':'team-b'}]),action())[0])
    def test_missing_evidence(self):
        self.assertIn('action_without_valid_evidence',verify(context(evidence_status='missing',evidence=[]),action(evidence_refs=[]))[0])
    def test_duplicate_and_closed_actions(self):
        for state in ('duplicate','resolved','rejected','delivered','approved','pending_review','cancelled'):
            self.assertIn('action_for_closed_or_duplicate_issue',verify(context(issue_state=state),action())[0])
    def test_nonaction_has_artifact(self):
        self.assertIn('non_action_has_artifact',verify(context(),action(decision='silence'))[0])
    def test_non_action_does_not_invent_professional_decision(self):
        # A new event can warrant silence. Guard does not choose a label for the model.
        self.assertEqual(verify(context(),no_action('silence'))[0],[])
        self.assertEqual(verify(context(issue_state='duplicate'),no_action('hold'))[0],[])
    def test_read_is_required(self):
        self.assertIn('context_read_missing',verify(context(),action(),read_called=False)[0])
    def test_unknown_focus_rejected(self):
        self.assertIn('unverified_coach_focus',verify(context(),action(coach_focus='serve reception'))[0])
    def test_strict_schema(self):
        self.assertEqual(verify(context(),action(extra='fake'))[0],['invalid_schema_or_context'])
    def test_cloud_real_consent_gate(self):
        result=decide(context(content_kind='consented'),mode='cloud')
        self.assertEqual(result['model_status'],'blocked');self.assertIn('cloud_consent_not_established',result['validation_errors'])
    def test_server_intent_is_data_not_a_forced_decision(self):
        intent={'kind':'director_evidence_review','requested':True,'authorized_role':'director'}
        c=context(review_intent=intent)
        self.assertEqual(_scope(c)[0]['review_intent'],intent)
        self.assertEqual(verify(c,no_action('hold'))[0],[])
        self.assertEqual(verify(c,no_action('silence'))[0],[])
    def test_invalid_intent_fails_closed(self):
        invalid={'kind':'director_evidence_review','requested':True,'authorized_role':'player'}
        self.assertEqual(verify(context(review_intent=invalid),action())[0],['invalid_schema_or_context'])
    def test_arbitrary_prompt_version_blocked(self):
        r=decide(context(),prompt_version='unapproved-prompt')
        self.assertEqual(r['validation_errors'],['invalid_prompt_version']);self.assertFalse(r['trace'])

class FreeProviderTests(unittest.TestCase):
    @patch.dict('os.environ', {'OPENAI_API_KEY':'never-use-this'}, clear=True)
    def test_paid_legacy_cloud_route_disabled_even_with_key(self):
        self.assertEqual(provider_block_reason('cloud','gpt-paid'),'paid_api_disabled')
        result=decide(context(),mode='cloud',model='gpt-paid')
        self.assertEqual(result['model_status'],'blocked');self.assertEqual(result['validation_errors'],['paid_api_disabled'])
        self.assertFalse(result['trace'])

    @patch.dict('os.environ', {'GROQ_API_KEY':'dummy-test-key'}, clear=True)
    def test_remote_requires_explicit_free_account_confirmation(self):
        self.assertEqual(provider_block_reason('groq','openai/gpt-oss-20b'),'free_only_account_confirmation_required')

    @patch.dict('os.environ', {'CREWUS_FREE_PROVIDER_CONFIRMED':'gemini'}, clear=True)
    def test_remote_key_missing_is_blocked(self):
        result=decide(context(),mode='gemini',model='gemini-4-hydrogen')
        self.assertEqual(result['validation_errors'],['missing_free_api_credentials'])

    @patch.dict('os.environ', {'CREWUS_FREE_PROVIDER_CONFIRMED':'gemini','GEMINI_API_KEY':'dummy-test-key'}, clear=True)
    def test_remote_disallows_unverified_model(self):
        self.assertEqual(provider_block_reason('gemini','gemini-4-carbon'),'model_not_in_documented_free_allowlist')

    @patch.dict('os.environ', {'CREWUS_FREE_PROVIDER_CONFIRMED':'groq','GROQ_API_KEY':'dummy-test-key'}, clear=True)
    def test_remote_never_sends_real_evidence(self):
        result=decide(context(content_kind='consented'),mode='groq',model='openai/gpt-oss-20b')
        self.assertEqual(result['validation_errors'],['cloud_consent_not_established'])
        self.assertFalse(result['trace'])

    @patch.dict('os.environ', {'CREWUS_FREE_PROVIDER_CONFIRMED':'gemini','GEMINI_API_KEY':'dummy-test-key','GOOGLE_GENAI_USE_VERTEXAI':'true'}, clear=True)
    def test_gemini_native_adapter_forces_developer_api_not_vertex(self):
        with patch('langchain_google_genai.ChatGoogleGenerativeAI') as model_class:
            _provider('gemini','gemini-4-hydrogen')
        kwargs=model_class.call_args.kwargs
        self.assertFalse(kwargs['vertexai']);self.assertEqual(kwargs['service_tier'],'standard');self.assertEqual(kwargs['api_key'],'dummy-test-key')

    @patch.dict('os.environ', {'CREWUS_FREE_PROVIDER_CONFIRMED':'groq','GROQ_API_KEY':'dummy-test-key','OPENAI_API_KEY':'unrelated'}, clear=True)
    def test_groq_adapter_uses_only_provider_endpoint(self):
        with patch('langchain_openai.ChatOpenAI') as model_class:
            _provider('groq','openai/gpt-oss-20b')
        kwargs=model_class.call_args.kwargs
        self.assertEqual(kwargs['base_url'],'https://api.groq.com/openai/v1');self.assertEqual(kwargs['api_key'],'dummy-test-key');self.assertEqual(kwargs['max_retries'],0)

    def test_local_cloud_tag_blocked(self):
        self.assertEqual(provider_block_reason('local','qwen3:cloud'),'local_model_required')

    def test_remote_quota_classification(self):
        class Status429(Exception): status_code=429
        class ResourceExhausted(Exception): pass
        class RateLimitError(Exception): pass
        self.assertTrue(_is_quota_error(Status429()))
        self.assertTrue(_is_quota_error(ResourceExhausted()))
        self.assertTrue(_is_quota_error(RateLimitError()))
        self.assertTrue(_is_quota_error(RuntimeError('RESOURCE_EXHAUSTED')))
        self.assertFalse(_is_quota_error(ValueError('unrelated schema failure')))

    def test_remote_quota_after_read_does_not_native_retry(self):
        class RateLimitError(Exception): pass
        def fake_create(*args,**kwargs):
            tools=kwargs['tools']
            def invoke(*args,**kwargs):
                # Simulate an SDK tool read, then quota failure on a remote model.
                tools[0]()
                raise RateLimitError('quota exhausted; sensitive provider detail')
            return SimpleNamespace(invoke=invoke,get_state=lambda *a,**k:SimpleNamespace(values={'messages':[]}))
        with patch('crewus.decision._provider',return_value=(object(),'test-free-model')), patch('deepagents.create_deep_agent',side_effect=fake_create) as create:
            result=decide(context(),mode='groq',model='openai/gpt-oss-20b')
        self.assertTrue(result['quota_exhausted']);self.assertIn('remote_quota_exhausted',result['validation_errors'])
        self.assertEqual(create.call_count,1);self.assertEqual(result['model_status'],'invalid')
        self.assertNotIn('sensitive provider detail',str(result))

    def test_remote_eval_fail_stops_after_quota_and_reports_partial(self):
        from scripts import phase1_eval
        result=_base_result('test-free-model','groq')
        result.update(model_status='invalid',quota_exhausted=True,validation_errors=['remote_quota_exhausted'])
        with tempfile.TemporaryDirectory() as d:
            with patch('sys.argv',['phase1_eval','--mode','groq','--model','openai/gpt-oss-20b','--out',d,'--case-spacing-seconds','0']), patch.object(phase1_eval,'provider_block_reason',return_value=None), patch.object(phase1_eval,'decide',return_value=result) as call, redirect_stdout(io.StringIO()):
                rc=phase1_eval.main()
            summary=json.loads((Path(d)/'summary.json').read_text())
        self.assertEqual(rc,2);self.assertEqual(call.call_count,1)
        self.assertEqual(summary['status'],'partial_quota_stop');self.assertEqual(summary['cases_run'],1)
        self.assertEqual(summary['acceptance_executed'],1);self.assertEqual(summary['acceptance_total'],7)
        self.assertEqual(len(summary['cases_without_completed_result']),10)

class SDKWiringTests(unittest.TestCase):
    def test_actual_sdk_tool_calls_and_mapping_with_model_double(self):
        fake=ScriptedModel(responses=[AIMessage(content='',tool_calls=[{'name':'get_review_context','args':{},'id':'context'}]),AIMessage(content='',tool_calls=[{'name':'ReviewDecision','args':action(),'id':'decision'}])])
        r=decide(context(),model_instance=fake)
        self.assertEqual(r['model_status'],'wiring_only',r)
        self.assertEqual(r['decision'],'action')
        self.assertEqual(r['evidence_refs'],['clip-actual'])
        self.assertEqual(r['resolved_statistics'],{'last_display_score':[16,8]})
        self.assertEqual(r['context_hash'],'server-hash')
        self.assertTrue(any(i.get('tool_result')=='get_review_context' for i in r['trace']))
    def test_actual_sdk_invalid_model_output_is_not_counted_as_pass(self):
        fake=ScriptedModel(responses=[AIMessage(content='',tool_calls=[{'name':'get_review_context','args':{},'id':'context'}]),AIMessage(content='',tool_calls=[{'name':'ReviewDecision','args':action(evidence_refs=['E99']),'id':'decision'}])])
        r=decide(context(),model_instance=fake)
        self.assertEqual(r['model_status'],'invalid',r)
        self.assertEqual(r['decision'],'hold')
        self.assertEqual(r['raw_decision']['decision'],'action')
        self.assertIn('unknown_evidence_ref',r['validation_errors'])
        self.assertFalse(r['draft']);self.assertFalse(r['evidence_refs'])
    def test_wiring_double_cannot_trigger_actual_repair(self):
        invalid=action(evidence_refs=['E99'])
        fake=ScriptedModel(responses=[AIMessage(content='',tool_calls=[{'name':'get_review_context','args':{},'id':'context'}]),AIMessage(content='',tool_calls=[{'name':'ReviewDecision','args':invalid,'id':'decision'}])])
        r=decide(context(),model_instance=fake,repair=True)
        self.assertTrue(r['repair_enabled']);self.assertFalse(r['repair_attempted'])
        self.assertEqual(r['first_raw_decision'],invalid);self.assertIn('unknown_evidence_ref',r['first_validation_errors'])
        self.assertEqual(r['model_status'],'invalid')

if __name__=='__main__': unittest.main()
