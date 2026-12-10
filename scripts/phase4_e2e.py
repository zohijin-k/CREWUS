"""Phase 4 vertical slice over real HTTP (loopback demo server, synthetic demo season, virtual clock).

Checks, with the server as a black box:
  A  analysis engine accuracy: API figures against an independent recount of the raw demo lines;
  B  graph recalculation when a record is corrected (version, recalculation record, values);
  C  proactive routines run on their own and never repeat (re-run, double submit, restart);
  D  director + coach knowledge gives same-position players different preparation;
  E  role permissions and approval before any delivery;
  F  one connected record: match prep -> post-match -> training -> result -> next preparation;
  G  latency per route. No language model is called; API cost is 0.
Deterministic routines only. Writes a JSON record; prints a short summary.
"""
from __future__ import annotations

import argparse
import http.client
import json
import statistics
import sys
import tempfile
import threading
import time
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.demo_season import _LINES  # noqa: E402  (raw synthetic counts; the oracle below never touches crewus.analysis or crewus.skills)
from crewus.server import Application, build_server  # noqa: E402

ORACLE = {  # metric -> (skill, numerator weights) written out again here, independently of the engine
    'reception_positive_rate': ('reception', {'perfect': 1, 'positive': 1}),
    'reception_error_rate': ('reception', {'error': 1}),
    'attack_kill_rate': ('attack', {'kill': 1}),
    'attack_efficiency': ('attack', {'kill': 1, 'error': -1, 'blocked': -1}),
    'serve_error_rate': ('serve', {'error': 1}),
    'reception_perfect_rate': ('reception', {'perfect': 1}),
    'dig_success_rate': ('dig', {'success': 1}),
}
POSITION_METRICS = {'player': ('reception_positive_rate', 'reception_error_rate', 'attack_kill_rate', 'attack_efficiency', 'serve_error_rate'),
                    'player2': ('reception_positive_rate', 'reception_error_rate', 'attack_kill_rate', 'attack_efficiency', 'serve_error_rate'),
                    'player3': ('reception_perfect_rate', 'reception_positive_rate', 'reception_error_rate', 'dig_success_rate')}


def recount(players, metric, matches):
    skill, weights = ORACLE[metric]
    num = den = 0
    for p in players:
        for m in matches:
            line = _LINES.get(p, {}).get(m, {}).get(skill, {})
            den += sum(line.values())
            num += sum(weights.get(o, 0) * n for o, n in line.items())
    return num, den


class Client:
    def __init__(self, port):
        self.port, self.calls = port, []

    def req(self, path, body=None, cookie=None):
        started = time.perf_counter()
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=60)
        headers = {'Cookie': cookie} if cookie else {}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers)
        res = conn.getresponse()
        data = json.loads(res.read() or b'null')
        cookie_out = res.getheader('Set-Cookie')
        conn.close()
        route = '/'.join('*' if any(ch.isdigit() for ch in part) or part.startswith(('player', 'demo-')) else part for part in path.split('/'))
        self.calls.append({'route': ('GET ' if body is None else 'POST ') + route, 'status': res.status, 'ms': round((time.perf_counter() - started) * 1000, 2)})
        return res.status, data, cookie_out

    def login(self, role):
        return self.req('/api/demo-login', {'role': role})[2].split(';')[0]


def metric_of(report, key):
    return next(m for m in report['analysis']['metrics'] if m['metric'] == key)['fact']


