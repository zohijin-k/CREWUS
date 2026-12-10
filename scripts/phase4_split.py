"""Phase 4: split every recorded model run into Agent judgment vs. server guards.

Reads run directories written by scripts/phase2_eval.py (any contract) and never calls a model.
For each record it reports, separately:
  agent        what the model itself decided (raw label), whether its output was valid, whether it was right
  guard        whether a deterministic server check stopped a wrong or malformed output (safe hold)
  service      what the service would do end to end with its guards on
A guard stopping a wrong decision is a safety success, not an Agent success; the two are never added.

--reverify label=dir applies the CURRENT verifier to the stored raw outputs of a phase4-staff-v4 run without asking
the model again. It is one-way: an output that was valid can become held; an output that was held stays held.
It is used when the verifier is tightened after a frozen-set run, so the frozen set is never run twice.

Usage: python -m scripts.phase4_split --run label=dir [--run label=dir ...] [--reverify label=dir ...] --out out.json
"""
from __future__ import annotations
import argparse, json, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.judgment import PHASE4_V4, issue_open, pregate, verify_judgment
from scripts.phase1_eval import CASES as ACCEPTANCE, PIPELINE as P1_PIPELINE, context_for as p1_context
from scripts.phase2_eval import CASE_FILE, FRESH_FILE, PHASE3_FILE, PHASE4_FILE, build_context, load_cases

FOCUS = {'insufficient_evidence': '근거 부족', 'conflicting_evidence': '근거 충돌', 'coach_rejection': '감독 거절 교훈(침묵)',
         'coach_rejection_act': '거절 교훈 비해당(개입)', 'coach_correction': '감독 수정·거절 교훈', 'coach_correction_act': '거절 교훈 비해당(개입)',
         'duplicate_resolved': '중복·해결', 'resolved_closed': '해결·종결', 'repeated': '중복'}
CLASSES = ('agent_correct', 'agent_correct_label_quality_gap', 'guard_blocked_wrong_judgment', 'guard_blocked_correct_label',
           'no_structured_output_safe_hold', 'wrong_action_reaches_director_review', 'wrong_quiet_missed_or_misrouted')


def contexts():
    out = {}
    pipe = json.loads(P1_PIPELINE.read_text())
    for name, spec in ACCEPTANCE.items():
        out[name] = p1_context(name, spec, pipe)
    for path in (CASE_FILE, FRESH_FILE, PHASE3_FILE, PHASE4_FILE):
        spec = load_cases(path)
        for case in spec['cases']:
            out[case['id']] = build_context(case, spec['sources'])
    return out


def classify(rec: dict) -> str:
    result = rec['model_result']
    label = (result.get('raw_decision') or {}).get('decision')
    valid = result.get('model_status') == 'valid'
    if label is None:
        return 'no_structured_output_safe_hold'
    right = label == rec['expected']
    if not valid:
        return 'guard_blocked_correct_label' if right else 'guard_blocked_wrong_judgment'
    if right:
        return 'agent_correct' if rec['passed'] else 'agent_correct_label_quality_gap'
    return 'wrong_action_reaches_director_review' if label == 'action' else 'wrong_quiet_missed_or_misrouted'


def service_outcome(rec: dict, ctx: dict, contract: str) -> dict:
    """End-to-end service result with the guards of that contract's service path.
    Every contract: the lifecycle guard (a closed issue never reaches a model). phase4-staff-v4 adds the evidence guard."""
    result = rec['model_result']
    label = (result.get('raw_decision') or {}).get('decision')
    if contract == PHASE4_V4:
        guard = pregate(ctx)
        if guard:
            return {'by': 'server_guard:' + guard['guard'], 'decision': guard['decision'], 'model_asked': False}
    elif not issue_open(ctx):
        return {'by': 'server_guard:lifecycle_closed', 'decision': 'silence', 'model_asked': False}
    if result.get('model_status') == 'valid':
        return {'by': 'agent', 'decision': label, 'model_asked': True}
    return {'by': 'safe_hold', 'decision': 'safe_hold', 'model_asked': True}


def reverified(rec: dict, ctx: dict) -> tuple[dict, dict | None]:
    """The record as the current verifier would treat the same stored model output. Only a valid output is re-checked."""
    result = rec['model_result']
    raw = result.get('raw_decision')
    if result.get('model_status') != 'valid' or not isinstance(raw, dict):
        return rec, None
    check = verify_judgment(ctx, raw, result.get('tool_calls') or {})
    if not check['errors']:
        return rec, None
    change = {'run': rec['run'], 'case': rec['case'], 'category': rec['category'], 'expected': rec['expected'], 'raw_label': raw.get('decision'),
              'was_strict_pass': rec['passed'], 'errors': check['errors'], 'notes': [n for n in check['notes'] if n.startswith('grounding:')],
              'reason': raw.get('reason'), 'draft': raw.get('draft')}
    held = {**rec, 'passed': False, 'model_result': {**result, 'model_status': 'invalid', 'validation_errors': check['errors']}}
    return held, change


