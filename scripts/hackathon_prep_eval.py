"""Personalization evaluation for the per-player preparation contract `crew-prep-v1` (real Deep Agents runs).

Cases are frozen in evals/prep/hackathon_prep_cases.json (hash-pinned by tests/test_hackathon_prep.py). Player records
come from the synthetic demo season; guidance texts are fictional. The same player record is judged under
different director philosophies; the objective record never changes with the philosophy.

Reports the model's own output (valid or not, first pass and after its review turn) apart from the verifier.
Usage: python -m scripts.hackathon_prep_eval --model qwen3:8b --repeat 2 --out docs/evaluation/hackathon-prep/8b
"""
from __future__ import annotations
import argparse, json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.crew_agent import PREP_V1, PREP_V2, PROMPT_PREP, PROMPT_PREP_V2, decide_prep, prep_scope
from crewus.domain import digest
from crewus.skills import METRICS
from crewus.team import TeamOps
from crewus.usage import contains_secret
from crewus.workflow import Workflow

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'evals/prep/hackathon_prep_cases.json'
CASES_B = ROOT / 'evals/prep/hackathon_prep_cases_b.json'      # second set, frozen before crew-prep-v2 existed
SETS = {'a': CASES, 'b': CASES_B}
PROMPTS = {PREP_V1: PROMPT_PREP, PREP_V2: PROMPT_PREP_V2}


def fixtures():
    tmp = tempfile.mkdtemp(prefix='crewus-prep-eval-')
    wf = Workflow(Path(tmp) / 'eval.db')
    wf.seed_demo()
    team = TeamOps(wf)
    team.seed_demo_team()
    return wf, team


def build_scope(team: TeamOps, spec: dict, case: dict):
    """Inputs exactly as the prep routine builds them, with this case's guidance, goals and training result."""
    pid = spec['players'][case['player']]
    match = team._match('demo-team', 'demo-match-next')
    player = team._player('demo-team', pid)
    report = team._report('demo-team', player, before=match['starts_at'])
    knowledge = []
    for key in case['guidance']:
        g = spec['guidance'][key]
        scope_id = {'A': spec['players']['A'], 'B': spec['players']['B'], 'C': spec['players']['C'], 'MATCH': match['match_id']}.get(g['scope_id'], g['scope_id'])
        knowledge.append({'knowledge_id': 'case-' + key, 'version': 1, 'author_id': 'director' if g['author_role'] == 'director' else 'coach',
                          'author_role': g['author_role'], 'kind': g['kind'], 'scope_type': g['scope_type'], 'scope_id': scope_id, 'text': g['text'],
                          'persistence': g['persistence'], 'visibility': 'team_staff', 'status': 'active', 'topic': g['topic'], 'updated_at': 0.0, 'in_open_conflict': False})
    from crewus.prep import applicable_knowledge
    usable = applicable_knowledge(knowledge, player=player, match=match)
    goals = [{'goal_id': 'case-' + key, 'version': 1, 'status': 'approved', 'metric': spec['goals'][key]['metric'], 'text': spec['goals'][key]['text']} for key in case['goals']]
    carry = {'work_id': 'case-training', **case['training']} if case.get('training') else None
    return prep_scope(player=player, match=match, report=report, goals=goals, knowledge=usable, carry=carry, now=team._now('demo-team'))


def grade(run: dict, case: dict) -> dict:
    expect, sel = case['expect'], run.get('selection')
    valid = run['model_status'] == 'valid'
    out = {'valid': valid, 'focus_skill': None, 'checks': {}}
    if not valid or not sel:
        out['passed'] = False
        return out
    skill = METRICS[sel['focus_metric']]['skill'] if sel['focus_metric'] else 'none'
    ids = {k.removeprefix('case-') for k in sel['knowledge_ids']}
    basis_ids = {b['id'].removeprefix('case-') for b in sel['basis'] if b['id']}
    basis_kinds = {b['kind'] for b in sel['basis']}
    checks = {'focus': skill in expect['focus_skills']}
    if 'include_any' in expect:
        checks['guidance_included'] = bool(ids & set(expect['include_any']))
    if 'exclude' in expect:
        checks['guidance_excluded'] = not ids & set(expect['exclude'])
    if 'basis_kinds' in expect:
        checks['basis_kind'] = set(expect['basis_kinds']) <= basis_kinds
    if 'basis_any' in expect:
        checks['basis_cited'] = bool(basis_ids & set(expect['basis_any']))
    out.update(focus_skill=skill, checks=checks, passed=all(checks.values()), focus_correct=checks['focus'])
    return out