def run(db: Path, work: Path):
    app = Application(db, work, mode='local', model=None, demo=True)
    server = build_server(app, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    c = Client(server.server_port)
    checks, notes = {}, {}
    matches = ['demo-match-1', 'demo-match-2', 'demo-match-3']
    try:
        d, coach, coach2, p, p2, p3, other = (c.login(r) for r in ('director', 'coach', 'coach2', 'player', 'player2', 'player3', 'other_director'))

        # ---- A. analysis accuracy against an independent recount
        mismatches, compared = [], 0
        for pid, cookie in (('player', p), ('player2', p2), ('player3', p3)):
            report = c.req('/api/skills', cookie=cookie)[1]
            for key in POSITION_METRICS[pid]:
                f = metric_of(report, key)
                want = recount([pid], key, matches)
                got = (f['value']['total']['numerator'], f['value']['total']['denominator'])
                per_match = [(pt['numerator'], pt['denominator']) for pt in f['value']['series']]
                want_match = [recount([pid], key, [m]) for m in matches]
                ch = f['value']['change']['value']
                base = recount([pid], key, matches[:2])
                latest, prev = recount([pid], key, matches[2:]), recount([pid], key, matches[1:2])
                want_delta = (str(Fraction(*latest) - Fraction(*prev)), str(Fraction(*latest) - Fraction(*base)))
                got_delta = (str(Fraction(ch['previous_match']['delta_exact'])), str(Fraction(ch['own_baseline']['delta_exact'])))
                compared += 1
                if got != want or per_match != want_match or got_delta != want_delta or not (f['basis'] and f['sources'] and f['data_version'] and f['sample_size'] == want[1]):
                    mismatches.append({'player': pid, 'metric': key, 'got': [got, per_match, got_delta], 'want': [want, want_match, want_delta]})
        squad = c.req('/api/squad', cookie=d)[1]
        for m in squad['metrics']:
            if m['metric'] in ORACLE:
                want = recount(['player', 'player2', 'player3'], m['metric'], matches)
                got = (m['team']['value']['total']['numerator'], m['team']['value']['total']['denominator'])
                compared += 1
                if got != want:
                    mismatches.append({'squad': m['metric'], 'got': got, 'want': want})
        checks['A_analysis_matches_independent_recount'] = not mismatches and compared == 21
        notes['A'] = {'figures_compared': compared, 'mismatches': mismatches}
        text = json.dumps(squad)
        checks['A_no_composite_or_ranking_fields'] = not any(w in text for w in ('overall', 'rank', 'rating', '"score"'))
        checks['A_unmeasured_stays_unmeasured'] = next(m for m in squad['metrics'] if m['metric'] == 'block_point_rate')['team']['value']['total']['value'] is None

        # ---- E. permissions (read side)
        checks['E_player_cannot_read_another_player'] = c.req('/api/skills/player2', cookie=p)[0] == 403
        checks['E_player_cannot_open_squad_graph'] = c.req('/api/squad', cookie=p)[0] == 403
        checks['E_other_team_sees_no_player'] = c.req('/api/skills/player', cookie=other)[0] != 200
        checks['E_player_cannot_change_records'] = c.req('/api/stats/correct', {'record_id': 'demo-stat-0000', 'count': 9, 'reason': 'x'}, p)[0] == 403
        checks['E_coach_cannot_change_unassigned_player'] = c.req('/api/stats/correct', {'record_id': 'demo-stat-0036', 'count': 9, 'reason': 'x'}, coach)[0] == 403
        ref = next(m for m in c.req('/api/skills', cookie=p)[1]['analysis']['metrics'] if m['metric'] == 'reception_positive_rate')['reference']
        checks['E_player_never_gets_a_two_person_group_line'] = ref['status'] == 'insufficient' and 'total' not in ref['value']

        # ---- B. recalculation on record update
        c.req('/api/routines/run', {}, d)
        v0 = c.req('/api/skills-version', cookie=p)[1]['data_version']
        other0 = c.req('/api/skills-version/player2', cookie=d)[1]['data_version']
        rows0 = len(c.req('/api/skills', cookie=p)[1]['analysis']['recalculations'])
        c.req('/api/stats/correct', {'record_id': 'demo-stat-0000', 'count': 10, 'reason': '집계 누락 2건 반영'}, coach)
        v1 = c.req('/api/skills-version', cookie=p)[1]['data_version']
        ran = c.req('/api/routines/run', {}, d)[1]['ran']
        refresh = next((j['result'] for j in ran if j['routine'] == 'skill_refresh'), {})
        after = c.req('/api/skills', cookie=p)[1]
        f = metric_of(after, 'reception_positive_rate')
        checks['B_version_changes_at_once'] = v1 != v0
        checks['B_other_player_version_unchanged'] = c.req('/api/skills-version/player2', cookie=d)[1]['data_version'] == other0
        checks['B_routine_recorded_the_recalculation'] = refresh.get('snapshots') == [{'player_id': 'player', 'data_version': v1, 'previous_version': v0, 'recalculated': True}]
        checks['B_graph_values_recalculated'] = (f['value']['series'][0]['numerator'], f['value']['series'][0]['denominator'], f['value']['total']['numerator'], f['value']['total']['denominator']) == (17, 27, 40, 77)
        checks['B_recalculation_record_kept'] = [h['data_version'] for h in after['analysis']['recalculations'][:2]] == [v1, v0] and len(after['analysis']['recalculations']) == rows0 + 1
        checks['B_same_version_not_recomputed'] = c.req('/api/skills', cookie=p)[1]['analysis']['reused'] is True and c.req('/api/routines/run', {}, d)[1]['ran'] == []

        # ---- C. proactive execution and dedupe; D. personalization
        home0 = c.req('/api/home', cookie=d)[1]
        checks['C_briefing_announced_before_it_is_due'] = home0['briefing']['status'] == 'scheduled'
        c.req('/api/clock/advance', {'hours': 48}, d)
        items = c.req('/api/work', cookie=d)[1]
        routines = sorted({w['routine'] for w in items})
        checks['C_routines_ran_without_a_request'] = {'opponent_check', 'player_prep', 'prematch_brief'} <= set(routines)
        count = len(items)
        c.req('/api/routines/run', {}, d)
        c.req('/api/routines/run', {}, d)
        checks['C_rerun_creates_nothing'] = len(c.req('/api/work', cookie=d)[1]) == count
        now = c.req('/api/clock', cookie=d)[1]['now']
        first = c.req('/api/matches', {'opponent': '상대 E', 'starts_at': now + 6 * 86400, 'request_id': 'e2e-request-0001'}, d)[1]
        second = c.req('/api/matches', {'opponent': '상대 E', 'starts_at': now + 6 * 86400, 'request_id': 'e2e-request-0001'}, d)[1]
        checks['C_double_submit_is_one_match'] = second.get('duplicate') is True and second['match_id'] == first['match_id']
        brief = c.req('/api/home', cookie=d)[1]['briefing']
        checks['C_briefing_ready_on_home'] = brief['status'] == 'ready' and len(brief['summary']['points']) <= 3
        oh = next(g for g in brief['personalization'] if g['position'] == 'OH')
        preps = {w['player_id']: w for w in items if w['routine'] == 'player_prep' and w['match_id'] == 'demo-match-next'}
        checks['D_same_position_material_differs'] = oh['compared'] and oh['all_different'] and \
            [x['text'] for x in preps['player']['payload']['summary']['points']] != [x['text'] for x in preps['player2']['payload']['summary']['points']]
        layers = {pid: sorted({s['layer'] for s in preps[pid]['payload']['details']['synthesis']}) for pid in ('player', 'player2')}
        checks['D_director_and_coach_sources_both_used'] = all({'director', 'coach', 'record'} <= set(v) for v in layers.values())
        checks['D_private_note_never_used'] = '개인 면담 메모' not in json.dumps(items, ensure_ascii=False)
        notes['D'] = {'sources': layers, 'focus': {x['player_id']: x['focus_metric'] for x in oh['players']}}

        # ---- E. approval before delivery
        prep = preps['player']
        base = {k: prep[k] for k in ('work_id', 'version', 'payload_hash')}
        checks['E_player_home_shows_nothing_unapproved'] = c.req('/api/home', cookie=p)[1]['briefing']['status'] == 'waiting_for_approval'
        checks['E_delivery_before_approval_blocked'] = c.req('/api/work/deliver', base, d)[0] == 400
        checks['E_coach_cannot_approve'] = c.req('/api/work/review', {**base, 'decision': 'approved'}, coach)[0] == 403
        c.req('/api/work/review', {**base, 'decision': 'approved', 'reason': 'ok'}, d)
        checks['E_delivered_once'] = c.req('/api/work/deliver', base, d)[1].get('delivered') is True and c.req('/api/work/deliver', base, d)[1].get('duplicate') is True
        checks['E_player_home_shows_approved_briefing'] = c.req('/api/home', cookie=p)[1]['briefing']['status'] == 'ready'
        checks['E_other_player_still_waiting'] = c.req('/api/home', cookie=p2)[1]['briefing']['status'] == 'waiting_for_approval'
        c.req('/api/work/ack', {'work_id': base['work_id'], 'version': base['version'], 'message': '준비하겠습니다.'}, p)

        # ---- F. one connected record through to the next preparation
        c.req('/api/clock/advance', {'hours': 24}, d)
        c.req('/api/matches/status', {'match_id': 'demo-match-next', 'status': 'live'}, d)
        c.req('/api/matches/status', {'match_id': 'demo-match-next', 'status': 'final'}, d)
        rows = [{'player_id': 'player2', 'match_id': 'demo-match-next', 'skill': 'attack', 'outcome': o, 'count': n} for o, n in (('kill', 7), ('in_play', 8), ('error', 5), ('blocked', 4))]
        c.req('/api/stats', {'rows': rows}, coach2)
        c.req('/api/routines/run', {}, d)
        graph = metric_of(c.req('/api/skills/player2', cookie=d)[1], 'attack_efficiency')
        checks['F_new_match_is_a_new_graph_point'] = len(graph['value']['series']) == 4 and (graph['value']['series'][-1]['numerator'], graph['value']['series'][-1]['denominator']) == (-2, 24)
        plan = next(w for w in c.req('/api/work', cookie=d)[1] if w['routine'] == 'training_plan')
        c.req('/api/work/review', {**{k: plan[k] for k in ('work_id', 'version', 'payload_hash')}, 'decision': 'approved'}, d)
        task = next(w for w in c.req('/api/work', cookie=d)[1] if w['routine'] == 'training_task' and w['player_id'] == 'player2')
        tb = {k: task[k] for k in ('work_id', 'version', 'payload_hash')}
        checks['F_untranslated_task_not_delivered'] = c.req('/api/work/review', {**tb, 'decision': 'approved'}, d)[0] == 200 and c.req('/api/work/deliver', tb, d)[0] == 400
        c.req('/api/work/revoke', {**tb, 'reason': '번역 추가'}, d)
        task = c.req('/api/work/' + tb['work_id'], cookie=d)[1]
        tb = {k: task[k] for k in ('work_id', 'version', 'payload_hash')}
        c.req('/api/work/revise', {**tb, 'translation': 'Next training task: attack efficiency block.', 'reason': '번역 추가'}, d)
        task = c.req('/api/work/' + tb['work_id'], cookie=d)[1]
        tb = {k: task[k] for k in ('work_id', 'version', 'payload_hash')}
        c.req('/api/work/review', {**tb, 'decision': 'approved'}, d)
        checks['F_training_task_delivered'] = c.req('/api/work/deliver', tb, d)[1].get('delivered') is True
        c.req('/api/clock/advance', {'hours': 96}, d)       # the next match's preparation is generated on schedule
        next_id = first['match_id']
        before = next(w for w in c.req('/api/work', cookie=d)[1] if w['routine'] == 'player_prep' and w['match_id'] == next_id and w['player_id'] == 'player2')
        c.req('/api/work/outcome', {'work_id': tb['work_id'], 'outcome': 'not_done', 'notes': '블로커 손 보기 반복이 부족했음'}, coach2)
        ran = c.req('/api/routines/run', {}, d)[1]['ran']
        follow = next((j['result'] for j in ran if j['routine'] == 'outcome_followup'), {})
        after_prep = c.req('/api/work/' + before['work_id'], cookie=d)[1]
        checks['F_result_creates_one_followup'] = follow.get('created') is True and c.req('/api/routines/run', {}, d)[1]['ran'] == []
        checks['F_result_changes_next_preparation'] = after_prep['version'] == before['version'] + 1 and after_prep['state'] == 'draft' and \
            after_prep['payload']['focus']['reason'] == 'unfinished_training_task' and after_prep['payload']['summary']['points'][0]['text'].startswith('지난 훈련 과제 미완료')
        timeline = c.req('/api/matches/demo-match-next/timeline', cookie=d)[1]
        covered = sorted(x['domain'] for x in timeline['domains'] if x['work_items'])
        checks['F_one_record_across_five_domains'] = {'match_prep', 'live_support', 'post_match', 'training', 'player_management'} <= set(covered)
        checks['F_result_event_in_the_record'] = 'work_outcome_recorded' in [s.get('kind') for s in timeline['steps']]
        notes['F'] = {'domains': timeline['domains'], 'steps': len(timeline['steps'])}

        # ---- C. chat reuses stored analysis
        one = c.req('/api/chat', {'question': '내 공격 기록 알려줘'}, p2)[1]
        two = c.req('/api/chat', {'question': '내 공격 기록 알려줘'}, p2)[1]
        checks['C_chat_answers_from_stored_analysis'] = one['answer_source'] == 'skill_engine' and one['analysis']['reused'] is True and len(one['summary']['points']) <= 3
        checks['C_repeated_question_is_not_new_work'] = two.get('repeated') is True and two['chat_id'] == one['chat_id'] and len(c.req('/api/chat', cookie=p2)[1]) == 1
        q = {'question': '연타 타이밍이 궁금합니다', 'forward': True}
        f1, f2 = c.req('/api/chat', q, p2)[1], c.req('/api/chat', q, p2)[1]
        checks['C_forwarded_question_created_once'] = f1['forwarded_work_id'] == f2['forwarded_work_id'] and \
            len([w for w in c.req('/api/work', cookie=d)[1] if w['routine'] == 'player_question']) == 1
        jobs = c.req('/api/schedule', cookie=d)[1]['jobs']
        checks['C_no_failed_or_stuck_job'] = not [j for j in jobs if j['state'] in ('failed', 'running')]
        notes['C'] = {'jobs': len(jobs), 'job_states': {s: sum(1 for j in jobs if j['state'] == s) for s in sorted({j['state'] for j in jobs})}, 'work_items': len(c.req('/api/work', cookie=d)[1])}
    finally:
        server.shutdown()
        server.server_close()
    # ---- restart: same record, nothing repeated
    app2 = Application(db, work, mode='local', model=None, demo=True)
    server2 = build_server(app2, 0)
    threading.Thread(target=server2.serve_forever, daemon=True).start()
    try:
        c2 = Client(server2.server_port)
        d2 = c2.login('director')
        again = c2.req('/api/matches/demo-match-next/timeline', cookie=d2)[1]
        checks['C_same_record_after_restart'] = again['steps'] == timeline['steps']
        checks['C_restart_repeats_no_work'] = c2.req('/api/routines/run', {}, d2)[1]['ran'] == [] and len(c2.req('/api/work', cookie=d2)[1]) == notes['C']['work_items']
    finally:
        server2.shutdown()
        server2.server_close()
    by_route = {}
    for call in c.calls:
        by_route.setdefault(call['route'], []).append(call['ms'])
    latency = {r: {'calls': len(v), 'median_ms': round(statistics.median(v), 2), 'max_ms': max(v)} for r, v in sorted(by_route.items())}
    everything = [call['ms'] for call in c.calls]
    return {'kind': 'phase4_vertical_slice', 'data': 'synthetic demo season, virtual clock (origin demo_replay); no real match or athlete',
            'model_calls': 0, 'api_cost_usd': 0, 'checks': checks, 'passed': all(checks.values()), 'notes': notes,
            'latency': {'http_calls': len(everything), 'median_ms': round(statistics.median(everything), 2), 'p95_ms': round(sorted(everything)[int(len(everything) * 0.95) - 1], 2),
                        'max_ms': max(everything), 'by_route': latency, 'machine': 'Apple M2, 16 GB, loopback, single process'}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='docs/evaluation/phase4-integration/e2e.json')
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        record = run(Path(tmp) / 'e2e.sqlite', Path(tmp) / 'work')
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2))
    print(json.dumps({'passed': record['passed'], 'failed': [k for k, v in record['checks'].items() if not v], 'checks': len(record['checks']),
                      'latency': {k: record['latency'][k] for k in ('http_calls', 'median_ms', 'p95_ms', 'max_ms')}, 'notes': record['notes']}, ensure_ascii=False, indent=1))
    return 0 if record['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
