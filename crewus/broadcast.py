"""Phase 5: reading a real broadcast scoreboard (team names, set label, both scores).

What this module measures from pixels, and nothing more:
  - the two displayed scores (pinned Tesseract LSTM, two independent preprocessings that must agree);
  - which registered team is shown in the left slot and which in the right slot (local Hangul text
    recognition matched against the operator's roster), so a team is never tied to a screen side;
  - the set label shown under the scores.
It does not see players, techniques, rotations, the serving team, rally boundaries or the cause of
a point. `first_seen_ms` is when the *display* changed; it is not when the rally ended.

Layers (kept apart on purpose):
  BoardReader   one frame  -> one Reading or an explicit Unknown reason (never a guess)
  BoardTracker  readings   -> display states that persisted, each step classified
                              (baseline / single_point / correction / jump / set_change)
  run()         video file -> pipeline.json in the Phase 1 shape + evidence clips cut from the source

The tracker reports what the display showed. Interpreting a correction (which earlier point was
withdrawn) is the analysis engine's job: `crewus.analysis.resolve_corrections`.
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import json
import re
import selectors
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .domain import ScoreEvent, digest
from .vision_phase1 import ScoreROI, TesseractVision, build_bridge

READER_VERSION = 'broadcast-board-v1'
SAMPLE_MS = 200
PERSIST_SAMPLES = 3            # a new display state must be read identically this many times in a row
ABNORMAL_PERSIST_MS = 2000     # anything that is not "one side +1" must also stay on screen this long
IDENTITY_RECHECK_MS = 2000     # team names and set label are re-read at least this often
TILE_SAME = 0.90               # normalized correlation above which a name tile counts as unchanged
NAME_MATCH = 0.80              # similarity of recognized text to a roster name
MIN_CONFIDENCE = 0.55
CLIP_PRE_MS, CLIP_POST_MS = 15000, 2000
CLIP_SIZE = (640, 360)
SET_LABEL = re.compile(r'^\s*(\d)\s*세트\s*$')


# --------------------------------------------------------------------------- calibration

@dataclass(frozen=True)
class BoardLayout:
    """Operator-confirmed slots of one broadcast graphic, normalized to the frame."""
    left_name: ScoreROI
    left_score: ScoreROI
    right_score: ScoreROI
    right_name: ScoreROI
    set_label: ScoreROI

    @classmethod
    def from_pixels(cls, width: int, height: int, **boxes):
        """Each box is (x0, y0, x1, y1) in pixels of a width x height frame."""
        def roi(b):
            x0, y0, x1, y1 = b
            return ScoreROI(x0 / width, y0 / height, (x1 - x0) / width, (y1 - y0) / height)
        return cls(**{k: roi(boxes[k]) for k in ('left_name', 'left_score', 'right_score', 'right_name', 'set_label')})

    @classmethod
    def from_calibration(cls, data: dict):
        w, h = data['frame_size']
        return cls.from_pixels(w, h, **{k: data['boxes'][k] for k in ('left_name', 'left_score', 'right_score', 'right_name', 'set_label')})

    def to_dict(self):
        return {k: dict(getattr(self, k).__dict__) for k in ('left_name', 'left_score', 'right_score', 'right_name', 'set_label')}


@dataclass(frozen=True)
class Reading:
    left: int
    right: int
    left_team: str
    right_team: str
    set_number: int | None
    confidence: float


# --------------------------------------------------------------------------- digits

class ConsensusDigits:
    """Two Tesseract readings of one score box, one from the gray image and one from the red channel. Both must
    be numeric, confident, equal and have as many digits as there are glyph shapes; otherwise the box is Unknown.
    Letters are never coerced into digits.

    Each reading first isolates the digit glyphs (bright connected shapes at least GLYPH_MIN_HEIGHT of the box
    high), crops tightly around them, thins the heavy broadcast strokes slightly and adds a white border. This
    preprocessing was chosen on the calibration clip only (docs/evaluation/phase5-video/README.md)."""
    engine = 'tesseract_lstm_consensus'
    confidence_description = 'Lower of two Tesseract text confidences / 100; not a validated probability'
    CHANNELS = ('gray', 'red')
    WORK_HEIGHT, GLYPH_HEIGHT, BORDER, THIN = 128, 36, 14, 3
    GLYPH_MIN_HEIGHT, GLYPH_MIN_AREA = 0.55, 0.005

    def __init__(self):
        import tesserocr
        from PIL import Image
        model = TesseractVision.model_path / TesseractVision.model_filename
        if not model.is_file():
            raise RuntimeError('Official eng.traineddata missing; see Phase 1 OCR setup documentation')
        self.model_sha256 = hashlib.sha256(model.read_bytes()).hexdigest()
        if self.model_sha256 != TesseractVision.expected_model_sha256:
            raise RuntimeError('OCR weights hash differs from the validated model; verify license/source')
        self.Image = Image
        self.api = tesserocr.PyTessBaseAPI(path=str(TesseractVision.model_path), lang='eng', psm=tesserocr.PSM.SINGLE_LINE,
                                           oem=tesserocr.OEM.LSTM_ONLY)

    def close(self):
        self.api.End()

    @classmethod
    def prepare(cls, crop: np.ndarray, channel: str):
        """(black-on-white glyph image, number of glyph shapes) or (None, reason)."""
        gray = crop[..., 2] if channel == 'red' else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        scale = cls.WORK_HEIGHT / gray.shape[0]
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)          # bright digits = ink
        _n, _labels, stats, _c = cv2.connectedComponentsWithStats(ink, 8)
        height, width = ink.shape
        glyphs = [(x, y, w, h) for x, y, w, h, area in stats[1:] if h >= cls.GLYPH_MIN_HEIGHT * height and area >= cls.GLYPH_MIN_AREA * height * width]
        if not 1 <= len(glyphs) <= 2:
            return None, 'glyph_count_out_of_range'
        x0, y0 = min(g[0] for g in glyphs), min(g[1] for g in glyphs)
        x1, y1 = max(g[0] + g[2] for g in glyphs), max(g[1] + g[3] for g in glyphs)
        tight = cv2.erode(ink[y0:y1, x0:x1], np.ones((cls.THIN, cls.THIN), np.uint8))
        shrink = cls.GLYPH_HEIGHT / tight.shape[0]
        tight = cv2.resize(tight, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        return cv2.copyMakeBorder(255 - tight, cls.BORDER, cls.BORDER, cls.BORDER, cls.BORDER, cv2.BORDER_CONSTANT, value=255), len(glyphs)

    def read(self, crop: np.ndarray):
        """(value, confidence) or (None, reason)."""
        if min(crop.shape[:2]) < 12:
            return None, 'roi_too_small'
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if np.percentile(gray, 99) - np.percentile(gray, 1) < 28:
            return None, 'low_contrast_or_occlusion'
        values = []
        for channel in self.CHANNELS:
            image, glyphs = self.prepare(crop, channel)
            if image is None:
                return None, glyphs
            self.api.SetImage(self.Image.fromarray(image))
            text, conf = self.api.GetUTF8Text().strip(), self.api.MeanTextConf() / 100
            self.api.Clear()
            if not re.fullmatch(r'[0-9]{1,2}', text) or len(text) != glyphs:
                return None, 'non_numeric_or_unbounded'
            if conf < MIN_CONFIDENCE:
                return None, 'low_confidence'
            values.append((int(text), conf))
        if len({v for v, _ in values}) != 1:
            return None, 'preprocessings_disagree'
        return (values[0][0], min(c for _, c in values)), None


# --------------------------------------------------------------------------- text (team names, set label)

class NativeText:
    """Local macOS Vision text recognition with Hangul enabled. One persistent helper process; no network."""
    engine = 'apple_vision_native_ko'

    def __init__(self, languages=('ko-KR', 'en-US')):
        self.process = subprocess.Popen([str(build_bridge()), '--languages', ','.join(languages)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)

    def close(self):
        self.selector.close()
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        if self.process.stdout:
            self.process.stdout.close()

    def read(self, crops: list[np.ndarray]) -> list[str | None]:
        """One recognized string per crop; None when the crop has no single confident text region."""
        images = []
        for crop in crops:
            scale = max(1., 120 / crop.shape[0])
            ok, data = cv2.imencode('.png', cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
            if not ok:
                raise RuntimeError('encode_error')
            images.append(base64.b64encode(data.tobytes()).decode('ascii'))
        if self.process.poll() is not None:
            raise RuntimeError('Vision helper exited')
        self.process.stdin.write((json.dumps(images) + '\n').encode())
        self.process.stdin.flush()
        if not self.selector.select(20):
            raise RuntimeError('Vision helper timeout')
        result = json.loads(self.process.stdout.readline() or b'[]')
        if not isinstance(result, list) or len(result) != len(crops):
            return [None] * len(crops)
        out = []
        for response in result:
            regions = response.get('observations') if isinstance(response, dict) and not response.get('error') else None
            if not isinstance(regions, list) or len(regions) != 1 or not regions[0]:
                out.append(None)
                continue
            top = regions[0][0]
            conf = top.get('confidence')
            out.append(str(top.get('text', '')).strip() if isinstance(conf, (int, float)) and conf >= 0.3 else None)
        return out


def match_team(text: str | None, roster: dict[str, str]) -> str | None:
    """Roster team id whose display name the recognized text matches, or None. Never the "closest" of a bad lot:
    the best match must reach NAME_MATCH and be the only one that does."""
    if not text:
        return None
    clean = re.sub(r'\s+', '', text)
    scored = sorted(((difflib.SequenceMatcher(None, clean, re.sub(r'\s+', '', name)).ratio(), team) for team, name in roster.items()), reverse=True)
    if not scored or scored[0][0] < NAME_MATCH or (len(scored) > 1 and scored[1][0] >= NAME_MATCH):
        return None
    return scored[0][1]


def parse_set_label(text: str | None) -> int | None:
    m = SET_LABEL.match(text or '')
    return int(m.group(1)) if m and int(m.group(1)) >= 1 else None


def _signature(crop: np.ndarray) -> np.ndarray:
    small = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (48, 16), interpolation=cv2.INTER_AREA).astype(np.float32)
    return (small - small.mean()) / (small.std() + 1e-6)


def _same(a: np.ndarray | None, b: np.ndarray) -> bool:
    return a is not None and float((a * b).mean()) >= TILE_SAME


# --------------------------------------------------------------------------- one frame

class BoardReader:
    """Reads one frame. Team names and the set label are text-recognized when their tiles change and at least
    every IDENTITY_RECHECK_MS; between those checks the tiles must still look the same."""

    def __init__(self, layout: BoardLayout, roster: dict[str, str], digits=None, text=None):
        if len(roster) != 2 or len(set(roster.values())) != 2:
            raise ValueError('roster must name exactly two different teams')
        self.layout, self.roster = layout, dict(roster)
        self.digits = digits or ConsensusDigits()
        self.text = text or NativeText()
        self._identity = None     # {'left_team', 'right_team', 'set_number', 'at_ms', 'sig': (left, right, set)}
        self.identity_reads = 0
        self.identity_ms: list[float] = []

    def close(self):
        for part in (self.digits, self.text):
            if hasattr(part, 'close'):
                part.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _identify(self, frame, t_ms):
        crops = [self.layout.left_name.crop(frame), self.layout.right_name.crop(frame), self.layout.set_label.crop(frame)]
        sigs = tuple(_signature(c) for c in crops)
        known = self._identity
        if known and t_ms - known['at_ms'] < IDENTITY_RECHECK_MS and all(_same(a, b) for a, b in zip(known['sig'], sigs)):
            return known, None
        started = time.perf_counter()
        left_text, right_text, set_text = self.text.read(crops)
        self.identity_ms.append((time.perf_counter() - started) * 1000)
        self.identity_reads += 1
        left, right = match_team(left_text, self.roster), match_team(right_text, self.roster)
        if left is None or right is None or left == right:
            self._identity = None
            return None, 'team_names_unreadable'
        set_number = parse_set_label(set_text)
        if set_number is None:
            self._identity = None              # not cached: the label is read again on the next sample
            return None, 'set_label_unreadable'
        self._identity = {'left_team': left, 'right_team': right, 'set_number': set_number, 'at_ms': t_ms, 'sig': sigs}
        return self._identity, None

    def read(self, frame: np.ndarray, t_ms: int):
        """(Reading, None) or (None, reason)."""
        values = []
        for side, roi in (('left', self.layout.left_score), ('right', self.layout.right_score)):
            value, reason = self.digits.read(roi.crop(frame))
            if reason:
                return None, f'{side}_score:{reason}'
            values.append(value)
        identity, reason = self._identify(frame, t_ms)
        if reason:
            return None, reason
        return Reading(values[0][0], values[1][0], identity['left_team'], identity['right_team'], identity['set_number'],
                       min(values[0][1], values[1][1])), None


# --------------------------------------------------------------------------- display states over time

def classify_step(previous: dict | None, state: dict) -> str:
    """baseline | single_point | correction (a score went down) | jump (more than one point appeared) | set_change."""
    if previous is None:
        return 'baseline'
    if previous['set_number'] != state['set_number']:
        return 'set_change'
    deltas = [state['scores'][t] - previous['scores'][t] for t in sorted(state['scores'])]
    if any(d < 0 for d in deltas):
        return 'correction'
    return 'single_point' if sorted(deltas) == [0, 1] else 'jump'


class BoardTracker:
    """Turns per-sample readings into display states that really stayed on screen.

    A state is keyed by set number and score per *team*, so the same score shown with the teams on swapped
    sides is the same state. An Unknown sample neither confirms nor cancels a candidate; a different
    reading starts a new candidate. A step that is not exactly one point must also persist ABNORMAL_PERSIST_MS."""

    def __init__(self, teams: tuple[str, str], *, persist_samples=PERSIST_SAMPLES, abnormal_persist_ms=ABNORMAL_PERSIST_MS):
        self.teams = teams
        self.persist_samples, self.abnormal_persist_ms = persist_samples, abnormal_persist_ms
        self.current = None
        self.candidate = None
        self.rejected = []        # candidate states that appeared and vanished before persisting

    @staticmethod
    def _key(state):
        return (state['set_number'], tuple(sorted(state['scores'].items())))

    def feed(self, t_ms: int, reading: Reading | None) -> dict | None:
        if reading is None:
            return None
        state = {'set_number': reading.set_number, 'scores': {reading.left_team: reading.left, reading.right_team: reading.right},
                 'left_team': reading.left_team, 'right_team': reading.right_team, 'left': reading.left, 'right': reading.right}
        if set(state['scores']) != set(self.teams):
            return None
        if self.current and self._key(state) == self._key(self.current):
            if self.candidate:
                self.rejected.append({'first_seen_ms': self.candidate['first_seen_ms'], 'last_seen_ms': self.candidate['last_seen_ms'],
                                      'samples': self.candidate['count'], 'scores': self.candidate['state']['scores'],
                                      'set_number': self.candidate['state']['set_number']})
            self.candidate = None
            self.current.update(left_team=state['left_team'], right_team=state['right_team'], left=state['left'], right=state['right'])
            return None
        if self.candidate and self._key(self.candidate['state']) == self._key(state):
            c = self.candidate
            c['count'] += 1
            c['last_seen_ms'] = t_ms
            c['confidence'] = min(c['confidence'], reading.confidence)
        else:
            if self.candidate:
                self.rejected.append({'first_seen_ms': self.candidate['first_seen_ms'], 'last_seen_ms': self.candidate['last_seen_ms'],
                                      'samples': self.candidate['count'], 'scores': self.candidate['state']['scores'],
                                      'set_number': self.candidate['state']['set_number']})
            self.candidate = {'state': state, 'first_seen_ms': t_ms, 'last_seen_ms': t_ms, 'count': 1, 'confidence': reading.confidence}
        c = self.candidate
        kind = classify_step(self.current, c['state'])
        if c['count'] < self.persist_samples:
            return None
        if kind not in ('baseline', 'single_point') and t_ms - c['first_seen_ms'] < self.abnormal_persist_ms:
            return None
        event = {**c['state'], 'kind': kind, 'first_seen_ms': c['first_seen_ms'], 'confirmed_ms': t_ms, 'samples': c['count'],
                 'confidence': round(c['confidence'], 4),
                 'previous_scores': dict(self.current['scores']) if self.current else None}
        self.current, self.candidate = dict(c['state']), None
        return event


# --------------------------------------------------------------------------- video file -> pipeline

def _percentile(values, pct):
    return float(np.percentile(values, pct)) if values else None


def cut_clip(source: Path, target: Path, start_ms: int, end_ms: int, fps: float, size=CLIP_SIZE) -> dict:
    """Evidence clip cut from the source file (downscaled). Returns first/last media ms, frame count and hash."""
    cap = cv2.VideoCapture(str(source))
    first, last = max(0, round(start_ms * fps / 1000)), round(end_ms * fps / 1000)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    writer = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*'mp4v'), fps, size)
    if not writer.isOpened():
        raise RuntimeError('clip writer unavailable')
    frames = 0
    try:
        for _ in range(first, last + 1):
            ok, frame = cap.read()
            if not ok:
                break
            writer.write(cv2.resize(frame, size, interpolation=cv2.INTER_AREA))
            frames += 1
    finally:
        writer.release()
        cap.release()
    if not frames:
        raise RuntimeError('empty clip')
    check = cv2.VideoCapture(str(target))
    decoded = 0
    while check.read()[0]:
        decoded += 1
    check.release()
    if decoded != frames:
        raise RuntimeError('clip frame count mismatch')
    return {'first_ms': round(first * 1000 / fps), 'last_ms': round((first + frames - 1) * 1000 / fps), 'frames': frames,
            'decoded_frames': decoded, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}


def run(video: Path, out: Path, layout: BoardLayout, roster: dict[str, str], *, home_team: str, team_id: str, match_id: str,
        rights: dict, reader: BoardReader | None = None, sample_ms: int = SAMPLE_MS, realtime: bool = False, clips: bool = True,
        clip_pre_ms: int = CLIP_PRE_MS, clip_post_ms: int = CLIP_POST_MS) -> dict:
    """Decode a recorded broadcast, read the scoreboard and write pipeline.json (Phase 1 shape + broadcast fields).

    `home_team` is a roster team id; `home`/`away` in every event follow the team, not the screen side.
    `rights` must state why this footage may be processed ({'basis': ..., 'confirmed_by_operator': True}).
    `realtime=True` paces decoding at 1x and measures wall-clock lag as a stand-in for a live feed
    (file decode, not a capture device)."""
    if not (isinstance(rights, dict) and rights.get('basis') and rights.get('confirmed_by_operator') is True):
        raise ValueError('explicit confirmation of the right to process this footage is required')
    if home_team not in roster:
        raise ValueError('home_team must be a roster team id')
    if sample_ms <= 0:
        raise ValueError('positive sample interval required')
    video, out = Path(video), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    away_team = next(t for t in roster if t != home_team)
    source_id = hashlib.sha256(video.read_bytes()).hexdigest()
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError('cannot decode video')
    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        raise RuntimeError('unknown FPS')
    own_reader = reader is None
    reader = reader or BoardReader(layout, roster)
    tracker = BoardTracker((home_team, away_team))
    states, unknown, read_ms, lags, decode_ms = [], [], [], [], []
    frames = sampled = 0
    next_sample = 0
    size = None
    started = time.perf_counter()
    try:
        while True:
            t0 = time.perf_counter()
            ok, frame = cap.read()
            if not ok:
                break
            decode_ms.append((time.perf_counter() - t0) * 1000)
            t_ms = round(frames * 1000 / fps)
            frames += 1
            if size is None:
                size = (frame.shape[1], frame.shape[0])
            elif size != (frame.shape[1], frame.shape[0]):
                raise ValueError('source frame dimensions changed')
            if realtime:
                wait = t_ms / 1000 - (time.perf_counter() - started)
                if wait > 0:
                    time.sleep(wait)
            if t_ms < next_sample:
                continue
            next_sample = t_ms + sample_ms
            sampled += 1
            t1 = time.perf_counter()
            reading, reason = reader.read(frame, t_ms)
            read_ms.append((time.perf_counter() - t1) * 1000)
            if reading is None:
                unknown.append({'timestamp_ms': t_ms, 'observation': None, 'reason': reason})
            event = tracker.feed(t_ms, reading)
            if event:
                event['wall_lag_ms'] = round(((time.perf_counter() - started) - event['first_seen_ms'] / 1000) * 1000) if realtime else None
                states.append(event)
    finally:
        cap.release()
        if own_reader:
            reader.close()
    elapsed = time.perf_counter() - started
    clip_dir = out / 'clips'
    clip_dir.mkdir(exist_ok=True)
    events, evidence, clip_ms = [], [], []
    for s in states:
        eid = digest([team_id, match_id, source_id, s['first_seen_ms'], 'clip'])
        ref = {'evidence_id': eid, 'file': f'clips/{eid[:16]}.mp4', 'first_ms': max(0, s['first_seen_ms'] - clip_pre_ms),
               'last_ms': s['first_seen_ms'] + clip_post_ms, 'frames': 0, 'display_change_ms': s['first_seen_ms'],
               'basis': 'Cut from the source around the display change; the rally that led to it ends before the display change.'}
        if clips:
            t2 = time.perf_counter()
            ref.update(cut_clip(video, out / ref['file'], ref['first_ms'], ref['last_ms'], fps))
            clip_ms.append((time.perf_counter() - t2) * 1000)
        evidence.append(ref)
        base = ScoreEvent(team_id, match_id, source_id, 'replay', 'consented', s['first_seen_ms'], s['scores'][home_team], s['scores'][away_team],
                          s['confidence'], eid)
        events.append({**base.to_dict(), 'kind': s['kind'], 'set_number': s['set_number'], 'left_team': s['left_team'], 'right_team': s['right_team'],
                       'left': s['left'], 'right': s['right'], 'home_team': home_team, 'away_team': away_team,
                       'first_seen_ms': s['first_seen_ms'], 'confirmed_ms': s['confirmed_ms'], 'samples': s['samples'], 'wall_lag_ms': s['wall_lag_ms']})
    reasons = {}
    for row in unknown:
        reasons[row['reason']] = reasons.get(row['reason'], 0) + 1
    confirm = [e['confirmed_ms'] - e['first_seen_ms'] for e in events]
    metrics = {
        'reader_version': READER_VERSION, 'frames': frames, 'declared_fps': fps, 'frame_size': list(size or ()), 'duration_ms': round(frames * 1000 / fps),
        'sample_interval_ms': sample_ms, 'sampled_frames': sampled, 'sampled_unknown_frames': len(unknown), 'unknown_reason_counts': reasons,
        'elapsed_seconds': elapsed, 'offline_frames_per_second': frames / elapsed if elapsed else 0,
        'realtime_factor': (frames / fps) / elapsed if elapsed else None, 'paced_at_1x': bool(realtime),
        'decode_ms_p50': _percentile(decode_ms, 50), 'decode_ms_p95': _percentile(decode_ms, 95),
        'recognition_ms_p50': _percentile(read_ms, 50), 'recognition_ms_p95': _percentile(read_ms, 95), 'recognition_ms_max': max(read_ms, default=None),
        'identity_text_reads': reader.identity_reads, 'identity_text_ms_p50': _percentile(reader.identity_ms, 50),
        'confirm_delay_ms_p50': _percentile(confirm, 50), 'confirm_delay_ms_p95': _percentile(confirm, 95),
        'wall_lag_ms_p50': _percentile([e['wall_lag_ms'] for e in events if e['wall_lag_ms'] is not None], 50),
        'wall_lag_ms_p95': _percentile([e['wall_lag_ms'] for e in events if e['wall_lag_ms'] is not None], 95),
        'clip_cut_ms_p50': _percentile(clip_ms, 50), 'clip_cut_ms_p95': _percentile(clip_ms, 95), 'clip_window_ms': [clip_pre_ms, clip_post_ms],
        'clip_size': list(CLIP_SIZE), 'source_kind': 'replay', 'content_kind': 'consented', 'input_kind': 'authorized_video',
        'ocr_engine': getattr(reader.digits, 'engine', 'custom_test_adapter'), 'text_engine': getattr(reader.text, 'engine', 'custom_test_adapter'),
        'ocr_model_sha256': getattr(reader.digits, 'model_sha256', None),
        'confidence_interpretation': getattr(reader.digits, 'confidence_description', 'unvalidated confidence'),
        'board_layout': layout.to_dict(), 'roi_confirmed_manually': True, 'roster': roster, 'home_team': home_team, 'away_team': away_team,
        'timestamp_basis': 'constant_fps_media_offset', 'live_wall_clock_delay_measured': False,
        'timestamp_meaning': 'first_seen_ms/timestamp_ms = first sample showing the new display state; not the end of the rally',
        'rights': rights, 'capture_rights_confirmed_by_operator': True,
        'not_measured': ['players', 'techniques', 'serving team', 'rotation', 'rally boundaries', 'cause of each point'],
    }
    report = {'metrics': metrics, 'events': events, 'evidence': evidence, 'unknown_observations': unknown,
              'rejected_candidates': tracker.rejected, 'source': {'file': video.name, 'sha256': source_id}}
    (out / 'pipeline.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


# --------------------------------------------------------------------------- evaluation against independent labels

def evaluate(report: dict, labels: list[dict], *, window_ms: int = 3000) -> dict:
    """One-to-one match of detected display states against independently annotated display changes.

    A label is {'display_change_ms', 'home', 'away', 'kind', 'rally_end_window_ms': [lo, hi] | None}. A detection
    matches a label when the team scores are equal and the detection's first_seen_ms lies within window_ms of
    the annotated display change. The baseline state is not a transition and is counted separately."""
    detections = [e for e in report['events'] if e['kind'] != 'baseline']
    remaining = list(labels)
    matches, false_positives = [], []
    for e in detections:
        hit = next((l for l in remaining if (l['home'], l['away']) == (e['home'], e['away'])
                    and abs(e['first_seen_ms'] - l['display_change_ms']) <= window_ms), None)
        if hit is None:
            false_positives.append(e)
            continue
        remaining.remove(hit)
        clip = next((c for c in report['evidence'] if c['evidence_id'] == e['evidence_id']), None)
        rally = hit.get('rally_end_window_ms')
        matches.append({'label': hit, 'event_id': e['event_id'], 'kind_detected': e['kind'], 'kind_matches': e['kind'] == hit.get('kind', e['kind']),
                        'timing_error_ms': e['first_seen_ms'] - hit['display_change_ms'], 'confirm_delay_ms': e['confirmed_ms'] - hit['display_change_ms'],
                        'display_lag_after_rally_ms': None if not rally else hit['display_change_ms'] - rally[1],
                        'clip_contains_rally_end': None if not rally or not clip or not clip.get('frames') else clip['first_ms'] <= rally[0] and rally[1] <= clip['last_ms']})
    tp, fp, fn = len(matches), len(false_positives), len(remaining)
    # Descriptive only (does not change tp/fp/fn): an unmatched label and an unmatched detection with the same
    # score are the same display change seen outside the window, i.e. a late or early detection, not a wrong score.
    outside, spare = [], list(false_positives)
    for label in remaining:
        twin = next((e for e in spare if (e['home'], e['away']) == (label['home'], label['away'])), None)
        if twin:
            spare.remove(twin)
            outside.append({'n': label.get('n'), 'home': label['home'], 'away': label['away'], 'display_change_ms': label['display_change_ms'],
                            'first_seen_ms': twin['first_seen_ms'], 'timing_error_ms': twin['first_seen_ms'] - label['display_change_ms']})
    order_detected = [(e['home'], e['away']) for e in detections]
    order_labelled = [(l['home'], l['away']) for l in labels]
    timing = [abs(m['timing_error_ms']) for m in matches]
    with_rally = [m for m in matches if m['clip_contains_rally_end'] is not None]
    return {'labels': len(labels), 'detections': len(detections), 'tp': tp, 'fp': fp, 'fn': fn,
            'precision': tp / (tp + fp) if tp + fp else None, 'recall': tp / (tp + fn) if tp + fn else None,
            'kind_agreement': sum(m['kind_matches'] for m in matches), 'window_ms': window_ms,
            'right_score_outside_window': outside, 'wrong_score_detections': len(spare), 'labels_never_detected': fn - len(outside),
            'state_sequence_identical': order_detected == order_labelled,
            'timing_abs_error_ms_p50': _percentile(timing, 50), 'timing_abs_error_ms_p95': _percentile(timing, 95), 'timing_abs_error_ms_max': max(timing, default=None),
            'confirm_delay_ms_p50': _percentile([m['confirm_delay_ms'] for m in matches], 50),
            'confirm_delay_ms_p95': _percentile([m['confirm_delay_ms'] for m in matches], 95),
            'display_lag_after_rally_ms_p50': _percentile([m['display_lag_after_rally_ms'] for m in matches if m['display_lag_after_rally_ms'] is not None], 50),
            'display_lag_after_rally_ms_max': max([m['display_lag_after_rally_ms'] for m in matches if m['display_lag_after_rally_ms'] is not None], default=None),
            'clips_checked_against_rally_end': len(with_rally), 'clips_containing_rally_end': sum(m['clip_contains_rally_end'] for m in with_rally),
            'matched': matches, 'unmatched_labels': remaining, 'false_positive_events': false_positives,
            'note': 'Timing is media time against the annotated display change. The rally end is a separate annotation and is never used as the detection target.'}
