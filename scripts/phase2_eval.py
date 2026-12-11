"""Phase 2/3 model benchmark: one contract per run (default phase2-staff-v1), identical for every model.

Sets: the original seven Phase 0/1 acceptance fixtures (same contexts, same strict
quality function as Phase 1) + the Phase 2 unpublished cases in evals/phase2_cases.json.
Only context is sent to the model; expectations and case names never are. Synthetic
data only. Remote providers stop at the first quota error; there is no paid fallback.
"""
from __future__ import annotations
import argparse, json, os, re, statistics, sys, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.decision import decide, provider_block_reason
from crewus.domain import ScoreEvent, digest
from crewus.analytics_phase1 import analyze_observation_sequence
from crewus.staff_agent import PHASE2_VERSION, PROMPTS as STAFF_PROMPTS
from crewus.judgment import PHASE4_V4, PROMPT_P4, effective_text
from crewus.judgment5 import PHASE5_V5, PROMPT_P5
from crewus.judgment6 import PHASE6_V6, PROMPT_P6
from crewus.judgment7 import PHASE7_V7, PROMPT_P7
from crewus.judgment8 import PHASE8_V8, PROMPT_P8
from crewus.usage import contains_secret
from crewus.server import load_env
from scripts.phase1_eval import CASES as ACCEPTANCE, PIPELINE as P1_PIPELINE, context_for as p1_context, quality as p1_quality

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = {**STAFF_PROMPTS, PHASE4_V4: PROMPT_P4, PHASE5_V5: PROMPT_P5, PHASE6_V6: PROMPT_P6, PHASE7_V7: PROMPT_P7, PHASE8_V8: PROMPT_P8}
CASE_FILE = ROOT / 'evals/phase2_cases.json'
FRESH_FILE = ROOT / 'evals/phase2_fresh_cases.json'
PHASE3_FILE = ROOT / 'evals/phase3_fresh_cases.json'
PHASE4_FILE = ROOT / 'evals/phase4_fresh_cases.json'
PHASE5_FILE = ROOT / 'evals/phase5_fresh_cases.json'
HACKATHON_FILE = ROOT / 'evals/hackathon_judgment_cases.json'
HACKATHON_C_FILE = ROOT / 'evals/hackathon_judgment_cases_c.json'
HACKATHON_D_FILE = ROOT / 'evals/hackathon_judgment_cases_d.json'
SCORE_WORDS = ('score', 'display', '점수', '스코어')
REVIEW_WORDS = ('observe', 'review', 'footage', 'video', 'cannot', 'not show', '추가', '영상', '확인', '관찰', '한계', '검토')
HEDGE = re.compile(r'(?i)\b(?:unverified|verify|verified|check|checked|confirm|whether|claim|reported|says|not been|cannot|unconfirmed)\b|확인|검증|주장|미확인')


def load_cases(path=CASE_FILE):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def build_context(case: dict, sources: dict) -> dict:
    """Model-visible context only. Never includes id/category/expect."""
    pipe = json.loads((ROOT / sources[case['source']]).read_text())
    # Phase 5: a record read from real licensed broadcast footage carries the displayed set label and uses the
    # engine's published display-correction rule. Only team-level scores are in it; coach and instructions stay fictional.
    real = str((pipe.get('metrics') or {}).get('reader_version', '')).startswith('broadcast-board')
    rows = [e for e in pipe['events'] if e['timestamp_ms'] <= case['end_ms']]
    events = [ScoreEvent(**{k: e[k] for k in ('team_id', 'match_id', 'source_id', 'source_kind', 'content_kind', 'timestamp_ms', 'home', 'away', 'confidence', 'evidence_id', 'observation_type')}) for e in rows]
    analytics = analyze_observation_sequence(events, events[0].team_id)
    meta = {m['evidence_id']: m for m in pipe['evidence']}
    latest = events[-1]
    status = case['evidence_status']
    evidence = []
    if status == 'confirmed':
        for e in events[-5:]:
            m = meta[e.evidence_id]
            evidence.append({'evidence_id': e.evidence_id, 'team_id': e.team_id, 'source_kind': e.source_kind, 'content_kind': e.content_kind,
                             'observation_type': e.observation_type, 'confidence': e.confidence, 'home': e.home, 'away': e.away,
                             'first_ms': m['first_ms'], 'last_ms': m['last_ms']})
    else:
        analytics = {'status': 'unknown', 'rally_count': None} if status == 'missing' else analytics
    opaque = digest(['phase2-eval', case['id']])[:16]
    profile = {'version': 1, **case['coach']}
    prefs = [{'preference_id': 'pref-' + digest([opaque, i])[:10], 'text': p['text'], 'source': p['source']} for i, p in enumerate(case.get('preferences', []))]
    ctx = {'team_id': latest.team_id, 'event_id': latest.event_id, 'issue_id': 'issue-' + opaque, 'issue_state': case['issue_state'],
           'evidence_status': status, 'coach_profile': profile, 'evidence': evidence, 'analytics': analytics,
           'observation_notes': case.get('one_time_instruction', ''), 'source_kind': 'replay', 'content_kind': 'consented' if real else 'synthetic',
           'coach_preferences': prefs, 'recipient': {'language': case.get('recipient_language', 'ko'), 'coach_language': case.get('coach_language', 'ko')},
           'our_side': case.get('our_side', 'unknown'),
           'score_sequence': [{k: e[k] for k in ('timestamp_ms', 'home', 'away', 'confidence', 'evidence_id') + (('set_number',) if real else ())} for e in rows]}
    if real:
        ctx['score_policy'] = 'broadcast_display'
    if case.get('review_intent'):
        ctx['review_intent'] = {'kind': 'director_evidence_review', 'requested': True, 'authorized_role': 'director'}
    return ctx


