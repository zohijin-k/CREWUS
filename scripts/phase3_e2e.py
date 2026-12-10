"""Phase 3 vertical slice over real HTTP (loopback demo server, synthetic demo season, virtual clock).

match scheduled -> opponent check -> per-player prep -> director approval -> delivery -> player ack ->
match live/final -> stats entry -> post-match + training plan -> approval -> training tasks -> delivery ->
ack -> training ended -> task check -> outcome recorded -> restart -> same timeline.
Deterministic routines only (no language model). Writes a JSON record; prints a short summary.
"""
from __future__ import annotations
import argparse, http.client, json, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.server import Application, build_server


class Client:
    def __init__(self, port):
        self.port, self.calls = port, []

    def req(self, path, body=None, cookie=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=60)
        headers = {'Cookie': cookie} if cookie else {}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers)
        res = conn.getresponse()
        data = json.loads(res.read() or b'null')
        cookie_out = res.getheader('Set-Cookie')
        conn.close()
        self.calls.append({'path': path, 'method': 'GET' if body is None else 'POST', 'status': res.status})
        return res.status, data, cookie_out

    def login(self, role):
        return self.req('/api/demo-login', {'role': role})[2].split(';')[0]


def run(db: Path, work: Path):
    app = Application(db, work, mode='local', model=None, demo=True)
    server = build_server(app, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    c = Client(server.server_port)
    checks = {}
    try:
        d, coach, p, p2 = (c.login(r) for r in ('director', 'coach', 'player', 'player2'))
        c.req('/api/routines/run', {}, d)
        c.req('/api/clock/advance', {'hours': 48}, d)
        work_items = c.req('/api/work', cookie=d)[1]
        prep = next(w for w in work_items if w['routine'] == 'player_prep' and w['player_id'] == 'player')
        base = {k: prep[k] for k in ('work_id', 'version', 'payload_hash')}
        checks['delivery_before_approval_blocked'] = c.req('/api/work/deliver', base, d)[0] == 400
        checks['coach_cannot_approve'] = c.req('/api/work/review', {**base, 'decision': 'approved'}, coach)[0] == 403
        c.req('/api/work/review', {**base, 'decision': 'approved', 'reason': 'ok'}, d)
        checks['delivered_once'] = c.req('/api/work/deliver', base, d)[1].get('delivered') is True
        checks['second_delivery_is_duplicate'] = c.req('/api/work/deliver', base, d)[1].get('duplicate') is True
        checks['other_player_inbox_empty'] = c.req('/api/team-inbox', cookie=p2)[1] == []
        checks['player_ack'] = c.req('/api/work/ack', {**{k: base[k] for k in ('work_id', 'version')}, 'message': '준비하겠습니다.'}, p)[1].get('acknowledged') is True
        c.req('/api/clock/advance', {'hours': 24}, d)
        c.req('/api/matches/status', {'match_id': 'demo-match-next', 'status': 'live'}, d)
        c.req('/api/matches/status', {'match_id': 'demo-match-next', 'status': 'final'}, d)
        rows = [{'player_id': 'player', 'match_id': 'demo-match-next', 'skill': 'reception', 'outcome': o, 'count': n}
                for o, n in (('perfect', 5), ('positive', 6), ('ok', 6), ('negative', 5), ('error', 3))]
        checks['stats_entry'] = c.req('/api/stats', {'rows': rows}, coach)[0] == 200
        c.req('/api/routines/run', {}, d)
        work_items = c.req('/api/work', cookie=d)[1]
        plan = next(w for w in work_items if w['routine'] == 'training_plan')
        c.req('/api/work/review', {**{k: plan[k] for k in ('work_id', 'version', 'payload_hash')}, 'decision': 'approved'}, d)
        task = next(w for w in c.req('/api/work', cookie=d)[1] if w['routine'] == 'training_task' and w['player_id'] == 'player')
        tb = {k: task[k] for k in ('work_id', 'version', 'payload_hash')}
        c.req('/api/work/review', {**tb, 'decision': 'approved'}, d)
        checks['training_task_delivered'] = c.req('/api/work/deliver', tb, d)[1].get('delivered') is True
        c.req('/api/work/ack', {'work_id': tb['work_id'], 'version': tb['version'], 'message': '했습니다'}, p)
        now = c.req('/api/clock', cookie=d)[1]['now']
        sid = c.req('/api/trainings', {'starts_at': now + 3600, 'ends_at': now + 7200, 'focus': '리시브 첫 발'}, coach)[1]['session_id']
        c.req('/api/trainings/end', {'session_id': sid}, coach)
        c.req('/api/routines/run', {}, d)
        checks['outcome_recorded'] = c.req('/api/work/outcome', {'work_id': tb['work_id'], 'outcome': 'done', 'notes': '첫 발 반응 개선 확인'}, coach)[0] == 200
        timeline = c.req('/api/matches/demo-match-next/timeline', cookie=d)[1]
        checks['connected'] = timeline['connected']
        deliveries = [s for s in timeline['steps'] if s['stage'] == 'delivered']
    finally:
        server.shutdown(); server.server_close()
    # Restart: a new application on the same database must show the same record.
    app2 = Application(db, work, mode='local', model=None, demo=True)
    server2 = build_server(app2, 0)
    threading.Thread(target=server2.serve_forever, daemon=True).start()
    try:
        c2 = Client(server2.server_port)
        again = c2.req('/api/matches/demo-match-next/timeline', cookie=c2.login('director'))[1]
        checks['same_after_restart'] = again['steps'] == timeline['steps']
    finally:
        server2.shutdown(); server2.server_close()
    return {'kind': 'phase3_vertical_slice', 'data': 'synthetic demo season, virtual clock (origin demo_replay); no real match or athlete',
            'model_calls': 0, 'api_cost_usd': 0, 'checks': checks, 'passed': all(checks.values()), 'chain': timeline['chain'],
            'deliveries': len(deliveries), 'steps': timeline['steps'], 'http_calls': c.calls}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='docs/evaluation/phase3-integration/e2e.json')
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        record = run(Path(tmp) / 'e2e.sqlite', Path(tmp) / 'work')
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2))
    print(json.dumps({k: record[k] for k in ('passed', 'checks', 'chain', 'deliveries')}, ensure_ascii=False, indent=2))
    return 0 if record['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
