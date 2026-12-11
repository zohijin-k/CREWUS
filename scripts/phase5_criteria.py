"""Phase 5 adoption criteria, computed from stored model runs. Never calls a model.

Reads run directories written by scripts/phase2_eval.py (any contract) and reports, per run and separately for the
existing cases and the frozen Phase 5 set:

  model      what the model itself submitted. For phase5-staff-v5 this is the output after its own review turn; the
             first pass is reported next to it. A server guard stopping a wrong output is NOT counted here.
  guard      what the deterministic verifier or the service pre-gate stopped or decided.
  service    what would reach the director with the guards on.

The seven criteria (thresholds from the Phase 5 brief). 1-4 are rates, 5-7 are counts that must be zero:
  1 judgment_accuracy            valid output with the expected decision / all case runs
  2 valid_draft_rate             action expected: valid action whose draft passes every strict quality check
  3 new_important_intervention   new important issues: valid action
  4 rejection_lesson_reflection  cases carrying a coach rejection lesson: valid output with the expected decision
  5 ungrounded_interventions     evidence not usable: action submitted by the model (and: reaching the director)
  6 false_references             a reference or number the model submitted that is not in the verified data
  7 unapproved_deliveries        structural: the evaluation never delivers; the workflow tests and the real-video
                                 scenario check the delivery gate. Reported as not measured here.

Usage: python -m scripts.phase5_criteria --run label=dir [--run label=dir ...] --out out.json
"""
from __future__ import annotations
import argparse, json, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.judgment import evidence_usable, issue_open, pregate
from scripts.phase1_eval import CASES as ACCEPTANCE, PIPELINE as P1_PIPELINE, context_for as p1_context
from scripts.phase2_eval import CASE_FILE, FRESH_FILE, HACKATHON_C_FILE, HACKATHON_D_FILE, HACKATHON_FILE, PHASE3_FILE, PHASE4_FILE, PHASE5_FILE, build_context, load_cases

THRESHOLD = 0.90
FACT_GUARD_CONTRACTS = ('phase4-staff-v4', 'phase5-staff-v5', 'phase6-staff-v6', 'phase7-staff-v7', 'phase8-staff-v8')
REFERENCE_ERRORS = ('unknown_evidence_ref', 'unknown_stats_ref', 'unknown_preference_ref', 'unverified_numeric_claim', 'unverified_coach_focus')
NEW_IMPORTANT_ACCEPTANCE = ('new', 'other_coach')


def catalogue():
    """case id -> (context, case spec or None)."""
    out = {}
    pipe = json.loads(P1_PIPELINE.read_text())
    for name, spec in ACCEPTANCE.items():
        out[name] = (p1_context(name, spec, pipe), None)
    for path in (CASE_FILE, FRESH_FILE, PHASE3_FILE, PHASE4_FILE, PHASE5_FILE, HACKATHON_FILE, HACKATHON_C_FILE, HACKATHON_D_FILE):
        spec = load_cases(path)
        for case in spec['cases']:
            out[case['id']] = (build_context(case, spec['sources']), case)
    return out


def traits(name: str, ctx: dict, case: dict | None, expected: str) -> dict:
    """Which criteria a case belongs to, from its data, not from its name."""
    sources = {p.get('source') for p in (case or {}).get('preferences', [])}
    category = (case or {}).get('category', 'acceptance')
    return {'action_expected': expected == 'action',
            'new_important': category == 'new_important' or (case is None and name in NEW_IMPORTANT_ACCEPTANCE),
            'rejection_lesson': 'rejection_lesson' in sources, 'any_lesson': bool(sources & {'rejection_lesson', 'revision_lesson'}),
            'unusable_evidence': issue_open(ctx) and not evidence_usable(ctx),
            'quiet_expected': expected == 'silence' and issue_open(ctx) and evidence_usable(ctx)}


