"""Structured execution records of the CREWUS agent (local; LangSmith is not connected).

One record per agent run: what triggered it, who asked, what the agent read, which references and coach guidance
it used, what it decided, what was produced, and what happened afterwards (approval, delivery, follow-up).
Records are assembled from the real run result and the durable workflow rows; nothing is written by hand.
"""
from __future__ import annotations

import json
import time
import uuid

STATE = {'action': 'INTERVENE', 'silence': 'SILENT', 'hold': 'DEFER'}
STATE_KO = {'INTERVENE': '개입', 'SILENT': '침묵', 'DEFER': '보류', 'REVIEW': '감독 검토'}
GUARD_STATE = {'lifecycle_closed': 'SILENT', 'evidence_not_usable': 'DEFER'}


def _tools(trace: list[dict]) -> list[dict]:
    """Tool calls paired with what they returned (parsed when the result is JSON)."""
    results = {t.get('id'): t.get('result') for t in trace if 'tool_result' in t}
    out = []
    for t in trace:
        if 'tool' not in t:
            continue
        result = results.get(t.get('id'))
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except ValueError:
                pass
        out.append({'tool': t['tool'], 'args': t.get('args') or {}, 'result': result})
    return out


def judgment_record(result: dict, context: dict, *, input_event: dict, actor: dict, path: str, case: str | None = None) -> dict:
    """Record for one observation judgment (crewus.decision.decide result). `path` says how it ran:
    'service' (server guards first, then the agent) or 'agent_only' (the agent is asked even where a guard would answer)."""
    guard = result.get('server_guard')
    raw = result.get('raw_decision') or {}
    j = result.get('judgment') or {}
    valid = result.get('model_status') in ('valid', 'wiring_only')
    if guard:
        decided_by, state, label = 'server_guard:' + guard['guard'], GUARD_STATE.get(guard['guard'], 'DEFER'), guard['decision']
    elif valid:
        decided_by, state, label = 'agent', STATE.get(result.get('decision')), result.get('decision')
    else:
        decided_by, state, label = 'safe_hold:agent_output_not_valid', 'DEFER', raw.get('decision')
    tools = _tools(result.get('trace') or [])
    guidance = next((t['result'].get('guidance') for t in tools if t['tool'] == 'get_coach_context' and isinstance(t['result'], dict)), None) or []
    used = set(raw.get('supports_action_refs') or []) | set(raw.get('against_action_refs') or [])
    applied = [{'ref': g['ref'], 'kind': g['kind'], 'text': g['text'],
                'bearing': 'supports' if g['ref'] in (raw.get('supports_action_refs') or []) else 'against'} for g in guidance if g['ref'] in used]
    checks = [{'args': t['args'], 'answer': t['result']} for t in tools if t['tool'] == 'check_condition' and (t['args'] or t['result'] is not None)]
    # The service stores a reduced trace (tool names, no arguments or model text). What it does store is the judgment it accepted:
    # the guidance the Agent applied and each condition check as the engine recomputed it. Use those when the trace has no detail.
    if not applied and j.get('guidance'):
        applied = [{'ref': g['ref'], 'kind': g['kind'], 'text': g['text'], 'bearing': g['bearing']} for g in j['guidance']]
    if not checks and j.get('condition_checks'):
        checks = [{'stored_check': c, 'note': 'as recomputed by the engine when the judgment was stored'} for c in j['condition_checks']]
    return {
        'run_id': 'run-' + uuid.uuid4().hex[:16], 'recorded_at': round(time.time(), 3), 'case': case, 'kind': 'observation_judgment', 'path': path,
        'input_event': input_event, 'user': actor,
        'data_read': [t['tool'] for t in tools if t['tool'].startswith('get_')],
        'tool_calls': tools,
        'references': {'fact_refs': raw.get('fact_refs') or j.get('fact_refs') or [], 'evidence_refs': result.get('evidence_refs') or [],
                       'statistics': result.get('stats_refs') or [],
                       'facts': [{'ref': f['ref'], 'statement': f['ko'], 'status': f['status'], 'cited': f['cited']} for f in j.get('facts', [])] or (guard or {}).get('facts'),
                       # v6: every written score condition the Agent had the engine evaluate, with the engine's answer
                       'condition_checks': checks},
        'applied_guidance': applied,
        'applied_preference_ids': result.get('applied_preference_ids') or [],
        'judgment': {'state': state, 'state_ko': STATE_KO.get(state), 'decision': label, 'decided_by': decided_by, 'importance': raw.get('importance'),
                     'reason': raw.get('reason') if not guard else result.get('reason'), 'agent_output_valid': valid if not guard else None,
                     'validation_errors': result.get('validation_errors') or [],
                     'first_pass': result.get('first_pass'), 'review_turn': bool(result.get('review_attempted')), 'review_findings': result.get('review_findings') or [],
                     'schema_rejections': len(result.get('schema_rejections') or [])},
        'output': ({'draft': result.get('draft'), 'staff_roles': result.get('staff_roles'), 'coach_focus': result.get('coach_focus')}
                   if valid and result.get('decision') == 'action' else None),
        'approval': None, 'delivery': None, 'followup': None,
        'model': result.get('model'), 'mode': result.get('mode'), 'contract': result.get('prompt_version'),
        'elapsed_seconds': result.get('elapsed_seconds'), 'usage': result.get('usage') or {}, 'api_cost_usd': 0 if result.get('mode') == 'local' else None,
        'model_attempts': [a.get('strategy') for a in result.get('model_attempts') or []],
        'context': {'issue_state': context.get('issue_state'), 'evidence_status': context.get('evidence_status'), 'content_kind': context.get('content_kind'),
                    'source_kind': context.get('source_kind'), 'score_policy': context.get('score_policy'), 'context_hash': context.get('context_hash')},
        'tracing': {'langsmith': False, 'note': 'Local structured record. LangSmith tracing is disabled (LANGSMITH_TRACING=false); no trace left this machine.'},
    }


