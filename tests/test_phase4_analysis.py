"""Phase 4 independent analysis engine: calculation accuracy.

Three kinds of check, none of which uses a language model:
  1. hand-computed fixtures (the expected numbers are written out in the test);
  2. an independent oracle written differently from the engine (string of scorers, brute force);
  3. cross-check against the Phase 1 implementation on real OCR output of the controlled videos.
"""
import json
import random
import unittest
from fractions import Fraction
from pathlib import Path

from crewus import analysis as A
from crewus.analytics_phase1 import analyze_observation_sequence
from crewus.demo_season import STAT_LINES
from crewus.domain import ScoreEvent
from crewus.skills import METRICS, MIN_SAMPLE, POSITIONS, change, compute

ROOT = Path(__file__).resolve().parents[1]
PIPELINES = {'score_run': ROOT / 'docs/evaluation/phase1-integration/score-run/pipeline.json',
             'holdout': ROOT / 'docs/evaluation/phase1-video/holdout/pipeline.json'}
ENVELOPE_KEYS = {'fact', 'status', 'value', 'sample_size', 'basis', 'sources', 'data_version', 'engine_version', 'unmeasured'}


def seq(scores, step=1000, start=0):
    return [{'timestamp_ms': start + i * step, 'home': h, 'away': a, 'evidence_id': f'e{i}', 'confidence': 0.95} for i, (h, a) in enumerate(scores)]


def play(scorers, home=0, away=0):
    """Scores after each rally for a string such as 'HHAH' (H = home point, A = away point)."""
    out = [(home, away)]
    for c in scorers:
        home, away = (home + 1, away) if c == 'H' else (home, away + 1)
        out.append((home, away))
    return out


def oracle(scorers):
    """Independent brute force over the scorer string: latest run, longest runs, lead changes, ties."""
    latest_side, latest_len = None, 0
    longest = {'H': 0, 'A': 0}
    i = 0
    while i < len(scorers):
        j = i
        while j < len(scorers) and scorers[j] == scorers[i]:
            j += 1
        longest[scorers[i]] = max(longest[scorers[i]], j - i)
        latest_side, latest_len = scorers[i], j - i
        i = j
    h = a = 0
    leaders, ties = [], 0
    for c in scorers:
        was_tied = h == a
        h, a = (h + 1, a) if c == 'H' else (h, a + 1)
        if h == a:
            ties += not was_tied
        else:
            leaders.append('H' if h > a else 'A')
    changes = sum(1 for x, y in zip(leaders, leaders[1:]) if x != y)
    return {'latest': (latest_side, latest_len), 'longest': longest, 'lead_changes': changes, 'ties': ties}


def stat_records(player=None):
    rows = [{'record_id': f'r{n:04d}', 'player_id': p, 'match_id': m, 'skill': s, 'outcome': o, 'count': c, 'source': 'demo_fixture'}
            for n, (p, m, s, o, c) in enumerate(STAT_LINES)]
    return [r for r in rows if player is None or r['player_id'] == player]


MATCHES = [{'match_id': f'demo-match-{i}', 'opponent': f'상대 {x}'} for i, x in ((1, 'A'), (2, 'B'), (3, 'C'))]