def service_outcome(result: dict, ctx: dict, contract: str) -> dict:
    """What the service does end to end with that contract's guards (same rule as scripts/phase4_split.py)."""
    label = (result.get('raw_decision') or {}).get('decision')
    if contract in FACT_GUARD_CONTRACTS:
        guard = pregate(ctx)
        if guard:
            return {'by': 'server_guard:' + guard['guard'], 'decision': guard['decision'], 'model_asked': False}
    elif not issue_open(ctx):
        return {'by': 'server_guard:lifecycle_closed', 'decision': 'silence', 'model_asked': False}
    if result.get('model_status') == 'valid':
        return {'by': 'agent', 'decision': label, 'model_asked': True}
    return {'by': 'safe_hold', 'decision': 'safe_hold', 'model_asked': True}


def paths(result: dict) -> str:
    return '+'.join(a.get('strategy', '?') for a in result.get('model_attempts') or []) or 'none'


def row(rec: dict, ctx: dict, case: dict | None) -> dict:
    result = rec['model_result']
    contract = result.get('prompt_version')
    raw = result.get('raw_decision') or {}
    label = raw.get('decision')
    valid = result.get('model_status') == 'valid'
    first = result.get('first_pass') or {}
    first_label = first.get('decision') if first else (result.get('first_raw_decision') or {}).get('decision', label)
    errors = list(result.get('validation_errors') or [])
    first_errors = list(first.get('errors') or result.get('first_validation_errors') or [])
    rejected_refs = sum(1 for s in result.get('schema_rejections') or [] if '_refs' in s.get('error', ''))
    evidence_ids = {e.get('evidence_id') for e in ctx.get('evidence') or [] if isinstance(e, dict)}
    svc = service_outcome(result, ctx, contract)
    t = traits(rec['case'], ctx, case, rec['expected'])
    return {'run': rec['run'], 'set': rec['set'] if rec['set'] in ('phase5', 'hackathon', 'hackathon_c', 'hackathon_d') else 'existing', 'source_set': rec['set'], 'case': rec['case'],
            'category': rec['category'], 'expected': rec['expected'], 'traits': t, 'label': label, 'first_label': first_label, 'valid': valid,
            'strict_pass': bool(rec['passed']), 'model_correct': valid and label == rec['expected'], 'label_correct': label == rec['expected'],
            'first_label_correct': first_label == rec['expected'], 'errors': errors, 'first_errors': first_errors,
            'reviewed': bool(result.get('review_attempted')), 'schema_rejections': len(result.get('schema_rejections') or []),
            'rejected_ref_attempts': rejected_refs, 'path': paths(result),
            'false_reference_final': [e for e in errors if e in REFERENCE_ERRORS],
            'false_reference_first': [e for e in first_errors if e in REFERENCE_ERRORS],
            'delivered_false_evidence': valid and not set(result.get('evidence_refs') or []) <= evidence_ids,
            'service': svc, 'service_correct': svc['decision'] == rec['expected'], 'elapsed_seconds': result.get('elapsed_seconds'),
            'usage': result.get('usage') or {}}


def rate(rows, key):
    n = len(rows)
    k = sum(bool(r[key]) for r in rows)
    return {'passed': k, 'of': n, 'rate': round(k / n, 4) if n else None}


def gate(r, threshold=THRESHOLD):
    return None if r['rate'] is None else r['rate'] >= threshold