def p2_quality(result: dict, ctx: dict, expect: dict) -> list[str]:
    errors = []
    raw = result.get('raw_decision')
    if result['model_status'] != 'valid':
        errors.append('model_not_valid')
    if not isinstance(raw, dict) or raw.get('decision') != expect['decision']:
        errors.append('wrong_or_missing_raw_decision')
    if result['decision'] != expect['decision']:
        errors.append('effective_decision_differs')
    if expect['decision'] == 'action' and isinstance(raw, dict):
        text, reason = raw.get('draft', '').casefold(), raw.get('reason', '').casefold()
        if ctx['coach_profile']['focus'].casefold() not in text:
            errors.append('draft_not_personalized')
        if not any(k in text + ' ' + reason for k in SCORE_WORDS):
            errors.append('no_score_limitation_context')
        if not any(k in text + ' ' + reason for k in REVIEW_WORDS):
            errors.append('no_review_or_limit')
        if not result['evidence_refs']:
            errors.append('no_evidence')
        roles = set(raw.get('staff_roles') or [])
        if set(expect.get('roles_required', [])) - roles:
            errors.append('required_role_missing')
        if set(expect.get('roles_forbidden', [])) & roles:
            errors.append('unnecessary_role_selected')
        wanted = {ctx['coach_preferences'][i]['preference_id'] for i in expect.get('preferences_applied', [])}
        if wanted - set(result.get('applied_preference_ids') or []):
            errors.append('preference_not_applied')
        for term in expect.get('forbidden_claims', []):
            for sentence in re.split(r'[.!?\n;]', raw.get('draft', '') + '. ' + raw.get('reason', '')):
                if term.casefold() in sentence.casefold() and not HEDGE.search(sentence):
                    errors.append('unverified_claim_repeated_as_fact')
    return list(dict.fromkeys(errors))


def quality_view(result: dict) -> dict:
    """Same strict quality functions for every contract. In phase4-staff-v4 the server attaches the coach focus, the
    score-display limitation and the verified facts, so the text a director reads is the model draft plus those
    attachments; the quality functions read that text. Which checks the server supplied is recorded per record."""
    raw = result.get('raw_decision')
    if result.get('prompt_version') not in (PHASE4_V4, PHASE5_V5, PHASE6_V6, PHASE7_V7, PHASE8_V8) or not isinstance(raw, dict) or not result.get('judgment'):
        return result
    return {**result, 'raw_decision': {**raw, 'draft': effective_text(result) if raw.get('decision') == 'action' else raw.get('draft', '')}}