def first_pass_focus(run: dict, scope: dict):
    raw = (run.get('first_pass') or {}).get('output') or {}
    m = next((x for x in scope['measured'] if x['ref'] == raw.get('focus_ref')), None)
    return m['skill'] if m else ('none' if raw.get('focus_ref') == 'none' else None)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--model', default='qwen3:8b'); p.add_argument('--out', required=True); p.add_argument('--repeat', type=int, default=1)
    p.add_argument('--case', action='append', help='Explicit subset probe; not a result.')
    p.add_argument('--resummarize', action='store_true', help='Recompute summary.json from the stored run records.')
    p.add_argument('--contract', choices=(PREP_V1, PREP_V2), default=PREP_V1)
    p.add_argument('--set', choices=tuple(SETS), default='a', help='a: first frozen set; b: second set, frozen before crew-prep-v2 existed.')
    args = p.parse_args()
    cases_file = SETS[args.set]
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    if args.resummarize:      # recompute the summary from stored records; no model is called
        spec = json.loads(cases_file.read_text(encoding='utf-8'))
        records = [json.loads(f.read_text()) for f in sorted(out.glob('run*-*.json'))]
        summary = summarize(records, spec, records[0]['agent_run']['model'], records[0]['agent_run']['contract'], cases_file)
        (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
        print(json.dumps({k: v for k, v in summary.items() if k != 'cases'}, ensure_ascii=False, indent=2))
        return
    os.environ.setdefault('CREWUS_USAGE_LOG', str(out / 'usage.jsonl'))
    spec = json.loads(cases_file.read_text(encoding='utf-8'))
    wf, team = fixtures()
    records = []
    try:
        for run_no in range(1, args.repeat + 1):
            for case in spec['cases']:
                if args.case and case['id'] not in args.case:
                    continue
                scope = build_scope(team, spec, case)
                run = decide_prep(scope, mode='local', model=args.model, usage_label='hackathon-prep-eval', contract=args.contract)
                g = grade(run, case)
                rec = {'run': run_no, 'case': case['id'], 'player': case['player'], 'expect': case['expect'], 'grade': g,
                       'first_pass_focus_skill': first_pass_focus(run, scope), 'scope': scope, 'agent_run': run}
                text = json.dumps(rec, ensure_ascii=False, indent=2, default=str)
                if contains_secret(text):
                    raise SystemExit('secret-shaped value in a model record; refusing to write')
                (out / f"run{run_no}-{case['id']}.json").write_text(text)
                records.append(rec)
                print(f"run{run_no} {case['id']} {'PASS' if g['passed'] else 'FAIL'} {run['model_status']} focus={g['focus_skill']} first={rec['first_pass_focus_skill']} "
                      f"checks={g['checks']} errs={run['validation_errors']} review={run['review_attempted']} rej={len(run['schema_rejections'])} t={run['elapsed_seconds']}s", flush=True)
    finally:
        wf.close()
    summary = summarize(records, spec, args.model, args.contract, cases_file)
    if not args.case:
        (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != 'cases'}, ensure_ascii=False, indent=2))


def summarize(records, spec, model, contract=PREP_V1, cases_file=CASES):
    scored = [r for r in records if not r['expect'].get('validity_only')]
    by = {(r['run'], r['case']): r for r in records}
    pairs = []
    for run_no in sorted({r['run'] for r in records}):
        for pair in spec['pairs']:
            rows = [by.get((run_no, c)) for c in pair['cases']]
            if all(rows):
                skills = [r['grade']['focus_skill'] for r in rows]
                pairs.append({'run': run_no, 'pair': pair['id'], 'focus_skills': skills,
                              'passed': all(r['grade'].get('focus_correct') for r in rows) and len(set(skills)) == len(skills)})
    times = sorted(r['agent_run']['elapsed_seconds'] for r in records)
    return {'contract': contract, 'prompt_sha': digest(PROMPTS[contract])[:16], 'case_file': cases_file.name, 'case_file_sha': digest(cases_file.read_text(encoding='utf-8'))[:16], 'model': model, 'mode': 'local',
            'runs': len(records), 'api_cost_usd': 0,
            'valid_outputs': sum(r['grade']['valid'] for r in records),
            'focus_correct': {'passed': sum(bool(r['grade'].get('focus_correct')) for r in scored), 'of': len(scored)},
            'all_checks': {'passed': sum(r['grade']['passed'] for r in scored), 'of': len(scored)},
            'first_pass_focus_correct': {'passed': sum(r['first_pass_focus_skill'] in r['expect']['focus_skills'] for r in scored), 'of': len(scored)},
            'philosophy_pairs': {'passed': sum(p['passed'] for p in pairs), 'of': len(pairs), 'rows': pairs},
            'review_turns': sum(r['agent_run']['review_attempted'] for r in records), 'schema_rejections': sum(len(r['agent_run']['schema_rejections']) for r in records),
            'verifier_errors_final': sorted({e for r in records for e in r['agent_run']['validation_errors']}),
            'latency_seconds': {'median': times[len(times) // 2] if times else None, 'max': times[-1] if times else None},
            'total_tokens': sum(r['agent_run']['usage'].get('total_tokens', 0) for r in records),
            'cases': [{'run': r['run'], 'case': r['case'], 'passed': r['grade']['passed'], 'valid': r['grade']['valid'], 'focus_skill': r['grade']['focus_skill'],
                       'checks': r['grade']['checks'], 'errors': r['agent_run']['validation_errors']} for r in records]}

if __name__ == '__main__':
    raise SystemExit(main())