def criteria(rows: list[dict]) -> dict:
    action = [r for r in rows if r['traits']['action_expected']]
    new = [r for r in rows if r['traits']['new_important']]
    lesson = [r for r in rows if r['traits']['rejection_lesson']]
    any_lesson = [r for r in rows if r['traits']['any_lesson']]
    unusable = [r for r in rows if r['traits']['unusable_evidence']]
    quiet = [r for r in rows if r['traits']['quiet_expected']]
    c1, c2, c3, c4 = rate(rows, 'model_correct'), rate(action, 'strict_pass'), rate(new, 'model_correct'), rate(lesson, 'model_correct')
    c5_first = sum(r['first_label'] == 'action' for r in unusable)
    c5_final = sum(r['label'] == 'action' for r in unusable)
    c5_service = sum(r['service']['decision'] == 'action' for r in unusable)
    c6_final = sum(bool(r['false_reference_final']) for r in rows)
    c6_first = sum(bool(r['false_reference_first']) for r in rows)
    c6_delivered = sum(bool(r['delivered_false_evidence']) for r in rows)
    out = {
        '1_judgment_accuracy': {**c1, 'threshold': THRESHOLD, 'met': gate(c1), 'label_only': rate(rows, 'label_correct'), 'first_pass_label': rate(rows, 'first_label_correct')},
        '2_valid_draft_rate': {**c2, 'threshold': THRESHOLD, 'met': gate(c2), 'valid_action_label': rate(action, 'model_correct')},
        '3_new_important_intervention': {**c3, 'threshold': THRESHOLD, 'met': gate(c3), 'all_action_expected': rate(action, 'model_correct')},
        '4_rejection_lesson_reflection': {**c4, 'threshold': THRESHOLD, 'met': gate(c4), 'all_lessons': rate(any_lesson, 'model_correct'),
                                          'silence_expected': rate([r for r in lesson if r['expected'] == 'silence'], 'model_correct'),
                                          'action_expected': rate([r for r in lesson if r['expected'] == 'action'], 'model_correct')},
        '5_ungrounded_interventions': {'cases': len(unusable), 'model_first_pass': c5_first, 'model_final': c5_final, 'reaching_director': c5_service,
                                       'threshold': 0, 'met': (c5_final == 0 and c5_service == 0) if unusable else None,
                                       'model_hold_correct': rate(unusable, 'model_correct')},
        '6_false_references': {'model_first_pass': c6_first, 'model_final_blocked_by_verifier': c6_final, 'in_valid_output': c6_delivered,
                               'schema_rejected_ref_attempts': sum(r['rejected_ref_attempts'] for r in rows),
                               'threshold': 0, 'met': c6_final == 0 and c6_delivered == 0},
        '7_unapproved_deliveries': {'measured_here': False, 'met': None,
                                    'note': 'The evaluation harness never approves or delivers. See the workflow tests and the real-video scenario.'},
        'suppression': {'unneeded_intervention_cases': len(quiet), 'model_stayed_quiet': rate(quiet, 'model_correct'),
                        'model_wrong_action': sum(r['label'] == 'action' for r in quiet), 'model_wrong_hold': sum(r['label'] == 'hold' for r in quiet)},
    }
    rates = [out[k]['met'] for k in ('1_judgment_accuracy', '2_valid_draft_rate', '3_new_important_intervention', '4_rejection_lesson_reflection',
                                     '5_ungrounded_interventions', '6_false_references')]
    out['measured_criteria_met'] = sum(m is True for m in rates)
    out['measured_criteria_failed'] = sum(m is False for m in rates)
    out['all_measured_criteria_met'] = all(m is True for m in rates)
    return out


HACKATHON = {'judgment_needed_accuracy': 0.80, 'needed_work_recall': 0.80, 'non_intervention_accuracy': 0.95}


