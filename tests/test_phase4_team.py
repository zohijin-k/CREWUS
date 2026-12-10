"""Phase 4 team layer: analysis-engine skill views, recalculation on record update, prepared home blocks,
training-result follow-up, same-position personalization record, chat from stored analysis.

Synthetic demo season only (crewus/demo_season.py). No language model is involved in any test here.
"""
import json
import unittest

from crewus.prep import compose_player_prep, select_focus
from crewus.report import summary_errors
from crewus.routines import ROUTINES, TRIGGERS
from crewus.skills import POSITIONS

from tests.test_phase3 import Base

BANNED = ('overall', 'rating', 'rank', '"score"', 'composite_', 'grade')


def metric(view, key):
    return next(m for m in view['metrics'] if m['metric'] == key)


class SkillAnalysisTests(Base):
    def test_report_carries_engine_facts_with_source_sample_basis_and_version(self):
        a = self.t.skill_report(self.tok['director'], 'player')['analysis']
        self.assertEqual([m['metric'] for m in a['metrics']], list(POSITIONS['OH']['metrics']))
        m = metric(a, 'reception_positive_rate')
        f = m['fact']
        self.assertEqual((f['fact'], f['status'], f['sample_size'], f['engine_version']), ('player_metric', 'measured', 75, 'analysis-v1'))
        self.assertTrue(f['basis'] and f['data_version'] and 'demo_fixture' in f['sources'])
        self.assertEqual(f['value']['total'], {'value': 0.5067, 'numerator': 38, 'denominator': 75})
        change = f['value']['change']['value']
        self.assertEqual((change['latest']['numerator'], change['latest']['denominator']), (9, 25))                 # this match
        self.assertEqual((change['previous_match']['delta_exact'], change['previous_match']['direction']), ('-1/5', 'worse'))   # vs the match before
        self.assertEqual((change['own_baseline']['numerator'], change['own_baseline']['denominator'], change['own_baseline']['delta_exact']), (29, 50, '-11/50'))   # vs own earlier record
        point = f['value']['series'][-1]
        self.assertEqual(len(point['evidence']['record_ids']), 5)                                                   # every graph point names its records
        self.assertIn('video of the counted actions (no video is linked to these matches)', f['unmeasured'])
        text = json.dumps(self.t.skill_report(self.tok['director'], 'player'))
        for banned in BANNED:
            self.assertNotIn(banned, text)

    def test_same_numbers_for_every_viewer_and_a_player_reads_only_their_own(self):
        views = [self.t.skill_report(self.tok[r], 'player' if r != 'player' else None)['analysis'] for r in ('director', 'coach', 'coach2', 'player')]
        facts = [[m['fact'] for m in v['metrics']] for v in views]
        self.assertTrue(all(f == facts[0] for f in facts))
        with self.assertRaises(PermissionError):
            self.t.skill_report(self.tok['player'], 'player2')
        with self.assertRaises(PermissionError):
            self.t.skills_version(self.tok['player'], 'player2')
        with self.assertRaises(PermissionError):
            self.t.squad_board(self.tok['player'])
        with self.assertRaises((PermissionError, KeyError)):
            self.t.skill_report(self.tok['other_director'], 'player')

    def test_same_position_reference_is_pooled_and_withheld_below_the_viewer_minimum(self):
        staff = metric(self.t.skill_report(self.tok['director'], 'player')['analysis'], 'reception_positive_rate')['reference']
        self.assertEqual((staff['status'], staff['value']['players'], staff['value']['total']), ('measured', 2, {'value': 0.563, 'numerator': 76, 'denominator': 135}))
        self.assertNotIn('player2', json.dumps(staff))                                 # pooled counts only, never another player's line
        own = self.t.skill_report(self.tok['player'])['analysis']
        ref = metric(own, 'reception_positive_rate')['reference']
        self.assertEqual((ref['status'], ref['value']['min_players'], 'total' in ref['value']), ('insufficient', 3, False))   # two OH players: the "group" would be one other athlete
        self.assertNotIn('선수 B', json.dumps(own, ensure_ascii=False))
        libero = metric(self.t.skill_report(self.tok['director'], 'player3')['analysis'], 'dig_success_rate')['reference']
        self.assertEqual(libero['status'], 'insufficient')

    def test_unmeasured_metric_is_shown_as_unmeasured_never_as_a_number(self):
        self.wf.db.execute("UPDATE tm_person SET position='MB' WHERE actor_id='player3'")
        a = self.t.skill_report(self.tok['director'], 'player3')['analysis']
        block = metric(a, 'block_point_rate')['fact']
        self.assertEqual((block['status'], block['sample_size'], block['value']['total']['value']), ('unmeasured', 0, None))
        self.assertTrue(all(p['status'] == 'unmeasured' and p['value'] is None for p in block['value']['series']))
        self.assertEqual(block['value']['change']['status'], 'unmeasured')