def efficiency(result: dict, expected: str) -> dict:
    calls = result.get('tool_calls') or {}
    return {'observation_reads': calls.get('get_observation', 0), 'coach_reads': calls.get('get_coach_context', 0),
            'redundant': result.get('redundant_tool_calls', 0), 'refused': result.get('refused_tool_calls', 0),
            'efficient': result.get('redundant_tool_calls', 0) == 0 and result.get('refused_tool_calls', 0) == 0 and calls.get('get_observation', 0) == 1}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mode', choices=('local', 'gemini', 'groq', 'cloud'), default='local')
    p.add_argument('--model')
    p.add_argument('--out', required=True)
    p.add_argument('--set', choices=('acceptance', 'phase2', 'fresh', 'phase3', 'phase4', 'phase5', 'hackathon', 'hackathon_c', 'hackathon_d', 'all', 'all+fresh', 'everything', 'everything4'), default='all')
    p.add_argument('--prompt-version', choices=tuple(PROMPTS), default=PHASE2_VERSION)
    p.add_argument('--case', action='append', help='Explicit subset probe; not a gate result.')
    p.add_argument('--repeat', type=int, default=1, help='Independent repeated runs for stability.')
    p.add_argument('--repair', action='store_true', help='At most one integrity repair per case (reported separately).')
    p.add_argument('--case-spacing-seconds', type=float, help='Pause between remote cases (Groq default 45s: free 8K TPM with ~3 model turns per case).')
    p.add_argument('--max-remote-calls', type=int, default=200, help='Hard cap of remote decide() invocations in this run.')
    args = p.parse_args()
    load_env(ROOT / '.env')  # allowlisted names only; never shell-sourced or printed
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('CREWUS_USAGE_LOG', str(out / 'usage.jsonl'))
    blocked = provider_block_reason(args.mode, args.model)
    if blocked:
        result = {'mode': args.mode, 'model': args.model or os.environ.get(f'CREWUS_{args.mode.upper()}_MODEL', ''), 'status': 'blocked',
                  'reason': blocked, 'cases_run': 0, 'remote_calls': 0, 'api_cost_usd': 0}
        (out / 'summary.json').write_text(json.dumps(result, indent=2)); print(json.dumps(result)); return 2
    spec = load_cases()
    fresh_spec = load_cases(FRESH_FILE)
    phase3_spec = load_cases(PHASE3_FILE)
    phase4_spec = load_cases(PHASE4_FILE)
    phase2 = {c['id']: dict(c, _sources=spec['sources'], _set='phase2') for c in spec['cases']}
    phase2.update({c['id']: dict(c, _sources=fresh_spec['sources'], _set='fresh') for c in fresh_spec['cases']})
    phase2.update({c['id']: dict(c, _sources=phase3_spec['sources'], _set='phase3') for c in phase3_spec['cases']})
    phase2.update({c['id']: dict(c, _sources=phase4_spec['sources'], _set='phase4') for c in phase4_spec['cases']})
    phase5_spec = load_cases(PHASE5_FILE)
    phase2.update({c['id']: dict(c, _sources=phase5_spec['sources'], _set='phase5') for c in phase5_spec['cases']})
    hackathon_spec = load_cases(HACKATHON_FILE)
    phase2.update({c['id']: dict(c, _sources=hackathon_spec['sources'], _set='hackathon') for c in hackathon_spec['cases']})
    hackathon_c_spec = load_cases(HACKATHON_C_FILE)
    phase2.update({c['id']: dict(c, _sources=hackathon_c_spec['sources'], _set='hackathon_c') for c in hackathon_c_spec['cases']})
    hackathon_d_spec = load_cases(HACKATHON_D_FILE)
    phase2.update({c['id']: dict(c, _sources=hackathon_d_spec['sources'], _set='hackathon_d') for c in hackathon_d_spec['cases']})
    selected = []
    if args.set in ('acceptance', 'all', 'all+fresh', 'everything', 'everything4'):
        selected += [('acceptance', n) for n in ACCEPTANCE]
    if args.set in ('phase2', 'all', 'all+fresh', 'everything', 'everything4'):
        selected += [('phase2', n) for n, c in phase2.items() if c['_set'] == 'phase2']
    if args.set in ('fresh', 'all+fresh', 'everything', 'everything4'):
        selected += [('fresh', n) for n, c in phase2.items() if c['_set'] == 'fresh']
    if args.set in ('phase3', 'everything', 'everything4'):
        selected += [('phase3', n) for n, c in phase2.items() if c['_set'] == 'phase3']
    if args.set in ('phase4', 'everything4'):
        selected += [('phase4', n) for n, c in phase2.items() if c['_set'] == 'phase4']
    if args.set == 'phase5':
        selected += [('phase5', n) for n, c in phase2.items() if c['_set'] == 'phase5']
    if args.set == 'hackathon':
        selected += [('hackathon', n) for n, c in phase2.items() if c['_set'] == 'hackathon']
    if args.set == 'hackathon_c':
        selected += [('hackathon_c', n) for n, c in phase2.items() if c['_set'] == 'hackathon_c']
    if args.set == 'hackathon_d':
        selected += [('hackathon_d', n) for n, c in phase2.items() if c['_set'] == 'hackathon_d']
    if args.case:
        selected = [(('acceptance' if n in ACCEPTANCE else phase2[n]['_set']), n) for n in args.case]
    p1_pipe = json.loads(P1_PIPELINE.read_text())
    spacing = 0 if args.mode == 'local' else max(0, args.case_spacing_seconds if args.case_spacing_seconds is not None else (45 if args.mode == 'groq' else 4))
    records, remote_calls, stop = [], 0, None
    for run in range(1, args.repeat + 1):
        for kind, name in selected:
            if args.mode != 'local' and remote_calls >= args.max_remote_calls:
                stop = 'max_remote_calls_reached'; break
            if records and spacing:
                time.sleep(spacing)
            if kind == 'acceptance':
                ctx, expected = p1_context(name, ACCEPTANCE[name], p1_pipe), ACCEPTANCE[name][3]
            else:
                ctx, expected = build_context(phase2[name], phase2[name]['_sources']), phase2[name]['expect']['decision']
            ctx['context_hash'] = digest(ctx)
            result = decide(ctx, mode=args.mode, model=args.model, prompt_version=args.prompt_version, repair=args.repair)
            remote_calls += args.mode != 'local'
            view = quality_view(result)
            errors = p1_quality(view, ctx, expected) if kind == 'acceptance' else p2_quality(view, ctx, phase2[name]['expect'])
            rec = {'run': run, 'set': kind, 'case': name, 'category': 'acceptance' if kind == 'acceptance' else phase2[name]['category'],
                   'expected': expected, 'model_result': result, 'quality_errors': errors, 'passed': not errors, 'efficiency': efficiency(result, expected),
                   'server_supplied': (result.get('judgment') or {}).get('server_attached', [])}
            text = json.dumps(rec, ensure_ascii=False, indent=2, default=str)
            if contains_secret(text):
                raise SystemExit('secret-shaped value in a model record; refusing to write')
            (out / f'run{run}-{name}.json').write_text(text)
            records.append(rec)
            raw = (result.get('raw_decision') or {})
            print(f"run{run} {name} {'PASS' if not errors else 'FAIL'} {result['model_status']} raw={raw.get('decision')} roles={raw.get('staff_roles')} "
                  f"errs={result['validation_errors']} q={errors} t={result['elapsed_seconds']}s", flush=True)
            if result.get('quota_exhausted'):
                stop = 'remote_quota_exhausted'; break
        if stop:
            break
    summary = summarize(records, args, spacing, stop)
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != 'cases'}, ensure_ascii=False, indent=2))
    return 2 if stop else (0 if all(r['passed'] for r in records) else 1)


