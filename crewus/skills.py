"""CREWUS player skill engine (Phase 3): deterministic, LLM-free, coach-independent.

Input is counted outcome records per player, match, skill and outcome, entered by an
authorized staff member or imported from a verified file. Every metric is a ratio of
exact counts with a published formula; the engine returns the numerator, denominator,
sample size and sources with every value so anyone can recompute it.

Deliberately NOT provided: any composite or 0-100 "overall skill" score, rankings,
or outputs meant for selection, contracts or discipline. Missing data is reported as
"unmeasured", never as zero. Coach preferences are not an input to any function here.
"""
from __future__ import annotations
from fractions import Fraction

SKILLS = {
    'reception': {'ko': '리시브', 'outcomes': ('perfect', 'positive', 'ok', 'negative', 'error')},
    'attack': {'ko': '공격', 'outcomes': ('kill', 'in_play', 'error', 'blocked')},
    'serve': {'ko': '서브', 'outcomes': ('ace', 'in_play', 'error')},
    'block': {'ko': '블로킹', 'outcomes': ('point', 'touch', 'error')},
    'dig': {'ko': '디그', 'outcomes': ('success', 'error')},
}
OUTCOME_KO = {'perfect': '정확(#)', 'positive': '양호(+)', 'ok': '보통(!)', 'negative': '불량(-)', 'error': '범실(=)',
              'kill': '득점', 'in_play': '연결', 'blocked': '블로킹 당함', 'ace': '에이스', 'point': '득점', 'touch': '유효 터치',
              'success': '성공'}

# numerator: outcome -> integer weight; denominator: all attempts of the skill.
METRICS = {
    'reception_perfect_rate': {'skill': 'reception', 'ko': '리시브 정확률', 'formula': 'perfect / attempts', 'weights': {'perfect': 1}, 'higher_is_better': True},
    'reception_positive_rate': {'skill': 'reception', 'ko': '리시브 효율(정확+양호)', 'formula': '(perfect + positive) / attempts', 'weights': {'perfect': 1, 'positive': 1}, 'higher_is_better': True},
    'reception_error_rate': {'skill': 'reception', 'ko': '리시브 범실률', 'formula': 'error / attempts', 'weights': {'error': 1}, 'higher_is_better': False},
    'attack_kill_rate': {'skill': 'attack', 'ko': '공격 성공률', 'formula': 'kill / attempts', 'weights': {'kill': 1}, 'higher_is_better': True},
    'attack_efficiency': {'skill': 'attack', 'ko': '공격 효율', 'formula': '(kill - error - blocked) / attempts', 'weights': {'kill': 1, 'error': -1, 'blocked': -1}, 'higher_is_better': True},
    'serve_ace_rate': {'skill': 'serve', 'ko': '서브 에이스율', 'formula': 'ace / attempts', 'weights': {'ace': 1}, 'higher_is_better': True},
    'serve_error_rate': {'skill': 'serve', 'ko': '서브 범실률', 'formula': 'error / attempts', 'weights': {'error': 1}, 'higher_is_better': False},
    'block_point_rate': {'skill': 'block', 'ko': '블로킹 득점률', 'formula': 'point / attempts', 'weights': {'point': 1}, 'higher_is_better': True},
    'dig_success_rate': {'skill': 'dig', 'ko': '디그 성공률', 'formula': 'success / attempts', 'weights': {'success': 1}, 'higher_is_better': True},
}
POSITIONS = {
    'OH': {'ko': '아웃사이드 히터', 'metrics': ('reception_positive_rate', 'reception_error_rate', 'attack_kill_rate', 'attack_efficiency', 'serve_error_rate')},
    'OP': {'ko': '아포짓', 'metrics': ('attack_kill_rate', 'attack_efficiency', 'serve_ace_rate', 'serve_error_rate', 'block_point_rate')},
    'MB': {'ko': '미들 블로커', 'metrics': ('attack_kill_rate', 'attack_efficiency', 'block_point_rate', 'serve_error_rate')},
    'S': {'ko': '세터', 'metrics': ('serve_ace_rate', 'serve_error_rate', 'block_point_rate', 'dig_success_rate')},
    'L': {'ko': '리베로', 'metrics': ('reception_perfect_rate', 'reception_positive_rate', 'reception_error_rate', 'dig_success_rate')},
}
MIN_SAMPLE = 10  # below this the value is shown with a small-sample flag, never hidden or extrapolated
USAGE_POLICY = 'Development feedback only. Not for selection, contract or disciplinary decisions; no composite score.'


