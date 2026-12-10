"""Local OCR tests: actual pixels for holdout; fake frames only for guard wiring."""
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from crewus.domain import ScoreEvent
from crewus.vision import Frame, ReplayAdapter
from crewus.vision_phase1 import TesseractVision, ScoreROI, _strict_candidate, evaluate, run
from scripts.phase1_video import HOME, AWAY, generate_controlled_video, main, validate_labels


class FakeCamera:
    source_kind = 'camera'
    source_id = 'test-camera'
    fps = 10
    def __iter__(self):
        raise AssertionError('must reject before camera capture')


class VisionContracts(unittest.TestCase):
    def test_roi_validation(self):
        self.assertEqual(ScoreROI(.25,.25,.5,.5).crop(np.zeros((40,80,3))).shape, (20,40,3))
        for args in ((-.1,.1,.1,.1),(.5,.5,.6,.1),(.0,.0,.0,.5),(float('nan'),0,.1,.2)):
            with self.assertRaises(ValueError):
                ScoreROI(*args)

    def test_weak_ambiguous_and_text_candidates(self):
        def obs(text, confidence, *alternates):
            return {'observations': [[{'text': text, 'confidence': confidence}, *alternates]]}
        self.assertEqual(_strict_candidate(obs('19',.9)), ((19,.9),None))
        self.assertEqual(_strict_candidate(obs('19',.9,{'text':'18','confidence':.88}))[1], 'ambiguous_digits')
        self.assertEqual(_strict_candidate(obs('l9',.9))[1], 'non_numeric_or_unbounded')
        self.assertEqual(_strict_candidate(obs('4',.15))[1], 'low_confidence')

    def test_camera_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run(FakeCamera(),tmp,'synthetic',None)
            with self.assertRaises(ValueError):
                run(FakeCamera(),tmp,'consented',None)

    def test_denied_camera_does_not_open_device(self):
        with tempfile.TemporaryDirectory() as tmp, patch('scripts.phase1_video.camera_status',return_value='denied'), \
                patch('scripts.phase1_video.CameraAdapter') as adapter:
            with self.assertRaises(SystemExit):
                main(['--camera','0','--out',tmp,'--consent','--home-roi','.1,.1,.1,.1','--away-roi','.4,.4,.1,.1'])
            adapter.assert_not_called()

    def test_one_to_one_labels(self):
        labels=[{'timestamp_ms':100,'home':0,'away':0},{'timestamp_ms':200,'home':1,'away':0}]
        report={'metrics':{'input_kind':'controlled_video'},'unknown_observations':[],
                'events':[{'timestamp_ms':100,'home':0,'away':0,'event_id':'one'},
                          {'timestamp_ms':120,'home':0,'away':0,'event_id':'duplicate'}]}
        result=evaluate(report,labels)
        self.assertEqual((result['tp'],result['fp'],result['fn']), (1,1,1))
        self.assertEqual(result['precision'],.5)
        self.assertEqual(result['recall'],.5)
        with self.assertRaises(ValueError): validate_labels(labels[::-1])


@unittest.skipUnless(importlib.util.find_spec('tesserocr') and
    (TesseractVision.model_path / TesseractVision.model_filename).is_file(),
    'Tesseract optional dependency/verified local weights missing')
class OfflineOCR(unittest.TestCase):
    def test_occluded_roi_is_unknown(self):
        with TesseractVision(HOME,AWAY) as recognizer:
            value, reason = recognizer.read(np.full((480,864,3),128,dtype=np.uint8))
        self.assertIsNone(value)
        self.assertIn('low_contrast_or_occlusion',reason)

    def test_replay_holdout_clips_and_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path,labels=generate_controlled_video(root/'fixture',calibration=False)
            with TesseractVision(HOME,AWAY) as recognizer:
                report=run(ReplayAdapter(path),root/'output','synthetic',recognizer)
            perf=evaluate(report,labels)
            # Controlled numerical thresholds only; not a real footage/field accuracy assertion.
            self.assertGreaterEqual(perf['precision'],.9)
            self.assertGreaterEqual(perf['recall'],.75)
            self.assertEqual(perf['input_kind'],'controlled_video')
            self.assertEqual(report['metrics']['ocr_engine'],'tesseract_lstm')
            self.assertEqual(report['metrics']['frames'],450)
            self.assertFalse(report['metrics']['live_wall_clock_delay_measured'])
            self.assertGreater(len(report['unknown_observations']),0)
            self.assertIsNone(report['analytics']['rally_count'])
            self.assertIsNone(report['analytics']['player'])
            for raw, evidence in zip(report['events'],report['evidence']):
                e=ScoreEvent(**{k:v for k,v in raw.items() if k!='event_id'})
                self.assertEqual(e.event_id,raw['event_id'])
                self.assertEqual(e.evidence_id,evidence['evidence_id'])
                self.assertEqual(evidence['frames'],evidence['decoded_frames'])
                self.assertEqual(hashlib.sha256((root/'output'/evidence['file']).read_bytes()).hexdigest(),evidence['sha256'])