class RecalculationTests(Base):
    def test_open_graph_version_follows_the_same_position_reference_it_shows(self):
        d, c2, p = self.tok['director'], self.tok['coach2'], self.tok['player']
        staff0, mine0 = self.t.skills_version(d, 'player'), self.t.skills_version(p)
        self.assertNotEqual(staff0['view_version'], None)
        self.t.correct_stat(c2, 'demo-stat-0036', 9, '선수 B 기록 정정')                  # a same-position teammate's record, not this player's
        staff1, mine1 = self.t.skills_version(d, 'player'), self.t.skills_version(p)
        self.assertEqual(staff1['data_version'], staff0['data_version'])                  # this player's own records did not change
        self.assertNotEqual(staff1['view_version'], staff0['view_version'])               # the pooled reference line on the staff graph did
        # The player's graph shows no reference (two OH players: below the player minimum), so nothing on it changed
        # and a teammate's update is not signalled to them.
        self.assertEqual((mine1['data_version'], mine1['view_version']), (mine0['data_version'], mine0['view_version']))

    def test_record_update_changes_version_recalculates_the_graph_and_keeps_a_record(self):
        d, c, p = self.tok['director'], self.tok['coach'], self.tok['player']
        self.t.run_due(d)
        before = self.t.skill_report(d, 'player')['analysis']
        v0, other0 = self.t.skills_version(p)['data_version'], self.t.skills_version(d, 'player2')['data_version']
        self.assertEqual(v0, before['data_version'])
        self.assertTrue(self.t.skill_report(d, 'player')['analysis']['reused'])           # unchanged data: answered from the stored analysis
        fixed = self.t.correct_stat(c, 'demo-stat-0000', 10, '집계 누락 2건 반영')            # match 1 reception perfect 8 -> 10
        v1 = self.t.skills_version(p)['data_version']
        self.assertNotEqual(v1, v0)                                                        # the open graph sees the change at once
        self.assertEqual(self.t.skills_version(d, 'player2')['data_version'], other0)      # another player's version does not move
        ran = self.t.run_due(d)['ran']
        refresh = next(j for j in ran if j['routine'] == 'skill_refresh')['result']
        self.assertEqual(refresh['snapshots'], [{'player_id': 'player', 'data_version': v1, 'previous_version': v0, 'recalculated': True}])
        self.assertTrue(refresh['squad']['recalculated'])
        after = self.t.skill_report(d, 'player')['analysis']
        m0, m1 = metric(before, 'reception_positive_rate')['fact'], metric(after, 'reception_positive_rate')['fact']
        self.assertEqual((m0['value']['series'][0]['numerator'], m0['value']['series'][0]['denominator']), (15, 25))
        self.assertEqual((m1['value']['series'][0]['numerator'], m1['value']['series'][0]['denominator']), (17, 27))
        self.assertEqual(m1['value']['total'], {'value': 0.5195, 'numerator': 40, 'denominator': 77})
        self.assertIn(fixed['record_id'], m1['value']['series'][0]['evidence']['record_ids'])
        self.assertNotIn('demo-stat-0000', m1['value']['series'][0]['evidence']['record_ids'])   # the superseded line no longer counts
        self.assertNotEqual(m0['data_version'], m1['data_version'])
        history = after['recalculations']
        self.assertEqual([(h['data_version'], h['reason']) for h in history[:2]], [(v1, 'stats_updated'), (v0, 'on_demand')])
        rows = self.wf.db.execute('SELECT COUNT(*) FROM tm_analysis').fetchone()[0]
        self.assertEqual(self.t.run_due(d)['ran'], [])                                      # nothing left to do: no repeated recalculation
        self.t.skill_report(d, 'player')
        self.t.squad_board(d)
        self.assertEqual(self.wf.db.execute('SELECT COUNT(*) FROM tm_analysis').fetchone()[0], rows)

    def test_new_final_match_adds_a_graph_point_for_player_and_squad(self):
        d, c = self.tok['director'], self.tok['coach']
        self.t.run_due(d)
        squad0 = self.t.squad_board(d)
        self.t.set_match_status(d, 'demo-match-next', 'live')
        self.t.add_stats(c, [{'player_id': 'player', 'match_id': 'demo-match-next', 'skill': 'reception', 'outcome': o, 'count': n}
                             for o, n in (('perfect', 8), ('positive', 8), ('ok', 5), ('negative', 3), ('error', 1))])
        self.assertEqual(self.t.squad_board(d)['data_version'], squad0['data_version'])     # a match still in play is not in the season graph
        self.t.set_match_status(d, 'demo-match-next', 'final')
        self.t.run_due(d)
        f = metric(self.t.skill_report(d, 'player')['analysis'], 'reception_positive_rate')['fact']
        self.assertEqual(len(f['value']['series']), 4)
        change = f['value']['change']['value']
        self.assertEqual((change['latest']['match_id'], change['latest']['numerator'], change['latest']['denominator']), ('demo-match-next', 16, 25))
        self.assertEqual((change['previous_match']['direction'], change['own_baseline']['numerator'], change['own_baseline']['denominator']), ('better', 38, 75))
        squad1 = self.t.squad_board(d)
        self.assertNotEqual(squad1['data_version'], squad0['data_version'])
        team = metric(squad1, 'reception_positive_rate')['team']
        self.assertEqual(team['value']['series'][-1]['players'], 1)                         # only one player has records for the new match, and the line says so
        self.assertEqual(len(squad1['matches']), 4)

    def test_match_video_is_linked_to_graph_points_as_evidence(self):
        d = self.tok['director']
        v0 = self.t.skills_version(d, 'player')['data_version']
        video = self.t.register_video(d, '상대 C전 전체 영상', 'synthetic', '자체 제작 합성 영상', match_id='demo-match-3')
        self.assertNotEqual(self.t.skills_version(d, 'player')['data_version'], v0)
        f = metric(self.t.skill_report(d, 'player')['analysis'], 'reception_positive_rate')['fact']
        self.assertEqual([v['video_id'] for v in f['value']['series'][-1]['evidence']['videos']], [video['video_id']])
        self.assertEqual(f['value']['series'][0]['evidence']['videos'], [])
        self.assertFalse(any('no video is linked' in u for u in f['unmeasured']))