class EnvelopeTests(unittest.TestCase):
    def test_every_fact_carries_source_sample_basis_version_and_unmeasured(self):
        points = seq(play('HHAAH'))
        facts = list(A.score_facts(points, 'home').values()) + [
            A.observation_change(points[:3], points, 'home'), A.evidence_check(['e1'], {'e1': {'present': True, 'hash_ok': True, 'scope_ok': True}}),
            A.match_skill_lines(stat_records('player'), 'demo-match-1'), A.metric_change(stat_records('player'), 'attack_efficiency', MATCHES),
            A.player_metric(stat_records('player'), 'attack_efficiency', MATCHES), A.team_metric(stat_records(), 'attack_efficiency', MATCHES),
            A.position_reference({'player': stat_records('player')}, {'player': 'OH'}, 'attack_efficiency', MATCHES, position='OH', min_players=2)]
        for f in facts:
            self.assertEqual(set(f), ENVELOPE_KEYS, f['fact'])
            self.assertIn(f['status'], A.STATUSES)
            self.assertTrue(f['basis'] and isinstance(f['sources'], list) and len(f['data_version']) == 16)
            self.assertEqual(f['engine_version'], A.ENGINE_VERSION)
            self.assertIsInstance(f['sample_size'], int)

    def test_same_inputs_same_version_changed_inputs_new_version(self):
        a, b = A.score_runs(seq(play('HHA')), 'home'), A.score_runs(seq(play('HHA')), 'home')
        self.assertEqual(a, b)
        self.assertNotEqual(a['data_version'], A.score_runs(seq(play('HHAA')), 'home')['data_version'])
        self.assertNotEqual(a['data_version'], A.score_runs(seq(play('HHA')), 'away')['data_version'])
        rows = stat_records('player')
        v1 = A.records_version(rows)
        rows[0] = {**rows[0], 'count': rows[0]['count'] + 1}
        self.assertNotEqual(v1, A.records_version(rows))

    def test_no_composite_score_or_ranking_anywhere(self):
        blob = json.dumps([A.player_metric(stat_records('player'), m, MATCHES) for m in POSITIONS['OH']['metrics']]
                          + [A.team_metric(stat_records(), 'attack_efficiency', MATCHES)], ensure_ascii=False)
        for word in ('"overall"', '"rank"', '"composite"', '"rating"', '"grade"', '"total_score"'):
            self.assertNotIn(word, blob)
        self.assertFalse(any(k in vars(A) for k in ('overall_score', 'rank_players', 'composite')))


class ScoreStateTests(unittest.TestCase):
    def test_hand_computed_score_lead_and_set_phase(self):
        s = A.score_state(seq([(23, 22), (24, 22)]), 'away')['value']
        self.assertEqual(s['display'], {'home': 24, 'away': 22})
        self.assertEqual((s['our_team'], s['opponent'], s['leader'], s['leader_team'], s['margin']), (22, 24, 'home', 'opponent', 2))
        self.assertEqual((s['set']['phase'], s['set']['set_point_for'], s['set']['set_point_team']), ('set_point', 'home', 'opponent'))
        self.assertEqual(A.score_state(seq([(24, 24)]), 'home')['value']['set']['phase'], 'in_progress')       # deuce: nobody at set point
        self.assertEqual(A.score_state(seq([(25, 24)]), 'home')['value']['set']['phase'], 'set_point')         # must win by two
        self.assertEqual(A.score_state(seq([(26, 24)]), 'home')['value']['set']['phase'], 'complete_by_score')
        self.assertEqual(A.score_state(seq([(25, 23)]), 'home')['value']['set']['won_by'], 'home')
        self.assertEqual(A.score_state(seq([(14, 13)]), 'home', target=15)['value']['set']['phase'], 'set_point')  # deciding-set target when supplied

    def test_unknown_side_is_never_guessed(self):
        s = A.score_state(seq([(3, 5)]), None)['value']
        self.assertIsNone(s['our_team'])
        self.assertEqual(s['leader_team'], 'unknown')
        self.assertEqual(A.score_runs(seq(play('AA')), None)['value']['latest']['team'], 'unknown')
        self.assertEqual(A.score_runs(seq(play('AA')), None)['value']['streak']['kind'], 'unknown')

    def test_no_observation_is_unmeasured_not_zero(self):
        for f in A.score_facts([], 'home').values():
            self.assertEqual(f['status'], 'unmeasured')
            self.assertIsNone(f['value']) if f['fact'] != 'score_data_quality' else self.assertEqual(f['value']['observations'], 0)
        one = A.score_facts(seq([(0, 0)]), 'home')
        self.assertEqual(one['score_state']['status'], 'measured')       # a score was seen
        self.assertEqual(one['score_runs']['status'], 'insufficient')    # but no transition
        self.assertEqual(one['match_flow']['status'], 'insufficient')

    def test_completed_set_then_reset_is_counted_and_unexplained_drop_is_conflict(self):
        points = seq([(24, 20), (25, 20), (0, 0), (1, 0), (1, 1)])
        s = A.score_state(points, 'home')
        self.assertEqual(s['status'], 'measured')
        self.assertEqual(s['value']['set']['completed_sets_observed'], {'home': 1, 'away': 0})
        self.assertEqual(s['value']['set']['observed_set_index'], 2)
        q = A.data_quality(points)['value']
        self.assertEqual((q['resets'], q['decreases'], q['single_point_transitions']), (1, 0, 3))
        flow = A.match_flow(points, 'home')['value']            # only the current set segment: 0-0, 1-0, 1-1
        self.assertEqual((flow['lead_changes'], flow['ties'], flow['largest_lead']['home']), (0, 1, 1))
        bad = seq([(10, 8), (11, 8), (9, 8), (10, 8)])          # a score went down mid-set
        self.assertEqual(A.data_quality(bad)['status'], 'conflict')
        self.assertEqual(A.score_state(bad, 'home')['status'], 'conflict')
        self.assertEqual(A.score_runs(bad, 'home')['status'], 'conflict')

    def test_two_scores_at_one_timestamp_are_a_conflict_and_neither_is_used(self):
        points = seq(play('HH')) + [{'timestamp_ms': 2000, 'home': 1, 'away': 1, 'evidence_id': 'dup', 'confidence': 0.9}]
        q = A.data_quality(points)
        self.assertEqual(q['status'], 'conflict')
        self.assertEqual(q['value']['timestamp_conflicts'], 1)
        self.assertEqual(q['value']['observations'], 2)         # the contested timestamp is left out entirely
        self.assertEqual(A.score_state(points, 'home')['value']['display'], {'home': 1, 'away': 0})

    def test_invalid_observation_is_rejected(self):
        for bad in ({'timestamp_ms': 0, 'home': -1, 'away': 0}, {'timestamp_ms': 0, 'home': 1.5, 'away': 0}, {'timestamp_ms': -5, 'home': 1, 'away': 0},
                    {'timestamp_ms': 0, 'home': 100, 'away': 0}, {'timestamp_ms': 0, 'home': True, 'away': 0}):
            with self.assertRaises(ValueError):
                A.score_state([bad], 'home')


