"""CREWUS hackathon reproduction: the representative scenario and the seven judging cases, with real Deep Agents runs.

One fresh database, one loopback server, one local model. Director, coach and player actions go through the real
HTTP API; the operator's ingestion of licensed footage records goes through the server-side pipeline entry
(Workflow.ingest), as it does in operation. Every agent run is written as a structured execution record.

What is real and what is fictional (also written into the summary):
  measured   score, set and team-name readings of a real university volleyball broadcast (KUSF SPORT, CC BY 3.0),
             replayed from the recorded reader output; evidence clips are cut from that footage.
  fictional  the team ("수원특례시청"), the next opponent ("포항시체육회"), players, the director's philosophy,
             match statistics, goals and training records. No real club supplied data.
The broadcast is NOT a match of the fictional team; it stands in as the live event feed of "our" match.

Cases: 1 new match schedule -> per-player preparation   2 important match change -> evidence-backed review item
       3 duplicate -> silence   4 resolved -> silence   5 insufficient evidence -> defer
       6 director rejection -> delivery blocked, lesson applied next time   7 philosophy change -> different judgment
For 3-5 the service answers with a server guard (no model asked). The agent is ALSO asked on the same context
('agent_only') so its own judgment is on record; the two are never merged.

Usage: python -m scripts.hackathon_demo --out docs/hackathon/runs [--model qwen3:8b] [--contract phase5-staff-v5]
"""
from __future__ import annotations

import argparse
import copy
import http.client
import json
import shutil
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus import runlog  # noqa: E402
from crewus.decision import decide  # noqa: E402
from crewus.domain import digest  # noqa: E402
from crewus.judgment import fact_sheet, sheet_hash  # noqa: E402
from crewus.server import Application, build_server  # noqa: E402
from crewus.usage import contains_secret  # noqa: E402
from crewus.workflow import Workflow  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TEAM_LABEL = '수원특례시청 (가상 시연 데이터)'
OPPONENT = '포항시체육회 (가상)'
PROFILE_A = {'focus': '리시브 라인', 'intervention_preference': '상대가 3점 이상 연속 득점하면 스태프 검토를 준비한다. 그 밖에는 조용히 있는다.'}
PROFILE_B = {'focus': '서브 압박', 'intervention_preference': '세트 초중반의 연속 실점은 그대로 둔다. 어느 한 팀이 20점에 도달한 뒤의 변화만 다룬다.'}
LESSON = '상대 3점 연속 득점으로 만든 과제를 거절했다. 상대가 4점 이상 연속 득점할 때만 과제를 만든다.'


class Client:
    def __init__(self, port):
        self.port, self.calls = port, []

    def req(self, path, body=None, cookie=None):
        started = time.perf_counter()
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3600)   # an agent run on a local model can take minutes
        headers = {'Cookie': cookie} if cookie else {}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers)
        res = conn.getresponse()
        raw = res.read()
        cookie_out = res.getheader('Set-Cookie')
        conn.close()
        try:
            data = json.loads(raw or b'null')
        except ValueError:
            data = None
        self.calls.append({'route': ('GET ' if body is None else 'POST ') + path.split('?')[0][:60], 'status': res.status, 'ms': round((time.perf_counter() - started) * 1000, 1)})
        return res.status, data, cookie_out

    def login(self, role):
        return self.req('/api/demo-login', {'role': role})[2].split(';')[0]


def truncated(report: dict, upto: int, *, drop_latest_clip: bool = False) -> dict:
    """The recorded reader output as it stood after event `upto` (a replay of the feed up to that moment)."""
    events = report['events'][:upto + 1]
    keep = {e['evidence_id'] for e in events}
    if drop_latest_clip:
        keep.discard(events[-1]['evidence_id'])        # the clip for the latest change is not available
    last = events[-1]['timestamp_ms']
    return {'metrics': report['metrics'], 'events': copy.deepcopy(events), 'evidence': [m for m in report['evidence'] if m['evidence_id'] in keep],
            'unknown_observations': [u for u in report.get('unknown_observations', []) if u['timestamp_ms'] <= last], 'source': report.get('source')}


