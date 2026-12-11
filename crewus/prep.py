"""Per-player match preparation composed from team intelligence + the skill engine (Phase 3, P0).

Deterministic template (generator `deterministic_template_v1`): no language model writes any
sentence here. It combines, for ONE player only:
  - that player's own position metrics (skill engine; identical for every coach/viewer),
  - that player's director-approved goals,
  - active, non-private, non-conflicting staff knowledge whose scope covers the player
    (player > position > team), the opponent and one-time instructions for this match.
Every point carries references (knowledge id + version, goal id, metric record counts) so the
director can see where each sentence came from before approving it.
"""
from __future__ import annotations

from .report import summary
from .skills import METRICS, SKILLS, pct

GENERATOR = 'deterministic_template_v1'
SCOPE_RANK = {'player': 0, 'position': 1, 'team': 2}


def applicable_knowledge(items: list[dict], *, player: dict, match: dict | None) -> list[dict]:
    """Items usable for this player's material. Private, archived, pending-review and conflicted items never are."""
    out = []
    for k in items:
        if k['status'] != 'active' or k['visibility'] != 'team_staff' or k.get('in_open_conflict'):
            continue
        scope, sid = k['scope_type'], k['scope_id']
        if k['persistence'] == 'one_time':
            if scope == 'match' and match and sid == match['match_id']:
                out.append(k)
            continue
        if (scope == 'team' or (scope == 'position' and sid == player.get('position')) or (scope == 'player' and sid == player['actor_id'])
                or (scope == 'opponent' and match and sid == match.get('opponent'))):
            out.append(k)
    return out


CARRY_KO = {'done': '지난 훈련 과제 완료', 'partly_done': '지난 훈련 과제 일부 완료', 'not_done': '지난 훈련 과제 미완료'}


def select_focus(report: dict, goals: list[dict], carry: dict | None = None) -> tuple[str | None, str, dict | None]:
    """Order: a director-approved goal, then an unfinished coach-recorded training task, then the largest measured decline."""
    metrics = {m['metric']: m for m in report['metrics']}
    for goal in goals:
        if goal['status'] == 'approved' and goal.get('metric') in metrics:
            return goal['metric'], 'approved_goal', goal
    if carry and carry.get('outcome') in ('partly_done', 'not_done') and carry.get('metric') in metrics:
        return carry['metric'], 'unfinished_training_task', None
    declines = [m for m in report['metrics'] if m['change']['status'] == 'compared' and m['change']['direction'] == 'worse'
                and not m['change']['small_sample']]
    if declines:
        worst = max(declines, key=lambda m: (abs(m['change']['delta']), m['metric']))
        return worst['metric'], 'largest_measured_decline', None
    return None, 'no_measured_decline', None


def _metric_text(m: dict) -> str:
    c = m['change']
    if m['status'] == 'unmeasured':
        return f"{m['ko']}: 아직 측정 기록이 없습니다"
    if c['status'] == 'compared':
        flag = ' · 표본 적음' if c['small_sample'] else ''
        return (f"{m['ko']}: 지난 경기 {pct(c['latest']['value'])} ({c['latest']['numerator']}/{c['latest']['denominator']}), "
                f"이전 {pct(c['previous']['value'])} ({c['previous']['numerator']}/{c['previous']['denominator']}){flag}")
    flag = ' · 표본 적음' if m['small_sample'] else ''
    return f"{m['ko']}: 누적 {pct(m['value'])} ({m['numerator']}/{m['denominator']}){flag}"


def _author(k: dict, names: dict) -> str:
    name = names.get(k['author_id']) or ('감독' if k['author_role'] == 'director' else '코치')
    return name if ('감독' in name or '코치' in name) else f"{'감독' if k['author_role'] == 'director' else '코치'} {name}"


def _kref(k: dict) -> str:
    return f"knowledge:{k['knowledge_id']}@v{k['version']}"