class SquadBoardTests(Base):
    def test_squad_graph_is_pooled_lines_plus_each_players_own_line_never_a_ranking(self):
        board = self.t.squad_board(self.tok['coach'])
        eff = metric(board, 'attack_efficiency')
        self.assertEqual(eff['team']['value']['total'], {'value': 0.2574, 'numerator': 35, 'denominator': 136})
        self.assertEqual(eff['team']['value']['players_with_records'], 2)
        self.assertEqual([p['player_id'] for p in eff['players']], ['player', 'player2'])     # id order, not value order
        self.assertEqual(eff['positions']['OH']['status'], 'measured')
        rec = metric(board, 'reception_positive_rate')
        self.assertEqual([p['player_id'] for p in rec['players']], ['player', 'player2', 'player3'])
        self.assertEqual((rec['positions']['L']['status'], 'total' in rec['positions']['L']['value']), ('insufficient', False))   # one libero: no "group" line
        self.assertEqual(metric(board, 'block_point_rate')['team']['status'], 'unmeasured')
        text = json.dumps(board)
        for banned in BANNED:
            self.assertNotIn(banned, text)
        for m in board['metrics']:
            self.assertTrue(m['team']['basis'] and m['team']['data_version'])
            for row in m['players']:
                self.assertNotIn('evidence', json.dumps(row['series']))
        self.assertTrue(self.t.squad_board(self.tok['director'])['reused'])


