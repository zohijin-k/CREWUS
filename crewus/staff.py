"""Phase 2: one agent, several professional staff roles, selected per situation.

The model only *selects* which roles a situation needs. Every role section in the
work package is rendered here from server-verified data (evidence clips, independent
statistics, recipient language), so a role can never introduce a new fact. Only the
position-coach section carries the model's draft, and only a director-approved
version of the package is ever delivered.
"""
from __future__ import annotations

ROLES = {
    'performance_analyst': {'ko': '전력분석', 'needs': 'At least one verified statistic ref; renders only server-computed values.'},
    'video_analyst': {'ko': '영상분석', 'needs': 'At least one verified evidence clip ref; renders the clip timeline for staff review.'},
    'position_coach_assistant': {'ko': '포지션 코칭 보조', 'needs': 'A player-facing task in draft; it is delivered to the player only after director approval.'},
    'team_manager': {'ko': '매니징', 'needs': 'Schedules a follow-up observation and outcome record; no external execution.'},
    'interpreter': {'ko': '통역', 'needs': 'Only when the recipient language differs from the coach language; the director supplies and approves the translation.'},
}
ROLE_NAMES = tuple(ROLES)
PLAYER_FACING = 'position_coach_assistant'


def interpreter_needed(recipient: dict | None) -> bool:
    if not isinstance(recipient, dict):
        return False
    a, b = recipient.get('language'), recipient.get('coach_language')
    return isinstance(a, str) and isinstance(b, str) and bool(a) and bool(b) and a.casefold() != b.casefold()


def role_errors(roles, *, decision: str, evidence_refs, stats_refs, draft: str, recipient: dict | None) -> list[str]:
    """Deterministic preconditions. Never adds or removes a role for the model."""
    errors = []
    if not isinstance(roles, list) or any(r not in ROLES for r in roles):
        return ['unknown_staff_role']
    if len(roles) != len(set(roles)):
        errors.append('duplicate_staff_role')
    if decision != 'action':
        if roles:
            errors.append('non_action_has_staff_role')
        return errors
    if not roles:
        errors.append('action_without_staff_role')
    if 'video_analyst' in roles and not evidence_refs:
        errors.append('video_analyst_without_evidence')
    if 'performance_analyst' in roles and not stats_refs:
        errors.append('performance_analyst_without_statistics')
    if PLAYER_FACING in roles and not (draft or '').strip():
        errors.append('player_task_without_draft')
    needed = interpreter_needed(recipient)
    if 'interpreter' in roles and not needed:
        errors.append('interpreter_not_needed')
    if needed and PLAYER_FACING in roles and 'interpreter' not in roles:
        errors.append('interpreter_required_for_recipient_language')
    if 'interpreter' in roles and PLAYER_FACING not in roles:
        errors.append('interpreter_without_player_task')
    return errors


def build_work_package(roles, *, draft: str, evidence: list[dict], evidence_refs, resolved_statistics: dict, recipient: dict | None) -> dict:
    """Render role sections from verified data only. Order follows ROLES, not model order."""
    by_id = {e['evidence_id']: e for e in evidence}
    sections = {}
    for role in ROLE_NAMES:
        if role not in roles:
            continue
        if role == 'performance_analyst':
            sections[role] = {'statistics': dict(resolved_statistics), 'note': 'Independent display-score analysis; not official match statistics.'}
        elif role == 'video_analyst':
            sections[role] = {'clips': [{'evidence_id': ref, 'first_ms': by_id[ref].get('first_ms'), 'last_ms': by_id[ref].get('last_ms'),
                                         'display_score': [by_id[ref].get('home'), by_id[ref].get('away')]} for ref in evidence_refs if ref in by_id]}
        elif role == PLAYER_FACING:
            sections[role] = {'player_task': draft}
        elif role == 'team_manager':
            sections[role] = {'followup': 'After approval, link the next observation to this issue and record the director outcome.', 'external_execution': False}
        elif role == 'interpreter':
            sections[role] = {'source_language': (recipient or {}).get('coach_language'), 'target_language': (recipient or {}).get('language'),
                              'translation': None, 'status': 'needs_director_translation'}
    return {'roles': [r for r in ROLE_NAMES if r in roles], 'sections': sections,
            'audience': 'player' if PLAYER_FACING in roles else 'staff'}


def delivery_block_reason(payload: dict) -> str | None:
    """Return why an approved payload cannot go to a player inbox, if any."""
    package = payload.get('work_package')
    if package is None:
        return None  # Phase 1 payloads keep their original contract.
    if package.get('audience') != 'player':
        return 'staff-only work package has no player delivery'
    interp = package.get('sections', {}).get('interpreter')
    if interp is not None and not (isinstance(interp.get('translation'), str) and interp['translation'].strip()):
        return 'interpreter translation required before delivery'
    return None


def player_view(payload: dict) -> dict:
    """Only the player-facing part of an approved delivery. No staff analysis, model ids or reasons."""
    package = payload.get('work_package')
    if package is None:
        return {k: payload[k] for k in ('draft', 'evidence_refs', 'provenance') if k in payload}
    sections = package.get('sections', {})
    view = {'draft': sections.get(PLAYER_FACING, {}).get('player_task', payload.get('draft', '')),
            'evidence_refs': payload.get('evidence_refs', []), 'provenance': payload.get('provenance')}
    interp = sections.get('interpreter')
    if interp and interp.get('translation'):
        view['translation'] = {'language': interp.get('target_language'), 'text': interp['translation']}
    return view