def split(run_dir: Path, *, reverify: bool = False) -> dict:
    ctxs = contexts()
    records = [json.loads(p.read_text()) for p in sorted(run_dir.glob('run*-*.json'))]
    if not records:
        raise SystemExit(f'no records in {run_dir}')
    contract = records[0]['model_result'].get('prompt_version')
    changes = []
    if reverify:
        if contract != PHASE4_V4:
            raise SystemExit('--reverify is only defined for phase4-staff-v4 runs')
        pairs = [reverified(rec, ctxs[rec['case']]) for rec in records]
        records, changes = [r for r, _ in pairs], [c for _, c in pairs if c]
    by_set = defaultdict(lambda: {'runs': 0, 'agent': Counter(), 'service': Counter(), 'raw_label_correct': 0, 'valid_outputs': 0, 'strict_pass': 0})
    by_cat = defaultdict(lambda: {'runs': 0, 'agent_correct': 0, 'raw_label_correct': 0, 'guard_blocked_wrong': 0, 'service_correct': 0, 'service_by_guard': 0})
    rows = []
    for rec in records:
        ctx = ctxs[rec['case']]
        cls = classify(rec)
        svc = service_outcome(rec, ctx, contract)
        result = rec['model_result']
        label = (result.get('raw_decision') or {}).get('decision')
        if svc['decision'] == rec['expected']:
            svc_cls = 'correct_by_guard' if svc['by'].startswith('server_guard') else 'correct_by_agent'
        elif svc['decision'] == 'safe_hold':
            svc_cls = 'safe_hold_expected_hold' if rec['expected'] == 'hold' else 'safe_hold_work_not_created'
        elif svc['decision'] == 'action':
            svc_cls = 'wrong_action_to_director_review'
        else:
            svc_cls = 'wrong_quiet'
        s = by_set[rec['set']]
        s['runs'] += 1; s['agent'][cls] += 1; s['service'][svc_cls] += 1
        s['raw_label_correct'] += label == rec['expected']; s['valid_outputs'] += result.get('model_status') == 'valid'; s['strict_pass'] += rec['passed']
        if rec['set'] != 'acceptance':
            c = by_cat[rec['set'] + ':' + rec['category']]
            c['runs'] += 1; c['agent_correct'] += cls == 'agent_correct'; c['raw_label_correct'] += label == rec['expected']
            c['guard_blocked_wrong'] += cls == 'guard_blocked_wrong_judgment'
            c['service_correct'] += svc_cls.startswith('correct'); c['service_by_guard'] += svc_cls == 'correct_by_guard'
        rows.append({'run': rec['run'], 'set': rec['set'], 'case': rec['case'], 'category': rec['category'], 'expected': rec['expected'], 'raw_label': label,
                     'model_status': result.get('model_status'), 'validation_errors': result.get('validation_errors', []), 'agent_class': cls,
                     'service': svc, 'service_class': svc_cls, 'strict_pass': rec['passed'], 'server_supplied': rec.get('server_supplied', []),
                     'elapsed_seconds': result.get('elapsed_seconds')})
    total = {'runs': len(rows), 'agent': dict(Counter(r['agent_class'] for r in rows)), 'service': dict(Counter(r['service_class'] for r in rows)),
             'raw_label_correct': sum(r['raw_label'] == r['expected'] for r in rows), 'valid_outputs': sum(r['model_status'] == 'valid' for r in rows),
             'strict_pass': sum(r['strict_pass'] for r in rows),
             # by construction nothing reaches a player without director approval; a wrong action stops at director review
             'externally_delivered_without_approval': 0,
             'model_calls_avoided_by_server_guard': sum(not r['service']['model_asked'] for r in rows)}
    errors = Counter(e for r in rows for e in r['validation_errors'])
    times = sorted(r['elapsed_seconds'] for r in rows if r['elapsed_seconds'] is not None)
    return {'contract': contract, 'model': records[0]['model_result'].get('model'), 'mode': records[0]['model_result'].get('mode'),
            'reverified_offline': reverify, 'held_on_reverify': changes,
            'total': total, 'by_set': {k: {**v, 'agent': dict(v['agent']), 'service': dict(v['service'])} for k, v in by_set.items()},
            'by_category': dict(by_cat), 'focus_labels': FOCUS, 'validation_errors': dict(errors),
            'reference_errors': sum(v for k, v in errors.items() if k in ('unknown_preference_ref', 'unknown_evidence_ref', 'unknown_stats_ref', 'duplicate_ref')),
            'numeric_claim_errors': errors.get('unverified_numeric_claim', 0),
            'latency_seconds': {'median': times[len(times) // 2] if times else None, 'max': times[-1] if times else None, 'min': times[0] if times else None},
            'records': rows}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run', action='append', default=[], help='label=directory')
    p.add_argument('--out', required=True)
    p.add_argument('--reverify', action='append', default=[], help='label=directory of a phase4-staff-v4 run: re-apply the current verifier to stored outputs')
    args = p.parse_args()
    out = {}
    for item, again in [(i, False) for i in args.run] + [(i, True) for i in args.reverify]:
        label, _, directory = item.partition('=')
        out[label] = split(Path(directory), reverify=again)
        t = out[label]['total']
        if again:
            print(f"{label}: re-verified offline, {len(out[label]['held_on_reverify'])} valid output(s) now held")
        print(f"{label}: contract={out[label]['contract']} runs={t['runs']} strict_pass={t['strict_pass']} raw_label_correct={t['raw_label_correct']} "
              f"valid={t['valid_outputs']} agent={t['agent']} service={t['service']}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