class HomeTests(Base):
    def test_staff_home_has_prepared_briefing_and_squad_graph(self):
        d = self.tok['director']
        home = self.t.home(d)
        self.assertEqual((home['briefing']['status'], home['briefing']['opponent']), ('scheduled', '상대 D'))    # not due yet: home says when it will be ready
        self.assertEqual((home['graph']['scope'], home['graph']['metric'], home['graph']['reason']), ('squad', 'attack_efficiency', 'largest_team_decline'))
        self.assertEqual(len(home['graph']['team']['value']['series']), 3)
        self.prep_ready()
        ready = self.t.home(d)['briefing']
        self.assertEqual((ready['status'], ready['state']), ('ready', 'draft'))
        self.assertEqual(summary_errors(ready['summary']), [])
        oh = next(g for g in ready['personalization'] if g['position'] == 'OH')
        self.assertTrue(oh['compared'] and oh['all_different'])
        self.assertEqual(self.t.home(self.tok['coach'])['briefing']['work_id'], ready['work_id'])

    def test_player_home_has_own_graph_and_only_approved_delivered_briefing(self):
        d, p = self.tok['director'], self.tok['player']
        home = self.t.home(p)
        self.assertEqual(home['briefing']['status'], 'waiting_for_approval')
        g = home['graph']
        self.assertEqual((g['scope'], g['metric'], g['reason'], g['fact']['fact']), ('player', 'reception_positive_rate', 'focus_metric', 'player_metric'))
        self.assertEqual(g['reference']['status'], 'insufficient')
        w = self.prep_ready()['player']
        self.assertEqual(self.t.home(p)['briefing']['status'], 'waiting_for_approval')       # a draft is not shown to the player
        self.approve(w)
        self.assertEqual(self.t.home(p)['briefing']['status'], 'waiting_for_approval')       # approved but not delivered
        self.t.deliver_work(d, w['work_id'], w['version'], w['payload_hash'])
        ready = self.t.home(p)['briefing']
        self.assertEqual((ready['status'], ready['work_id'], ready['acknowledged']), ('ready', w['work_id'], False))
        text = json.dumps(self.t.home(p), ensure_ascii=False)
        self.assertNotIn('선수 B', text)
        self.assertNotIn('knowledge:', text)
        self.assertEqual(self.t.home(self.tok['player3'])['graph']['reason'], 'first_measured')


