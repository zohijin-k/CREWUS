import unittest,tempfile
from pathlib import Path
import numpy as np
from crewus.domain import ScoreEvent,analyze
from crewus.vision import recognize,generate_fixture,ReplayAdapter,run,evaluate,CameraAdapter
from crewus.store import Store
import json

def ev(t=0,h=0,a=0,team='A'):
    return ScoreEvent(team,'m','src','replay','synthetic',t,h,a,.9,f'e{t}')

class AnalyticsTests(unittest.TestCase):
    def test_no_rally_inference_and_dedup(self):
        events=[ev(),ev(100,1,0),ev(100,1,0),ev(200,3,0),ev(300,0,0,team='B')]
        result=analyze(events,'A','m'); self.assertEqual(result['observations'],3); self.assertEqual(result['observed_single_point_transitions']['denominator'],1); self.assertEqual(result['unknown_or_discontinuous_transitions'],1); self.assertIsNone(result['rally_count'])
    def test_personalization_independent_stats(self):
        self.assertEqual(analyze([ev(),ev(100,1)],'A'),analyze([ev(),ev(100,1)],'A'))
    def test_unknown_pixels(self): self.assertIsNone(recognize(np.zeros((360,640,3),np.uint8)))
    def test_camera_requires_consent(self):
        with self.assertRaises(ValueError): CameraAdapter(consent=False)
    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            path=generate_fixture(Path(d)/'data'); result=run(ReplayAdapter(path),Path(d)/'out','synthetic'); score=evaluate(result,json.loads((path.parent/'labels.json').read_text())); self.assertGreaterEqual(score['precision'],.9); self.assertGreaterEqual(score['recall'],.8); self.assertEqual(len(result['evidence']),len(result['events'])); self.assertTrue(all(e['decoded_frames']==e['frames'] for e in result['evidence']))

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'db.sqlite'; self.s=Store(self.path)
        for team,actor,role in [('A','d','director'),('A','c','coach'),('A','p','player'),('A','p2','player'),('B','d2','director')]: self.s.seed_member(team,actor,role)
        self.row=self.s.proposal('A','c','one','p',{'task':'review clip','evidence':'E1'})
    def tearDown(self): self.s.close(); self.tmp.cleanup()
    def test_duplicate_event(self): self.assertTrue(self.s.ingest(ev())); self.assertFalse(self.s.ingest(ev()))
    def test_no_unapproved_and_no_unauthorized(self):
        with self.assertRaises(ValueError): self.s.deliver('A','d','one',1,self.row['hash'])
        with self.assertRaises(PermissionError): self.s.review('A','p','one',1,self.row['hash'],'approved')
        with self.assertRaises(PermissionError): self.s.review('A','d2','one',1,self.row['hash'],'approved')
        self.assertEqual(self.s.inbox('A','p'),[])
    def test_rejected(self):
        self.s.review('A','d','one',1,self.row['hash'],'rejected','not enough evidence')
        with self.assertRaises(ValueError): self.s.deliver('A','d','one',1,self.row['hash'])
        self.assertEqual(self.s.inbox('A','p'),[])
    def test_correction_stales_approval(self):
        self.s.review('A','d','one',1,self.row['hash'],'approved'); self.s.revise('A','c','one',{'task':'corrected'})
        with self.assertRaises(ValueError): self.s.deliver('A','d','one',1,self.row['hash'])
    def test_approve_deliver_followup_restart(self):
        self.s.review('A','d','one',1,self.row['hash'],'approved'); self.assertTrue(self.s.deliver('A','d','one',1,self.row['hash'])); self.assertFalse(self.s.deliver('A','d','one',1,self.row['hash'])); self.s.close(); self.s=Store(self.path)
        self.assertEqual(len(self.s.inbox('A','p')),1); self.assertEqual(self.s.inbox('A','p2'),[])
        with self.assertRaises(PermissionError): self.s.acknowledge('A','p2','one',1,{})
        self.s.acknowledge('A','p','one',1,{'received':True}); self.assertEqual(self.s.get('A','one')['state'],'followup')
