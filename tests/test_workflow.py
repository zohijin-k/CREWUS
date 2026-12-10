"""Workflow wiring tests, not model-quality or real-match accuracy tests.

Test reports use synthetic score metadata and a repository-owned clip; one integration
test runs the actual Phase 0 synthetic video pipeline. Agent decisions are explicitly
marked wiring_only; no provider/API is needed.
"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import threading
import unittest

from crewus.domain import ScoreEvent, digest
from crewus.workflow import Workflow

CLIP = Path(__file__).resolve().parents[1] / 'docs/evaluation/sample-evidence.mp4'


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root/'workflow.sqlite'
        self.w = Workflow(self.db, allow_test_decisions=True)
        self.tokens = self.w.seed_demo()
        self.d = self.tokens['director']
        self.c = self.tokens['coach']
        self.p = self.tokens['player']
        self.p2 = self.tokens['player2']
        self.o = self.tokens['other_director']

    def tearDown(self):
        self.w.close()
        self.tmp.cleanup()

    def report(self, source='source-a', team='demo-team', with_clip=True, content='synthetic'):
        path=self.root/source
        path.mkdir(exist_ok=True)
        score=ScoreEvent(team,'match',source,'replay',content,1300,1,0,0.9,digest([team,source,'clip']))
        evidence=[]
        if with_clip:
            clip=path/'evidence.mp4'; clip.write_bytes(CLIP.read_bytes())
            evidence=[{'evidence_id':score.evidence_id,'first_ms':1000,'last_ms':2000,'file':'evidence.mp4','sha256':sha256(clip.read_bytes()).hexdigest()}]
        return {'events':[score.to_dict()],'evidence':evidence,'unknown_observations':[],
                'analytics':{'last_display_score':[99,99]}},path

    def ingest(self, source='source-a', with_clip=True):
        report,path=self.report(source=source,with_clip=with_clip)
        return self.w.ingest(report,self.d,artifact_dir=path)

    def result(self, issue, choice='action'):
        context=self.w.context(self.d,issue)
        evidence=[context['evidence'][-1]['evidence_id']] if choice=='action' else []
        refs=['last_display_score'] if choice=='action' else []
        return {'context_hash':context['context_hash'],'decision':choice,'reason':'Wiring test only.',
                'draft':'Review footage; technique remains unknown.' if choice=='action' else '',
                'evidence_refs':evidence,'stats_refs':refs,'resolved_statistics':{k:context['analytics'][k] for k in refs},
                'model':'explicit-test-double','model_status':'wiring_only','validation_errors':[],
                'trace':[{'tool':'get_review_context','id':'test-read','args':{}},
                         {'tool_result':'get_review_context','id':'test-read','result':json.dumps({
                             'team': context['team_id'],'event':context['event_id'],'issue':context['issue_id'],
                             'issue_state':context['issue_state'],'evidence_status':context['evidence_status'],
                             'source_kind':context['source_kind'],'content_kind':context['content_kind'],
                             'coach_profile': {'version':context['coach_profile']['version']},
                             'statistics': [{'metric':k,'value':context['analytics'][k]} for k in refs]})}]}

    def proposal(self):
        issue=self.ingest()['issue_id']
        applied=self.w.apply_decision(self.d,issue,self.result(issue))
        self.assertTrue(applied['applied'])
        return issue,applied['proposal']

    def approve(self,p):
        return self.w.review(self.d,p['proposal_id'],p['version'],p['payload_hash'],'approved')

    def deliver(self,p):
        return self.w.deliver(self.d,p['proposal_id'],p['version'],p['payload_hash'])

    def test_typed_director_review_intent_is_one_time_and_authorized(self):
        report,path=self.report(source='review-intent')
        with self.assertRaises(PermissionError):
            self.w.ingest(report,self.c,artifact_dir=path,review_requested=True)
        with self.assertRaises(ValueError):
            self.w.ingest(report,self.d,artifact_dir=path,review_requested='true')
        initial_profile=self.w.get_profile(self.d)
        issue=self.w.ingest(report,self.d,artifact_dir=path,review_requested=True,
                          observation_notes='One-time review purpose only.')['issue_id']
        ctx=self.w.context(self.d,issue)
        self.assertEqual(ctx['review_intent'],{'kind':'director_evidence_review','requested':True,'authorized_role':'director'})
        self.assertEqual(ctx['observation_notes'],'One-time review purpose only.')
        dup=self.w.ingest(report,self.d,artifact_dir=path,observation_notes='Must not overwrite original event.')
        self.assertTrue(dup['duplicate'])
        self.assertEqual(self.w.context(self.d,issue)['context_hash'],ctx['context_hash'])
        self.assertEqual(self.w.get_profile(self.d),initial_profile)
        other=self.ingest('separate-observation')['issue_id']
        self.assertIsNone(self.w.context(self.d,other)['review_intent'])

    def test_fresh_login_revoke_persist_restart(self):
        token=self.w.demo_login('director')
        self.assertNotEqual(token,self.d)
        self.assertEqual(self.w.authenticate(token)['team_id'],'demo-team')
        self.w.revoke(token)
        with self.assertRaises(PermissionError): self.w.authenticate(token)
        with self.assertRaises(PermissionError): self.w.demo_login('invented')
        self.w.close(); self.w=Workflow(self.db)
        self.assertEqual(self.w.authenticate(self.d)['role'],'director')
        self.assertNotIn(self.d,[r['token_hash'] for r in self.w.db.execute('SELECT token_hash FROM wf_session')])

    def test_identity_and_team_isolation_and_unapproved(self):
        issue,p=self.proposal()
        self.assertEqual(self.w.list_issues(self.o),[])
        with self.assertRaises(KeyError): self.w.get_issue(self.o,issue)
        with self.assertRaises(PermissionError): self.w.list_issues(self.p)
        with self.assertRaises(PermissionError): self.w.review(self.c,p['proposal_id'],p['version'],p['payload_hash'],'approved')
        with self.assertRaises(PermissionError): self.w.get_evidence(self.p,p['payload']['evidence_refs'][0])
        with self.assertRaises(ValueError): self.deliver(p)
        self.assertEqual(self.w.inbox(self.p),[])

    def test_provenance_independent_stats_and_duplicate(self):
        report,path=self.report()
        r=self.w.ingest(report,self.d,artifact_dir=path)
        self.assertEqual(r['ingested'],1)
        ctx=self.w.context(self.d,r['issue_id'])
        self.assertEqual(ctx['analytics']['last_display_score'],[1,0])
        self.assertIsNone(ctx['analytics']['rally_count'])
        self.assertEqual(ctx['source_kind'],'replay')
        self.assertEqual(ctx['content_kind'],'synthetic')
        self.assertEqual(ctx['provenance']['input_kind'],'controlled_video')
        self.assertFalse(ctx['provenance']['is_real_match_verified'])
        self.assertEqual(self.w.get_issue(self.d,r['issue_id'])['evidence_refs'],[report['events'][0]['evidence_id']])
        duplicate=self.w.ingest(report,self.d,artifact_dir=path)
        self.assertTrue(duplicate['duplicate']); self.assertEqual(duplicate['issue_id'],r['issue_id'])
        self.assertEqual(len(self.w.list_issues(self.d)),1)
        foreign,foreign_path=self.report('foreign','other-team')
        with self.assertRaises(PermissionError): self.w.ingest(foreign,self.d,artifact_dir=foreign_path)

    def test_invalid_evidence_stats_and_trace_record_no_mutation(self):
        issue=self.ingest()['issue_id']
        for patch in ({'evidence_refs':['nonexistent']},
                      {'stats_refs':['player'],'resolved_statistics':{'player':None}},
                      {'resolved_statistics':{'last_display_score':[99,99]}},
                      {'context_hash':'stale'}, {'validation_errors':['structured_response_missing']},
                      {'model_status':'valid','trace': []}):
            invalid={**self.result(issue),**patch}
            result=self.w.apply_decision(self.d,issue,invalid)
            self.assertFalse(result['applied'],patch)
        record=self.w.get_issue(self.d,issue)
        self.assertEqual(record['state'],'observed')
        self.assertEqual(len(record['attempts']),6)
        self.assertEqual(self.w.list_proposals(self.d),[])
        self.assertEqual(self.w.inbox(self.p),[])

    def test_production_rejects_test_double_and_wrong_sdk_scope(self):
        issue=self.ingest()['issue_id']
        double=self.result(issue)
        prod=Workflow(self.db)
        try:
            self.assertFalse(prod.apply_decision(self.d,issue,double)['applied'])
            wrong=deepcopy(double); wrong['model_status']='valid'; wrong['model']='trace-validation-test'
            scoped=json.loads(wrong['trace'][1]['result']); scoped['team']='other-team'
            wrong['trace'][1]['result']=json.dumps(scoped)
            self.assertFalse(prod.apply_decision(self.d,issue,wrong)['applied'])
        finally:
            prod.close()

    def test_missing_or_altered_evidence_and_hold(self):
        issue=self.ingest(with_clip=False)['issue_id']
        self.assertEqual(self.w.context(self.d,issue)['evidence_status'],'missing')
        hold=self.w.apply_decision(self.d,issue,self.result(issue,'hold'))
        self.assertTrue(hold['applied'])
        self.assertIsNone(hold['proposal_id'])
        self.assertEqual(self.w.get_issue(self.d,issue)['state'],'hold')
        issue2,p=self.proposal_from_source('tampered')
        self.approve(p)
        path=Path(self.w.get_evidence(self.d,p['payload']['evidence_refs'][0])['path'])
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError): self.deliver(p)
        self.assertEqual(self.w.inbox(self.p),[])

    def proposal_from_source(self,src):
        issue=self.ingest(src)['issue_id']
        return issue,self.w.apply_decision(self.d,issue,self.result(issue))['proposal']

    def test_revision_invalidates_approval_and_rejection_not_replayed(self):
        issue,p=self.proposal()
        self.approve(p)
        revised=self.w.revise(self.d,p['proposal_id'],p['version'],p['payload_hash'],'Updated draft.',reason='one-time')
        self.assertEqual(revised['version'],2); self.assertNotEqual(revised['payload_hash'],p['payload_hash'])
        with self.assertRaises(ValueError): self.deliver(p)
        with self.assertRaises(ValueError): self.deliver(revised)
        self.w.review(self.d,revised['proposal_id'],revised['version'],revised['payload_hash'],'rejected')
        with self.assertRaises(ValueError): self.deliver(revised)
        with self.assertRaises(ValueError): self.w.apply_decision(self.d,issue,self.result(issue))
        self.assertTrue(self.ingest()['duplicate'])
        with self.assertRaises(ValueError): self.w.revise(self.d,revised['proposal_id'],revised['version'],revised['payload_hash'],'reopen')

    def test_correction_invalidates_old_approval(self):
        issue,p=self.proposal()
        self.approve(p)
        correction,path=self.report('correction')
        linked=self.w.correct_observation(self.d,issue,correction,path)
        self.assertFalse(linked['duplicate'])
        ctx=self.w.context(self.d,issue)
        self.assertEqual(ctx['evidence_status'],'conflicting')
        self.assertEqual(ctx['issue_state'],'corrected')
        self.assertEqual(self.w.get_proposal(self.d,p['proposal_id'])['state'],'superseded')
        with self.assertRaises(ValueError): self.deliver(p)
        self.assertFalse(self.w.apply_decision(self.d,issue,self.result(issue,'action'))['applied'])
        self.assertTrue(self.w.apply_decision(self.d,issue,self.result(issue,'hold'))['applied'])

    def test_end_to_end_delivery_ack_followup_restart(self):
        issue,p=self.proposal()
        self.approve(p)
        self.assertTrue(self.deliver(p)['delivered'])
        self.assertTrue(self.deliver(p)['duplicate'])
        self.assertEqual(len(self.w.inbox(self.p)),1)
        self.assertEqual(len(self.w.inbox(self.p2)),0)
        evidence=p['payload']['evidence_refs'][0]
        self.assertTrue(self.w.get_evidence(self.p,evidence)['available'])
        with self.assertRaises(PermissionError): self.w.get_evidence(self.p2,evidence)
        self.assertTrue(self.w.acknowledge(self.p,p['proposal_id'],p['version'],'Confirmed')['acknowledged'])
        self.assertTrue(self.w.acknowledge(self.p,p['proposal_id'],p['version'],'Confirmed')['duplicate'])
        with self.assertRaises(ValueError): self.w.followup(self.d,issue,'resolved','No new evidence')
        follow,path=self.report('follow-up')
        self.w.followup_observation(self.d,issue,follow,path)
        self.w.followup(self.d,issue,'insufficient_evidence','Score alone cannot establish improvement.')
        self.w.close(); self.w=Workflow(self.db)
        detail=self.w.get_issue(self.d,issue)
        self.assertEqual(detail['state'],'insufficient_evidence')
        self.assertEqual(len(detail['observations']),2)
        self.assertEqual(len(detail['followup']),1)
        self.assertEqual(len(self.w.inbox(self.p)),1)

    def test_profile_version_and_one_time_vs_persistent(self):
        issue,p=self.proposal(); first=self.w.context(self.d,issue)
        revised=self.w.revise(self.d,p['proposal_id'],p['version'],p['payload_hash'],'One-time wording.',reason='specific instance')
        self.assertEqual(self.w.get_profile(self.d)['version'],1)
        self.w.revise(self.d,revised['proposal_id'],revised['version'],revised['payload_hash'],'Explicit preference.',
                      reason='future work',persistent_preference={'focus':'block timing','feedback_style':'short'})
        self.assertEqual(self.w.get_profile(self.d)['version'],2)
        self.assertEqual([m['persistent'] for m in self.w.get_profile(self.d)['memory']],[False,True])
        second=self.w.context(self.d,issue)
        self.assertEqual(second['coach_profile']['focus'],'block timing')
        self.assertNotEqual(first['context_hash'],second['context_hash'])
        self.assertEqual(first['analytics'],second['analytics'])
        self.assertEqual(self.w.get_profile(self.o)['focus'],'serve reception')
        with self.assertRaises(PermissionError): self.w.update_profile(self.c,{'focus':'no'})

    def test_concurrent_delivery_is_one_row(self):
        _,p=self.proposal(); self.approve(p)
        outcomes=[]; errors=[]
        def deliver_other():
            connection=Workflow(self.db)
            try: outcomes.append(connection.deliver(self.d,p['proposal_id'],p['version'],p['payload_hash']))
            except Exception as error: errors.append(error)
            finally: connection.close()
        threads=[threading.Thread(target=deliver_other) for _ in range(2)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(errors,[])
        self.assertEqual(sum(row['delivered'] for row in outcomes),1)
        self.assertEqual(sum(row['duplicate'] for row in outcomes),1)
        self.assertEqual(len(self.w.inbox(self.p)),1)

    def test_actual_controlled_video_pipeline_wiring(self):
        from crewus.vision import ReplayAdapter, generate_fixture, run
        video=generate_fixture(self.root/'generated')
        output=self.root/'pipeline'
        report=run(ReplayAdapter(video),output,'synthetic','demo-team','demo-match')
        ingested=self.w.ingest(report,self.d,artifact_dir=output)
        self.assertGreater(ingested['ingested'],0)
        ctx=self.w.context(self.d,ingested['issue_id'])
        for key,value in report['analytics'].items():
            if key=='warnings': self.assertEqual(ctx['analytics'][key][:len(value)],value)
            else: self.assertEqual(ctx['analytics'][key],value)
        self.assertIn('latest_contiguous_display_run',ctx['analytics'])
        self.assertTrue(ctx['evidence'])
        applied=self.w.apply_decision(self.d,ingested['issue_id'],self.result(ingested['issue_id']))
        self.assertTrue(applied['applied'])
        self.approve(applied['proposal'])
        self.deliver(applied['proposal'])
        self.assertEqual(len(self.w.inbox(self.p)),1)

if __name__=='__main__':
    unittest.main()