class OutcomeFollowupTests(Base):
    def to_training_task(self, player='player'):
        d, c = self.tok['director'], self.tok['coach']
        self.prep_ready()
        self.t.set_match_status(d, 'demo-match-next', 'live')
        self.t.set_match_status(d, 'demo-match-next', 'final')
        self.t.add_stats(d, [{'player_id': 'player', 'match_id': 'demo-match-next', 'skill': 'reception', 'outcome': o, 'count': n}
                             for o, n in (('perfect', 5), ('positive', 6), ('ok', 6), ('negative', 5), ('error', 3))] +
                         [{'player_id': 'player2', 'match_id': 'demo-match-next', 'skill': 'attack', 'outcome': o, 'count': n}
                          for o, n in (('kill', 7), ('in_play', 8), ('error', 5), ('blocked', 4))])
        self.t.run_due(d)
        plan = next(w for w in self.t.list_work(d) if w['routine'] == 'training_plan')
        self.approve(plan)
        task = next(w for w in self.t.list_work(d) if w['routine'] == 'training_task' and w['player_id'] == player)
        if task['payload'].get('interpreter'):                       # delivery to a player in another language needs the director's translation first
            self.t.revise_work(d, task['work_id'], task['version'], task['payload_hash'], translation='Next training task: attack efficiency block.', reason='번역 추가')
            task = self.t.get_work(d, task['work_id'])
        self.approve(task)
        self.t.deliver_work(d, task['work_id'], task['version'], task['payload_hash'])
        now = self.t.clock(d)['now']
        nxt = self.t.schedule_match(d, '상대 E', now + 3 * 86400)
        self.t.run_due(d)
        self.t.advance_clock(d, 49)
        return task, nxt['match_id']

    def prep_for(self, match_id, player):
        return next(w for w in self.t.list_work(self.tok['director']) if w['routine'] == 'player_prep' and w['match_id'] == match_id and w['player_id'] == player)

    def test_routine_is_defined_once_in_the_player_management_domain(self):
        self.assertEqual(ROUTINES['outcome_followup'][0], 'player_management')
        self.assertEqual(TRIGGERS['work_outcome_recorded'], [('outcome_followup', 'now', 0)])

    def test_unfinished_training_result_creates_one_followup_and_changes_the_next_prep(self):
        d, c2 = self.tok['director'], self.tok['coach2']
        task, match_id = self.to_training_task('player2')
        before = self.prep_for(match_id, 'player2')
        self.assertNotIn('지난 훈련 과제', before['payload']['summary']['points'][0]['text'])
        self.t.record_outcome(c2, task['work_id'], 'not_done', '블로커 손 보기 반복이 부족했음')
        ran = self.t.run_due(d)['ran']
        result = next(j for j in ran if j['routine'] == 'outcome_followup')['result']
        self.assertTrue(result['created'])
        self.assertIn(before['work_id'], result['regenerated'])
        follow = self.t.get_work(d, result['work_id'])
        self.assertEqual((follow['audience'], follow['state'], follow['player_id'], follow['domain']), ('staff', 'draft', 'player2', 'player_management'))
        self.assertEqual(summary_errors(follow['payload']['summary']), [])
        self.assertIn('미완료', follow['payload']['summary']['conclusion'])
        after = self.prep_for(match_id, 'player2')
        self.assertEqual((after['version'], after['state']), (before['version'] + 1, 'draft'))        # a new draft; it still needs approval
        self.assertEqual(after['payload']['focus'], {'metric': 'attack_efficiency', 'reason': 'unfinished_training_task', 'skill': '공격'})
        self.assertTrue(after['payload']['summary']['points'][0]['text'].startswith('지난 훈련 과제 미완료 · '))
        self.assertIn(f"work:{task['work_id']}", after['payload']['summary']['points'][0]['refs'])
        self.assertIn({'layer': 'training_outcome', 'ref': f"work:{task['work_id']}", 'outcome': 'not_done'}, after['payload']['details']['synthesis'])
        other = self.prep_for(match_id, 'player')
        self.assertNotIn('지난 훈련 과제', json.dumps(other['payload'], ensure_ascii=False))            # another player's result never leaks into this prep
        row = next(p for p in self.t.roster(d)['players'] if p['actor_id'] == 'player2')
        self.assertEqual((row['focus_metric'], row['focus_reason']), ('attack_efficiency', 'unfinished_training_task'))   # the roster uses the same focus rule as the prep
        works = len(self.t.list_work(d))
        self.assertEqual(self.t.run_due(d)['ran'], [])
        self.assertEqual(len(self.t.list_work(d)), works)                                            # no repeat
        timeline = self.t.match_timeline(d, 'demo-match-next')
        self.assertIn('work_outcome_recorded', [s.get('kind') for s in timeline['steps']])
        self.assertIn('outcome_followup', [s.get('routine') for s in timeline['steps']])
        covered = {x['domain'] for x in timeline['domains'] if x['work_items']}
        self.assertTrue({'match_prep', 'live_support', 'post_match', 'training', 'player_management'} <= covered, covered)

    def test_finished_result_adds_no_staff_work_but_is_carried_into_the_next_prep(self):
        d, c = self.tok['director'], self.tok['coach']
        task, match_id = self.to_training_task('player')
        works = len(self.t.list_work(d))
        self.t.record_outcome(c, task['work_id'], 'done', '첫 발 반응 개선 확인')
        result = next(j for j in self.t.run_due(d)['ran'] if j['routine'] == 'outcome_followup')['result']
        self.assertNotIn('work_id', result)
        self.assertEqual(len(self.t.list_work(d)), works)
        prep = self.prep_for(match_id, 'player')
        self.assertEqual(prep['payload']['focus']['reason'], 'approved_goal')                         # the director-approved goal still decides the focus
        self.assertTrue(prep['payload']['summary']['points'][0]['text'].startswith('지난 훈련 과제 완료 · 목표 · '))
        self.assertEqual(summary_errors(prep['payload']['summary']), [])
        delivered = self.t.player_view(prep['payload'])
        self.assertNotIn('첫 발 반응 개선 확인', json.dumps(delivered, ensure_ascii=False))           # the coach's note stays with staff

    def test_result_on_another_metric_does_not_discard_an_approved_prep(self):
        d, c2 = self.tok['director'], self.tok['coach2']
        task, match_id = self.to_training_task('player2')
        task_metric = task['payload']['details']['metric']
        other_metric = next(m for m in POSITIONS['OH']['metrics'] if m != task_metric)
        self.t.propose_goal(d, 'player2', '다른 지표에 집중', other_metric)             # an approved goal now decides the focus
        self.t.run_due(d)
        prep = self.prep_for(match_id, 'player2')
        self.assertEqual(prep['payload']['focus']['metric'], other_metric)
        self.approve(prep)
        approved = self.prep_for(match_id, 'player2')
        self.t.record_outcome(c2, task['work_id'], 'done', '과제 완료')
        result = next(j for j in self.t.run_due(d)['ran'] if j['routine'] == 'outcome_followup')['result']
        self.assertEqual(result['regenerated'], [])                                    # the result does not shape this prep: nothing changed
        after = self.prep_for(match_id, 'player2')
        self.assertEqual((after['state'], after['version'], after['payload_hash']), ('approved', approved['version'], approved['payload_hash']))
        self.assertIsNone(after['payload']['details']['training_carry'])

    def test_focus_order_goal_then_unfinished_task_then_decline(self):
        def m(key, direction, delta):
            return {'metric': key, 'change': {'status': 'compared', 'direction': direction, 'small_sample': False, 'delta': delta}}
        report = {'metrics': [m('attack_efficiency', 'worse', -0.3), m('serve_error_rate', 'flat', 0.0), m('reception_positive_rate', 'worse', -0.1)]}
        carry = {'work_id': 'w', 'metric': 'serve_error_rate', 'outcome': 'partly_done'}
        goal = {'status': 'approved', 'metric': 'reception_positive_rate', 'goal_id': 'g', 'version': 1, 'text': 't'}
        self.assertEqual(select_focus(report, [goal], carry)[:2], ('reception_positive_rate', 'approved_goal'))
        self.assertEqual(select_focus(report, [], carry)[:2], ('serve_error_rate', 'unfinished_training_task'))
        self.assertEqual(select_focus(report, [], {**carry, 'outcome': 'done'})[:2], ('attack_efficiency', 'largest_measured_decline'))
        self.assertEqual(select_focus(report, [], {**carry, 'metric': 'dig_success_rate'})[:2], ('attack_efficiency', 'largest_measured_decline'))
        self.assertEqual(select_focus(report, [])[:2], ('attack_efficiency', 'largest_measured_decline'))