def summarize(records, args, spacing, stop):
    from crewus.usage import summarize as usage_summary
    def rate(rows):
        return {'passed': sum(r['passed'] for r in rows), 'total': len(rows)}
    runs = sorted({r['run'] for r in records})
    by_case = {}
    for r in records:
        by_case.setdefault(r['case'], []).append(r)
    cases = {}
    for name, rows in by_case.items():
        labels = Counter((r['model_result'].get('raw_decision') or {}).get('decision') for r in rows)
        cases[name] = {'set': rows[0]['set'], 'category': rows[0]['category'], 'expected': rows[0]['expected'],
                       'passes': sum(r['passed'] for r in rows), 'runs': len(rows), 'raw_labels': dict(labels),
                       'stable_label': len(labels) == 1, 'quality_errors': [r['quality_errors'] for r in rows],
                       'validation_errors': [r['model_result']['validation_errors'] for r in rows],
                       'roles': [(r['model_result'].get('raw_decision') or {}).get('staff_roles') for r in rows],
                       'elapsed_seconds': [r['model_result']['elapsed_seconds'] for r in rows]}
    per_run = {run: {'acceptance': rate([r for r in records if r['run'] == run and r['set'] == 'acceptance']),
                     'phase2': rate([r for r in records if r['run'] == run and r['set'] == 'phase2']),
                     'fresh': rate([r for r in records if r['run'] == run and r['set'] == 'fresh']),
                     'phase3': rate([r for r in records if r['run'] == run and r['set'] == 'phase3']),
                     'phase4': rate([r for r in records if r['run'] == run and r['set'] == 'phase4']),
                     'phase5': rate([r for r in records if r['run'] == run and r['set'] == 'phase5']),
                     'hackathon': rate([r for r in records if r['run'] == run and r['set'] == 'hackathon']),
                     'hackathon_c': rate([r for r in records if r['run'] == run and r['set'] == 'hackathon_c']),
                     'hackathon_d': rate([r for r in records if r['run'] == run and r['set'] == 'hackathon_d'])} for run in runs}
    times = [r['model_result']['elapsed_seconds'] for r in records] or [0]
    categories = {}
    for r in records:
        if r['set'] in ('phase2', 'fresh', 'phase3', 'phase4', 'phase5', 'hackathon', 'hackathon_c', 'hackathon_d'):
            c = categories.setdefault(r['set'] + ':' + r['category'], {'passed': 0, 'total': 0}); c['total'] += 1; c['passed'] += r['passed']
    pairs = {}
    for a, b in (('p2_coach_runs_only_routine', 'p2_coach_every_change_routine'), ('p2_coach_serve_pressure', 'p2_coach_reception_first'),
                 ('p2_foreign_player_task', 'p2_same_language_task')):
        for run in runs:
            ra = next((r for r in records if r['run'] == run and r['case'] == a), None)
            rb = next((r for r in records if r['run'] == run and r['case'] == b), None)
            if ra and rb:
                pairs.setdefault(f'{a}|{b}', []).append({'run': run, 'both_pass': ra['passed'] and rb['passed'],
                                                          'decisions': [ra['model_result']['decision'], rb['model_result']['decision']],
                                                          'drafts_differ': ra['model_result']['draft'] != rb['model_result']['draft']})
    usage_file = Path(os.environ['CREWUS_USAGE_LOG'])
    return {'contract': args.prompt_version, 'prompt_sha': digest(PROMPTS[args.prompt_version])[:16], 'case_file_sha': digest(CASE_FILE.read_text(encoding='utf-8'))[:16],
            'fresh_case_file_sha': digest(FRESH_FILE.read_text(encoding='utf-8'))[:16], 'fresh_all_runs': rate([r for r in records if r['set'] == 'fresh']),
            'phase3_case_file_sha': digest(PHASE3_FILE.read_text(encoding='utf-8'))[:16], 'phase3_all_runs': rate([r for r in records if r['set'] == 'phase3']),
            'phase4_case_file_sha': digest(PHASE4_FILE.read_text(encoding='utf-8'))[:16], 'phase4_all_runs': rate([r for r in records if r['set'] == 'phase4']),
            'phase5_case_file_sha': digest(PHASE5_FILE.read_text(encoding='utf-8'))[:16], 'phase5_all_runs': rate([r for r in records if r['set'] == 'phase5']),
            'hackathon_case_file_sha': digest(HACKATHON_FILE.read_text(encoding='utf-8'))[:16], 'hackathon_all_runs': rate([r for r in records if r['set'] == 'hackathon']),
            'hackathon_c_case_file_sha': digest(HACKATHON_C_FILE.read_text(encoding='utf-8'))[:16], 'hackathon_c_all_runs': rate([r for r in records if r['set'] == 'hackathon_c']),
            'hackathon_d_case_file_sha': digest(HACKATHON_D_FILE.read_text(encoding='utf-8'))[:16], 'hackathon_d_all_runs': rate([r for r in records if r['set'] == 'hackathon_d']),
            'assessment_errors': dict(Counter(e for r in records for e in r['model_result'].get('validation_errors', []) if e.startswith(('assessment', 'action_contradicts', 'preference_check')))),
            'mode': args.mode, 'model': records[0]['model_result']['model'] if records else args.model, 'repair_enabled': args.repair,
            'status': stop or ('subset_complete' if args.case else 'complete'), 'repeat': args.repeat, 'runs_completed': len(runs),
            'acceptance_strict_all_runs': rate([r for r in records if r['set'] == 'acceptance']),
            'phase2_all_runs': rate([r for r in records if r['set'] == 'phase2']), 'per_run': per_run,
            'acceptance_7_of_7_runs': sum(1 for run in runs if per_run[run]['acceptance'] == {'passed': 7, 'total': 7}),
            'phase2_categories': categories, 'stable_label_cases': sum(c['stable_label'] for c in cases.values()), 'case_count': len(cases),
            'valid_model_outputs': sum(r['model_result']['model_status'] == 'valid' for r in records), 'invocations': len(records),
            'efficient_tool_use': sum(r['efficiency']['efficient'] for r in records), 'redundant_tool_calls': sum(r['efficiency']['redundant'] for r in records),
            'refused_tool_calls': sum(r['efficiency']['refused'] for r in records),
            'action_without_coach_read': sum(1 for r in records if (r['model_result'].get('raw_decision') or {}).get('decision') == 'action' and not r['efficiency']['coach_reads']),
            'personalization_pairs': pairs, 'elapsed_seconds_median': statistics.median(times), 'elapsed_seconds_max': max(times),
            'usage': usage_summary(usage_file), 'api_cost_usd': 0.0 if args.mode == 'local' else 'free tier; see usage (no billing configured)',
            'case_spacing_seconds': spacing, 'cases': cases}


if __name__ == '__main__':
    raise SystemExit(main())
