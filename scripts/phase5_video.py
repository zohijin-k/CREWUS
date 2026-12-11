"""Phase 5 real-match video validation: run the broadcast scoreboard reader on the licensed KUSF clips and
score it against independently annotated labels. Run as `python -m scripts.phase5_video`.

  verify    check the validation pack files against the SHA-256 values in the calibration file
  run       read one clip -> <out>/<clip>/pipeline.json (+ evidence clips)
  evaluate  compare a pipeline.json with a label file -> evaluation.json

The video files are not in Git (see docs/evaluation/phase5-video/README.md). Labels are produced by a separate
annotator from raw frames and are only ever read by `evaluate`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus import broadcast

ROOT = Path(__file__).resolve().parents[1]
CALIBRATION = ROOT / 'docs/evaluation/phase5-video/calibration.json'


def load_calibration(path=CALIBRATION):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def verify_pack(pack: Path, calibration: dict) -> dict:
    rows = {}
    for name, src in calibration['sources'].items():
        file = pack / src['file']
        actual = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None
        rows[name] = {'file': src['file'], 'present': file.is_file(), 'sha256': actual, 'matches': actual == src['sha256']}
    return {'pack': str(pack), 'files': rows, 'ok': all(r['matches'] for r in rows.values())}


def labels_from_annotation(annotation: dict, calibration: dict, fps: float = 30.0) -> list[dict]:
    """Annotator file (left/right as seen on screen, frame numbers) -> evaluation labels in team terms.
    The annotator's team names are mapped through the roster; nothing from the reader is used."""
    by_name = {name: team for team, name in calibration['roster'].items()}
    left, right = by_name[annotation['left_team']], by_name[annotation['right_team']]
    home = calibration['home_team']
    out = []
    for t in annotation['transitions']:
        scores = {left: t['left_after'], right: t['right_after']}
        away = next(k for k in scores if k != home)
        rally = t.get('rally_end_window_s')
        out.append({'n': t['n'], 'display_change_ms': round(t['display_change_frame'] * 1000 / fps), 'home': scores[home], 'away': scores[away],
                    'kind': t['kind'], 'rally_end_window_ms': None if not rally else [round(rally[0] * 1000), round(rally[1] * 1000)],
                    'rally_end_confidence': t.get('rally_end_confidence')})
    return out


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    v = sub.add_parser('verify'); v.add_argument('--pack', type=Path, required=True)
    r = sub.add_parser('run')
    r.add_argument('--pack', type=Path, required=True); r.add_argument('--clip', choices=('set1', 'set2'), required=True)
    r.add_argument('--out', type=Path, required=True); r.add_argument('--realtime', action='store_true', help='Pace decoding at 1x and record wall-clock lag.')
    r.add_argument('--no-clips', action='store_true'); r.add_argument('--sample-ms', type=int, default=broadcast.SAMPLE_MS)
    r.add_argument('--team-id', default='kusf-demo-team', help='Team that owns the record (the demo team for the integrated scenario).')
    r.add_argument('--consent', action='store_true', help='Operator confirms the right to process this footage (license in the calibration file).')
    e = sub.add_parser('evaluate')
    e.add_argument('--pipeline', type=Path, required=True); e.add_argument('--annotation', type=Path, required=True); e.add_argument('--out', type=Path, required=True)
    args = p.parse_args(argv)
    cal = load_calibration()
    if args.cmd == 'verify':
        result = verify_pack(args.pack, cal)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result['ok'] else 1
    if args.cmd == 'run':
        if not args.consent:
            p.error('real footage requires --consent')
        check = verify_pack(args.pack, cal)
        if not check['files'][args.clip]['matches']:
            p.error('clip is missing or does not match the recorded SHA-256')
        report = broadcast.run(args.pack / cal['sources'][args.clip]['file'], args.out, broadcast.BoardLayout.from_calibration(cal), cal['roster'],
                               home_team=cal['home_team'], team_id=args.team_id, match_id=cal['match_id'], rights=cal['rights'],
                               sample_ms=args.sample_ms, realtime=args.realtime, clips=not args.no_clips)
        print(json.dumps({k: report['metrics'][k] for k in ('frames', 'sampled_frames', 'sampled_unknown_frames', 'unknown_reason_counts', 'elapsed_seconds',
                                                               'realtime_factor', 'recognition_ms_p50', 'recognition_ms_p95', 'identity_text_reads',
                                                               'confirm_delay_ms_p50', 'wall_lag_ms_p50', 'wall_lag_ms_p95', 'clip_cut_ms_p50')}, ensure_ascii=False, indent=2))
        for ev in report['events']:
            print(f"{ev['first_seen_ms'] / 1000:8.2f}s  set {ev['set_number']}  {ev['left_team']} {ev['left']:>2} : {ev['right']:<2} {ev['right_team']}  {ev['kind']}")
        print('rejected candidates:', len(report['rejected_candidates']))
        return 0
    annotation = json.loads(args.annotation.read_text(encoding='utf-8'))
    report = json.loads(args.pipeline.read_text(encoding='utf-8'))
    labels = labels_from_annotation(annotation, cal)
    result = broadcast.evaluate(report, labels)
    by_name = {name: team for team, name in cal['roster'].items()}
    first = report['events'][0] if report['events'] else None
    result['baseline'] = {'annotated': annotation['initial'], 'detected': None if not first else {'left': first['left'], 'right': first['right'], 'first_seen_ms': first['first_seen_ms']},
                          'matches': bool(first) and (first['left'], first['right']) == (annotation['initial']['left'], annotation['initial']['right'])}
    result['identity'] = {'annotated': {'left': by_name[annotation['left_team']], 'right': by_name[annotation['right_team']], 'set_label': annotation['set_label']},
                          'detected': sorted({(e['left_team'], e['right_team'], e['set_number']) for e in report['events']}),
                          'all_events_match': all(e['left_team'] == by_name[annotation['left_team']] and e['right_team'] == by_name[annotation['right_team']]
                                                  and broadcast.parse_set_label(annotation['set_label']) == e['set_number'] for e in report['events'])}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps({k: result[k] for k in ('labels', 'detections', 'tp', 'fp', 'fn', 'precision', 'recall', 'kind_agreement', 'timing_abs_error_ms_p50',
                                              'timing_abs_error_ms_p95', 'timing_abs_error_ms_max', 'confirm_delay_ms_p50', 'confirm_delay_ms_p95',
                                              'display_lag_after_rally_ms_p50', 'clips_checked_against_rally_end', 'clips_containing_rally_end', 'baseline', 'identity')},
                     ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