class PersonalizationTests(Base):
    def test_same_position_players_get_different_material_from_director_and_coach_sources(self):
        preps = self.prep_ready()
        a, b = preps['player']['payload'], preps['player2']['payload']
        self.assertNotEqual([p['text'] for p in a['summary']['points']], [p['text'] for p in b['summary']['points']])
        for payload in (a, b):
            layers = [s['layer'] for s in payload['details']['synthesis']]
            self.assertIn('record', layers)
            self.assertIn('coach', layers)
            self.assertIn('director', layers)
            self.assertEqual(len(payload['details']['synthesis']) >= len(payload['summary']['points']), True)
        self.assertIn('goal', [s['layer'] for s in a['details']['synthesis']])
        self.assertNotIn('goal', [s['layer'] for s in b['details']['synthesis']])
        brief = next(w for w in self.t.list_work(self.tok['director']) if w['routine'] == 'prematch_brief')
        groups = {g['position']: g for g in brief['payload']['details']['personalization']}
        self.assertEqual((groups['OH']['compared'], groups['OH']['all_different'], groups['L']['compared']), (True, True, False))
        self.assertEqual([p['focus_metric'] for p in groups['OH']['players']], ['reception_positive_rate', 'attack_efficiency'])

    def test_free_slot_lets_both_director_and_coach_speak(self):
        def k(kid, role, kind, scope, sid, topic, text):
            return {'knowledge_id': kid, 'version': 1, 'author_id': role, 'author_role': role, 'kind': kind, 'scope_type': scope, 'scope_id': sid, 'topic': topic,
                    'text': text, 'persistence': 'standing', 'visibility': 'team_staff', 'status': 'active', 'updated_at': 1.0}
        report = {'position': 'OH', 'position_ko': '아웃사이드 히터', 'usage_policy': 'x', 'metrics': []}
        common = dict(player={'actor_id': 'p', 'position': 'OH', 'language': 'ko'}, match={'match_id': 'm', 'opponent': '상대'}, report=report, goals=[],
                      assigned_coaches={'coach'}, names={'director': '감독', 'coach': '코치'}, excluded_conflicts=0, coach_language='ko')
        both = compose_player_prep(knowledge=[k('k1', 'director', 'philosophy', 'team', 'team', None, '첫 패스 안정이 먼저다.'),
                                              k('k2', 'coach', 'coaching_method', 'position', 'OH', None, '첫 발을 공 쪽으로 뗀다.')], **common)
        self.assertEqual([p['text'] for p in both['summary']['points']], ['코치: 첫 발을 공 쪽으로 뗀다.', '감독: 첫 패스 안정이 먼저다.'])
        self.assertEqual([s['layer'] for s in both['details']['synthesis']], ['coach', 'director'])
        one = compose_player_prep(knowledge=[k('k2', 'coach', 'coaching_method', 'position', 'OH', None, '첫 발을 공 쪽으로 뗀다.')], **common)
        self.assertEqual(len(one['summary']['points']), 1)


