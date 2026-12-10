"""CREWUS report contract (Phase 3 UX): conclusion first, at most three key points, long detail folded.

Every work item and staff-chat answer carries a `summary` that passes `summary_errors`.
Numbers inside summary text must come from the deterministic skill engine or stored records,
never from a language model.
"""
from __future__ import annotations

MAX_POINTS = 3
MAX_CONCLUSION = 90
MAX_POINT = 160


def clip(text: str, limit: int) -> str:
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def summary(conclusion: str, points: list[dict] | None = None) -> dict:
    rows = [{'text': clip(p['text'], MAX_POINT), 'refs': list(p.get('refs', []))} for p in (points or [])[:MAX_POINTS]]
    return {'conclusion': clip(conclusion, MAX_CONCLUSION), 'points': rows}


def summary_errors(value) -> list[str]:
    if not isinstance(value, dict) or not isinstance(value.get('conclusion'), str) or not value['conclusion'].strip():
        return ['summary_without_conclusion']
    errors = []
    if len(value['conclusion']) > MAX_CONCLUSION:
        errors.append('conclusion_too_long')
    points = value.get('points')
    if not isinstance(points, list):
        return errors + ['points_not_list']
    if len(points) > MAX_POINTS:
        errors.append('more_than_three_points')
    for point in points:
        if not isinstance(point, dict) or not isinstance(point.get('text'), str) or not point['text'].strip():
            errors.append('empty_point')
        elif len(point['text']) > MAX_POINT:
            errors.append('point_too_long')
    return errors