def compose_player_prep(*, player: dict, match: dict, report: dict, goals: list[dict], knowledge: list[dict],
                        assigned_coaches: set[str], names: dict, excluded_conflicts: int, coach_language: str, carry: dict | None = None,
                        selection: dict | None = None) -> dict:
    """`selection` is a verified crew-prep-v1 Agent selection (focus metric + knowledge ids). With it the Agent's
    judgment decides the focus and the guidance; every sentence is still composed here from verified text."""
    usable = applicable_knowledge(knowledge, player=player, match=match)
    if selection is not None:
        return _compose_selected(player=player, match=match, report=report, goals=goals, usable=usable, names=names,
                                 excluded_conflicts=excluded_conflicts, coach_language=coach_language, carry=carry, selection=selection)
    focus, reason, goal = select_focus(report, goals, carry)
    metrics = {m['metric']: m for m in report['metrics']}
    points = []
    synthesis = []   # which approved source produced which point: record, goal, training result, director, coach
    carried = bool(carry and carry.get('outcome') in CARRY_KO and carry.get('metric') == focus)
    if focus:
        m = metrics[focus]
        text = _metric_text(m)
        if goal:
            text = f"목표 · {goal['text']} — " + text
        if carried:
            text = f"{CARRY_KO[carry['outcome']]} · " + text
        points.append({'text': text, 'refs': [f"metric:{focus}"] + ([f"goal:{goal['goal_id']}@v{goal['version']}"] if goal else [])
                       + ([f"work:{carry['work_id']}"] if carried else [])})
        synthesis.append({'layer': 'record', 'ref': f'metric:{focus}'})
        if goal:
            synthesis.append({'layer': 'goal', 'ref': f"goal:{goal['goal_id']}@v{goal['version']}"})
        if carried:
            synthesis.append({'layer': 'training_outcome', 'ref': f"work:{carry['work_id']}", 'outcome': carry['outcome']})
    topic = METRICS[focus]['skill'] if focus else None
    coaching = [k for k in usable if k['kind'] in ('coaching_method', 'player_note', 'philosophy') and k['scope_type'] in SCOPE_RANK
                and (topic is None or k.get('topic') in (topic, None))]
    coaching.sort(key=lambda k: (SCOPE_RANK[k['scope_type']], k.get('topic') != topic, k['author_id'] not in assigned_coaches,
                                 k['author_role'] != 'director', -k['updated_at']))
    if coaching:
        k = coaching[0]
        points.append({'text': f"{_author(k, names)}: {k['text']}", 'refs': [_kref(k)]})
        synthesis.append({'layer': k['author_role'], 'ref': _kref(k), 'kind': k['kind'], 'scope': k['scope_type']})
    match_items = sorted([k for k in usable if k['scope_type'] == 'match'], key=lambda k: -k['updated_at']) or \
        sorted([k for k in usable if k['scope_type'] == 'opponent'], key=lambda k: -k['updated_at']) or \
        sorted([k for k in usable if k['kind'] == 'team_principle'], key=lambda k: -k['updated_at'])
    if match_items:
        k = match_items[0]
        label = {'match': '이번 경기 지시', 'opponent': f"상대 메모({match.get('opponent')})"}.get(k['scope_type'], '팀 원칙')
        points.append({'text': f"{label}: {k['text']}", 'refs': [_kref(k)]})
        synthesis.append({'layer': k['author_role'], 'ref': _kref(k), 'kind': k['kind'], 'scope': k['scope_type']})
    if len(points) < 3 and coaching:   # a free slot: let the other role's approved guidance speak too (director + coach, not one of them)
        other = next((k for k in coaching[1:] if k['author_role'] != coaching[0]['author_role']), None)
        if other:
            points.append({'text': f"{_author(other, names)}: {other['text']}", 'refs': [_kref(other)]})
            synthesis.append({'layer': other['author_role'], 'ref': _kref(other), 'kind': other['kind'], 'scope': other['scope_type']})
    focus_ko = METRICS[focus]['ko'] if focus else '기본 점검'
    conclusion = f"{match.get('opponent')}전 준비 — {focus_ko} 중심" if focus else f"{match.get('opponent')}전 준비 — 측정된 하락 지표 없음"
    capabilities = ['performance_analyst', 'position_coach_assistant']
    language = player.get('language', 'ko')
    interpreter = None
    if language and coach_language and language != coach_language:
        capabilities.append('interpreter')
        interpreter = {'source_language': coach_language, 'target_language': language, 'translation': None, 'status': 'needs_director_translation'}
    return {
        'kind': 'player_prep', 'generator': GENERATOR, 'player_id': player['actor_id'], 'match_id': match['match_id'],
        'title': f"{names.get(player['actor_id'], player['actor_id'])} · {match.get('opponent')}전 개인 준비 자료",
        'summary': summary(conclusion, points),
        'focus': {'metric': focus, 'reason': reason, 'skill': SKILLS[METRICS[focus]['skill']]['ko'] if focus else None},
        'capabilities': capabilities, 'interpreter': interpreter,
        'details': {'position': report['position'], 'position_ko': report['position_ko'], 'metrics': report['metrics'],
                    'usage_policy': report['usage_policy'],
                    'goals': [{'goal_id': g['goal_id'], 'version': g['version'], 'text': g['text'], 'metric': g.get('metric')} for g in goals if g['status'] == 'approved'],
                    'knowledge_used': [{'knowledge_id': k['knowledge_id'], 'version': k['version'], 'author_id': k['author_id'], 'author_role': k['author_role'],
                                        'kind': k['kind'], 'scope_type': k['scope_type'], 'persistence': k['persistence'], 'text': k['text']} for k in usable],
                    'excluded_open_conflicts': excluded_conflicts, 'synthesis': synthesis,
                    # Stored only when the result shaped this prep: a result on another metric changes nothing here,
                    # so it must not look like a changed input and discard an approved or hand-edited version.
                    'training_carry': carry if carried else None},
    }


