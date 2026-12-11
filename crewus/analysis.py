"""CREWUS independent analysis engine (Phase 4): everything that can be computed is computed here.

No language model, no coach preference and no database is an input to any function in this
module. The Agent reads these results; it never produces them. Each result is a *fact envelope*:

    {'fact', 'status', 'value', 'sample_size', 'basis', 'sources', 'data_version',
     'engine_version', 'unmeasured'}

  status        measured | small_sample | unmeasured | insufficient | conflict
  sample_size   how many counted observations the value rests on
  basis         the published counting rule or formula, so anyone can recompute the value
  sources       where the inputs came from (record sources, evidence ids, 'score_display')
  data_version  hash of the exact inputs; the same inputs always give the same version
  unmeasured    what this fact deliberately does NOT establish

Missing data is 'unmeasured', never zero. Contradictory inputs are 'conflict', never averaged.
There is no composite score and no ranking anywhere in this module.

Score-display rules follow `crewus.analytics_phase1` exactly (a non single-point step breaks a
run), so the two independent implementations can be cross-checked against each other.
"""
from __future__ import annotations

from fractions import Fraction

from .domain import digest
from .skills import METRICS, MIN_SAMPLE, POSITIONS, SKILLS, compute

ENGINE_VERSION = 'analysis-v1'
STATUSES = ('measured', 'small_sample', 'unmeasured', 'insufficient', 'conflict')
RUN_MIN = 3              # a "run" worth listing is three or more consecutive single points
FLOW_WINDOW = 5          # momentum looks at the last five observed single-point transitions
FLOW_DOMINANT = 4        # one side needs four of those five
SCORE_SMALL_SAMPLE = 20  # fewer observed transitions than this is flagged as a small sample
LOW_CONFIDENCE = 0.8     # template similarity below this is counted (not dropped) as low confidence
SET_TARGET = 25
POSITION_GROUP_MIN_STAFF = 2
POSITION_GROUP_MIN_PLAYER = 3  # a player never sees a "group" that is really one other athlete
SIDES = ('home', 'away')


def fact(key: str, value, *, status: str, sample_size: int, basis: str, sources, inputs, unmeasured=()) -> dict:
    if status not in STATUSES:
        raise ValueError('unknown fact status')
    return {'fact': key, 'status': status, 'value': value, 'sample_size': int(sample_size), 'basis': basis,
            'sources': sorted({str(s) for s in sources}), 'data_version': digest(inputs)[:16],
            'engine_version': ENGINE_VERSION, 'unmeasured': list(unmeasured)}


def _other(side):
    return {'home': 'away', 'away': 'home'}.get(side)


def team_of(side, our_side) -> str:
    """Translate a display side into the team's point of view. Unknown stays unknown; it is never guessed."""
    if side not in SIDES or our_side not in SIDES:
        return 'unknown'
    return 'our_team' if side == our_side else 'opponent'


# --------------------------------------------------------------------------- score display