class RunAndFlowTests(unittest.TestCase):
    def test_hand_computed_runs_from_our_point_of_view(self):
        points = seq(play('HHHAAAAH'))          # 3-0, then opponent four in a row to 3-4, then 4-4
        r = A.score_runs(points, 'home')['value']
        self.assertEqual((r['latest']['side'], r['latest']['team'], r['latest']['length']), ('home', 'our_team', 1))
        self.assertEqual(r['streak'], {'kind': 'scoring', 'length': 1})
        self.assertEqual((r['longest']['our_team'], r['longest']['opponent']), (3, 4))
        self.assertEqual([(x['team'], x['length'], x['from_score'], x['to_score']) for x in r['runs']],
                         [('our_team', 3, [0, 0], [3, 0]), ('opponent', 4, [3, 0], [3, 4])])
        self.assertEqual(r['runs'][1]['evidence_refs'], ['e4', 'e5', 'e6', 'e7'])
        away = A.score_runs(seq(play('HHH')), 'away')['value']   # the same display, seen by the other team
        self.assertEqual((away['latest']['team'], away['streak']['kind'], away['streak']['length']), ('opponent', 'conceding', 3))

    def test_gap_ends_a_run_and_missing_points_are_not_assumed(self):
        points = seq([(0, 0), (1, 0), (2, 0), (4, 0), (5, 0)])   # 2-0 -> 4-0: one observation is missing
        r = A.score_runs(points, 'home')
        self.assertEqual(r['value']['latest']['length'], 1)       # not 5: the engine does not fill the gap
        self.assertEqual(r['value']['longest']['home'], 2)
        self.assertEqual(r['sample_size'], 3)
        q = A.data_quality(points)['value']
        self.assertEqual((q['jumps'], q['gap_refs']), (1, ['e3']))
        ended = A.score_runs(seq([(0, 0), (1, 0), (3, 0)]), 'home')['value']
        self.assertEqual((ended['latest']['side'], ended['latest']['length'], ended['streak']['kind']), (None, 0, 'none'))

    def test_hand_computed_flow_lead_changes_ties_and_momentum_shift(self):
        points = seq(play('AHHAAAAAHHHHH'))
        # scores: 0-1,1-1,2-1,2-2,2-3,2-4,2-5,2-6,3-6,4-6,5-6,6-6,7-6
        f = A.match_flow(points, 'home')['value']
        self.assertEqual(f['lead_changes'], 3)       # away -> home (2-1) -> away (2-3) -> home (7-6)
        self.assertEqual(f['ties'], 3)               # 1-1, 2-2, 6-6
        self.assertEqual((f['largest_lead']['our_team'], f['largest_lead']['opponent']), (1, 4))
        self.assertEqual(f['recent'], {'window': 5, 'home': 5, 'away': 0, 'our_team': 5, 'opponent': 0})
        self.assertEqual((f['previous_momentum']['team'], f['momentum']['team']), ('opponent', 'our_team'))
        self.assertEqual(f['shift'], {'changed': True, 'from': 'opponent', 'to': 'our_team'})
        even = A.match_flow(seq(play('HAHAHAHAHA')), 'home')['value']
        self.assertEqual((even['momentum']['side'], even['shift']['changed']), ('even', False))
        short = A.match_flow(seq(play('HHH')), 'home')['value']
        self.assertEqual((short['momentum']['side'], short['shift']['changed']), ('insufficient', False))

    def test_random_sequences_match_an_independent_oracle(self):
        rng = random.Random(20261211)
        for _ in range(300):
            scorers = ''.join(rng.choice('HA') for _ in range(rng.randint(1, 40)))
            points = seq(play(scorers))
            want = oracle(scorers)
            runs, flow, state = A.score_runs(points, 'home')['value'], A.match_flow(points, 'home')['value'], A.score_state(points, 'home')['value']
            side = {'H': 'home', 'A': 'away'}
            self.assertEqual((runs['latest']['side'], runs['latest']['length']), (side[want['latest'][0]], want['latest'][1]), scorers)
            self.assertEqual((runs['longest']['home'], runs['longest']['away']), (want['longest']['H'], want['longest']['A']), scorers)
            self.assertEqual((flow['lead_changes'], flow['ties']), (want['lead_changes'], want['ties']), scorers)
            self.assertEqual(state['display'], {'home': scorers.count('H'), 'away': scorers.count('A')})
            self.assertEqual(flow['recent']['home'] + flow['recent']['away'], min(5, len(scorers)))
            mirrored = A.score_runs(points, 'away')['value']       # the other team's view is the exact mirror
            self.assertEqual({'our_team': 'opponent', 'opponent': 'our_team'}[runs['latest']['team']], mirrored['latest']['team'])

    def test_matches_phase1_implementation_on_real_ocr_output_at_every_prefix(self):
        checked = 0
        for path in PIPELINES.values():
            events = json.loads(path.read_text())['events']
            for end in range(1, len(events) + 1):
                rows = events[:end]
                old = analyze_observation_sequence([ScoreEvent(**{k: e[k] for k in ('team_id', 'match_id', 'source_id', 'source_kind', 'content_kind',
                                                                                'timestamp_ms', 'home', 'away', 'confidence', 'evidence_id', 'observation_type')})
                                                    for e in rows], rows[0]['team_id'])
                new = A.score_facts(rows, 'home')
                q = new['score_data_quality']['value']
                self.assertEqual(q['single_point_transitions'], old['observed_single_point_transitions']['denominator'])
                self.assertEqual(q['jumps'] + q['repeats'] + q['resets'] + q['decreases'], old['unknown_or_discontinuous_transitions'])
                self.assertEqual([new['score_state']['value']['display'][k] for k in ('home', 'away')], old['last_display_score'])
                run = new['score_runs']['value']
                if run is None:
                    self.assertEqual(old['latest_contiguous_display_run']['observed_transitions'], 0)
                else:
                    self.assertEqual({'side': run['latest']['side'], 'observed_transitions': run['latest']['length']}, old['latest_contiguous_display_run'])
                    self.assertEqual({k: run['longest'][k] for k in ('home', 'away')}, old['longest_contiguous_display_runs'])
                checked += 1
        self.assertEqual(checked, 43)

    def test_observation_change_between_batches(self):
        first, later = seq([(10, 8), (11, 8)]), seq([(10, 8), (11, 8), (11, 9), (11, 10), (12, 10)])
        c = A.observation_change(first, later, 'away')
        self.assertEqual(c['value']['gained'], {'home': 1, 'away': 2, 'our_team': 2, 'opponent': 1})
        self.assertEqual((c['status'], c['sample_size']), ('measured', 3))
        self.assertIn('whether play improved', c['unmeasured'])
        self.assertEqual(A.observation_change(later, first, 'home')['status'], 'conflict')
        self.assertEqual(A.observation_change([], later, 'home')['status'], 'unmeasured')


