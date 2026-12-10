"""Phase 1 manually calibrated score OCR. No player, technique, rally or set inference.

Same ScoreEvent and analytics schema as Phase 0. Vision operates locally on cropped
pixel arrays, never on the synthetic ground-truth labels.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import selectors
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .domain import ScoreEvent, digest
from .analytics_phase1 import analyze_observation_sequence
from .vision import ReplayAdapter, CameraAdapter, Frame

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SOURCE = ROOT / 'docs/evaluation/phase1-video/vision_bridge.swift'
BRIDGE_DIR = ROOT / 'artifacts/run-vision-phase1'


def build_bridge() -> Path:
    if sys.platform != 'darwin':
        raise RuntimeError('Native Vision OCR requires macOS; no fallback recognition claimed')
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    bridge = BRIDGE_DIR / 'vision_bridge'
    cache = BRIDGE_DIR / 'cache'
    cache.mkdir(exist_ok=True)
    if not bridge.exists() or bridge.stat().st_mtime_ns < BRIDGE_SOURCE.stat().st_mtime_ns:
        env = dict(os.environ, CLANG_MODULE_CACHE_PATH=str(cache), SWIFT_MODULE_CACHE_PATH=str(cache))
        subprocess.run(['swiftc', '-module-cache-path', str(cache), str(BRIDGE_SOURCE), '-o', str(bridge)],
                       env=env, check=True, timeout=180)
    return bridge


def camera_status() -> str:
    """Read-only status, no TCC request/reset and no capture."""
    return subprocess.check_output([str(build_bridge()), '--camera-status'], text=True, timeout=20).strip()


@dataclass(frozen=True)
class ScoreROI:
    """Normalized x/y/width/height in [0,1]; user must verify score locations."""
    x: float
    y: float
    width: float
    height: float

    def __post_init__(self):
        if not all(np.isfinite(v) for v in (self.x, self.y, self.width, self.height)):
            raise ValueError('ROI parameters must be finite')
        if min(self.x, self.y) < 0 or min(self.width, self.height) <= 0 or (
            self.x + self.width > 1 or self.y + self.height > 1):
            raise ValueError('ROI must be inside the image')

    @classmethod
    def parse(cls, value: str):
        return cls(*map(float, value.split(',')))

    def crop(self, frame: np.ndarray):
        height, width = frame.shape[:2]
        x0, y0 = round(self.x * width), round(self.y * height)
        x1, y1 = round((self.x + self.width) * width), round((self.y + self.height) * height)
        return frame[y0:y1, x0:x1]


def _strict_candidate(response, threshold=.55, margin=.04):
    if not isinstance(response, dict) or response.get('error'):
        return None, 'ocr_error:'+str(response.get('error', 'invalid_response')) if isinstance(response,dict) else 'ocr_error:invalid_response'
    observations = response.get('observations')
    if not isinstance(observations, list) or len(observations) != 1 or not observations[0]:
        return None, 'no_or_multiple_text_regions'
    candidates = observations[0]
    top = candidates[0]
    # Never coerce letters into digits, ignore weak/ambiguous alternatives.
    text, conf = str(top.get('text', '')).strip(), top.get('confidence')
    if not re.fullmatch(r'[0-9]{1,2}', text):
        return None, 'non_numeric_or_unbounded'
    if not isinstance(conf, (int, float)) or not np.isfinite(conf) or not threshold <= conf <= 1:
        return None, 'low_confidence'
    for alt in candidates[1:]:
        alt_text, alt_conf = str(alt.get('text', '')).strip(), alt.get('confidence', 0)
        if (re.fullmatch(r'[0-9]{1,2}', alt_text) and int(alt_text) != int(text)
            and isinstance(alt_conf, (float, int)) and conf-alt_conf < margin):
            return None, 'ambiguous_digits'
    return (int(text), float(conf)), None


class NativeVision:
    engine = "apple_vision_native"
    confidence_description = "Vision OCR candidate confidence; not validated probability"
    """Persistent local Swift process; one JSON response per request."""
    def __init__(self, home: ScoreROI, away: ScoreROI):
        # Overlap is almost certainly incorrect user calibration.
        if (max(home.x, away.x) < min(home.x+home.width, away.x+away.width)
            and max(home.y, away.y) < min(home.y+home.height, away.y+away.height)):
            raise ValueError('score ROIs must not overlap')
        self.rois = (home, away)
        self.process = subprocess.Popen([str(build_bridge())], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.selector.close()
        if self.process.stdin:
            self.process.stdin.close()
        try: self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try: self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self.process.stdout:
            self.process.stdout.close()

    def read(self, frame):
        images = []
        for roi in self.rois:
            crop = roi.crop(frame)
            if min(crop.shape[:2]) < 12:
                return None, 'roi_too_small'
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            if np.percentile(gray, 99) - np.percentile(gray, 1) < 28:
                return None, 'low_contrast_or_occlusion'
            # Normalize scale, not glyph shape. Preserve the original color/lighting.
            scale = max(1., 120 / crop.shape[0])
            scaled = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            ok, data = cv2.imencode('.png', scaled)
            if not ok:
                return None, 'encode_error'
            images.append(base64.b64encode(data.tobytes()).decode('ascii'))
        if self.process.poll() is not None:
            raise RuntimeError('Vision helper exited')
        self.process.stdin.write((json.dumps(images)+'\n').encode())
        self.process.stdin.flush()
        if not self.selector.select(20):
            raise RuntimeError('Vision helper timeout')
        raw = self.process.stdout.readline()
        if not raw:
            raise RuntimeError('Vision helper ended without OCR response')
        result = json.loads(raw)
        if not isinstance(result, list) or len(result) != 2:
            return None, 'ocr_response_error'
        home, error = _strict_candidate(result[0])
        if error: return None, 'home:'+error
        away, error = _strict_candidate(result[1])
        if error: return None, 'away:'+error
        return (home[0], away[0], min(home[1], away[1])), None



class TesseractVision:
    """Local LSTM OCR using the official pinned tessdata_fast model."""
    engine = "tesseract_lstm"
    confidence_description = "Tesseract text confidence / 100; not validated probability"
    model_path = ROOT / '.models/tesseract'
    model_filename = 'eng.traineddata'
    expected_model_sha256 = '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'

    def __init__(self, home: ScoreROI, away: ScoreROI):
        if (max(home.x, away.x) < min(home.x+home.width, away.x+away.width)
            and max(home.y, away.y) < min(home.y+home.height, away.y+away.height)):
            raise ValueError('score ROIs must not overlap')
        try:
            import tesserocr
        except ImportError as e:
            raise RuntimeError('Tesseract OCR dependency not installed: tesserocr==2.13.0') from e
        from PIL import Image
        self.Image = Image
        self.rois = (home, away)
        model = self.model_path / self.model_filename
        if not model.is_file():
            raise RuntimeError('Official eng.traineddata missing; see Phase 1 OCR setup documentation')
        self.model_sha256 = hashlib.sha256(model.read_bytes()).hexdigest()
        if self.model_sha256 != self.expected_model_sha256:
            raise RuntimeError('OCR weights hash differs from the validated model; verify license/source')
        self.api = tesserocr.PyTessBaseAPI(path=str(self.model_path), lang='eng',
                                           psm=tesserocr.PSM.SINGLE_LINE,
                                           oem=tesserocr.OEM.LSTM_ONLY)
        # Reject nonnumeric text after OCR rather than forcing letters into digits.

    def __enter__(self):
        return self

    def close(self):
        self.api.End()

    def __exit__(self, *_):
        self.close()

    def _recognize_crop(self, crop):
        if min(crop.shape[:2]) < 12:
            return None, 'roi_too_small'
        gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
        if np.percentile(gray,99)-np.percentile(gray,1)<28:
            return None,'low_contrast_or_occlusion'
        # Infer foreground polarity from the calibrated ROI border only.
        border=np.concatenate((gray[0],gray[-1],gray[:,0],gray[:,-1]))
        if np.median(border)<128:
            gray = 255-gray
        scale=max(1.,128/gray.shape[0])
        gray=cv2.resize(gray,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
        _,binary=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
        # Reject empty or grossly occluded patches before OCR.
        occupancy=float((binary<128).mean())
        if not .012 <= occupancy <= .65:
            return None,'foreground_occupancy_out_of_range'
        self.api.SetImage(self.Image.fromarray(binary))
        result=self.api.GetUTF8Text().strip()
        confidence=self.api.MeanTextConf()/100
        self.api.Clear()
        if not re.fullmatch(r'[0-9]{1,2}',result):
            return None,'non_numeric_or_unbounded'
        if confidence<.55:
            return None,'low_confidence'
        return (int(result),float(confidence)),None

    def read(self, frame):
        values = []
        for side, roi in zip(('home','away'),self.rois):
            value, reason = self._recognize_crop(roi.crop(frame))
            if reason: return None, side+':'+reason
            values.append(value)
        return (values[0][0],values[1][0],min(values[0][1],values[1][1])),None


def _percentile(values, pct):
    return float(np.percentile(values, pct)) if values else None


def run(adapter, out, content_kind, recognizer, *, team_id='demo-team', match_id='demo-match',
        sample_ms=200, consent=False):
    """Decode real frames and record OCR result timestamps, no labels passed to this method.

    All clips are re-decoded for digest/frame count verification. Camera timestamps
    are capture-loop offsets; actual end-to-end live delay must be separately measured.
    """
    if content_kind not in ('synthetic', 'consented'):
        raise ValueError('invalid content_kind')
    if content_kind == 'consented' and not consent:
        raise ValueError('explicit confirmation of rights/consent required')
    if adapter.source_kind == 'camera' and content_kind != 'consented':
        raise ValueError('camera must be explicitly consented, not synthetic')
    if sample_ms <= 0:
        raise ValueError('positive sample interval required')
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    clips = out/'clips'
    clips.mkdir(exist_ok=True)
    if hasattr(adapter, 'capture') and adapter.fps <= 0:
        raise ValueError('unknown source frame rate')
    events, evidence, unknown, processing, frame_delays = [], [], [], [], []
    previous = candidate = None
    streak = total_frames = sampled = 0
    next_sample = 0
    buffer = deque()
    pending = []
    last_timestamp = -1
    frame_size = None
    started = time.perf_counter()
    try:
        for f in adapter:
            loop_begin = time.perf_counter()
            if f.timestamp_ms < last_timestamp: raise ValueError('non-monotonic source timestamp')
            last_timestamp = f.timestamp_ms
            total_frames += 1
            size = (f.pixels.shape[1], f.pixels.shape[0])
            if frame_size is None: frame_size = size
            if size != frame_size: raise ValueError('source frame dimensions changed')
            buffer.append(f)
            while len(buffer)>1 and f.timestamp_ms-buffer[0].timestamp_ms > 750:
                buffer.popleft()
            for item in pending[:]:
                if f.timestamp_ms > item['end']:
                    item['writer'].release()
                    pending.remove(item)
                else:
                    item['writer'].write(f.pixels)
                    item['ref']['last_ms'] = f.timestamp_ms
                    item['ref']['frames'] += 1
            if f.timestamp_ms < next_sample:
                continue
            next_sample = f.timestamp_ms + sample_ms
            sampled += 1
            t = time.perf_counter()
            result, failure = recognizer.read(f.pixels)
            processing.append((time.perf_counter()-t)*1000)
            if result is None:
                unknown.append({'timestamp_ms':f.timestamp_ms,'observation':None,'reason':failure or 'uncertain_display'})
                candidate, streak = None, 0
                continue
            score = result[:2]
            if score == candidate:
                streak += 1
            else:
                candidate, streak = score, 1
            if streak < 2 or score == previous:
                continue
            previous = score
            eid = digest([team_id, match_id, adapter.source_id, f.timestamp_ms, 'clip'])
            file = clips/f'{eid[:16]}.mp4'
            writer = cv2.VideoWriter(str(file), cv2.VideoWriter_fourcc(*'mp4v'), adapter.fps, frame_size)
            if not writer.isOpened(): raise RuntimeError('clip writer unavailable')
            for b in buffer:
                writer.write(b.pixels)
            ref = {'evidence_id':eid,'file':str(file.relative_to(out)), 'first_ms':buffer[0].timestamp_ms,
                   'last_ms':f.timestamp_ms,'frames':len(buffer)}
            evidence.append(ref)
            pending.append({'writer':writer,'end':f.timestamp_ms+500,'ref':ref})
            events.append(ScoreEvent(team_id, match_id, adapter.source_id, adapter.source_kind, content_kind,
                                     f.timestamp_ms, *score, round(result[2],4), eid))
            frame_delays.append((time.perf_counter()-loop_begin)*1000)
    finally:
        for item in pending: item['writer'].release()
        if hasattr(adapter, 'capture'): adapter.capture.release()
    for ref in evidence:
        file = out/ref['file']
        ref['sha256'] = hashlib.sha256(file.read_bytes()).hexdigest()
        cap = cv2.VideoCapture(str(file))
        decoded = 0
        try:
            while cap.read()[0]: decoded += 1
        finally:
            cap.release()
        ref['decoded_frames'] = decoded
        if decoded != ref['frames']: raise RuntimeError('clip frame count mismatch')
    elapsed = time.perf_counter()-started
    metrics = {
        'frames':total_frames, 'unknown_frames':len(unknown), 'declared_fps':adapter.fps,
        'elapsed_seconds':elapsed, 'offline_frames_per_second':total_frames/elapsed if elapsed else 0,
        'recognition_ms_p50':_percentile(processing,50), 'recognition_ms_p95':_percentile(processing,95),
        'source_kind':adapter.source_kind, 'content_kind':content_kind,
        'input_kind':'authorized_live_camera' if adapter.source_kind=='camera' else
                     ('authorized_video' if content_kind=='consented' else 'controlled_video'),
        'ocr_engine':getattr(recognizer,'engine','custom_test_adapter'), 'sample_interval_ms':sample_ms, 'sampled_frames':sampled,
        'sampled_unknown_frames':len(unknown), 'event_frame_processing_ms_p50':_percentile(frame_delays,50),
        'event_frame_processing_ms_p95':_percentile(frame_delays,95), 'live_wall_clock_delay_measured':False,
        'timestamp_basis':'camera_capture_loop_offset' if adapter.source_kind=='camera' else 'constant_fps_media_offset',
        'confidence_interpretation':getattr(recognizer,'confidence_description','unvalidated confidence'),
        'ocr_model_sha256':getattr(recognizer,'model_sha256',None),
        'roi_confirmed_manually': hasattr(recognizer,'rois'),
        'score_rois': [dict(roi.__dict__) for roi in getattr(recognizer,'rois',())],
        'capture_rights_confirmed_by_operator': bool(consent) if content_kind=='consented' else None,
    }
    report = {'metrics':metrics,'events':[e.to_dict() for e in events],'evidence':evidence,
              'unknown_observations':unknown,'analytics':analyze_observation_sequence(events,team_id)}
    (out/'pipeline.json').write_text(json.dumps(report,indent=2))
    return report


def evaluate(report, labels, *, window_ms=1500):
    """One-to-one score and chronological match. Baseline scores counted separately."""
    remaining = list(labels)
    matches, false_positives = [], []
    for e in report['events']:
        match = next((l for l in remaining if (l['home'],l['away']) == (e['home'],e['away'])
                      and 0 <= e['timestamp_ms']-l['timestamp_ms'] <= window_ms), None)
        if match is None: false_positives.append(e)
        else:
            remaining.remove(match)
            matches.append({'label':match,'event_id':e['event_id'],'delay_ms':e['timestamp_ms']-match['timestamp_ms']})
    tp, fp, fn = len(matches), len(false_positives),len(remaining)
    errors = {}
    for row in report['unknown_observations']:
        errors[row['reason']] = errors.get(row['reason'],0)+1
    return {
        'labels':len(labels), 'tp':tp, 'fp':fp, 'fn':fn,
        'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None,
        'media_detection_delay_ms_p50':_percentile([m['delay_ms'] for m in matches],50),
        'media_detection_delay_ms_p95':_percentile([m['delay_ms'] for m in matches],95),
        'window_ms':window_ms,'matched_labels':matches,'unmatched_labels':remaining,
        'false_positive_events':false_positives,'unknown_reason_counts':errors,
        'note':'Media offset latency; independent of true live wall-clock delay. Label count includes baseline if supplied.',
        'input_kind':report['metrics']['input_kind'],
    }