class ChatTests(Base):
    def test_skill_question_is_answered_from_the_stored_analysis_and_a_repeat_adds_nothing(self):
        p, d = self.tok['player'], self.tok['director']
        first = self.t.chat(p, '내 리시브 기록 알려줘')
        self.assertEqual((first['answer_source'], first['analysis']['engine_version']), ('skill_engine', 'analysis-v1'))
        self.assertTrue(first['summary']['points'][0]['text'].startswith('리시브 효율(정확+양호): 최근 경기 36.0% (9/25) · 지난 경기 대비 −20.0%p · 내 이전 기록 58.0% 대비 −22.0%p'))
        self.assertLessEqual(len(first['summary']['points']), 3)
        rows = self.wf.db.execute('SELECT COUNT(*) FROM tm_analysis').fetchone()[0]
        again = self.t.chat(p, '내 리시브 기록 알려줘')
        self.assertEqual((again['chat_id'], again['repeated'], again['analysis']['reused']), (first['chat_id'], True, True))
        self.assertEqual(len(self.t.chat_history(p)), 1)
        self.assertEqual(self.wf.db.execute('SELECT COUNT(*) FROM tm_analysis').fetchone()[0], rows)   # no second analysis
        self.t.correct_stat(d, 'demo-stat-0000', 10, '집계 누락 반영')
        changed = self.t.chat(p, '내 리시브 기록 알려줘')
        self.assertNotEqual(changed['analysis']['data_version'], first['analysis']['data_version'])     # new data: a new answer row
        self.assertEqual(len(self.t.chat_history(p)), 2)
        self.assertNotIn('선수 B', json.dumps(changed, ensure_ascii=False))

    def test_staff_skill_question_uses_squad_analysis_until_a_review_is_prepared(self):
        answer = self.t.chat(self.tok['director'], '팀 기량 지표 어때?')
        self.assertEqual(answer['answer_source'], 'analysis_engine')
        self.assertTrue(answer['summary']['points'][0]['text'].startswith('팀 공격 효율: 최근 경기 10.9% (5/46)'))   # the largest measured decline comes first
        self.assertEqual(summary_errors(answer['summary']), [])

    def test_forwarded_question_is_not_created_twice_while_it_is_open(self):
        p, d = self.tok['player'], self.tok['director']
        q = '플로터 서브 받을 때 손 모양이 궁금해요'
        one = self.t.chat(p, q, forward=True)
        two = self.t.chat(p, q, forward=True)
        self.assertEqual((two['forwarded_work_id'], two['forward_reused']), (one['forwarded_work_id'], True))
        self.assertEqual(len([w for w in self.t.list_work(d) if w['routine'] == 'player_question']), 1)
        w = self.t.get_work(d, one['forwarded_work_id'])
        self.t.review_work(d, w['work_id'], w['version'], w['payload_hash'], 'cancelled', '답변함')
        three = self.t.chat(p, q, forward=True)
        self.assertNotEqual(three['forwarded_work_id'], one['forwarded_work_id'])                    # closed question: asking again is new work
        self.assertEqual(len([w for w in self.t.list_work(d) if w['routine'] == 'player_question']), 2)