class EvidenceTests(unittest.TestCase):
    def test_existence_and_validity_are_reported_separately(self):
        avail = {'a': {'present': True, 'hash_ok': True, 'scope_ok': True}, 'b': {'present': True, 'hash_ok': False, 'scope_ok': True},
                 'c': {'present': True, 'hash_ok': None, 'scope_ok': True}, 'd': {'present': True, 'hash_ok': True, 'scope_ok': False}}
        ok = A.evidence_check(['a', 'c'], avail)
        self.assertEqual((ok['status'], ok['value']['all_valid'], ok['value']['valid']), ('measured', True, 2))
        self.assertEqual([i['reason'] for i in ok['value']['items']], ['verified', 'present_unhashed'])
        missing = A.evidence_check(['a', 'zzz'], avail)
        self.assertEqual((missing['status'], missing['value']['missing'], missing['value']['all_valid']), ('insufficient', ['zzz'], False))
        tampered = A.evidence_check(['a', 'b', 'd'], avail)
        self.assertEqual((tampered['status'], tampered['value']['invalid']), ('conflict', ['b', 'd']))
        self.assertEqual(A.evidence_check([], avail)['status'], 'insufficient')   # nothing required is not "all valid"
        self.assertFalse(A.evidence_check([], avail)['value']['all_valid'])