AGENT_GENERATOR = 'deep_agent_selection:crew-prep-v1'


def _compose_selected(*, player, match, report, goals, usable, names, excluded_conflicts, coach_language, carry, selection) -> dict:
    """Material for one player from the Agent's selection. Same shape as the template output; only who chose differs."""
    metrics = {m['metric']: m for m in report['metrics']}
    focus = selection.get('focus_metric')
    if focus is not None and (focus not in metrics or metrics[focus]['status'] != 'measured'):
        raise ValueError('agent selection names an unmeasured item')
    by_id = {k['knowledge_id']: k for k in usable}
    if any(k not in by_id for k in selection.get('knowledge_ids', [])):
        raise ValueError('agent selection names guidance that is not usable for this player')
    goal = next((g for g in goals if g['status'] == 'approved' and g.get('metric') == focus), None) if focus else None
    carried = bool(focus and carry and carry.get('outcome') in CARRY_KO and carry.get('metric') == focus)
    points, synthesis = [], []
    if focus:
        text = _metric_text(metrics[focus])
        if goal:
            text = f"목표 · {goal['text']} — " + text
        if carried:
            text = f"{CARRY_KO[carry['outcome']]} · " + text
        points.append({'text': text, 'refs': [f"metric:{focus}"] + ([f"goal:{goal['goal_id']}@v{goal['version']}"] if goal else [])
                       + ([f"work:{carry['work_id']}"] if carried else [])})
        synthesis.append({'layer': 'record', 'ref': f'metric:{focus}'})
        if goal:
            synthesis.append({'layer': 'goal', 'ref': f"goal:{goal['goal_id']}@v{goal['version']}"})
        if carried:
            synthesis.append({'layer': 'training_outcome', 'ref': f"work:{carry['work_id']}", 'outcome': carry['outcome']})
    for kid in selection.get('knowledge_ids', []):
        k = by_id[kid]
        label = {'match': '이번 경기 지시', 'opponent': f"상대 메모({match.get('opponent')})"}.get(k['scope_type']) or ('팀 원칙' if k['kind'] == 'team_principle' else _author(k, names))
        points.append({'text': f"{label}: {k['text']}", 'refs': [_kref(k)]})
        synthesis.append({'layer': k['author_role'], 'ref': _kref(k), 'kind': k['kind'], 'scope': k['scope_type']})
    if not points:
        points.append({'text': '측정된 하락 지표가 없고 이번 경기에 지정된 지침이 없습니다.', 'refs': []})
    focus_ko = METRICS[focus]['ko'] if focus else '기본 점검'
    conclusion = f"{match.get('opponent')}전 준비 — {focus_ko} 중심" if focus else f"{match.get('opponent')}전 준비 — 측정된 하락 지표 없음"
    capabilities = ['performance_analyst', 'position_coach_assistant']
    language = player.get('language', 'ko')
    interpreter = None
    if language and coach_language and language != coach_language:
        capabilities.append('interpreter')
        interpreter = {'source_language': coach_language, 'target_language': language, 'translation': None, 'status': 'needs_director_translation'}
    return {
        'kind': 'player_prep', 'generator': 'deep_agent_selection:' + selection.get('contract', 'crew-prep-v1'), 'player_id': player['actor_id'], 'match_id': match['match_id'],
        'title': f"{names.get(player['actor_id'], player['actor_id'])} · {match.get('opponent')}전 개인 준비 자료",
        'summary': summary(conclusion, points[:3]),
        'focus': {'metric': focus, 'reason': 'agent_selected', 'skill': SKILLS[METRICS[focus]['skill']]['ko'] if focus else None},
        'capabilities': capabilities, 'interpreter': interpreter,
        'agent': {'run_id': selection.get('run_id'), 'contract': selection.get('contract', 'crew-prep-v1'), 'model': selection.get('model'), 'status': 'valid',
                  'reason': selection.get('reason'), 'basis': selection.get('basis', []), 'scope_hash': selection.get('scope_hash')},
        'details': {'position': report['position'], 'position_ko': report['position_ko'], 'metrics': report['metrics'],
                    'usage_policy': report['usage_policy'],
                    'goals': [{'goal_id': g['goal_id'], 'version': g['version'], 'text': g['text'], 'metric': g.get('metric')} for g in goals if g['status'] == 'approved'],
                    'knowledge_used': [{'knowledge_id': k['knowledge_id'], 'version': k['version'], 'author_id': k['author_id'], 'author_role': k['author_role'],
                                        'kind': k['kind'], 'scope_type': k['scope_type'], 'persistence': k['persistence'], 'text': k['text']} for k in usable],
                    'excluded_open_conflicts': excluded_conflicts, 'synthesis': synthesis,
                    'training_carry': carry if carried else None},
    }