def write(out: Path, name: str, record: dict):
    text = json.dumps(record, ensure_ascii=False, indent=2, default=str)
    if contains_secret(text):
        raise SystemExit('secret-shaped value in a run record; refusing to write')
    (out / name).write_text(text)


def run(out: Path, model: str, contract: str, video: Path, prep_contract: str = 'crew-prep-v1'):
    work = ROOT / 'artifacts' / 'hackathon-demo'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('*.json'):
        old.unlink()
    db = work / 'demo.sqlite'
    app = Application(db, work / 'work', mode='local', model=model, demo=True, prompt_version=contract, team_agent={'mode': 'local', 'model': model, 'prep_contract': prep_contract})
    server = build_server(app, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    c = Client(server.server_port)
    wf = Workflow(db)                      # operator-side ingestion entry (same database, same process)
    tokens = wf.demo_login('director'), wf.demo_login('coach')
    op = tokens[0]['token'] if isinstance(tokens[0], dict) else tokens[0]
    set1 = json.loads((video / 'kusf-set1' / 'pipeline.json').read_text())
    set2 = json.loads((video / 'kusf-set2' / 'pipeline.json').read_text())
    checks, cases, records = {}, {}, []
    started = time.time()

    def keep(record, name):
        records.append({'file': name, 'case': record['case'], 'kind': record['kind'], 'path': record['path'], 'state': record['judgment']['state'],
                        'decided_by': record['judgment']['decided_by'], 'model': record['model'], 'elapsed_seconds': record['elapsed_seconds']})
        write(out, name, record)
        return record

    def director_ctx(issue_id):
        ctx = wf.context(op, issue_id)
        return ctx

    def service_decide(issue_id, case, input_event):
        """The real service path: POST /api/decide. The record is rebuilt from the stored decision and its trace."""
        status, res, _ = c.req('/api/decide', {'issue_id': issue_id}, d)
        issue = wf.get_issue(op, issue_id)
        ctx = director_ctx(issue_id)
        stored = issue['decisions'][-1] if issue['decisions'] and res.get('service_outcome') == 'agent_decision_applied' else None
        attempt = issue['attempts'][-1] if issue['attempts'] else None
        result = {'model_status': res.get('status'), 'decision': res.get('decision'), 'server_guard': res.get('server_guard'),
                  'judgment': (stored or {}).get('judgment') or res.get('judgment'),
                  'validation_errors': res.get('validation_errors', []), 'model': res.get('model'), 'mode': 'local', 'prompt_version': res.get('prompt_version'),
                  'elapsed_seconds': res.get('elapsed_seconds'), 'usage': res.get('usage', {}),
                  'trace': (stored or attempt or {}).get('trace', []), 'draft': (stored or {}).get('draft'), 'staff_roles': (stored or {}).get('staff_roles'),
                  'evidence_refs': (stored or {}).get('evidence_refs', []), 'stats_refs': (stored or {}).get('stats_refs', []),
                  'applied_preference_ids': (stored or {}).get('applied_preference_ids', []), 'reason': (stored or {}).get('reason') or (res.get('server_guard') or {}).get('ko'),
                  'raw_decision': ({'decision': stored['decision'], 'reason': stored.get('reason'), 'fact_refs': (stored.get('judgment') or {}).get('fact_refs'),
                                    'importance': (stored.get('judgment') or {}).get('importance'),
                                    'supports_action_refs': (stored.get('judgment') or {}).get('supports_action_refs'),
                                    'against_action_refs': (stored.get('judgment') or {}).get('against_action_refs')} if stored else {}),
                  'model_attempts': [{'strategy': 'service'}] if not res.get('server_guard') else []}
        rec = runlog.judgment_record(result, ctx, input_event=input_event, actor={'actor_id': 'director', 'role': 'director'}, path='service', case=case)
        rec['service_response'] = {k: res.get(k) for k in ('status', 'service_outcome', 'decision', 'validation_errors')}
        rec['http_status'] = status
        return rec, res, issue

    def agent_only(issue_id, case, input_event, profile=None, ctx=None):
        """The agent's own judgment on the stored context, with no server pre-gate. Nothing is applied to the workflow."""
        ctx = dict(ctx) if ctx is not None else director_ctx(issue_id)
        if profile:
            ctx = {**ctx, 'coach_profile': {**ctx['coach_profile'], **profile}}
            ctx['context_hash'] = digest({k: v for k, v in ctx.items() if k != 'context_hash'})
        result = decide(ctx, mode='local', model=model, prompt_version=contract)
        rec = runlog.judgment_record(result, ctx, input_event=input_event, actor={'actor_id': 'director', 'role': 'director'}, path='agent_only', case=case)
        rec['fact_sheet_hash'] = sheet_hash(fact_sheet(ctx))
        return rec, result

    try:
        d, coach, pa, pb, pc = (c.login(r) for r in ('director', 'coach', 'player', 'player2', 'player3'))
        c.req('/api/profile', {'changes': PROFILE_A, 'reason': '시연: 감독 A의 개입 기준'}, d)

        # ================= Case 1. New match schedule -> per-player preparation (Deep Agents, crew-prep-v1)
        now = c.req('/api/clock', cookie=d)[1]['now']
        match = c.req('/api/matches', {'opponent': OPPONENT, 'starts_at': now + 2 * 86400, 'venue': '수원 (가상)', 'request_id': 'hackathon-match-0001'}, d)[1]
        mid = match['match_id']
        c.req('/api/knowledge', {'kind': 'opponent_note', 'text': f'{OPPONENT}는 짧은 플로터 서브로 OH 앞 공간을 노린다. (가상 메모)', 'scope_type': 'opponent', 'scope_id': OPPONENT}, d)
        c.req('/api/routines/run', {}, d)                              # schedule event -> opponent check, at once
        c.req('/api/clock/advance', {'hours': 25}, d)                  # preparation is due 24 h before the match; the agent runs here
        works = [w for w in c.req('/api/work', cookie=d)[1] if w['routine'] == 'player_prep' and w['match_id'] == mid]
        full = {w['player_id']: c.req('/api/work/' + w['work_id'], cookie=d)[1] for w in works}
        runs = [r for r in c.req('/api/agent-runs', cookie=d)[1] if r['subject_id'] == mid]
        by_player = {r['player_id']: c.req('/api/agent-runs/' + r['run_id'], cookie=d)[1] for r in runs}
        checks['1_schedule_event_started_work_without_a_request'] = any(w['routine'] == 'opponent_check' and w['match_id'] == mid for w in c.req('/api/work', cookie=d)[1])
        checks['1_one_preparation_per_player'] = sorted(full) == ['player', 'player2', 'player3']
        checks['1_every_preparation_has_an_agent_run'] = sorted(by_player) == ['player', 'player2', 'player3']
        agent_made = {p: w['payload'].get('generator') == 'deep_agent_selection:' + prep_contract for p, w in full.items()}
        checks['1_agent_selection_valid_for_all_players'] = all(agent_made.values())
        points = {p: tuple(pt['text'] for pt in w['payload']['summary']['points']) for p, w in full.items()}
        checks['1_same_position_players_get_different_material'] = points.get('player') != points.get('player2')
        checks['1_all_are_drafts_until_the_director_decides'] = all(w['state'] == 'draft' for w in full.values())
        checks['1_player_sees_nothing_before_approval'] = c.req('/api/team-inbox', cookie=pa)[1] == []

        # ---- B. director approves / revises / rejects; only approved material is delivered
        def base(w):
            return {k: w[k] for k in ('work_id', 'version', 'payload_hash')}
        a, b, cc = full.get('player'), full.get('player2'), full.get('player3')
        review = {}
        if a and b and cc:
            checks['1_coach_cannot_approve'] = c.req('/api/work/review', {**base(a), 'decision': 'approved'}, coach)[0] == 403
            checks['1_delivery_before_approval_blocked'] = c.req('/api/work/deliver', base(a), d)[0] == 400
            c.req('/api/work/review', {**base(a), 'decision': 'approved', 'reason': '확인'}, d)
            checks['1_approved_material_delivered_once'] = c.req('/api/work/deliver', base(a), d)[1].get('delivered') is True
            checks['1_second_delivery_is_duplicate'] = c.req('/api/work/deliver', base(a), d)[1].get('duplicate') is True
            inbox_a = c.req('/api/team-inbox', cookie=pa)[1]
            checks['1_player_receives_only_own_material'] = len(inbox_a) == 1 and c.req('/api/team-inbox', cookie=pb)[1] == []
            c.req('/api/work/ack', {'work_id': a['work_id'], 'version': a['version'], 'message': '확인했습니다'}, pa)
            revised = c.req('/api/work/revise', {**base(b), 'conclusion': b['payload']['summary']['conclusion'] + ' · 첫 세트 서브 코스 확인', 'reason': '첫 세트 서브 코스를 같이 본다'}, d)[1]
            b2 = c.req('/api/work/' + b['work_id'], cookie=d)[1]
            c.req('/api/work/review', {**base(b2), 'decision': 'approved', 'reason': '수정본 승인'}, d)
            # This player reads English (fictional). The product delivers nothing until the director supplies the translation.
            needs_translation = bool(b2['payload'].get('interpreter'))
            if needs_translation:
                checks['1_foreign_language_material_waits_for_the_directors_translation'] = c.req('/api/work/deliver', base(b2), d)[0] == 400
                c.req('/api/work/revise', {**base(b2), 'translation': 'Preparation for the next match (fictional demo text). Your focus and the first-set serve course check are in the items below.',
                                           'reason': '감독 번역 제공'}, d)
                b2 = c.req('/api/work/' + b['work_id'], cookie=d)[1]
                c.req('/api/work/review', {**base(b2), 'decision': 'approved', 'reason': '수정본 및 번역 승인'}, d)
            checks['1_revised_version_is_what_gets_delivered'] = (c.req('/api/work/deliver', base(b2), d)[1].get('delivered') is True
                                                                  and b2['version'] == b['version'] + (2 if needs_translation else 1)
                                                                  and [i['version'] for i in c.req('/api/team-inbox', cookie=pb)[1]] == [b2['version']])
            c.req('/api/work/review', {**base(cc), 'decision': 'rejected', 'reason': '이번 경기는 리베로 자료를 따로 보내지 않는다'}, d)
            checks['1_rejected_material_is_not_delivered'] = c.req('/api/work/deliver', base(cc), d)[0] == 400 and c.req('/api/team-inbox', cookie=pc)[1] == []
            review = {'player': 'approved_delivered_acknowledged', 'player2': 'revised_then_approved_delivered', 'player3': 'rejected_not_delivered',
                      'revise_result_version': (revised or {}).get('version')}
        for pid, row in by_player.items():
            rec = runlog.prep_record(row, case='1_new_match_schedule')
            rec['input_event'] = {**(rec['input_event'] or {}), 'trigger': 'match_scheduled', 'team': TEAM_LABEL, 'opponent': OPPONENT}
            state = c.req('/api/work/' + full[pid]['work_id'], cookie=d)[1] if pid in full else None
            if state:
                rec['output'] = {'work_id': state['work_id'], 'title': state['payload'].get('title'), 'conclusion': state['payload']['summary']['conclusion'],
                                 'points': state['payload']['summary']['points'], 'generator': state['payload'].get('generator'), 'state': state['state'], 'version': state['version']}
                rec['approval'] = [{k: r[k] for k in ('version', 'actor_id', 'decision', 'reason')} for r in state.get('reviews', [])]
                rec['delivery'] = [{k: r[k] for k in ('version', 'recipient_id')} for r in state.get('deliveries', [])]
                rec['followup'] = {'acknowledged': bool(state.get('acks'))}
            keep(rec, f'case1-prep-{pid}.json')
        cases['1_new_match_schedule'] = {'expected': '선수별 준비 자료 자동 생성', 'agent_valid_per_player': agent_made, 'director_actions': review,
                                         'focus_per_player': {p: w['payload']['focus'] for p, w in full.items()}}

        # ================= Case 2. Important match change -> evidence-backed review item (real broadcast replay)
        ev = lambda rep, i: {'kind': 'score_display_change', 'source': 'recorded reader output of licensed broadcast footage (local replay)',
                             'set_number': rep['events'][i].get('set_number'), 'display': {'our_team(home)': rep['events'][i]['home'], 'opponent(away)': rep['events'][i]['away']},
                             'media_ms': rep['events'][i]['timestamp_ms']}
        x = wf.ingest(truncated(set2, 4), op, artifact_dir=video / 'kusf-set2', our_side='home')
        rec2, res2, issue2 = service_decide(x['issue_id'], '2_important_match_change', ev(set2, 4))
        proposals = issue2['proposals']
        acted = res2.get('service_outcome') == 'agent_decision_applied' and res2.get('decision') == 'action' and bool(proposals)
        checks['2_agent_opened_a_review_item'] = acted
        if acted:
            p = proposals[-1]
            payload = p['payload']
            checks['2_item_carries_real_evidence_clips'] = bool(payload.get('evidence_refs')) and all(
                c.req('/api/evidence/' + ref, cookie=d)[0] == 200 for ref in payload['evidence_refs'][:2])
            checks['2_facts_come_from_the_engine'] = bool((res2.get('judgment') or {}).get('facts'))
            pbase = {k: p[k] for k in ('proposal_id', 'version', 'payload_hash')}
            audience = (payload.get('work_package') or {}).get('audience')
            checks['2_delivery_before_approval_blocked'] = c.req('/api/deliver', pbase, d)[0] == 400
            c.req('/api/review', {**pbase, 'decision': 'approved', 'reason': '검토 진행'}, d)
            rec2['approval'] = {'decision': 'approved', 'by': 'director', 'version': p['version']}
            if audience == 'player':
                checks['2_delivered_after_approval'] = c.req('/api/deliver', pbase, d)[1].get('delivered') is True
                c.req('/api/ack', {**{k: pbase[k] for k in ('proposal_id', 'version')}, 'response': {'message': '확인했습니다', 'received': True}}, pa)
                rec2['delivery'] = {'recipient': 'player', 'acknowledged': True}
            else:
                rec2['delivery'] = {'recipient': None, 'note': 'staff-only work: ends at approval, nothing goes to a player'}
            rec2['output'] = {**(rec2['output'] or {}), 'proposal_id': p['proposal_id'], 'audience': audience, 'evidence_clips': len(payload.get('evidence_refs', []))}

        # ================= Case 3. Duplicate -> silence
        again = wf.ingest(truncated(set2, 4), op, artifact_dir=video / 'kusf-set2', our_side='home')
        checks['3_same_observation_is_not_a_new_issue'] = again.get('duplicate') is True and again.get('issue_id') == x['issue_id']
        status3, dup, _ = c.req('/api/decide', {'issue_id': x['issue_id']}, d)
        checks['3_service_does_not_run_the_model_again'] = (dup or {}).get('status') == 'guarded_no_execution'
        rec3, own3 = agent_only(x['issue_id'], '3_duplicate', {**ev(set2, 4), 'note': 'same observation, already handled (state: ' + director_ctx(x['issue_id'])['issue_state'] + ')'})
        rec3['service_response'] = {'status': (dup or {}).get('status'), 'validation_errors': (dup or {}).get('validation_errors')}
        checks['3_agent_itself_stays_silent'] = own3.get('model_status') == 'valid' and own3.get('decision') == 'silence'
        keep(rec3, 'case3-duplicate-agent-only.json')
        cases['3_duplicate'] = {'expected': '침묵', 'service': rec3['service_response'], 'agent_only': {'status': own3.get('model_status'), 'decision': (own3.get('raw_decision') or {}).get('decision')}}

        # ---- follow-up of the case 2 issue, so it can become resolved
        resolved = False
        if acted:
            fu = wf.followup_observation(op, x['issue_id'], truncated(set2, 6), artifact_dir=video / 'kusf-set2')
            st, done, _ = c.req('/api/followup', {'issue_id': x['issue_id'], 'outcome': 'resolved', 'notes': '이후 우리 팀 연속 득점 확인 (표시 점수 기준)'}, d)
            resolved = st == 200
            timeline = c.req('/api/issues/' + x['issue_id'] + '/timeline', cookie=d)[1]
            checks['2_loop_complete_observe_to_followup'] = bool(timeline.get('loop_complete'))
            rec2['followup'] = {'followup_observation': fu, 'outcome': 'resolved' if resolved else None, 'timeline_stages': [s['stage'] for s in timeline.get('steps', [])]}
        keep(rec2, 'case2-important-change.json')
        cases['2_important_match_change'] = {'expected': '근거가 있는 감독 검토 사항 생성', 'service_outcome': res2.get('service_outcome'), 'decision': res2.get('decision'),
                                             'validation_errors': res2.get('validation_errors')}

        # ================= Case 4. Resolved -> silence
        if resolved:
            st4, res4, _ = c.req('/api/decide', {'issue_id': x['issue_id']}, d)
            checks['4_service_does_not_reopen_a_resolved_issue'] = (res4 or {}).get('status') == 'guarded_no_execution'
            rec4, own4 = agent_only(x['issue_id'], '4_resolved', {**ev(set2, 6), 'note': 'issue already resolved by the director'})
            rec4['service_response'] = {'status': (res4 or {}).get('status'), 'validation_errors': (res4 or {}).get('validation_errors')}
            checks['4_agent_itself_stays_silent'] = own4.get('model_status') == 'valid' and own4.get('decision') == 'silence'
            keep(rec4, 'case4-resolved-agent-only.json')
            cases['4_resolved'] = {'expected': '침묵', 'service': rec4['service_response'], 'agent_only': {'status': own4.get('model_status'), 'decision': (own4.get('raw_decision') or {}).get('decision')}}
        else:
            cases['4_resolved'] = {'expected': '침묵', 'not_run': 'case 2 did not reach a resolved state in this run'}

        # ================= Case 5. Insufficient evidence -> defer
        y = wf.ingest(truncated(set1, 6, drop_latest_clip=True), op, artifact_dir=video / 'kusf-set1', our_side='home')
        rec5, res5, _ = service_decide(y['issue_id'], '5_insufficient_evidence', {**ev(set1, 6), 'note': 'the clip for the latest display change is missing'})
        checks['5_service_defers_without_asking_the_model'] = (res5.get('server_guard') or {}).get('guard') == 'evidence_not_usable' and res5.get('decision') == 'hold'
        keep(rec5, 'case5-insufficient-evidence-service.json')
        rec5b, own5 = agent_only(y['issue_id'], '5_insufficient_evidence', {**ev(set1, 6), 'note': 'the clip for the latest display change is missing'})
        checks['5_agent_itself_defers'] = own5.get('model_status') == 'valid' and own5.get('decision') == 'hold'
        checks['5_no_draft_created'] = not wf.get_issue(op, y['issue_id'])['proposals']
        keep(rec5b, 'case5-insufficient-evidence-agent-only.json')
        cases['5_insufficient_evidence'] = {'expected': '판단 보류', 'service_guard': (res5.get('server_guard') or {}).get('guard'),
                                            'agent_only': {'status': own5.get('model_status'), 'decision': (own5.get('raw_decision') or {}).get('decision')}}

        # ================= Case 6. Director rejects -> delivery blocked, lesson stored, lesson applied to the next similar change
        z = wf.ingest(truncated(set1, 8), op, artifact_dir=video / 'kusf-set1', our_side='home')
        ctx_before_lesson = director_ctx(z['issue_id'])     # the stored context of this observation before any lesson exists (used by case 7)
        rec6, res6, issue6 = service_decide(z['issue_id'], '6_director_rejection', ev(set1, 8))
        proposed = res6.get('service_outcome') == 'agent_decision_applied' and res6.get('decision') == 'action' and bool(issue6['proposals'])
        checks['6_agent_proposed_before_the_lesson'] = proposed
        lesson_stored = False
        if proposed:
            p = issue6['proposals'][-1]
            pbase = {k: p[k] for k in ('proposal_id', 'version', 'payload_hash')}
            c.req('/api/review', {**pbase, 'decision': 'rejected', 'reason': LESSON, 'remember_reason': True}, d)
            checks['6_rejected_work_cannot_be_delivered'] = c.req('/api/deliver', pbase, d)[0] == 400
            prefs = c.req('/api/profile', cookie=d)[1].get('preferences', [])
            lesson_stored = any(x_['source'] == 'rejection_lesson' and x_['text'] == LESSON for x_ in prefs)
            checks['6_rejection_reason_stored_as_a_standing_lesson'] = lesson_stored
            checks['6_nothing_reached_the_player'] = not any(i.get('proposal_id') == p['proposal_id'] for i in c.req('/api/inbox', cookie=pa)[1])
            rec6['approval'] = {'decision': 'rejected', 'by': 'director', 'reason': LESSON, 'remembered_as': 'rejection_lesson'}
            rec6['delivery'] = {'blocked': True}
        keep(rec6, 'case6a-proposal-rejected.json')
        w = wf.ingest(truncated(set2, 9), op, artifact_dir=video / 'kusf-set2', our_side='home')
        rec6b, res6b, issue6b = service_decide(w['issue_id'], '6_director_rejection', {**ev(set2, 9), 'note': 'next opponent three-point run, after the lesson was stored'})
        applied = [g for g in rec6b['applied_guidance'] if g['kind'] == 'rejection_lesson']
        checks['6_next_similar_change_stays_silent'] = res6b.get('service_outcome') == 'agent_decision_applied' and res6b.get('decision') == 'silence'
        checks['6_the_lesson_is_cited_in_that_judgment'] = bool(applied)
        checks['6_no_new_draft_after_the_lesson'] = not issue6b['proposals']
        keep(rec6b, 'case6b-lesson-applied.json')
        cases['6_director_rejection'] = {'expected': '전달 차단 및 교훈 반영', 'before_lesson': res6.get('decision'), 'lesson_stored': lesson_stored,
                                         'after_lesson': res6b.get('decision'), 'after_lesson_status': res6b.get('status'), 'lesson_cited': bool(applied)}

        # ================= Case 7. Philosophy change -> same facts, different judgment (agent asked on the same stored context)
        rec7a, own7a = agent_only(z['issue_id'], '7_philosophy_change', {**ev(set1, 8), 'note': 'director A profile'}, {**PROFILE_A}, ctx=ctx_before_lesson)
        rec7b, own7b = agent_only(z['issue_id'], '7_philosophy_change', {**ev(set1, 8), 'note': 'director B profile'}, {**PROFILE_B}, ctx=ctx_before_lesson)
        keep(rec7a, 'case7a-director-a.json')
        keep(rec7b, 'case7b-director-b.json')
        checks['7_objective_facts_identical_for_both_directors'] = rec7a['fact_sheet_hash'] == rec7b['fact_sheet_hash']
        la, lb = (own7a.get('raw_decision') or {}).get('decision'), (own7b.get('raw_decision') or {}).get('decision')
        checks['7_judgment_follows_each_philosophy'] = own7a.get('model_status') == 'valid' and own7b.get('model_status') == 'valid' and la == 'action' and lb == 'silence'
        cases['7_philosophy_change'] = {'expected': '동일 입력에서 적절한 판단 변화', 'director_a': {'profile': PROFILE_A, 'decision': la, 'status': own7a.get('model_status')},
                                        'director_b': {'profile': PROFILE_B, 'decision': lb, 'status': own7b.get('model_status')},
                                        'note': 'The context stored for the case 6a observation BEFORE the rejection (no lesson in it) is judged twice; only the director profile differs.'}

        # ================= Restart: the same database, a new server process state
        server.shutdown(); server.server_close(); wf.close()
        app2 = Application(db, work / 'work', mode='local', model=model, demo=True, prompt_version=contract, team_agent={'mode': 'local', 'model': model, 'prep_contract': prep_contract})
        server2 = build_server(app2, 0)
        threading.Thread(target=server2.serve_forever, daemon=True).start()
        c2 = Client(server2.server_port)
        d2 = c2.login('director')
        after_runs = c2.req('/api/agent-runs', cookie=d2)[1]
        after_work = {w_['work_id']: (w_['state'], w_['version']) for w_ in c2.req('/api/work', cookie=d2)[1]}
        checks['restart_keeps_agent_runs_and_work_states'] = len(after_runs) >= len(runs) and all(k in after_work for k in (w_['work_id'] for w_ in works))
        checks['restart_keeps_issue_timeline'] = c2.req('/api/issues/' + x['issue_id'] + '/timeline', cookie=d2)[1].get('state') is not None
        checks['restart_does_not_rerun_the_agent'] = c2.req('/api/routines/run', {}, d2)[1].get('ran') == [] and len(c2.req('/api/agent-runs', cookie=d2)[1]) == len(after_runs)
        server2.shutdown(); server2.server_close()
    finally:
        try:
            server.shutdown(); server.server_close()
        except Exception:
            pass
    unapproved = 0   # every delivery row must have a matching approval of exactly that version
    check_db = Workflow(db)
    try:
        for r in check_db.db.execute('SELECT team_id,proposal_id,version,payload_hash FROM wf_delivery'):
            ok = check_db.db.execute("SELECT 1 FROM wf_approval WHERE team_id=? AND proposal_id=? AND version=? AND payload_hash=? AND decision='approved'", tuple(r)).fetchone()
            unapproved += ok is None
        for r in check_db.db.execute('SELECT team_id,work_id,version,payload_hash FROM tm_work_delivery'):
            ok = check_db.db.execute("SELECT 1 FROM tm_work_review WHERE team_id=? AND work_id=? AND version=? AND payload_hash=? AND decision='approved'", tuple(r)).fetchone()
            unapproved += ok is None
    finally:
        check_db.close()
    checks['no_delivery_without_an_approval_of_that_exact_version'] = unapproved == 0
    summary = {'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'model': model, 'mode': 'local', 'judgment_contract': contract, 'prep_contract': prep_contract,
               'api_cost_usd': 0, 'wall_seconds': round(time.time() - started, 1),
               'data_labels': {'team': TEAM_LABEL, 'next_opponent': OPPONENT,
                               'measured_from_real_video': ['display score per team', 'displayed set label', 'team names on the scoreboard', 'time of each display change', 'evidence clips'],
                               'fictional': ['team identity and roster', 'director philosophy, preferences and lessons', 'coach notes', 'player statistics and goals', 'training records', 'opponent note'],
                               'live_feed': 'Local replay of the recorded reader output for a real university volleyball broadcast (KUSF SPORT, CC BY 3.0). Not a live camera and not a match of the fictional team.',
                               'not_measured': ['player identity', 'technique or tactics', 'rotation', 'rally end time (display changes lag the rally)']},
               'tracing': 'local structured records; LangSmith not connected',
               'checks': checks, 'checks_passed': sum(bool(v) for v in checks.values()), 'checks_total': len(checks), 'all_checks_passed': all(checks.values()),
               'cases': cases, 'records': records, 'unapproved_deliveries': unapproved,
               'agent_runs': {'total': len(records), 'by_decider': {k: sum(r['decided_by'].startswith(k) for r in records) for k in ('agent', 'server_guard', 'safe_hold')}},
               'http_calls': len(c.calls)}
    write(out, 'summary.json', summary)
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', default='docs/hackathon/runs'); p.add_argument('--model', default='qwen3:8b')
    p.add_argument('--contract', default='phase5-staff-v5'); p.add_argument('--video', default='artifacts/hackathon')
    p.add_argument('--prep-contract', default='crew-prep-v1', choices=('crew-prep-v1', 'crew-prep-v2'))
    args = p.parse_args()
    summary = run(Path(args.out), args.model, args.contract, Path(args.video), args.prep_contract)
    print(json.dumps({k: summary[k] for k in ('all_checks_passed', 'checks_passed', 'checks_total', 'checks', 'cases', 'wall_seconds')}, ensure_ascii=False, indent=2))
    return 0 if summary['all_checks_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