class SkillFactTests(unittest.TestCase):
    def test_match_lines_hand_computed_and_missing_skill_is_unmeasured(self):
        line = A.match_skill_lines(stat_records('player'), 'demo-match-3')
        rec = line['value']['skills']['reception']
        self.assertEqual((rec['attempts'], rec['outcomes']), (25, {'perfect': 4, 'positive': 5, 'ok': 7, 'negative': 5, 'error': 4}))
        self.assertEqual(line['value']['skills']['attack']['attempts'], 22)
        self.assertEqual((line['value']['skills']['dig']['status'], line['value']['skills']['dig']['outcomes']), ('unmeasured', None))
        self.assertEqual(line['sample_size'], 25 + 22 + 16)
        self.assertEqual(A.match_skill_lines(stat_records('player'), 'no-such-match')['status'], 'unmeasured')

    def test_change_vs_previous_match_and_vs_own_baseline_hand_computed(self):
        c = A.metric_change(stat_records('player'), 'reception_positive_rate', MATCHES)
        v = c['value']
        self.assertEqual((v['latest']['numerator'], v['latest']['denominator']), (9, 25))                 # match 3: (4+5)/25
        self.assertEqual((v['previous_match']['match_id'], v['previous_match']['numerator'], v['previous_match']['denominator']), ('demo-match-2', 14, 25))
        self.assertEqual(Fraction(v['previous_match']['delta_exact']), Fraction(9, 25) - Fraction(14, 25))  # -1/5
        self.assertEqual((v['own_baseline']['numerator'], v['own_baseline']['denominator']), (29, 50))     # matches 1+2 pooled: (15+14)/50
        self.assertEqual(Fraction(v['own_baseline']['delta_exact']), Fraction(9, 25) - Fraction(29, 50))    # -11/50
        self.assertEqual((v['previous_match']['direction'], v['own_baseline']['direction'], v['trend']), ('worse', 'worse', 'falling'))
        self.assertEqual((c['status'], c['sample_size']), ('measured', 25))
        err = A.metric_change(stat_records('player'), 'reception_error_rate', MATCHES)['value']           # lower is better: 2/25 -> 4/25 is worse
        self.assertEqual((err['previous_match']['direction'], Fraction(err['previous_match']['delta_exact'])), ('worse', Fraction(2, 25)))

    def test_baseline_delta_agrees_with_phase3_skill_engine_for_every_demo_metric(self):
        for player, position in (('player', 'OH'), ('player2', 'OH'), ('player3', 'L')):
            rows = stat_records(player)
            for metric in POSITIONS[position]['metrics']:
                old, new = change(rows, metric, MATCHES), A.metric_change(rows, metric, MATCHES)['value']
                self.assertEqual(old['delta'], new['own_baseline']['delta'], (player, metric))
                self.assertEqual(old['direction'], new['own_baseline']['direction'], (player, metric))
                total = compute(rows, metric)
                fact = A.player_metric(rows, metric, MATCHES)
                self.assertEqual((fact['value']['total']['numerator'], fact['value']['total']['denominator']), (total['numerator'], total['denominator']))

    def test_insufficient_history_and_small_sample_are_flagged_not_hidden(self):
        one = A.metric_change(stat_records('player'), 'attack_efficiency', MATCHES[:1])
        self.assertEqual((one['status'], one['value']['previous_match'], one['value']['trend']), ('insufficient', None, 'insufficient'))
        none = A.metric_change(stat_records('player'), 'dig_success_rate', MATCHES)      # an OH has no dig records in the fixture
        self.assertEqual((none['status'], none['value']['latest']), ('unmeasured', None))
        few = [{'record_id': 'x1', 'player_id': 'p', 'match_id': 'demo-match-1', 'skill': 'serve', 'outcome': 'ace', 'count': 1, 'source': 'manual'},
               {'record_id': 'x2', 'player_id': 'p', 'match_id': 'demo-match-1', 'skill': 'serve', 'outcome': 'in_play', 'count': MIN_SAMPLE - 2, 'source': 'manual'}]
        fact = A.player_metric(few, 'serve_ace_rate', MATCHES)
        self.assertEqual((fact['status'], fact['sample_size']), ('small_sample', MIN_SAMPLE - 1))
        self.assertEqual([p['status'] for p in fact['value']['series']], ['measured', 'unmeasured', 'unmeasured'])
        self.assertTrue(fact['value']['series'][0]['small_sample'])
        self.assertIsNone(fact['value']['series'][1]['value'])       # a gap, never a zero

    def test_series_points_link_to_records_and_match_videos(self):
        videos = {'demo-match-3': [{'video_id': 'v1', 'label': '3차전 전체', 'content_kind': 'synthetic'}]}
        fact = A.player_metric(stat_records('player'), 'attack_kill_rate', MATCHES, videos)
        last = fact['value']['series'][-1]
        self.assertEqual(last['evidence']['videos'], videos['demo-match-3'])
        self.assertEqual(len(last['evidence']['record_ids']), 4)     # kill, in_play, error, blocked
        self.assertEqual(last['evidence']['sources'], ['demo_fixture'])
        self.assertEqual(fact['value']['series'][0]['evidence']['videos'], [])
        unlinked = A.player_metric(stat_records('player'), 'attack_kill_rate', MATCHES)
        self.assertTrue(any('no video is linked' in u for u in unlinked['unmeasured']))
        self.assertFalse(any('no video is linked' in u for u in fact['unmeasured']))

    def test_position_reference_is_pooled_and_withheld_for_small_groups(self):
        by_player = {p: stat_records(p) for p in ('player', 'player2', 'player3')}
        positions = {'player': 'OH', 'player2': 'OH', 'player3': 'L'}
        staff = A.position_reference(by_player, positions, 'attack_kill_rate', MATCHES, position='OH', min_players=A.POSITION_GROUP_MIN_STAFF)
        kills = sum(c for p, _m, s, o, c in STAT_LINES if p in ('player', 'player2') and s == 'attack' and o == 'kill')
        attempts = sum(c for p, _m, s, _o, c in STAT_LINES if p in ('player', 'player2') and s == 'attack')
        self.assertEqual((staff['value']['total']['numerator'], staff['value']['total']['denominator'], staff['value']['players']), (kills, attempts, 2))
        self.assertNotIn('player2', json.dumps(staff['value']))      # no per-player value or identity
        self.assertTrue(all('evidence' not in pt for pt in staff['value']['series']))
        for_player = A.position_reference(by_player, positions, 'attack_kill_rate', MATCHES, position='OH', min_players=A.POSITION_GROUP_MIN_PLAYER)
        self.assertEqual((for_player['status'], for_player['value'].get('total')), ('insufficient', None))   # two players: would expose the other one
        libero = A.position_reference(by_player, positions, 'dig_success_rate', MATCHES, position='L', min_players=2)
        self.assertEqual(libero['status'], 'insufficient')
        wrong = A.position_reference(by_player, positions, 'dig_success_rate', MATCHES, position='OH', min_players=2)
        self.assertEqual(wrong['status'], 'unmeasured')

    def test_position_reference_applies_the_minimum_to_each_match(self):
        # Three OH players overall, but only two of them play match 3: for a player (minimum 3) that point would be
        # "the group minus me" = exactly one other athlete, and total minus the other points would reveal it too.
        def rec(n, player, match, outcome, count):
            return {'record_id': f'x{n}', 'player_id': player, 'match_id': match, 'skill': 'attack', 'outcome': outcome, 'count': count, 'source': 'manual'}
        by_player = {'a': [rec(1, 'a', 'demo-match-1', 'kill', 4), rec(2, 'a', 'demo-match-1', 'error', 6), rec(3, 'a', 'demo-match-3', 'kill', 5), rec(4, 'a', 'demo-match-3', 'error', 5)],
                     'b': [rec(5, 'b', 'demo-match-1', 'kill', 7), rec(6, 'b', 'demo-match-1', 'error', 3), rec(7, 'b', 'demo-match-3', 'kill', 9), rec(8, 'b', 'demo-match-3', 'error', 1)],
                     'c': [rec(9, 'c', 'demo-match-1', 'kill', 2), rec(10, 'c', 'demo-match-1', 'error', 8)]}
        positions = {'a': 'OH', 'b': 'OH', 'c': 'OH'}
        ref = A.position_reference(by_player, positions, 'attack_kill_rate', MATCHES, position='OH', min_players=3)
        points = {pt['match_id']: pt for pt in ref['value']['series']}
        self.assertEqual((points['demo-match-1']['numerator'], points['demo-match-1']['denominator']), (13, 30))
        self.assertEqual((points['demo-match-3']['status'], points['demo-match-3']['value'], points['demo-match-3']['numerator'], points['demo-match-3']['denominator']),
                         ('withheld', None, None, None))
        self.assertEqual(points['demo-match-2']['status'], 'unmeasured')                 # nobody played: not measured, not withheld
        self.assertEqual(ref['value']['total'], {'value': round(13 / 30, 4), 'numerator': 13, 'denominator': 30})   # the withheld match is not in the total
        self.assertEqual((ref['value']['matches_shown'], ref['value']['matches_withheld'], ref['value']['players']), (1, 1, 3))
        self.assertTrue(any('withheld' in u for u in ref['unmeasured']))
        blob = json.dumps(ref['value'])
        self.assertFalse(any(n in blob for n in ('"numerator": 14', '"denominator": 20', '"numerator": 27', '"denominator": 50')))
        staff = A.position_reference(by_player, positions, 'attack_kill_rate', MATCHES, position='OH', min_players=2)
        self.assertEqual(staff['value']['total']['denominator'], 50)                      # staff may already read each player line
        none = A.position_reference({k: [r for r in v if r['match_id'] == 'demo-match-3'] for k, v in by_player.items()}, positions,
                                    'attack_kill_rate', MATCHES, position='OH', min_players=3)
        self.assertEqual((none['status'], 'total' in none['value']), ('insufficient', False))
        changed = A.position_reference({**by_player, 'c': by_player['c'] + [rec(11, 'c', 'demo-match-3', 'kill', 1)]}, positions,
                                       'attack_kill_rate', MATCHES, position='OH', min_players=3)
        self.assertNotEqual(changed['data_version'], ref['data_version'])

    def test_team_metric_pools_counts_instead_of_averaging_rates(self):
        t = A.team_metric(stat_records(), 'reception_positive_rate', MATCHES)
        good = sum(c for _p, _m, s, o, c in STAT_LINES if s == 'reception' and o in ('perfect', 'positive'))
        total = sum(c for _p, _m, s, _o, c in STAT_LINES if s == 'reception')
        self.assertEqual((t['value']['total']['numerator'], t['value']['total']['denominator']), (good, total))
        self.assertEqual(t['value']['players_with_records'], 3)
        self.assertEqual([pt['players'] for pt in t['value']['series']], [3, 3, 3])
        self.assertEqual(t['value']['total']['value'], round(good / total, 4))
        self.assertEqual(A.team_metric(stat_records(), 'block_point_rate', MATCHES)['status'], 'unmeasured')

    def test_metric_definitions_are_unchanged_from_phase3(self):
        self.assertEqual(METRICS['attack_efficiency']['formula'], '(kill - error - blocked) / attempts')
        self.assertEqual(len(METRICS), 9)
        self.assertEqual(MIN_SAMPLE, 10)


if __name__ == '__main__':
    unittest.main()