def prep_record(row: dict, *, case: str | None = None, actor: dict | None = None) -> dict:
    """Record for one per-player preparation run (crewus.team ag_run row as returned by TeamOps.agent_runs(run_id))."""
    run = row['record']
    sel = run.get('selection') or {}
    tools = _tools(run.get('trace') or [])
    scope = run.get('scope') or {}
    guidance = {g['ref']: g for g in scope.get('guidance', [])}
    raw = run.get('raw_output') or {}
    director = (raw.get('director_sets_focus_refs') or []) + (raw.get('director_not_applicable_refs') or [])
    used = list(dict.fromkeys(director + (raw.get('basis_refs') or []) + (raw.get('guidance_refs') or [])))
    valid = run.get('model_status') in ('valid', 'wiring_only')
    return {
        'run_id': run['run_id'], 'recorded_at': row.get('wall_at'), 'case': case, 'kind': 'player_preparation', 'path': 'service',
        'input_event': run.get('input_event'), 'user': actor or {'actor_id': 'crewus', 'role': 'scheduled_routine'},
        'data_read': [t['tool'] for t in tools if t['tool'].startswith('get_')], 'tool_calls': tools,
        'references': {'focus_ref': raw.get('focus_ref'), 'basis_refs': raw.get('basis_refs') or [], 'guidance_refs': raw.get('guidance_refs') or [],
                       'focus_record': next((m['record'] for m in scope.get('measured', []) if m['ref'] == raw.get('focus_ref')), None),
                       # v2: which director items set the focus, which do not apply to this player, and the engine's answer for each
                       'director_sets_focus_refs': raw.get('director_sets_focus_refs') or [], 'director_not_applicable_refs': raw.get('director_not_applicable_refs') or [],
                       'condition_checks': [{'args': t['args'], 'answer': t['result']} for t in tools if t['tool'] == 'check_player_condition']},
        'applied_guidance': [{'ref': r, 'author': guidance[r]['author'], 'kind': guidance[r]['kind'], 'text': guidance[r]['text'],
                              **({'role': 'sets_focus'} if r in (raw.get('director_sets_focus_refs') or []) else {}),
                              **({'role': 'does_not_apply_to_this_player'} if r in (raw.get('director_not_applicable_refs') or []) else {})} for r in used if r in guidance],
        'judgment': {'state': 'INTERVENE' if valid else 'DEFER', 'state_ko': STATE_KO['INTERVENE' if valid else 'DEFER'],
                     'decision': 'prepare_material' if valid else None, 'decided_by': 'agent' if valid else 'safe_hold:agent_output_not_valid',
                     'focus_metric': sel.get('focus_metric'), 'reason': raw.get('reason'), 'agent_output_valid': valid,
                     'validation_errors': run.get('validation_errors') or [], 'first_pass': run.get('first_pass'), 'review_turn': bool(run.get('review_attempted')),
                     'review_findings': run.get('review_findings') or [], 'schema_rejections': len(run.get('schema_rejections') or [])},
        'output': row.get('work'), 'approval': None, 'delivery': None, 'followup': None,
        'model': run.get('model'), 'mode': run.get('mode'), 'contract': run.get('contract'), 'elapsed_seconds': run.get('elapsed_seconds'),
        'usage': run.get('usage') or {}, 'api_cost_usd': 0 if run.get('mode') == 'local' else None,
        'model_attempts': [a.get('strategy') for a in run.get('model_attempts') or []],
        'context': {'scope_hash': run.get('scope_hash'), 'origin': row.get('origin')},
        'tracing': {'langsmith': False, 'note': 'Local structured record. LangSmith tracing is disabled (LANGSMITH_TRACING=false); no trace left this machine.'},
    }