def _get(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def normalize_points(observations) -> tuple[list[dict], list[int]]:
    """Sorted display observations. Two different scores at one timestamp are a conflict:
    neither is trusted, both are left out, and the timestamp is reported."""
    by_time: dict[int, list[dict]] = {}
    for row in observations:
        t, home, away = _get(row, 'timestamp_ms'), _get(row, 'home'), _get(row, 'away')
        if type(t) is not int or type(home) is not int or type(away) is not int or t < 0 or min(home, away) < 0 or max(home, away) > 99:
            raise ValueError('invalid score observation')
        conf = _get(row, 'confidence')
        by_time.setdefault(t, []).append({'timestamp_ms': t, 'home': home, 'away': away, 'evidence_id': _get(row, 'evidence_id'),
                                          'confidence': conf if isinstance(conf, (int, float)) else None})
    points, conflicts = [], []
    for t in sorted(by_time):
        scores = {(p['home'], p['away']) for p in by_time[t]}
        if len(scores) > 1:
            conflicts.append(t)
        else:
            points.append(by_time[t][0])
    return points, conflicts


def _phase(home: int, away: int, target: int) -> str:
    hi, lo = max(home, away), min(home, away)
    if hi >= target and hi - lo >= 2:
        return 'complete_by_score'
    if hi >= target - 1 and hi > lo:
        return 'set_point'
    return 'in_progress'


def classify_steps(points: list[dict], *, target: int = SET_TARGET) -> list[dict]:
    """One row per consecutive pair of observations.
    kind: home | away (exactly one point) | repeat (same score) | reset (score back to the start after a
    set that was complete by score) | decrease (a score went down without such a reset) | jump (more than
    one point appeared between two observations). Only home/away count as observed transitions."""
    steps = []
    for prev, cur in zip(points, points[1:]):
        dh, da = cur['home'] - prev['home'], cur['away'] - prev['away']
        if (dh, da) == (1, 0):
            kind = 'home'
        elif (dh, da) == (0, 1):
            kind = 'away'
        elif (dh, da) == (0, 0):
            kind = 'repeat'
        elif dh < 0 or da < 0:
            kind = 'reset' if cur['home'] + cur['away'] <= 1 and _phase(prev['home'], prev['away'], target) == 'complete_by_score' else 'decrease'
        else:
            kind = 'jump'
        steps.append({'kind': kind, 'from': prev, 'to': cur})
    return steps


def _score_inputs(points, conflicts, our_side, extra=None):
    return ['score', [(p['timestamp_ms'], p['home'], p['away']) for p in points], conflicts, our_side, extra]


def _score_sources(points):
    return ['score_display'] + [p['evidence_id'] for p in points if p['evidence_id']]


def data_quality(observations, *, target: int = SET_TARGET) -> dict:
    """How far the display observations can be relied on: sample size, gaps and contradictions."""
    points, conflicts = normalize_points(observations)
    steps = classify_steps(points, target=target)
    kinds = [s['kind'] for s in steps]
    valid = sum(k in SIDES for k in kinds)
    low = sum(1 for p in points if p['confidence'] is not None and p['confidence'] < LOW_CONFIDENCE)
    value = {'observations': len(points), 'single_point_transitions': valid, 'jumps': kinds.count('jump'), 'repeats': kinds.count('repeat'),
             'resets': kinds.count('reset'), 'decreases': kinds.count('decrease'), 'timestamp_conflicts': len(conflicts),
             'low_confidence_observations': low,
             'gap_refs': [s['to']['evidence_id'] for s in steps if s['kind'] not in SIDES and s['to']['evidence_id']]}
    if value['decreases'] or conflicts:
        status = 'conflict'
    elif not points:
        status = 'unmeasured'
    elif valid == 0:
        status = 'insufficient'
    else:
        status = 'small_sample' if valid < SCORE_SMALL_SAMPLE else 'measured'
    return fact('score_data_quality', value, status=status, sample_size=valid,
                basis=f'Consecutive display observations; a transition counts only when exactly one side gains exactly one point. '
                      f'Fewer than {SCORE_SMALL_SAMPLE} transitions = small sample. A falling score without a completed set, or two scores at one timestamp = conflict.',
                sources=_score_sources(points), inputs=_score_inputs(points, conflicts, None, target),
                unmeasured=('rallies between observations', 'official scoresheet'))


def score_state(observations, our_side=None, *, target: int = SET_TARGET) -> dict:
    """Latest display score and what the scoring rule says about the set. Not the official set state."""
    points, conflicts = normalize_points(observations)
    unmeasured = ('official set number', 'serving team', 'rotation', 'timeouts and substitutions',
                  f'deciding-set target (the {target}-point rule is assumed unless supplied)')
    basis = (f'Latest display observation. Rally scoring to {target}, win by two: complete_by_score when the leader has at least {target} and leads by 2; '
             f'set_point when the leader has at least {target - 1} and leads. Completed sets are counted only from observed resets.')
    if not points:
        return fact('score_state', None, status='unmeasured', sample_size=0, basis=basis, sources=['score_display'],
                    inputs=_score_inputs(points, conflicts, our_side, target), unmeasured=unmeasured)
    steps = classify_steps(points, target=target)
    completed = {'home': 0, 'away': 0}
    for s in steps:
        if s['kind'] == 'reset':
            completed['home' if s['from']['home'] > s['from']['away'] else 'away'] += 1
    last = points[-1]
    home, away = last['home'], last['away']
    leader = 'tied' if home == away else ('home' if home > away else 'away')
    phase = _phase(home, away, target)
    value = {'display': {'home': home, 'away': away}, 'observed_at_ms': last['timestamp_ms'],
             'our_team': None if our_side not in SIDES else (home if our_side == 'home' else away),
             'opponent': None if our_side not in SIDES else (away if our_side == 'home' else home),
             'leader': leader, 'leader_team': 'tied' if leader == 'tied' else team_of(leader, our_side), 'margin': abs(home - away),
             'set': {'target': target, 'phase': phase, 'set_point_for': leader if phase == 'set_point' else None,
                     'set_point_team': team_of(leader, our_side) if phase == 'set_point' else None,
                     'won_by': leader if phase == 'complete_by_score' else None,
                     'completed_sets_observed': completed, 'observed_set_index': 1 + completed['home'] + completed['away']}}
    quality = data_quality(observations, target=target)
    status = 'conflict' if quality['status'] == 'conflict' else 'measured'
    return fact('score_state', value, status=status, sample_size=len(points), basis=basis, sources=_score_sources(points),
                inputs=_score_inputs(points, conflicts, our_side, target), unmeasured=unmeasured)


def _runs(steps: list[dict]) -> list[dict]:
    """Maximal runs of consecutive single points by one side. Any other step ends the run."""
    runs, current = [], None
    for s in steps:
        if s['kind'] in SIDES:
            if current and current['side'] == s['kind']:
                current['length'] += 1
                current['end_ms'], current['to_score'] = s['to']['timestamp_ms'], [s['to']['home'], s['to']['away']]
                current['evidence'].append(s['to']['evidence_id'])
            else:
                current = {'side': s['kind'], 'length': 1, 'start_ms': s['to']['timestamp_ms'], 'end_ms': s['to']['timestamp_ms'],
                           'from_score': [s['from']['home'], s['from']['away']], 'to_score': [s['to']['home'], s['to']['away']],
                           'evidence': [s['to']['evidence_id']]}
                runs.append(current)
        else:
            current = None
    return runs


def score_runs(observations, our_side=None, *, run_min: int = RUN_MIN, target: int = SET_TARGET) -> dict:
    """Consecutive points scored and conceded, from the team's point of view when `our_side` is known."""
    points, conflicts = normalize_points(observations)
    steps = classify_steps(points, target=target)
    runs = _runs(steps)
    valid = sum(s['kind'] in SIDES for s in steps)
    basis = (f'A run is consecutive display transitions of exactly one point by the same side. Any other step (gap, repeat, reset) ends it; '
             f'the missing score is never assumed. Listed runs have at least {run_min} points.')
    unmeasured = ('why the points were scored', 'which players were involved', 'rallies not shown on the display')
    inputs = _score_inputs(points, conflicts, our_side, [run_min, target])
    if not valid:
        return fact('score_runs', None, status='unmeasured' if not points else 'insufficient', sample_size=0, basis=basis,
                    sources=_score_sources(points), inputs=inputs, unmeasured=unmeasured)
    # The latest run is only "live" if the very last step was a single point.
    live = runs[-1] if steps[-1]['kind'] in SIDES else None
    longest = {side: max([r['length'] for r in runs if r['side'] == side], default=0) for side in SIDES}

    def view(r):
        return {'side': r['side'], 'team': team_of(r['side'], our_side), 'length': r['length'], 'start_ms': r['start_ms'], 'end_ms': r['end_ms'],
                'from_score': r['from_score'], 'to_score': r['to_score'], 'evidence_refs': [e for e in r['evidence'] if e]}
    latest = view(live) if live else {'side': None, 'team': 'unknown', 'length': 0, 'start_ms': None, 'end_ms': None, 'from_score': None,
                                      'to_score': None, 'evidence_refs': []}
    kind = {'our_team': 'scoring', 'opponent': 'conceding'}.get(latest['team'], 'unknown' if live else 'none')
    value = {'latest': latest, 'streak': {'kind': kind, 'length': latest['length']},
             'longest': {**longest, 'our_team': None if our_side not in SIDES else longest[our_side],
                         'opponent': None if our_side not in SIDES else longest[_other(our_side)]},
             'runs': [view(r) for r in runs if r['length'] >= run_min]}
    quality = data_quality(observations, target=target)['status']
    status = 'conflict' if quality == 'conflict' else ('small_sample' if valid < SCORE_SMALL_SAMPLE else 'measured')
    return fact('score_runs', value, status=status, sample_size=valid, basis=basis, sources=_score_sources(points), inputs=inputs, unmeasured=unmeasured)


def _momentum(kinds: list[str], window: int, dominant: int) -> str:
    if len(kinds) < window:
        return 'insufficient'
    for side in SIDES:
        if kinds.count(side) >= dominant:
            return side
    return 'even'


def match_flow(observations, our_side=None, *, window: int = FLOW_WINDOW, dominant: int = FLOW_DOMINANT, target: int = SET_TARGET) -> dict:
    """How the current set has moved: lead changes, ties, largest leads and whether momentum shifted.
    Uses only the observations since the last reset or score decrease (the current continuous segment)."""
    points, conflicts = normalize_points(observations)
    steps = classify_steps(points, target=target)
    start = 0
    for i, s in enumerate(steps):
        if s['kind'] in ('reset', 'decrease'):
            start = i + 1
    segment, seg_steps = points[start:], steps[start:]
    basis = (f'Current continuous segment only. Lead change: the leading side differs from the previous leading side (ties ignored). '
             f'Tie: the score becomes level after the first observation. Momentum: one side has at least {dominant} of the last {window} '
             f'observed single-point transitions, otherwise even; fewer than {window} transitions = insufficient. '
             f'Shift: the momentum of the previous {window} transitions differs from the latest {window}.')
    unmeasured = ('causes of a momentum change', 'tactical or technical reasons', 'points not shown on the display')
    inputs = _score_inputs(points, conflicts, our_side, [window, dominant, target])
    kinds = [s['kind'] for s in seg_steps if s['kind'] in SIDES]
    if not segment or not kinds:
        return fact('match_flow', None, status='unmeasured' if not points else 'insufficient', sample_size=0, basis=basis,
                    sources=_score_sources(points), inputs=inputs, unmeasured=unmeasured)
    lead_changes, ties, leader = 0, 0, None
    largest = {'home': 0, 'away': 0}
    for i, p in enumerate(segment):
        diff = p['home'] - p['away']
        largest['home'], largest['away'] = max(largest['home'], diff), max(largest['away'], -diff)
        if diff == 0:
            if i > 0 and segment[i - 1]['home'] != segment[i - 1]['away']:
                ties += 1
            continue
        side = 'home' if diff > 0 else 'away'
        if leader is not None and side != leader:
            lead_changes += 1
        leader = side
    latest, previous = _momentum(kinds[-window:], window, dominant), _momentum(kinds[-2 * window:-window], window, dominant)
    recent = kinds[-window:]

    def named(m):
        return team_of(m, our_side) if m in SIDES else m
    value = {'lead_changes': lead_changes, 'ties': ties,
             'largest_lead': {**largest, 'our_team': None if our_side not in SIDES else largest[our_side],
                              'opponent': None if our_side not in SIDES else largest[_other(our_side)]},
             'recent': {'window': window, 'home': recent.count('home'), 'away': recent.count('away'),
                        'our_team': None if our_side not in SIDES else recent.count(our_side),
                        'opponent': None if our_side not in SIDES else recent.count(_other(our_side))},
             'momentum': {'side': latest, 'team': named(latest)},
             'previous_momentum': {'side': previous, 'team': named(previous)},
             'shift': {'changed': 'insufficient' not in (latest, previous) and latest != previous, 'from': named(previous), 'to': named(latest)}}
    quality = data_quality(observations, target=target)['status']
    status = 'conflict' if quality == 'conflict' else ('small_sample' if len(kinds) < SCORE_SMALL_SAMPLE else 'measured')
    return fact('match_flow', value, status=status, sample_size=len(kinds), basis=basis, sources=_score_sources(points), inputs=inputs, unmeasured=unmeasured)


def observation_change(previous_observations, observations, our_side=None, *, target: int = SET_TARGET) -> dict:
    """What changed between two observation batches of the same match and source (e.g. a follow-up)."""
    old, _c1 = normalize_points(previous_observations)
    new, _c2 = normalize_points(observations)
    basis = 'Difference between the latest display score of the earlier batch and of the later batch; points gained per side. Not an improvement verdict.'
    inputs = ['change', [(p['timestamp_ms'], p['home'], p['away']) for p in old], [(p['timestamp_ms'], p['home'], p['away']) for p in new], our_side]
    if not old or not new:
        return fact('observation_change', None, status='unmeasured', sample_size=0, basis=basis, sources=['score_display'], inputs=inputs,
                    unmeasured=('whether play improved',))
    a, b = old[-1], new[-1]
    gained = {'home': b['home'] - a['home'], 'away': b['away'] - a['away']}
    if gained['home'] < 0 or gained['away'] < 0 or b['timestamp_ms'] < a['timestamp_ms']:
        return fact('observation_change', {'from': [a['home'], a['away']], 'to': [b['home'], b['away']]}, status='conflict', sample_size=0, basis=basis,
                    sources=_score_sources(new), inputs=inputs, unmeasured=('whether play improved',))
    value = {'from': [a['home'], a['away']], 'to': [b['home'], b['away']], 'gained': {**gained,
             'our_team': None if our_side not in SIDES else gained[our_side], 'opponent': None if our_side not in SIDES else gained[_other(our_side)]},
             'elapsed_ms': b['timestamp_ms'] - a['timestamp_ms']}
    return fact('observation_change', value, status='measured', sample_size=gained['home'] + gained['away'], basis=basis,
                sources=_score_sources(new), inputs=inputs, unmeasured=('whether play improved', 'why the score moved'))


def score_facts(observations, our_side=None, *, target: int = SET_TARGET) -> dict:
    """All score-display facts for one observation sequence, keyed by fact name."""
    return {f['fact']: f for f in (score_state(observations, our_side, target=target), score_runs(observations, our_side, target=target),
                                   match_flow(observations, our_side, target=target), data_quality(observations, target=target))}


# --------------------------------------------------------------------------- broadcast display record (Phase 5)

CORRECTION_POLICY = 'display-correction-v1'
CORRECTION_WINDOW_MS = 60000   # a correction must come within this time of the first point it withdraws
CORRECTION_MAX_WITHDRAWN = 2   # a correction may withdraw at most this many displayed points


def resolve_corrections(observations, *, window_ms: int = CORRECTION_WINDOW_MS, max_withdrawn: int = CORRECTION_MAX_WITHDRAWN,
                        target: int = SET_TARGET) -> tuple[list[dict], list[dict], list[dict]]:
    """Read a falling display score as a scoreboard correction when, and only when, the rule below explains it.

    Returns (effective points, resolved corrections, unresolved decreases).

    Rule: the display shows A, then one or two single points later it shows a score in which a side went DOWN.
    If the new score is A itself, or exactly one point above A, and the withdrawn points were shown no longer
    than `window_ms` before, the withdrawn display states are removed from the effective record and the new
    score stands as "A plus at most one point". Nothing is invented: the effective record only ever contains
    scores that were displayed. A decrease the rule cannot explain is left in place, so the facts built on it
    are reported as a conflict exactly as before. A reset after a completed set is not a correction."""
    points, _conflicts = normalize_points(observations)
    effective: list[dict] = []
    resolved, unresolved = [], []
    for p in points:
        if not effective:
            effective.append(p)
            continue
        prev = effective[-1]
        dh, da = p['home'] - prev['home'], p['away'] - prev['away']
        reset = p['home'] + p['away'] <= 1 and _phase(prev['home'], prev['away'], target) == 'complete_by_score'
        if (dh >= 0 and da >= 0) or reset:
            effective.append(p)
            continue
        found = None
        for k in range(1, max_withdrawn + 1):
            if len(effective) <= k:
                break
            base, withdrawn = effective[-1 - k], effective[-k:]
            chain = [base] + withdrawn
            single = all((b['home'] - a['home'], b['away'] - a['away']) in ((1, 0), (0, 1)) for a, b in zip(chain, chain[1:]))
            if not single or p['timestamp_ms'] - withdrawn[0]['timestamp_ms'] > window_ms:
                break
            step = (p['home'] - base['home'], p['away'] - base['away'])
            if step in ((0, 0), (1, 0), (0, 1)):
                found = (k, base, withdrawn, step)
                break
        if not found:
            unresolved.append({'at_ms': p['timestamp_ms'], 'displayed_before': [prev['home'], prev['away']], 'displayed_after': [p['home'], p['away']],
                               'evidence_id': p['evidence_id']})
            effective.append(p)
            continue
        k, base, withdrawn, step = found
        del effective[-k:]
        kind = 'point_withdrawn' if step == (0, 0) else 'point_reassigned'
        if step != (0, 0):
            effective.append(p)
        resolved.append({'kind': kind, 'at_ms': p['timestamp_ms'], 'base_score': [base['home'], base['away']],
                         'withdrawn': [{'at_ms': w['timestamp_ms'], 'score': [w['home'], w['away']], 'evidence_id': w['evidence_id']} for w in withdrawn],
                         'corrected_score': [p['home'], p['away']], 'credited_side': {(1, 0): 'home', (0, 1): 'away'}.get(step),
                         'evidence_id': p['evidence_id']})
    return effective, resolved, unresolved


def broadcast_score_facts(observations, our_side=None, *, target: int = SET_TARGET) -> dict:
    """Score facts for a real broadcast display record: the current displayed set only, corrections resolved by
    the published rule. Adds a `display_record` fact that says what was excluded, withdrawn or left unresolved.

    Observations may carry `set_number` (the set label shown on the broadcast). Rows of earlier sets are not
    mixed into runs or flow. `home`/`away` are teams, never screen sides."""
    rows = sorted(observations, key=lambda r: _get(r, 'timestamp_ms'))
    numbers = [_get(r, 'set_number') for r in rows]
    current = numbers[-1] if rows else None
    in_set = [r for r in rows if _get(r, 'set_number') == current] if current is not None else rows
    effective, resolved, unresolved = resolve_corrections(in_set, target=target)
    facts = score_facts(effective, our_side, target=target)
    raw_points, conflicts = normalize_points(in_set)
    value = {'policy': CORRECTION_POLICY, 'displayed_set_number': current, 'observations_in_set': len(raw_points),
             'observations_of_other_sets_excluded': len(rows) - len(in_set), 'effective_observations': len(effective),
             'corrections_resolved': resolved, 'decreases_unresolved': unresolved, 'timestamp_conflicts': len(conflicts)}
    status = 'conflict' if unresolved or conflicts else ('unmeasured' if not raw_points else 'measured')
    facts['display_record'] = fact(
        'display_record', value, status=status, sample_size=len(raw_points),
        basis=(f'Displayed set label and displayed scores only. A falling score is treated as a scoreboard correction when the new score equals, '
               f'or is exactly one point above, a score shown at most {CORRECTION_MAX_WITHDRAWN} single points and {CORRECTION_WINDOW_MS // 1000} s earlier; '
               f'the withdrawn display states are removed and listed here. Any other decrease stays in the record and marks the facts as conflict.'),
        sources=_score_sources(raw_points), inputs=['display_record', CORRECTION_POLICY, current, [(p['timestamp_ms'], p['home'], p['away']) for p in raw_points], our_side, target],
        unmeasured=('why the scoreboard was corrected', 'the official scoresheet', 'which rally a corrected point belongs to'))
    return facts


# --------------------------------------------------------------------------- evidence

def evidence_check(required: list[str], available: dict[str, dict]) -> dict:
    """Does every required piece of evidence exist, and is each one valid?
    `available[id]` = {'present': bool, 'hash_ok': bool | None, 'scope_ok': bool}. hash_ok None means "no hash to check"."""
    rows, missing, invalid = [], [], []
    for ref in required:
        item = available.get(ref)
        if not item or not item.get('present'):
            rows.append({'ref': ref, 'exists': False, 'valid': False, 'reason': 'missing'})
            missing.append(ref)
        elif item.get('scope_ok') is False:
            rows.append({'ref': ref, 'exists': True, 'valid': False, 'reason': 'outside_team_scope'})
            invalid.append(ref)
        elif item.get('hash_ok') is False:
            rows.append({'ref': ref, 'exists': True, 'valid': False, 'reason': 'content_hash_mismatch'})
            invalid.append(ref)
        else:
            rows.append({'ref': ref, 'exists': True, 'valid': True, 'reason': 'verified' if item.get('hash_ok') else 'present_unhashed'})
    valid = sum(r['valid'] for r in rows)
    value = {'required': len(required), 'existing': len(required) - len(missing), 'valid': valid, 'missing': missing, 'invalid': invalid,
             'all_valid': bool(required) and valid == len(required), 'items': rows}
    status = 'conflict' if invalid else ('insufficient' if missing or not required else 'measured')
    return fact('evidence_check', value, status=status, sample_size=valid,
                basis='Each required reference must exist inside the team scope and, where a hash is recorded, match its stored content hash.',
                sources=required, inputs=['evidence', sorted(required), sorted((k, bool(v.get('present')), v.get('hash_ok'), v.get('scope_ok')) for k, v in available.items() if k in required)],
                unmeasured=('whether the evidence shows what a note claims',))


# --------------------------------------------------------------------------- skill records

def _records_inputs(rows):
    return sorted((r['record_id'], r['match_id'], r['skill'], r['outcome'], r['count']) for r in rows)


def _status(attempts: int) -> str:
    return 'unmeasured' if attempts == 0 else ('small_sample' if attempts < MIN_SAMPLE else 'measured')


def match_skill_lines(records, match_id: str) -> dict:
    """Counted outcomes per skill for one match (the box-score line). Skills without a record stay unmeasured."""
    rows = [r for r in records if r['match_id'] == match_id]
    lines = {}
    for skill, spec in SKILLS.items():
        own = [r for r in rows if r['skill'] == skill]
        attempts = sum(r['count'] for r in own)
        lines[skill] = {'ko': spec['ko'], 'status': _status(attempts), 'attempts': attempts,
                        'outcomes': {o: sum(r['count'] for r in own if r['outcome'] == o) for o in spec['outcomes']} if own else None,
                        'record_ids': sorted(r['record_id'] for r in own)}
    total = sum(v['attempts'] for v in lines.values())
    return fact('match_skill_lines', {'match_id': match_id, 'skills': lines}, status=_status(total), sample_size=total,
                basis='Sum of active counted records per skill and outcome for this match. A skill with no record is unmeasured, not zero.',
                sources={r['source'] for r in rows} | {'records'}, inputs=['lines', match_id, _records_inputs(rows)],
                unmeasured=('actions that were not recorded',))


def _point(records, metric: str) -> dict:
    c = compute(records, metric)
    return {'value': c['value'], 'numerator': c['numerator'], 'denominator': c['denominator'], 'status': _status(c['denominator'])}


def _delta(metric: str, latest: dict, earlier: dict) -> dict:
    exact = Fraction(latest['numerator'], latest['denominator']) - Fraction(earlier['numerator'], earlier['denominator'])
    better = exact > 0 if METRICS[metric]['higher_is_better'] else exact < 0
    return {'delta': round(float(exact), 4), 'delta_exact': f'{exact.numerator}/{exact.denominator}',
            'direction': 'flat' if exact == 0 else ('better' if better else 'worse'),
            'small_sample': latest['denominator'] < MIN_SAMPLE or earlier['denominator'] < MIN_SAMPLE}


def metric_change(records, metric: str, matches: list[dict]) -> dict:
    """Latest measured match against (a) the match before it and (b) the player's own earlier record pooled.
    A difference of exact counts; never a significance or ability claim."""
    spec = METRICS[metric]
    scoped = [r for r in records if r['skill'] == spec['skill'] and r['match_id'] in {m['match_id'] for m in matches}]
    per = [(m, _point([r for r in scoped if r['match_id'] == m['match_id']], metric)) for m in matches]
    measured = [(m, p) for m, p in per if p['denominator'] > 0]
    basis = (f"{spec['formula']}. Latest measured match minus the previous measured match, and minus all earlier measured matches pooled "
             f"(sum of counts, not an average of rates). Fewer than {MIN_SAMPLE} attempts on either side = small sample.")
    sources = {r['source'] for r in scoped} | {'records'}
    inputs = ['metric_change', metric, [m['match_id'] for m in matches], _records_inputs(scoped)]
    unmeasured = ('opponent strength', 'role or rotation changes', 'statistical significance')
    if len(measured) < 2:
        value = {'metric': metric, 'latest': ({'match_id': measured[0][0]['match_id'], **measured[0][1]} if measured else None),
                 'previous_match': None, 'own_baseline': None, 'trend': 'insufficient'}
        return fact('metric_change', value, status='unmeasured' if not measured else 'insufficient', sample_size=sum(p['denominator'] for _m, p in measured),
                    basis=basis, sources=sources, inputs=inputs, unmeasured=unmeasured)
    (last_m, last), (prev_m, prev) = measured[-1], measured[-2]
    earlier_ids = {m['match_id'] for m, _p in measured[:-1]}
    pooled = _point([r for r in scoped if r['match_id'] in earlier_ids], metric)
    trend = 'insufficient'
    if len(measured) >= 3:
        vals = [Fraction(p['numerator'], p['denominator']) for _m, p in measured[-3:]]
        ups, downs = (vals[1] > vals[0], vals[2] > vals[1]), (vals[1] < vals[0], vals[2] < vals[1])
        trend = 'rising' if all(ups) else 'falling' if all(downs) else 'flat' if vals[0] == vals[1] == vals[2] else 'mixed'
    value = {'metric': metric, 'higher_is_better': spec['higher_is_better'],
             'latest': {'match_id': last_m['match_id'], **last},
             'previous_match': {'match_id': prev_m['match_id'], **prev, **_delta(metric, last, prev)},
             'own_baseline': {'matches': sorted(earlier_ids), **pooled, **_delta(metric, last, pooled)},
             'trend': trend}
    small = last['denominator'] < MIN_SAMPLE
    return fact('metric_change', value, status='small_sample' if small else 'measured', sample_size=last['denominator'], basis=basis, sources=sources,
                inputs=inputs, unmeasured=unmeasured)


def metric_series(records, metric: str, matches: list[dict], videos_by_match: dict | None = None) -> list[dict]:
    """Per-match graph points with the evidence behind each point: record ids, sources and match videos."""
    spec = METRICS[metric]
    points = []
    for m in matches:
        own = [r for r in records if r['match_id'] == m['match_id'] and r['skill'] == spec['skill']]
        p = _point(own, metric)
        points.append({'match_id': m['match_id'], 'label': m.get('label') or m.get('opponent') or m['match_id'], 'starts_at': m.get('starts_at'),
                       'status': 'measured' if p['denominator'] else 'unmeasured', 'value': p['value'], 'numerator': p['numerator'],
                       'denominator': p['denominator'], 'small_sample': 0 < p['denominator'] < MIN_SAMPLE,
                       'evidence': {'record_ids': sorted(r['record_id'] for r in own), 'sources': sorted({r['source'] for r in own}),
                                    'videos': list((videos_by_match or {}).get(m['match_id'], []))}})
    return points


def player_metric(records, metric: str, matches: list[dict], videos_by_match: dict | None = None) -> dict:
    """One position metric for one player: period total, per-match series with evidence, and both comparisons."""
    spec = METRICS[metric]
    ids = {m['match_id'] for m in matches}
    scoped = [r for r in records if r['skill'] == spec['skill'] and r['match_id'] in ids]
    total = compute(scoped, metric)
    value = {'metric': metric, 'ko': spec['ko'], 'skill': spec['skill'], 'higher_is_better': spec['higher_is_better'],
             'total': {'value': total['value'], 'numerator': total['numerator'], 'denominator': total['denominator']},
             'series': metric_series(scoped, metric, matches, videos_by_match), 'change': metric_change(records, metric, matches)}
    linked = sum(len(p['evidence']['videos']) for p in value['series'])
    return fact('player_metric', value, status=_status(total['denominator']), sample_size=total['denominator'],
                basis=f"{spec['formula']} over active counted records. Fewer than {MIN_SAMPLE} attempts = small sample; no record = unmeasured.",
                sources={r['source'] for r in scoped} | {'records'}, inputs=['player_metric', metric, sorted(ids), _records_inputs(scoped)],
                unmeasured=('ability as a whole', 'order among players') + (() if linked else ('video of the counted actions (no video is linked to these matches)',)))


def position_reference(records_by_player: dict[str, list], positions: dict[str, str | None], metric: str, matches: list[dict], *,
                       position: str, min_players: int) -> dict:
    """Same-position reference: the counts of every player in the position pooled into one line.
    Never a ranking and never per-player values; withheld entirely when fewer than `min_players` contribute."""
    spec = METRICS[metric]
    ids = {m['match_id'] for m in matches}
    group = sorted(p for p, pos in positions.items() if pos == position)
    scoped = {p: [r for r in records_by_player.get(p, []) if r['skill'] == spec['skill'] and r['match_id'] in ids] for p in group}
    # The minimum applies to every match on its own: a match where fewer players contribute is withheld and left out of the
    # period total, so no point (and no difference between the total and the points) can stand for one or two other athletes.
    in_match = {m['match_id']: sorted(p for p in group if sum(r['count'] for r in scoped[p] if r['match_id'] == m['match_id']) > 0) for m in matches}
    shown = {mid for mid, who in in_match.items() if len(who) >= min_players}
    contributing = sorted({p for mid in shown for p in in_match[mid]})
    ever = [p for p in group if sum(r['count'] for r in scoped[p]) > 0]
    basis = (f"{spec['formula']} over the pooled counts of all {position} players with records (sum of counts, not an average of rates). "
             f"A match is shown only when at least {min_players} players contribute in that match; other matches are withheld and are not part of the total. "
             f"Individual values are never part of this reference.")
    inputs = ['position_reference', metric, position, min_players, sorted(ids), [(p, _records_inputs(scoped[p])) for p in group]]
    if metric not in POSITIONS.get(position, {}).get('metrics', ()):
        return fact('position_reference', None, status='unmeasured', sample_size=0, basis=basis, sources=['records'], inputs=inputs,
                    unmeasured=('this metric is not part of the position set',))
    if not shown:
        return fact('position_reference', {'metric': metric, 'position': position, 'players': len(ever), 'min_players': min_players},
                    status='insufficient', sample_size=0, basis=basis, sources=['records'], inputs=inputs,
                    unmeasured=(f'same-position comparison (needs {min_players} players with records in the same match)',))
    pooled = [r for p in group for r in scoped[p] if r['match_id'] in shown]
    total = compute(pooled, metric)
    series = []
    for pt in metric_series(pooled, metric, matches):
        pt = {k: v for k, v in pt.items() if k != 'evidence'}
        if pt['match_id'] not in shown and in_match[pt['match_id']]:
            pt.update(status='withheld', value=None, numerator=None, denominator=None, small_sample=False)
        series.append(pt)
    withheld = sum(1 for pt in series if pt['status'] == 'withheld')
    value = {'metric': metric, 'position': position, 'players': len(contributing), 'min_players': min_players,
             'matches_shown': len(shown), 'matches_withheld': withheld,
             'total': {'value': total['value'], 'numerator': total['numerator'], 'denominator': total['denominator']}, 'series': series}
    unmeasured = ('who is better or worse', 'order among players') + ((f'{withheld} match(es) withheld: fewer than {min_players} players contributed',) if withheld else ())
    return fact('position_reference', value, status=_status(total['denominator']), sample_size=total['denominator'], basis=basis,
                sources={r['source'] for r in pooled} | {'records'}, inputs=inputs, unmeasured=unmeasured)


def team_metric(records, metric: str, matches: list[dict]) -> dict:
    """Whole-squad line for one metric: all players' counted records pooled per match."""
    spec = METRICS[metric]
    ids = {m['match_id'] for m in matches}
    scoped = [r for r in records if r['skill'] == spec['skill'] and r['match_id'] in ids]
    total = compute(scoped, metric)
    players = sorted({r['player_id'] for r in scoped if r['count'] > 0})
    series = [{k: v for k, v in pt.items() if k != 'evidence'} | {'players': len({r['player_id'] for r in scoped if r['match_id'] == pt['match_id'] and r['count'] > 0})}
              for pt in metric_series(scoped, metric, matches)]
    value = {'metric': metric, 'ko': spec['ko'], 'higher_is_better': spec['higher_is_better'], 'players_with_records': len(players),
             'total': {'value': total['value'], 'numerator': total['numerator'], 'denominator': total['denominator']}, 'series': series,
             'change': metric_change(scoped, metric, matches)}
    return fact('team_metric', value, status=_status(total['denominator']), sample_size=total['denominator'],
                basis=f"{spec['formula']} over the pooled counted records of every player with an entry (sum of counts). Players without records are not included.",
                sources={r['source'] for r in scoped} | {'records'}, inputs=['team_metric', metric, sorted(ids), _records_inputs(scoped)],
                unmeasured=('players whose records were not entered', 'a composite team score'))


def records_version(records) -> str:
    """Version of a set of active stat records. Any added, corrected or removed line changes it."""
    return digest(['records', _records_inputs(records)])[:16]