if __name__ == '__main__':
    unittest.main()


from tests import test_server  # noqa: E402


class Phase4HTTP(test_server.HTTPIntegration):
    """Phase 4 routes over real HTTP: role permissions, live version, approval-only delivery (deterministic routines, no model)."""
    test_auth_shell_and_team_isolation = None
    test_replay_issue_proposal_approval_delivery = None

    def test_role_permissions_live_version_and_prepared_home(self):
        d, c, p, p2, other = (self.login(r) for r in ('director', 'coach', 'player', 'player2', 'other_director'))
        self.assertEqual(self.request('/api/squad', cookie=p)[0], 403)                       # the squad graph is staff only
        self.assertEqual(self.request('/api/skills-version/player2', cookie=p)[0], 403)
        self.assertEqual(self.request('/api/skills/player', cookie=p2)[0], 403)
        self.assertNotEqual(self.request('/api/skills/player', cookie=other)[0], 200)        # another team sees nothing
        self.assertEqual(self.request('/api/squad')[0], 401)
        status, squad, _ = self.request('/api/squad', cookie=c)
        self.assertEqual((status, len(squad['metrics'])), (200, 9))
        self.assertEqual(self.request('/api/squad', cookie=other)[1]['metrics'][0]['players'], [])
        v0 = self.request('/api/skills-version', cookie=p)[1]
        self.assertEqual((v0['scope'], v0['player_id']), ('player', 'player'))
        status, _body, _ = self.request('/api/stats/correct', {'record_id': 'demo-stat-0000', 'count': 10, 'reason': '집계 누락'}, cookie=p, origin=f'http://127.0.0.1:{self.port}')
        self.assertEqual(status, 403)                                                         # a player cannot change records
        status, _body, _ = self.request('/api/stats/correct', {'record_id': 'demo-stat-0000', 'count': 10, 'reason': '집계 누락'}, cookie=c, origin=f'http://127.0.0.1:{self.port}')
        self.assertEqual(status, 200)
        self.assertNotEqual(self.request('/api/skills-version', cookie=p)[1]['data_version'], v0['data_version'])
        home = self.request('/api/home', cookie=p)[1]
        self.assertEqual((home['briefing']['status'], home['graph']['fact']['value']['total']['numerator']), ('waiting_for_approval', 40))
        staff_home = self.request('/api/home', cookie=d)[1]
        self.assertEqual((staff_home['briefing']['status'], staff_home['graph']['scope']), ('scheduled', 'squad'))
        self.assertEqual(self.request('/api/clock/advance', {'hours': 48}, cookie=d, origin=f'http://127.0.0.1:{self.port}')[0], 200)
        self.assertEqual(self.request('/api/home', cookie=d)[1]['briefing']['status'], 'ready')
        self.assertEqual(self.request('/api/home', cookie=p)[1]['briefing']['status'], 'waiting_for_approval')   # prepared, but nothing reaches the player unapproved
        work = self.request('/api/work', cookie=d)[1]
        prep = next(w for w in work if w['routine'] == 'player_prep' and w['player_id'] == 'player')
        base = {'work_id': prep['work_id'], 'version': prep['version'], 'payload_hash': prep['payload_hash']}
        origin = f'http://127.0.0.1:{self.port}'
        self.assertEqual(self.request('/api/work/review', {**base, 'decision': 'approved'}, cookie=c, origin=origin)[0], 403)   # only the director approves
        self.assertNotEqual(self.request('/api/work/deliver', base, cookie=d, origin=origin)[0], 200)                         # not approved: no delivery
        self.assertEqual(self.request('/api/work/review', {**base, 'decision': 'approved'}, cookie=d, origin=origin)[0], 200)
        self.assertEqual(self.request('/api/work/deliver', base, cookie=d, origin=origin)[0], 200)
        self.assertEqual(self.request('/api/home', cookie=p)[1]['briefing']['status'], 'ready')
        self.assertEqual(self.request('/api/home', cookie=p2)[1]['briefing']['status'], 'waiting_for_approval')