def record_errors(record: dict) -> list[str]:
    errors = []
    skill = record.get('skill')
    if skill not in SKILLS:
        return ['unknown_skill']
    if record.get('outcome') not in SKILLS[skill]['outcomes']:
        errors.append('unknown_outcome_for_skill')
    count = record.get('count')
    if type(count) is not int or not 0 <= count <= 500:
        errors.append('invalid_count')
    return errors


def compute(records, metric: str) -> dict:
    """One metric over the given active records. Exact rational arithmetic; rounding only for display."""
    spec = METRICS[metric]
    rows = [r for r in records if r['skill'] == spec['skill']]
    attempts = sum(r['count'] for r in rows)
    numerator = sum(spec['weights'].get(r['outcome'], 0) * r['count'] for r in rows)
    base = {'metric': metric, 'ko': spec['ko'], 'formula': spec['formula'], 'numerator': numerator, 'denominator': attempts,
            'higher_is_better': spec['higher_is_better'], 'sources': sorted({r['source'] for r in rows}),
            'record_ids': sorted(r['record_id'] for r in rows)}
    if attempts == 0:
        return {**base, 'status': 'unmeasured', 'value': None, 'small_sample': False}
    value = Fraction(numerator, attempts)
    return {**base, 'status': 'measured', 'value': round(float(value), 4), 'exact': f'{numerator}/{attempts}',
            'small_sample': attempts < MIN_SAMPLE}


def series(records, metric: str, matches: list[dict]) -> list[dict]:
    """Per-match points in match order (the graph contract). Unmeasured matches stay in the series as gaps."""
    points = []
    for match in matches:
        point = compute([r for r in records if r['match_id'] == match['match_id']], metric)
        points.append({'match_id': match['match_id'], 'label': match.get('label') or match.get('opponent') or match['match_id'],
                       'starts_at': match.get('starts_at'), **{k: point[k] for k in ('status', 'value', 'numerator', 'denominator', 'small_sample')}})
    return points


def change(records, metric: str, matches: list[dict]) -> dict:
    """Latest measured match vs. all earlier matches pooled. A difference of counts, not a significance claim."""
    measured = [m for m in matches if compute([r for r in records if r['match_id'] == m['match_id']], metric)['status'] == 'measured']
    if len(measured) < 2:
        return {'metric': metric, 'status': 'insufficient_history', 'latest': None, 'previous': None, 'delta': None}
    last, earlier = measured[-1], {m['match_id'] for m in measured[:-1]}
    latest = compute([r for r in records if r['match_id'] == last['match_id']], metric)
    previous = compute([r for r in records if r['match_id'] in earlier], metric)
    exact = Fraction(latest['numerator'], latest['denominator']) - Fraction(previous['numerator'], previous['denominator'])
    delta = round(float(exact), 4)
    better = exact > 0 if METRICS[metric]['higher_is_better'] else exact < 0
    return {'metric': metric, 'status': 'compared', 'latest_match_id': last['match_id'],
            'latest': {k: latest[k] for k in ('value', 'numerator', 'denominator', 'small_sample')},
            'previous': {k: previous[k] for k in ('value', 'numerator', 'denominator', 'small_sample')},
            'delta': delta, 'direction': 'flat' if exact == 0 else ('better' if better else 'worse'),
            'small_sample': latest['small_sample'] or previous['small_sample']}


def player_report(records, position: str, matches: list[dict]) -> dict:
    """Position-specific metric set for one player: period totals, per-match series and latest change."""
    if position not in POSITIONS:
        raise ValueError('unknown position')
    metrics = POSITIONS[position]['metrics']
    match_ids = {m['match_id'] for m in matches}
    scoped = [r for r in records if r['match_id'] in match_ids]
    return {'position': position, 'position_ko': POSITIONS[position]['ko'], 'usage_policy': USAGE_POLICY, 'min_sample': MIN_SAMPLE,
            'period': {'matches': [m['match_id'] for m in matches]},
            'metrics': [{**compute(scoped, k), 'series': series(scoped, k, matches), 'change': change(scoped, k, matches)} for k in metrics]}


def pct(value) -> str:
    return '측정 안 됨' if value is None else f'{value * 100:.1f}%'
