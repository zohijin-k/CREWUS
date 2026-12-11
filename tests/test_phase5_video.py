"""Phase 5: broadcast scoreboard tracking and display-correction rules. Pure logic and rendered pixels; no real footage."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from crewus import analysis as A
from crewus import broadcast as B

ROOT = Path(__file__).resolve().parents[1]
TEAMS = ('alpha', 'beta')


def reading(left, right, *, left_team='alpha', right_team='beta', set_number=1, conf=.9):
    return B.Reading(left, right, left_team, right_team, set_number, conf)


def feed(tracker, rows, step=200):
    """rows: list of Reading | None, one per sample. Returns the emitted events."""
    out = []
    for i, r in enumerate(rows):
        e = tracker.feed(i * step, r)
        if e:
            out.append(e)
    return out


def seq(scores, set_number=None, step=1000):
    rows = []
    for i, (h, a) in enumerate(scores):
        row = {'timestamp_ms': i * step, 'home': h, 'away': a, 'confidence': .9, 'evidence_id': f'e{i}'}
        if set_number is not None:
            row['set_number'] = set_number
        rows.append(row)
    return rows


class TrackerRules(unittest.TestCase):
    def test_state_needs_three_identical_samples(self):
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(6, 6)] * 3 + [reading(7, 6)] * 2 + [reading(6, 6)] * 3)
        self.assertEqual([e['kind'] for e in events], ['baseline'])
        self.assertEqual(len(t.rejected), 1)              # 7:6 appeared twice and vanished: recorded, never emitted
        self.assertEqual(t.rejected[0]['samples'], 2)

    def test_single_point_reports_first_seen_and_confirmation_separately(self):
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(6, 6)] * 3 + [reading(7, 6)] * 3)
        self.assertEqual([(e['kind'], e['first_seen_ms'], e['confirmed_ms']) for e in events], [('baseline', 0, 400), ('single_point', 600, 1000)])
        self.assertEqual(events[1]['scores'], {'alpha': 7, 'beta': 6})
        self.assertEqual(events[1]['previous_scores'], {'alpha': 6, 'beta': 6})

    def test_unknown_samples_neither_confirm_nor_cancel(self):
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(6, 6)] * 3 + [reading(7, 6), None, None, reading(7, 6), None, reading(7, 6)])
        self.assertEqual(events[-1]['kind'], 'single_point')
        self.assertEqual((events[-1]['first_seen_ms'], events[-1]['samples']), (600, 3))

    def test_a_different_reading_restarts_the_candidate(self):
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(6, 6)] * 3 + [reading(7, 6), reading(7, 6), reading(6, 7), reading(7, 6), reading(7, 6)])
        self.assertEqual(len(events), 1)                  # 7:6 never reached three in a row

    def test_teams_follow_the_name_not_the_screen_side(self):
        t = B.BoardTracker(TEAMS)
        rows = [reading(6, 6)] * 3 + [reading(6, 6, left_team='beta', right_team='alpha')] * 4 + [reading(7, 6, left_team='beta', right_team='alpha')] * 3
        events = feed(t, rows)
        self.assertEqual([e['kind'] for e in events], ['baseline', 'single_point'])     # the swap alone is not a score event
        self.assertEqual(events[1]['scores'], {'beta': 7, 'alpha': 6})
        self.assertEqual((events[1]['left_team'], events[1]['left']), ('beta', 7))

    def test_swap_with_unequal_scores_is_not_a_correction(self):
        t = B.BoardTracker(TEAMS)
        rows = [reading(9, 4)] * 3 + [reading(4, 9, left_team='beta', right_team='alpha')] * 20
        self.assertEqual([e['kind'] for e in feed(t, rows)], ['baseline'])

    def test_correction_and_jump_need_two_seconds_on_screen(self):
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(12, 9)] * 3 + [reading(13, 8)] * 9)
        self.assertEqual([e['kind'] for e in events], ['baseline'])                     # 1.6 s is not enough
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(12, 9)] * 3 + [reading(13, 8)] * 12)
        self.assertEqual([(e['kind'], e['first_seen_ms']) for e in events], [('baseline', 0), ('correction', 600)])
        t = B.BoardTracker(TEAMS)
        events = feed(t, [reading(12, 9)] * 3 + [reading(14, 9)] * 12)
        self.assertEqual(events[-1]['kind'], 'jump')

    def test_brief_misread_is_not_a_jump(self):
        t = B.BoardTracker(TEAMS)
        rows = [reading(15, 9)] * 3 + [reading(19, 9)] * 6 + [reading(15, 9)] * 3 + [reading(16, 9)] * 3
        self.assertEqual([e['kind'] for e in feed(t, rows)], ['baseline', 'single_point'])

    def test_set_label_change_is_its_own_kind(self):
        t = B.BoardTracker(TEAMS)
        rows = [reading(25, 20)] * 3 + [reading(0, 0, left_team='beta', right_team='alpha', set_number=2)] * 12
        self.assertEqual([e['kind'] for e in feed(t, rows)], ['baseline', 'set_change'])

    def test_reading_with_a_foreign_team_is_ignored(self):
        t = B.BoardTracker(TEAMS)
        self.assertEqual(feed(t, [reading(1, 1, left_team='gamma')] * 5), [])


class TextMatching(unittest.TestCase):
    ROSTER = {'gntech': '경남과기대', 'inha': '인하대'}

    def test_roster_match_is_strict(self):
        self.assertEqual(B.match_team('경남과기대', self.ROSTER), 'gntech')
        self.assertEqual(B.match_team(' 인하대 ', self.ROSTER), 'inha')
        self.assertEqual(B.match_team('경남과기 대', self.ROSTER), 'gntech')
        for text in (None, '', '2017대학배구리그', '대', '한양대'):
            self.assertIsNone(B.match_team(text, self.ROSTER), text)

    def test_ambiguous_roster_is_never_guessed(self):
        self.assertIsNone(B.match_team('인하대', {'a': '인하대A', 'b': '인하대B'}))

    def test_set_label(self):
        self.assertEqual([B.parse_set_label(x) for x in ('1세트', ' 2 세트', '5세트')], [1, 2, 5])
        for text in (None, '', '세트', '0세트', '1set', '12세트'):
            self.assertIsNone(B.parse_set_label(text), text)

    def test_reader_requires_two_distinct_teams(self):
        with self.assertRaises(ValueError):
            B.BoardReader(None, {'a': 'x'}, digits=object(), text=object())
        with self.assertRaises(ValueError):
            B.BoardReader(None, {'a': 'x', 'b': 'x'}, digits=object(), text=object())


class CorrectionRule(unittest.TestCase):
    def test_reassigned_point_is_resolved_and_listed(self):
        raw = seq([(7, 11), (7, 12), (8, 12), (9, 12), (8, 13), (8, 14), (8, 15)], set_number=2)
        effective, resolved, unresolved = A.resolve_corrections(raw)
        self.assertEqual([(p['home'], p['away']) for p in effective], [(7, 11), (7, 12), (8, 12), (8, 13), (8, 14), (8, 15)])
        self.assertEqual(unresolved, [])
        self.assertEqual(len(resolved), 1)
        c = resolved[0]
        self.assertEqual((c['kind'], c['base_score'], c['corrected_score'], c['credited_side']), ('point_reassigned', [8, 12], [8, 13], 'away'))
        self.assertEqual([w['score'] for w in c['withdrawn']], [[9, 12]])
        self.assertEqual(c['withdrawn'][0]['evidence_id'], 'e3')

    def test_effective_record_contains_only_displayed_scores(self):
        raw = seq([(7, 11), (7, 12), (8, 12), (9, 12), (8, 13), (8, 14)])
        shown = {(r['home'], r['away']) for r in raw}
        effective, _r, _u = A.resolve_corrections(raw)
        self.assertTrue({(p['home'], p['away']) for p in effective} <= shown)

    def test_withdrawn_point_returns_to_the_base_score(self):
        effective, resolved, unresolved = A.resolve_corrections(seq([(3, 3), (4, 3), (3, 3), (3, 4)]))
        self.assertEqual([(p['home'], p['away']) for p in effective], [(3, 3), (3, 4)])
        self.assertEqual((resolved[0]['kind'], resolved[0]['credited_side']), ('point_withdrawn', None))
        self.assertEqual(unresolved, [])

    def test_two_points_can_be_withdrawn_but_not_three(self):
        effective, resolved, unresolved = A.resolve_corrections(seq([(3, 3), (4, 3), (5, 3), (3, 4)]))
        self.assertEqual([(p['home'], p['away']) for p in effective], [(3, 3), (3, 4)])
        self.assertEqual(len(resolved[0]['withdrawn']), 2)
        _e, resolved, unresolved = A.resolve_corrections(seq([(3, 3), (4, 3), (5, 3), (6, 3), (3, 4)]))
        self.assertEqual((resolved, len(unresolved)), ([], 1))

    def test_unexplained_decrease_stays_a_conflict(self):
        raw = seq([(7, 11), (7, 12), (3, 12)], set_number=1)
        _e, resolved, unresolved = A.resolve_corrections(raw)
        self.assertEqual((resolved, len(unresolved)), ([], 1))
        facts = A.broadcast_score_facts(raw, 'home')
        self.assertEqual(facts['display_record']['status'], 'conflict')
        self.assertEqual(facts['score_runs']['status'], 'conflict')
        self.assertEqual(facts['score_data_quality']['value']['decreases'], 1)

    def test_late_correction_is_not_resolved(self):
        raw = seq([(3, 3), (4, 3), (3, 4)], step=A.CORRECTION_WINDOW_MS + 1)
        _e, resolved, unresolved = A.resolve_corrections(raw)
        self.assertEqual((resolved, len(unresolved)), ([], 1))

    def test_decrease_after_a_jump_is_not_resolved(self):
        _e, resolved, unresolved = A.resolve_corrections(seq([(3, 3), (5, 3), (4, 4)]))
        self.assertEqual((resolved, len(unresolved)), ([], 1))

    def test_set_reset_is_not_a_correction(self):
        effective, resolved, unresolved = A.resolve_corrections(seq([(24, 20), (25, 20), (0, 0), (1, 0)]))
        self.assertEqual((len(effective), resolved, unresolved), (4, [], []))

    def test_runs_continue_through_a_resolved_correction(self):
        raw = seq([(7, 8), (7, 9), (7, 10), (7, 11), (7, 12), (8, 12), (7, 13), (7, 14)], set_number=2)
        facts = A.broadcast_score_facts(raw, 'away')
        self.assertEqual(facts['display_record']['status'], 'measured')
        run = facts['score_runs']['value']['latest']
        self.assertEqual((run['team'], run['length']), ('our_team', 6))      # 7:9 .. 7:14 with the withdrawn 8:12 removed
        self.assertEqual(facts['score_data_quality']['value']['decreases'], 0)
        strict = A.score_facts(raw, 'away')                                  # the Phase 4 engine is unchanged: still a conflict
        self.assertEqual(strict['score_runs']['status'], 'conflict')

    def test_only_the_current_displayed_set_is_used(self):
        raw = seq([(20, 24), (20, 25)], set_number=1) + [dict(r, timestamp_ms=r['timestamp_ms'] + 10000) for r in seq([(0, 1), (1, 1), (2, 1)], set_number=2)]
        facts = A.broadcast_score_facts(raw, 'home')
        v = facts['display_record']['value']
        self.assertEqual((v['displayed_set_number'], v['observations_in_set'], v['observations_of_other_sets_excluded']), (2, 3, 2))
        self.assertEqual(facts['score_state']['value']['display'], {'home': 2, 'away': 1})
        self.assertEqual(facts['score_runs']['value']['latest']['length'], 2)

    def test_facts_are_envelopes_and_reproducible(self):
        raw = seq([(7, 11), (7, 12), (8, 12), (9, 12), (8, 13)], set_number=2)
        a, b = A.broadcast_score_facts(raw, 'home'), A.broadcast_score_facts(list(reversed(raw)), 'home')
        self.assertEqual({k: v['data_version'] for k, v in a.items()}, {k: v['data_version'] for k, v in b.items()})
        for f in a.values():
            self.assertTrue({'fact', 'status', 'value', 'sample_size', 'basis', 'sources', 'data_version', 'engine_version', 'unmeasured'} <= set(f))
        self.assertIn('why the scoreboard was corrected', a['display_record']['unmeasured'])

    def test_no_set_label_keeps_every_row(self):
        facts = A.broadcast_score_facts(seq([(0, 0), (1, 0), (1, 1)]), 'home')
        self.assertEqual(facts['display_record']['value']['displayed_set_number'], None)
        self.assertEqual(facts['score_state']['value']['display'], {'home': 1, 'away': 1})


if __name__ == '__main__':
    unittest.main()