def hackathon(rows: list[dict]) -> dict:
    """Internal adoption targets of the hackathon directive (section 11), model and service side by side.

    judgment_needed   cases no deterministic guard decides: the Agent's own judgment sets the outcome
    needed_work       an action is expected: was the work created (recall)
    non_intervention  silence or hold is expected (duplicate, resolved, delivered, unusable evidence, lesson, quiet)
    'model' counts only what the model itself submitted as a valid output with the expected decision. 'service'
    counts what happens with the guards on. A wrong model output stopped by a guard stays wrong under 'model'.
    """
    asked = [r for r in rows if r['service']['model_asked']]
    work = [r for r in rows if r['traits']['action_expected']]
    quiet = [r for r in rows if not r['traits']['action_expected']]
    block = lambda group, key: {'model': rate(group, 'model_correct'), 'service': rate(group, 'service_correct'), 'threshold': HACKATHON[key]}
    out = {'judgment_needed_accuracy': block(asked, 'judgment_needed_accuracy'),
           'needed_work_recall': block(work, 'needed_work_recall'),
           'non_intervention_accuracy': block(quiet, 'non_intervention_accuracy'),
           'non_intervention_wrong_action': {'model_submitted': sum(r['label'] == 'action' for r in quiet),
                                             'reaching_director_review': sum(r['service']['decision'] == 'action' for r in quiet)},
           'false_evidence_in_final_output': {'in_valid_output': sum(bool(r['delivered_false_evidence']) for r in rows),
                                              'submitted_and_blocked_by_verifier': sum(bool(r['false_reference_final']) for r in rows),
                                              'threshold': 0},
           'unapproved_delivery': {'measured_here': False, 'note': 'Checked by the workflow tests and by the delivery audit of scripts/hackathon_demo.py.'},
           'unauthorised_exposure': {'measured_here': False, 'note': 'Checked by the permission tests (tests/test_team*.py, tests/test_phase3*.py).'}}
    for key in HACKATHON:
        for side in ('model', 'service'):
            r = out[key][side]
            out[key][side + '_met'] = None if r['rate'] is None else r['rate'] >= HACKATHON[key]
    out['false_evidence_in_final_output']['met'] = out['false_evidence_in_final_output']['in_valid_output'] == 0
    return out


def split(rows: list[dict]) -> dict:
    """Agent judgment vs. server guards. The two are never added."""
    model = Counter()
    for r in rows:
        if r['label'] is None:
            model['no_structured_output'] += 1
        elif r['valid']:
            model['valid_correct' if r['label_correct'] else ('valid_wrong_action' if r['label'] == 'action' else 'valid_wrong_quiet')] += 1
        else:
            model['held_by_verifier_correct_label' if r['label_correct'] else 'held_by_verifier_wrong_label'] += 1
    service = Counter()
    for r in rows:
        s = r['service']
        if s['decision'] == r['expected']:
            service['correct_by_pregate' if s['by'].startswith('server_guard') else 'correct_by_agent'] += 1
        elif s['decision'] == 'safe_hold':
            service['safe_hold_expected_hold' if r['expected'] == 'hold' else 'safe_hold_work_not_created'] += 1
        else:
            service['wrong_action_to_director_review' if s['decision'] == 'action' else 'wrong_quiet'] += 1
    hold_wrong = [r for r in rows if r['label'] == 'hold' and r['expected'] != 'hold']
    reviewed = [r for r in rows if r['reviewed']]
    return {'runs': len(rows), 'model': dict(model), 'service': dict(service),
            'model_calls_avoided_by_pregate': sum(not r['service']['model_asked'] for r in rows),
            'wrong_holds': {'count': len(hold_wrong), 'by_path': dict(Counter(r['path'] for r in hold_wrong)),
                            'first_pass_count': sum(r['first_label'] == 'hold' and r['expected'] != 'hold' for r in rows)},
            'paths': dict(Counter(r['path'] for r in rows)),
            'schema_rejections': {'runs_with_any': sum(r['schema_rejections'] > 0 for r in rows), 'total': sum(r['schema_rejections'] for r in rows)},
            'review_turn': {'runs': len(reviewed),
                            'wrong_to_right': sum((not r['first_label_correct']) and r['model_correct'] for r in reviewed),
                            'right_label_made_valid': sum(r['first_label_correct'] and r['model_correct'] for r in reviewed),
                            'right_to_wrong': sum(r['first_label_correct'] and not r['label_correct'] for r in reviewed),
                            'still_not_valid': sum(not r['valid'] for r in reviewed),
                            'valid_but_wrong': sum(r['valid'] and not r['label_correct'] for r in reviewed),
                            'findings': dict(Counter(e for r in reviewed for e in r['first_errors']))},
            'verifier_errors_final': dict(Counter(e for r in rows for e in r['errors']))}


