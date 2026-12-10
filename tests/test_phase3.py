"""Phase 3: skill engine, proactive routines, team intelligence, work approval/delivery, chat, report contract.

All data here is the synthetic demo season (crewus/demo_season.py) or invented test rows.
No language model is involved in these tests except the declared v3 contract unit checks.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from crewus.prep import select_focus
from crewus.report import summary, summary_errors
from crewus.skills import METRICS, POSITIONS, compute, player_report
from crewus.staff_agent import PHASE3_V3, assessment_errors, latest_run_side, response_schema, scope, verify
from crewus.team import TeamOps
from crewus.workflow import Workflow

PRIVATE_NOTE = '개인 면담 메모(비공개)'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'p3.sqlite'
        self.wf = Workflow(self.path)
        self.wf.seed_demo()
        self.t = TeamOps(self.wf)
        self.assertTrue(self.t.seed_demo_team())
        self.tok = {r: self.wf.demo_login(r) for r in ('director', 'coach', 'coach2', 'player', 'player2', 'player3', 'other_director')}

    def tearDown(self):
        self.wf.close()
        self.tmp.cleanup()

    def prep_ready(self):
        """Advance the virtual clock to the prep routine (24h before the seeded match)."""
        self.t.run_due(self.tok['director'])
        self.t.advance_clock(self.tok['director'], 48)
        return {w['player_id']: w for w in self.t.list_work(self.tok['director']) if w['routine'] == 'player_prep'}

    def approve(self, work):
        return self.t.review_work(self.tok['director'], work['work_id'], work['version'], work['payload_hash'], 'approved', 'ok')

    def deliveries(self):
        return self.wf.db.execute('SELECT COUNT(*) n FROM tm_work_delivery').fetchone()['n']


class SkillEngineTests(Base):
    def test_exact_formulas_and_unmeasured(self):
        rows = [{'record_id': 'r1', 'match_id': 'm', 'skill': 'attack', 'outcome': 'kill', 'count': 8, 'source': 'manual'},
                {'record_id': 'r2', 'match_id': 'm', 'skill': 'attack', 'outcome': 'error', 'count': 5, 'source': 'manual'},
                {'record_id': 'r3', 'match_id': 'm', 'skill': 'attack', 'outcome': 'blocked', 'count': 4, 'source': 'manual'},
                {'record_id': 'r4', 'match_id': 'm', 'skill': 'attack', 'outcome': 'in_play', 'count': 7, 'source': 'manual'}]
        eff = compute(rows, 'attack_efficiency')
        self.assertEqual((eff['numerator'], eff['denominator'], eff['exact']), (-1, 24, '-1/24'))
        self.assertAlmostEqual(eff['value'], -1 / 24, places=4)
        none = compute(rows, 'reception_positive_rate')
        self.assertEqual((none['status'], none['value']), ('unmeasured', None))  # never reported as zero
        small = compute(rows[:1], 'attack_kill_rate')
        self.assertTrue(small['small_sample'])

    def test_report_has_no_composite_score_and_position_sets(self):
        report = self.t.skill_report(self.tok['director'], 'player')
        self.assertEqual([m['metric'] for m in report['metrics']], list(POSITIONS['OH']['metrics']))
        text = json.dumps(report)
        for banned in ('overall', 'rating', 'rank', '"score"'):
            self.assertNotIn(banned, text)
        self.assertIn('Not for selection', report['usage_policy'])
        a = {m['metric']: m for m in report['metrics']}
        self.assertEqual((a['reception_positive_rate']['numerator'], a['reception_positive_rate']['denominator']), (38, 75))
        latest = a['reception_positive_rate']['change']
        self.assertEqual((latest['latest']['numerator'], latest['latest']['denominator'], latest['direction']), (9, 25, 'worse'))

    def test_correction_supersedes_and_recomputes(self):
        rid = self.wf.db.execute("SELECT record_id FROM tm_stat WHERE player_id='player' AND match_id='demo-match-3' AND skill='reception' AND outcome='perfect'").fetchone()[0]
        before = {m['metric']: m for m in self.t.skill_report(self.tok['coach'], 'player')['metrics']}['reception_positive_rate']
        with self.assertRaises(PermissionError):
            self.t.correct_stat(self.tok['coach2'], rid, 9, 'wrong coach')  # not assigned to player A
        with self.assertRaises(PermissionError):
            self.t.correct_stat(self.tok['player'], rid, 9, 'players cannot edit')
        out = self.t.correct_stat(self.tok['coach'], rid, 9, '영상 재확인: 정확 9회')
        after = {m['metric']: m for m in self.t.skill_report(self.tok['coach'], 'player')['metrics']}['reception_positive_rate']
        self.assertEqual(after['numerator'] - before['numerator'], 5)
        history = self.t.skill_report(self.tok['director'], 'player')['records']
        old = next(r for r in history if r['record_id'] == rid)
        self.assertEqual((old['status'], old['superseded_by'], old['correction_reason']), ('superseded', out['record_id'], '영상 재확인: 정확 9회'))
        with self.assertRaises(ValueError):
            self.t.correct_stat(self.tok['coach'], rid, 3, 'already superseded')

    def test_verified_file_import_all_or_nothing(self):
        good = Path(self.tmp.name) / 'ok.csv'
        good.write_text('player_id,match_id,skill,outcome,count\nplayer3,demo-match-3,serve,ace,2\nplayer3,demo-match-3,serve,in_play,10\n')
        out = self.t.import_stats_csv(self.tok['coach'], good)
        self.assertEqual(len(out['record_ids']), 2)
        src = self.wf.db.execute('SELECT DISTINCT source,source_ref FROM tm_stat WHERE record_id=?', (out['record_ids'][0],)).fetchone()
        self.assertEqual((src['source'], src['source_ref']), ('verified_file', 'sha256:' + out['sha256']))
        bad = Path(self.tmp.name) / 'bad.csv'
        bad.write_text('player_id,match_id,skill,outcome,count\nplayer3,demo-match-2,serve,ace,1\nplayer3,demo-match-2,serve,smash,1\n')
        n = self.wf.db.execute('SELECT COUNT(*) FROM tm_stat').fetchone()[0]
        with self.assertRaises(ValueError):
            self.t.import_stats_csv(self.tok['coach'], bad)
        self.assertEqual(self.wf.db.execute('SELECT COUNT(*) FROM tm_stat').fetchone()[0], n)

    def test_objective_stats_identical_for_every_viewer_and_coach_preference(self):
        views = [self.t.skill_report(self.tok[r], 'player')['metrics'] for r in ('director', 'coach', 'coach2')]
        views.append(self.t.skill_report(self.tok['player'])['metrics'])
        self.assertTrue(all(v == views[0] for v in views))
        self.t.add_knowledge(self.tok['director'], kind='philosophy', text='공격 효율보다 범실 관리가 먼저다.', topic='attack', stance='limit')
        self.assertEqual(self.t.skill_report(self.tok['director'], 'player')['metrics'], views[0])

    def test_player_isolation_and_board(self):
        with self.assertRaises(PermissionError):
            self.t.skill_report(self.tok['player'], 'player2')
        with self.assertRaises(PermissionError):
            self.t.team_board(self.tok['player'], 'attack_efficiency')
        with self.assertRaises(KeyError):
            self.t.skill_report(self.tok['other_director'], 'player')
        board = self.t.team_board(self.tok['coach'], 'attack_efficiency')
        self.assertEqual([p['player_id'] for p in board['players']], ['player', 'player2'])  # OH only, stable order
        self.assertEqual(len(board['players'][0]['series']), 3)
        self.assertIsNone(self.t.skill_report(self.tok['player'])['records'])  # raw entry history is staff-only


class RoutineTests(Base):
    def test_event_starts_work_and_never_duplicates(self):
        first = self.t.run_due(self.tok['director'])
        self.assertEqual([r['routine'] for r in first['ran']], ['opponent_check'])
        self.assertEqual(self.t.run_due(self.tok['director'])['ran'], [])
        preps = self.prep_ready()
        self.assertEqual(set(preps), {'player', 'player2', 'player3'})
        count = self.wf.db.execute('SELECT COUNT(*) FROM tm_work').fetchone()[0]
        self.t.run_due(self.tok['director'])
        self.t.run_due(self.tok['coach'])
        self.assertEqual(self.wf.db.execute('SELECT COUNT(*) FROM tm_work').fetchone()[0], count)
        brief = next(w for w in self.t.list_work(self.tok['director']) if w['routine'] == 'prematch_brief')
        self.assertIn('3건', brief['payload']['summary']['points'][0]['text'])  # prepared after the player material

    def test_same_schedule_request_is_idempotent(self):
        now = self.t.clock(self.tok['director'])['now']
        a = self.t.schedule_match(self.tok['director'], '상대 E', now + 86400 * 5, request_id='req-00000001')
        b = self.t.schedule_match(self.tok['director'], '상대 E', now + 86400 * 5, request_id='req-00000001')
        self.assertEqual((a['match_id'], b['duplicate']), (b['match_id'], True))
        jobs = self.wf.db.execute('SELECT COUNT(*) FROM tm_job WHERE subject_id=?', (a['match_id'],)).fetchone()[0]
        self.assertEqual(jobs, 4)

    def test_restart_recovery_runs_claimed_job_exactly_once(self):
        now = self.t.clock(self.tok['director'])['now']
        claimed = self.t._claim('demo-team', now)  # simulated crash: claimed, never completed
        self.assertEqual(len(claimed), 1)
        self.wf.close()
        self.wf = Workflow(self.path)
        self.t = TeamOps(self.wf)
        self.assertEqual(self.t.run_team('demo-team', now)['ran'], [])  # lease still valid: not run twice
        self.assertEqual(self.t.run_team('demo-team', now + 86400)['ran'], [])  # moving the virtual clock never expires a lease
        later = time.time() + 400  # leases use wall-clock time
        out = self.t.run_team('demo-team', now, wall=later)
        self.assertEqual([r['routine'] for r in out['ran']], ['opponent_check'])
        self.assertEqual(self.wf.db.execute("SELECT COUNT(*) FROM tm_work WHERE routine='opponent_check'").fetchone()[0], 1)
        self.assertEqual(self.t.run_team('demo-team', now, wall=later + 400)['ran'], [])

    def test_failing_handler_is_retried_then_failed_visibly(self):
        with patch.object(TeamOps, '_r_opponent_check', side_effect=RuntimeError('boom')):
            now = self.t.clock(self.tok['director'])['now']
            errs = [self.t.run_team('demo-team', now + i)['ran'] for i in range(4)]
        self.assertEqual([e[0]['error'] for e in errs[:3]], ['RuntimeError'] * 3)
        self.assertEqual(errs[3], [])
        job = self.wf.db.execute("SELECT state,result FROM tm_job WHERE routine='opponent_check'").fetchone()
        self.assertEqual((job['state'], json.loads(job['result'])), ('failed', {'error': 'RuntimeError'}))

    def test_reschedule_and_cancel(self):
        d = self.tok['director']
        clock = self.t.clock(d)['now']
        out = self.t.reschedule_match(d, 'demo-match-next', clock + 86400 * 5)
        self.assertEqual(out['version'], 2)
        self.assertGreaterEqual(out['cancelled_jobs'], 3)
        pending = self.wf.db.execute("SELECT routine,due_at,dedupe_key FROM tm_job WHERE subject_id='demo-match-next' AND state='pending' ORDER BY routine").fetchall()
        self.assertTrue(all(r['dedupe_key'].endswith(':v2') for r in pending))
        self.assertIn('schedule_change', [r['routine'] for r in pending])
        self.t.advance_clock(d, 24 * 4 + 1)
        preps = [w for w in self.t.list_work(d) if w['routine'] == 'player_prep']
        self.assertEqual(len(preps), 3)
        w = next(p for p in preps if p['player_id'] == 'player')
        self.approve(w)
        res = self.t.cancel_match(d, 'demo-match-next', '체육관 사정')
        self.assertGreaterEqual(res['cancelled_work'], 3)
        w = self.t.get_work(d, w['work_id'])
        self.assertEqual(w['state'], 'cancelled')
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        self.assertEqual(self.deliveries(), 0)
        self.t.run_due(d)
        notice = [x for x in self.t.list_work(d) if x['routine'] == 'schedule_change']
        self.assertTrue(any('취소' in x['payload']['summary']['conclusion'] for x in notice))

    def test_origin_is_marked(self):
        self.t.run_due(self.tok['director'])
        self.assertEqual({r['origin'] for r in self.wf.db.execute('SELECT origin FROM tm_work')}, {'demo_replay'})
        other = self.tok['other_director']
        self.assertEqual(self.t.clock(other)['origin'], 'operational')
        with self.assertRaises(PermissionError):
            self.t.advance_clock(other, 1)  # virtual time is a demo-only facility


class TeamIntelligenceTests(Base):
    def test_same_position_players_get_substantively_different_material(self):
        preps = self.prep_ready()
        a, b = preps['player']['payload'], preps['player2']['payload']
        self.assertEqual(a['details']['position'], b['details']['position'])
        self.assertNotEqual(a['focus']['metric'], b['focus']['metric'])
        self.assertEqual((a['focus']['reason'], b['focus']['reason']), ('approved_goal', 'largest_measured_decline'))
        ka = {k['knowledge_id'] for k in a['details']['knowledge_used']}
        kb = {k['knowledge_id'] for k in b['details']['knowledge_used']}
        self.assertNotEqual(ka, kb)
        pa = {p['text'] for p in a['summary']['points']}
        pb = {p['text'] for p in b['summary']['points']}
        self.assertLess(len(pa & pb) / len(pa | pb), 0.5)
        # Each package holds only its own player's numbers, identical to the skill engine.
        mine = self.t.skill_report(self.tok['director'], 'player')['metrics']
        self.assertEqual(a['details']['metrics'], mine)
        self.assertNotIn('선수 B', json.dumps(a, ensure_ascii=False).replace(a['title'], ''))

    def test_coach_and_director_knowledge_are_combined_with_attribution(self):
        a = self.prep_ready()['player']['payload']
        texts = ' '.join(p['text'] for p in a['summary']['points'])
        self.assertIn('리시브·수비 코치', texts)  # assigned coach's player note
        self.assertIn('상대 D', texts)
        refs = [r for p in a['summary']['points'] for r in p['refs']]
        self.assertTrue(any(r.startswith('goal:') for r in refs))
        self.assertTrue(all(r.split('@v')[1].isdigit() for r in refs if r.startswith('knowledge:')))

    def test_private_note_never_leaks(self):
        preps = self.prep_ready()
        for w in preps.values():
            self.assertNotIn(PRIVATE_NOTE, json.dumps(w['payload'], ensure_ascii=False))
        for who in ('director', 'coach2'):
            texts = [k['text'] for k in self.t.list_knowledge(self.tok[who])['knowledge']]
            self.assertFalse(any(PRIVATE_NOTE in x for x in texts))
        self.assertTrue(any(PRIVATE_NOTE in k['text'] for k in self.t.list_knowledge(self.tok['coach'])['knowledge']))
        with self.assertRaises(PermissionError):
            self.t.list_knowledge(self.tok['player'])
        pid = next(k['knowledge_id'] for k in self.t.list_knowledge(self.tok['coach'])['knowledge'] if PRIVATE_NOTE in k['text'])
        with self.assertRaises(KeyError):
            self.t.knowledge_history(self.tok['director'], pid)
        with self.assertRaises(KeyError):
            self.t.share_knowledge(self.tok['director'], pid)  # only the author may share

    def test_provenance_versions_and_one_time_scope(self):
        d = self.tok['director']
        with self.assertRaises(ValueError):
            self.t.add_knowledge(d, kind='philosophy', text='오늘만', persistence='one_time')  # one-time must name a match
        k = self.t.add_knowledge(self.tok['coach'], kind='coaching_method', text='리베로 콜을 크게.', scope_type='position', scope_id='L', topic='communication', stance='emphasize')
        self.t.update_knowledge(self.tok['coach'], k['knowledge_id'], text='리베로 콜을 먼저, 크게.')
        with self.assertRaises(PermissionError):
            self.t.update_knowledge(d, k['knowledge_id'], text='감독이 코치 문장을 대신 고칠 수 없음')
        hist = self.t.knowledge_history(d, k['knowledge_id'])
        self.assertEqual([(h['version'], h['change'], h['actor_id']) for h in hist], [(1, 'created', 'coach'), (2, 'updated', 'coach')])
        once = self.t.add_knowledge(d, kind='philosophy', text='이번 경기만: 서브는 안전하게.', scope_type='match', scope_id='demo-match-next', persistence='one_time')
        preps = self.prep_ready()
        self.assertIn('이번 경기 지시', preps['player']['payload']['summary']['points'][-1]['text'])
        now = self.t.clock(d)['now']
        other = self.t.schedule_match(d, '상대 E', now + 86400 * 4)
        self.t.advance_clock(d, 24 * 3 + 1)
        later = next(w for w in self.t.list_work(d) if w['routine'] == 'player_prep' and w['match_id'] == other['match_id'] and w['player_id'] == 'player')
        self.assertNotIn(once['knowledge_id'], json.dumps(later['payload']))

    def test_conflict_requests_review_and_is_excluded_until_resolved(self):
        d = self.tok['director']
        out = self.t.add_knowledge(self.tok['coach2'], kind='coaching_method', text='OH는 리시브보다 공격 준비를 우선한다.', scope_type='position',
                                   scope_id='OH', topic='reception', stance='limit')
        # Overlapping 'emphasize' items by other authors: director team philosophy, coach OH method, coach note on player A (an OH).
        self.assertEqual(len(out['conflicts']), 3)
        review = [w for w in self.t.list_work(d) if w['routine'] == 'knowledge_conflict']
        self.assertEqual({w['audience'] for w in review}, {'director'})
        preps = self.prep_ready()
        a = preps['player']['payload']
        self.assertGreater(a['details']['excluded_open_conflicts'], 0)
        used = {k['knowledge_id'] for k in a['details']['knowledge_used']}
        self.assertNotIn(out['knowledge_id'], used)
        first, *rest = out['conflicts']
        c = next(x for x in self.t.list_knowledge(d)['conflicts'] if x['conflict_id'] == first)
        keep = c['a_id'] if c['a_id'] != out['knowledge_id'] else c['b_id']
        with self.assertRaises(PermissionError):
            self.t.resolve_conflict(self.tok['coach'], first, keep)
        self.t.resolve_conflict(d, first, keep)
        for other in rest:
            with self.assertRaises(ValueError):
                self.t.resolve_conflict(d, other, keep)  # archiving the dropped item closed its other conflicts too
        rows = {k['knowledge_id']: k for k in self.t.list_knowledge(d)['knowledge']}
        self.assertEqual(rows[out['knowledge_id']]['status'], 'archived')
        self.assertFalse(any(c['status'] == 'open' for c in self.t.list_knowledge(d)['conflicts']))

    def test_knowledge_change_after_approval_blocks_delivery_until_reapproved(self):
        d = self.tok['director']
        w = self.prep_ready()['player']
        self.approve(w)
        self.t.update_knowledge(self.tok['coach'], 'demo-k-03', text='선수 A: 플로터 서브에는 한 발 뒤에서 준비한다.')
        w = self.t.get_work(d, w['work_id'])
        out = self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])  # inputs changed: regenerated, not delivered
        self.assertEqual((out['delivered'], out['regenerated']), (False, True))
        self.assertEqual(self.deliveries(), 0)
        self.t.run_due(d)  # the routine finds nothing more to do
        w2 = self.t.get_work(d, w['work_id'])
        self.assertEqual((w2['state'], w2['version']), ('draft', w['version'] + 1))
        self.assertIn('한 발 뒤에서', json.dumps(w2['payload'], ensure_ascii=False))
        self.assertEqual(w2['reviews'][-1]['decision'], 'stale')
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])  # the old approval cannot be reused
        self.approve(w2)
        self.assertTrue(self.t.deliver_work(d, w2['work_id'], w2['version'], w2['payload_hash'])['delivered'])

    def test_human_edit_is_not_overwritten_by_refresh_without_input_change(self):
        d = self.tok['director']
        w = self.prep_ready()['player']
        edited = self.t.revise_work(self.tok['coach'], w['work_id'], w['version'], w['payload_hash'], conclusion='상대 D전 — 첫 패스만 생각하자', reason='짧게')
        self.t.add_stats(self.tok['coach2'], [{'player_id': 'player2', 'match_id': 'demo-match-1', 'skill': 'dig', 'outcome': 'success', 'count': 3}])
        self.t.run_due(d)
        after = self.t.get_work(d, w['work_id'])
        self.assertEqual(after['payload']['summary']['conclusion'], '상대 D전 — 첫 패스만 생각하자')
        self.assertEqual(after['version'], edited['version'])

    def test_goals_need_director_approval(self):
        g = self.t.propose_goal(self.tok['coach2'], 'player2', '공격 효율 30% 회복', 'attack_efficiency')
        self.assertEqual(g['status'], 'proposed')
        self.assertEqual(self.t.goals(self.tok['player2']), [])
        with self.assertRaises(PermissionError):
            self.t.propose_goal(self.tok['coach2'], 'player', '담당 아님')
        with self.assertRaises(PermissionError):
            self.t.decide_goal(self.tok['coach2'], g['goal_id'], 'approved')
        self.t.decide_goal(self.tok['director'], g['goal_id'], 'approved')
        self.assertEqual([x['text'] for x in self.t.goals(self.tok['player2'])], ['공격 효율 30% 회복'])
        with self.assertRaises(PermissionError):
            self.t.goals(self.tok['player2'], 'player')


class ApprovalDeliveryTests(Base):
    def test_no_delivery_without_exact_approval(self):
        d = self.tok['director']
        w = self.prep_ready()['player']
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        with self.assertRaises(PermissionError):
            self.t.review_work(self.tok['coach'], w['work_id'], w['version'], w['payload_hash'], 'approved')
        approved = self.approve(w)
        with self.assertRaises(PermissionError):
            self.t.deliver_work(self.tok['coach'], w['work_id'], approved['version'], approved['payload_hash'])
        revised = self.t.revise_work(self.tok['coach'], w['work_id'], approved['version'], approved['payload_hash'], conclusion='상대 D전 — 첫 패스', reason='간결')
        self.assertEqual(revised['state'], 'draft')
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, w['work_id'], approved['version'], approved['payload_hash'])
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, w['work_id'], revised['version'], revised['payload_hash'])
        self.assertEqual(self.deliveries(), 0)
        ok = self.approve(revised)
        rev = self.t.revoke_approval(d, w['work_id'], ok['version'], ok['payload_hash'], '다시 보자')
        self.assertEqual(rev['state'], 'draft')
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, w['work_id'], ok['version'], ok['payload_hash'])
        self.approve(rev)
        self.assertTrue(self.t.deliver_work(d, w['work_id'], ok['version'], ok['payload_hash'])['delivered'])
        self.assertTrue(self.t.deliver_work(d, w['work_id'], ok['version'], ok['payload_hash'])['duplicate'])
        self.assertEqual(self.deliveries(), 1)

    def test_assigned_coach_only_and_staff_work_has_no_delivery(self):
        d = self.tok['director']
        preps = self.prep_ready()
        a = preps['player']
        with self.assertRaises(PermissionError):
            self.t.revise_work(self.tok['coach2'], a['work_id'], a['version'], a['payload_hash'], conclusion='남의 선수', reason='x')
        brief = next(w for w in self.t.list_work(d) if w['routine'] == 'prematch_brief')
        with self.assertRaises(PermissionError):
            self.t.revise_work(self.tok['coach'], brief['work_id'], brief['version'], brief['payload_hash'], conclusion='감독 전용', reason='x')
        self.approve(brief)
        brief = self.t.get_work(d, brief['work_id'])
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, brief['work_id'], brief['version'], brief['payload_hash'])

    def test_interpreter_translation_required_and_director_only(self):
        d = self.tok['director']
        b = self.prep_ready()['player2']
        self.assertIn('interpreter', b['payload']['capabilities'])
        self.approve(b)
        b = self.t.get_work(d, b['work_id'])
        with self.assertRaises(ValueError):
            self.t.deliver_work(d, b['work_id'], b['version'], b['payload_hash'])
        with self.assertRaises(PermissionError):
            self.t.revise_work(self.tok['coach2'], b['work_id'], b['version'], b['payload_hash'], translation='Mix tips and roll shots.')
        b = self.t.revise_work(d, b['work_id'], b['version'], b['payload_hash'], translation='Prep vs Opponent D: attack efficiency. Mix tips and tool shots.')
        self.approve(b)
        self.assertTrue(self.t.deliver_work(d, b['work_id'], b['version'], b['payload_hash'])['delivered'])
        inbox = self.t.inbox(self.tok['player2'])
        self.assertEqual(inbox[0]['payload']['translation']['language'], 'en')

    def test_player_view_is_own_and_staff_internal_free(self):
        d = self.tok['director']
        w = self.prep_ready()['player']
        self.approve(w)
        self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        mine = self.t.inbox(self.tok['player'])
        self.assertEqual(len(mine), 1)
        self.assertEqual(self.t.inbox(self.tok['player2']), [])
        self.assertEqual(self.t.inbox(self.tok['player3']), [])
        text = json.dumps(mine, ensure_ascii=False)
        for internal in ('knowledge:', 'knowledge_used', 'author_id', PRIVATE_NOTE, 'source_hash'):
            self.assertNotIn(internal, text)
        with self.assertRaises(PermissionError):
            self.t.acknowledge(self.tok['player2'], w['work_id'], w['version'], 'not mine')
        with self.assertRaises(PermissionError):
            self.t.list_work(self.tok['player'])
        with self.assertRaises(KeyError):
            self.t.get_work(self.tok['other_director'], w['work_id'])


class VerticalSliceTests(Base):
    def test_match_prep_to_player_delivery_to_followup_is_connected_and_survives_restart(self):
        d, c = self.tok['director'], self.tok['coach']
        preps = self.prep_ready()
        a = preps['player']
        self.approve(a)
        self.t.deliver_work(d, a['work_id'], a['version'], a['payload_hash'])
        self.assertTrue(self.t.acknowledge(self.tok['player'], a['work_id'], a['version'], '첫 발 준비하겠습니다.')['acknowledged'])
        self.t.advance_clock(d, 24)
        self.t.set_match_status(d, 'demo-match-next', 'live')
        self.t.set_match_status(d, 'demo-match-next', 'final')
        self.t.add_stats(c, [{'player_id': 'player', 'match_id': 'demo-match-next', 'skill': 'reception', 'outcome': o, 'count': n}
                             for o, n in (('perfect', 5), ('positive', 6), ('ok', 6), ('negative', 5), ('error', 3))])
        self.t.run_due(d)
        plan = next(w for w in self.t.list_work(d) if w['routine'] == 'training_plan')
        self.assertTrue(any('선수 A' in p['text'] for p in plan['payload']['summary']['points']))
        self.approve(plan)
        tasks = [w for w in self.t.list_work(d) if w['routine'] == 'training_task']
        self.assertTrue(tasks)
        task = next(w for w in tasks if w['player_id'] == 'player')
        self.approve(task)
        self.t.deliver_work(d, task['work_id'], task['version'], task['payload_hash'])
        self.t.acknowledge(self.tok['player'], task['work_id'], task['version'], '했습니다')
        now = self.t.clock(d)['now']
        s = self.t.add_training(c, now + 3600, now + 7200, '리시브 첫 발')
        self.t.end_training(c, s['session_id'])
        self.assertTrue(self.t.end_training(c, s['session_id'])['duplicate'])
        self.t.run_due(d)
        check = next(w for w in self.t.list_work(d) if w['routine'] == 'task_check')
        self.assertIn('확인', check['payload']['summary']['conclusion'])
        self.t.record_outcome(c, task['work_id'], 'done', '첫 발 반응 개선 확인')
        timeline = self.t.match_timeline(d, 'demo-match-next')
        self.assertTrue(timeline['connected'], timeline['chain'])
        self.wf.close()
        self.wf = Workflow(self.path)
        self.t = TeamOps(self.wf)
        again = self.t.match_timeline(self.wf.demo_login('director'), 'demo-match-next')
        self.assertEqual(again['steps'], timeline['steps'])
        self.assertEqual(self.wf.db.execute('SELECT COUNT(*) FROM tm_work_delivery').fetchone()[0], 2)


class ReportAndChatTests(Base):
    def test_every_generated_item_follows_report_contract(self):
        self.prep_ready()
        for w in self.t.list_work(self.tok['director']):
            self.assertEqual(summary_errors(w['payload']['summary']), [], w['routine'])
        self.assertIn('more_than_three_points', summary_errors({'conclusion': 'x', 'points': [{'text': 'a'}] * 4}))
        s = summary('가' * 200, [{'text': 'b' * 500}] * 5)
        self.assertEqual(summary_errors(s), [])
        self.assertEqual(len(s['points']), 3)

    def test_home_is_conclusion_first_per_role(self):
        self.prep_ready()
        for role in ('director', 'coach', 'player'):
            home = self.t.home(self.tok[role])
            self.assertEqual(summary_errors(home['summary']), [], role)
        self.assertIn('검토 대기', self.t.home(self.tok['director'])['summary']['points'][0]['text'])

    def test_chat_uses_prepared_material_and_stays_private(self):
        d = self.tok['director']
        p = self.tok['player']
        before = self.wf.db.execute('SELECT COUNT(*) FROM tm_knowledge').fetchone()[0]
        none = self.t.chat(p, '경기 준비 자료 있어요?')
        self.assertEqual(none['answer_source'], 'none')
        w = self.prep_ready()['player']
        self.approve(w)
        self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        prepared = self.t.chat(p, '다음 경기 준비는?')
        self.assertEqual((prepared['answer_source'], prepared['work_id']), ('prepared_material', w['work_id']))
        skills = self.t.chat(p, '내 리시브 기록 알려줘')
        self.assertEqual(skills['answer_source'], 'skill_engine')
        self.assertNotIn('선수 B', json.dumps(skills, ensure_ascii=False))
        fwd = self.t.chat(p, '플로터 서브 받을 때 손 모양이 궁금해요', forward=True)
        self.assertIn('forwarded_work_id', fwd)
        self.assertEqual(self.t.get_work(d, fwd['forwarded_work_id'])['audience'], 'staff')
        self.assertEqual(len(self.t.chat_history(p)), 4)
        self.assertEqual(self.t.chat_history(self.tok['player2']), [])
        self.assertEqual(self.t.chat_history(d), [])
        self.assertEqual(self.wf.db.execute('SELECT COUNT(*) FROM tm_knowledge').fetchone()[0], before)  # chat never becomes knowledge
        staff = self.t.chat(d, '승인 대기 업무 뭐 있어?')
        self.assertEqual(staff['answer_source'], 'prepared_material')


class ContractV3Tests(unittest.TestCase):
    def ctx(self, **kw):
        base = {'team_id': 't', 'event_id': 'e', 'issue_id': 'i', 'issue_state': 'new', 'evidence_status': 'confirmed',
                'coach_profile': {'focus': 'serve reception', 'version': 1}, 'our_side': 'home',
                'evidence': [{'evidence_id': 'clip', 'team_id': 't', 'home': 12, 'away': 4}],
                'analytics': {'latest_contiguous_display_run': {'side': 'away', 'observed_transitions': 4}},
                'coach_preferences': [{'preference_id': 'p1', 'text': 'No tasks during our own runs.', 'source': 'rejection_lesson'}],
                'recipient': {'language': 'ko', 'coach_language': 'ko'}, 'context_hash': 'h'}
        base.update(kw)
        return base

    def decision(self, **kw):
        base = {'observed_issue_state': 'new', 'observed_evidence_status': 'confirmed', 'latest_run_side': 'opponent',
                'philosophy_bearing': 'supports_action', 'one_time_bearing': 'not_applicable', 'preference_checks': [{'ref': 'P1', 'bearing': 'not_applicable'}],
                'decision': 'action', 'reason': 'Opponent run on the display.', 'draft': 'Review serve reception footage; the score display cannot show technique.',
                'evidence_refs': ['E1'], 'stats_refs': [], 'coach_focus': 'serve reception', 'staff_roles': ['video_analyst'], 'applied_preference_refs': []}
        base.update(kw)
        return base

    def test_schema_puts_assessment_before_decision(self):
        _o, _c, a, s, p = scope(self.ctx())
        fields = list(response_schema(PHASE3_V3, a, s, p).model_fields)
        self.assertLess(fields.index('preference_checks'), fields.index('decision'))

    def test_consistent_assessment_passes_and_copies_are_checked(self):
        reads = {'get_observation': 1, 'get_coach_context': 1}
        self.assertEqual(verify(self.ctx(), self.decision(), reads)[0], [])
        self.assertIn('assessment_mismatch:issue_state', assessment_errors(self.ctx(), self.decision(observed_issue_state='resolved')))
        self.assertIn('assessment_mismatch:latest_run_side', assessment_errors(self.ctx(), self.decision(latest_run_side='our_team')))
        self.assertIn('preference_check_incomplete', assessment_errors(self.ctx(), self.decision(preference_checks=[])))
        self.assertIn('assessment_mismatch:one_time_bearing', assessment_errors(self.ctx(), self.decision(one_time_bearing='supports_action')))
        self.assertEqual(latest_run_side(self.ctx(our_side='away')), 'our_team')
        self.assertEqual(latest_run_side(self.ctx(our_side='unknown')), 'unknown')

    def test_action_against_own_assessment_fails_closed(self):
        bad = self.decision(preference_checks=[{'ref': 'P1', 'bearing': 'against_action'}])
        self.assertIn('action_contradicts_own_assessment', assessment_errors(self.ctx(), bad))
        override = self.decision(preference_checks=[{'ref': 'P1', 'bearing': 'against_action'}], one_time_bearing='supports_action')
        ctx = self.ctx(observation_notes='Today prepare a review anyway.')
        self.assertNotIn('action_contradicts_own_assessment', assessment_errors(ctx, override))
        quiet = self.decision(decision='silence', draft='', evidence_refs=[], coach_focus='', staff_roles=[], preference_checks=[{'ref': 'P1', 'bearing': 'against_action'}])
        self.assertEqual(assessment_errors(self.ctx(), quiet), [])


class SafeHoldTests(unittest.TestCase):
    def test_invalid_model_output_is_a_safe_hold_not_a_decision(self):
        from tests.test_phase2 import CLIP  # noqa: F401  (fixture path exists)
        from crewus.server import Application
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = Application(Path(tmp.name) / 'db.sqlite', Path(tmp.name) / 'w', mode='local', model=None, demo=True)
        invalid = lambda ctx, **kw: {'context_hash': ctx['context_hash'], 'decision': None, 'model_status': 'invalid', 'model': 'm',
                                     'validation_errors': ['unknown_evidence_ref'], 'trace': []}
        wf = Workflow(app.db)
        self.addCleanup(wf.close)
        token = wf.demo_login('director')
        with patch('crewus.decision.decide', side_effect=invalid):
            out = app.process_replay(wf, token)
        self.assertEqual(out['service_outcome'], 'safe_hold_model_validation_failed')
        issue = wf.get_issue(token, out['issue_id'])
        self.assertEqual((issue['agent_status'], issue['proposals'], issue['state']), ('model_failed_safe_hold', [], 'observed'))


if __name__ == '__main__':
    unittest.main()


class ReviewFindingRegressionTests(Base):
    """Defects found by the independent Phase 3 review, each reproduced before the fix."""

    def test_other_match_final_does_not_strand_an_approved_prep(self):
        d = self.tok['director']
        w = self.approve(self.prep_ready()['player'])
        now = self.t.clock(d)['now']
        m2 = self.t.schedule_match(d, '연습 상대', now + 3600)['match_id']
        self.t.set_match_status(d, m2, 'final')
        self.t.add_stats(self.tok['coach'], [{'player_id': 'player', 'match_id': m2, 'skill': 'reception', 'outcome': 'error', 'count': 6}])
        out = self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        w2 = self.t.get_work(d, w['work_id'])
        if out.get('regenerated') or w2['version'] != w['version']:
            w2 = self.approve(w2)
            self.assertTrue(self.t.deliver_work(d, w2['work_id'], w2['version'], w2['payload_hash'])['delivered'])
        else:
            self.assertTrue(out['delivered'])

    def test_new_match_after_cancel_or_reschedule_is_not_a_duplicate(self):
        d = self.tok['director']
        t0 = self.t.clock(d)['now'] + 86400 * 6
        a = self.t.schedule_match(d, 'Y', t0)
        self.t.cancel_match(d, a['match_id'], '사정')
        b = self.t.schedule_match(d, 'Y', t0)
        self.assertNotEqual(a['match_id'], b['match_id'])
        self.assertFalse(b['duplicate'])

    def test_reschedule_keeps_opponent_check_and_cancels_old_brief(self):
        d = self.tok['director']
        self.t.reschedule_match(d, 'demo-match-next', self.t.clock(d)['now'] + 86400 * 5)
        self.t.advance_clock(d, 24 * 6)
        works = self.t.list_work(d)
        self.assertEqual(len([w for w in works if w['routine'] == 'opponent_check']), 1)
        live_briefs = [w for w in works if w['routine'] == 'prematch_brief' and w['state'] != 'cancelled']
        self.assertEqual(len(live_briefs), 1)

    def test_conflict_history_kept_and_wording_fix_does_not_reopen(self):
        d, c, c2 = self.tok['director'], self.tok['coach'], self.tok['coach2']
        a = self.t.add_knowledge(c, kind='coaching_method', text='서브는 강하게', scope_type='position', scope_id='OH', topic='serve', stance='emphasize')
        b = self.t.add_knowledge(c2, kind='coaching_method', text='서브는 안전하게', scope_type='position', scope_id='OH', topic='serve', stance='avoid')
        cid = b['conflicts'][0]
        self.t.resolve_conflict(d, cid, 'both')
        self.t.update_knowledge(c, a['knowledge_id'], text='서브는 강하게 (오타 수정)')
        conflicts = self.t.list_knowledge(d)['conflicts']
        self.assertEqual([x['resolution'] for x in conflicts if x['conflict_id'] == cid], ['kept:both'])
        self.assertFalse(any(x['status'] == 'open' for x in conflicts))
        self.t.update_knowledge(c, a['knowledge_id'], topic='serve', stance='limit')  # a changed directive is re-evaluated
        self.t.archive_knowledge(c2, b['knowledge_id'])
        orphan = [w for w in self.t.list_work(d) if w['routine'] == 'knowledge_conflict' and w['state'] == 'draft']
        self.assertEqual(orphan, [])
        with self.assertRaises(ValueError):
            w = next(w for w in self.t.list_work(d) if w['routine'] == 'knowledge_conflict')
            self.t.review_work(d, w['work_id'], w['version'], w['payload_hash'], 'approved')

    def test_one_notice_per_delivered_version(self):
        d = self.tok['director']
        w = self.approve(self.prep_ready()['player3'])
        self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        for text in ('C 메모', 'B 메모 1', 'B 메모 2'):
            target = 'player3' if text.startswith('C') else 'player2'
            coach = self.tok['coach'] if target == 'player3' else self.tok['coach2']
            self.t.add_knowledge(coach, kind='player_note', text=text, scope_type='player', scope_id=target)
            self.t.run_due(d)
        notices = [x for x in self.t.list_work(d) if x['routine'] == 'prep_review' and x['player_id'] == 'player3']
        self.assertEqual(len(notices), 1)

    def test_coach_cannot_close_an_undelivered_player_item(self):
        w = self.approve(self.prep_ready()['player'])
        with self.assertRaises(ValueError):
            self.t.record_outcome(self.tok['coach'], w['work_id'], 'no_longer_needed', 'x')

    def test_rejected_plan_cancels_its_tasks(self):
        d = self.tok['director']
        self.prep_ready()
        self.t.advance_clock(d, 24)
        self.t.set_match_status(d, 'demo-match-next', 'final')
        self.t.run_due(d)
        plan = next(w for w in self.t.list_work(d) if w['routine'] == 'training_plan')
        plan = self.approve(plan)
        self.t.revoke_approval(d, plan['work_id'], plan['version'], plan['payload_hash'], '다시')
        tasks = [w for w in self.t.list_work(d) if w['routine'] == 'training_task']
        self.assertTrue(tasks)
        self.assertEqual({w['state'] for w in tasks}, {'cancelled'})

    def test_correction_cannot_create_a_second_active_line(self):
        rid = self.wf.db.execute("SELECT record_id FROM tm_stat WHERE player_id='player' AND match_id='demo-match-3' AND skill='reception' AND outcome='positive'").fetchone()[0]
        with self.assertRaises(ValueError):
            self.t.correct_stat(self.tok['coach'], rid, 5, '분류 오류', outcome='perfect')

    def test_double_submit_with_request_id_creates_one_item(self):
        c = self.tok['coach']
        now = self.t.clock(c)['now']
        a = self.t.add_training(c, now + 3600, now + 7200, '서브', request_id='req-train-01')
        b = self.t.add_training(c, now + 3600, now + 7200, '서브', request_id='req-train-01')
        self.assertEqual((a['session_id'], b['duplicate']), (b['session_id'], True))
        k1 = self.t.add_knowledge(c, kind='coaching_method', text='x', request_id='req-know-001')
        k2 = self.t.add_knowledge(c, kind='coaching_method', text='x', request_id='req-know-001')
        self.assertEqual(k1['knowledge_id'], k2['knowledge_id'])
        with self.assertRaises(ValueError):
            self.t.add_training(c, float('nan'), now, 'x')