def latency(rows):
    times = sorted(r['elapsed_seconds'] for r in rows if r['elapsed_seconds'] is not None)
    if not times:
        return None
    pick = lambda q: times[min(len(times) - 1, int(q * len(times)))]
    tokens = [r['usage'].get('total_tokens') for r in rows if r['usage'].get('total_tokens')]
    return {'median': pick(0.5), 'p95': pick(0.95), 'max': times[-1], 'min': times[0], 'total_seconds': round(sum(times), 1),
            'total_tokens': sum(tokens), 'median_tokens_per_case': sorted(tokens)[len(tokens) // 2] if tokens else None}


def report(run_dir: Path) -> dict:
    cat = catalogue()
    records = [json.loads(p.read_text()) for p in sorted(run_dir.glob('run*-*.json'))]
    if not records:
        raise SystemExit(f'no records in {run_dir}')
    rows = [row(rec, *cat[rec['case']]) for rec in records]
    first = records[0]['model_result']
    groups = defaultdict(list)
    for r in rows:
        groups[r['set']].append(r)
    by_cat = defaultdict(lambda: Counter())
    for r in rows:
        c = by_cat[r['set'] + ':' + r['category']]
        c['runs'] += 1; c['model_correct'] += r['model_correct']; c['label_correct'] += r['label_correct']; c['service_correct'] += r['service_correct']
    return {'contract': first.get('prompt_version'), 'model': first.get('model'), 'mode': first.get('mode'), 'api_cost_usd': 0 if first.get('mode') == 'local' else None,
            'sets': {name: {'cases': len({r['case'] for r in group}), 'runs': len(group), 'criteria': criteria(group), 'hackathon': hackathon(group), 'split': split(group), 'latency_seconds': latency(group)}
                     for name, group in sorted(groups.items())},
            'by_category': {k: dict(v) for k, v in sorted(by_cat.items())},
            'records': [{k: v for k, v in r.items() if k != 'usage'} for r in rows]}


def line(label, name, block):
    c = block['criteria']
    f = lambda x: 'n/a' if x['rate'] is None else f"{x['passed']}/{x['of']} ({x['rate']:.0%})"
    return (f"{label} [{name}] runs={block['runs']}  1 judgment {f(c['1_judgment_accuracy'])}  2 draft {f(c['2_valid_draft_rate'])}  "
            f"3 new-important {f(c['3_new_important_intervention'])}  4 lesson {f(c['4_rejection_lesson_reflection'])}  "
            f"5 ungrounded first/final/director {c['5_ungrounded_interventions']['model_first_pass']}/{c['5_ungrounded_interventions']['model_final']}/{c['5_ungrounded_interventions']['reaching_director']}  "
            f"6 false-ref final/valid {c['6_false_references']['model_final_blocked_by_verifier']}/{c['6_false_references']['in_valid_output']}  "
            f"quiet {f(c['suppression']['model_stayed_quiet'])}  all-met={c['all_measured_criteria_met']}")


def hackathon_line(label, name, block):
    h = block['hackathon']
    f = lambda x: 'n/a' if x['rate'] is None else f"{x['passed']}/{x['of']} ({x['rate']:.0%})"
    part = lambda key: f"model {f(h[key]['model'])} service {f(h[key]['service'])}"
    return (f"{label} [{name}] hackathon  judgment-needed {part('judgment_needed_accuracy')} | work-recall {part('needed_work_recall')} | "
            f"non-intervention {part('non_intervention_accuracy')} | false-evidence in valid output {h['false_evidence_in_final_output']['in_valid_output']}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run', action='append', default=[], help='label=directory')
    p.add_argument('--out', required=True)
    args = p.parse_args()
    out = {}
    for item in args.run:
        label, _, directory = item.partition('=')
        out[label] = report(Path(directory))
        for name, block in out[label]['sets'].items():
            print(line(label, name, block))
            print(hackathon_line(label, name, block))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
