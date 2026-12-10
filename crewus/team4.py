"""CREWUS Phase 4 team layer: analysis-engine views of skill records, recalculation records,
prepared home briefing/graphs and the training-outcome follow-up routine.

Mixed into `crewus.team.TeamOps`; it shares that class's database, lock and permission rules.
Every number shown here comes from `crewus.analysis` (exact counted records with source, sample
size, basis and data version). No language model is involved in this module, and nothing here
is presented as an Agent judgment: generated work keeps `generator: deterministic_template_v1`.
  - `tm_analysis` stores each computed analysis under the version of the data it was computed
    from. An unchanged version is answered from the stored row (no second analysis); a changed
    record produces a new row, which is the recalculation record.
  - A player sees only their own analysis. The same-position reference is pooled counts only and
    is withheld when fewer players contribute than the viewer's minimum (staff 2, player 3).
  - There is no composite score and no ordering of players by value anywhere.
"""
from __future__ import annotations

import json

from . import analysis as A
from .domain import digest
from .report import summary
from .routines import DOMAINS
from .skills import METRICS, POSITIONS, USAGE_POLICY, pct

STAFF = ('director', 'coach')
OUTCOME_KO = {'done': '완료', 'partly_done': '일부 완료', 'not_done': '미완료', 'no_longer_needed': '필요 없어짐'}
CARRY_OUTCOMES = ('done', 'partly_done', 'not_done')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS tm_analysis(team_id TEXT,kind TEXT,subject_id TEXT,data_version TEXT,body TEXT NOT NULL,reason TEXT NOT NULL,
    computed_at REAL NOT NULL,reads INTEGER NOT NULL,PRIMARY KEY(team_id,kind,subject_id,data_version));
'''


def _j(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def points_text(delta: float) -> str:
    return f"{'+' if delta > 0 else '−' if delta < 0 else '±'}{abs(delta) * 100:.1f}%p"


def change_text(value: dict) -> str | None:
    """One Korean line for a metric_change fact value; None when there is nothing measured to say."""
    latest, base, prev = value.get('latest'), value.get('own_baseline'), value.get('previous_match')
    if not latest:
        return None
    text = f"최근 경기 {pct(latest['value'])} ({latest['numerator']}/{latest['denominator']})"
    if base and prev:
        text += f" · 지난 경기 대비 {points_text(prev['delta'])} · 내 이전 기록 {pct(base['value'])} 대비 {points_text(base['delta'])}"
        if base['small_sample'] or prev['small_sample']:
            text += ' · 표본 적음'
    else:
        text += ' · 비교할 이전 기록 없음'
    return text


def _decline_first(change: dict) -> tuple:
    """Order of METRICS in a three-point answer (never of players): measured declines against the own baseline first, largest first."""
    base = change.get('own_baseline')
    worse = bool(base and base['direction'] == 'worse' and not base['small_sample'])
    return (not worse, -abs(base['delta']) if worse else 0)


class Phase4Mixin:
    # ------------------------------------------------------------------ inputs and cache
    def _p4_inputs(self, team):
        """(final matches, active records per player within those matches, match videos)."""
        matches = self._matches(team, status='final')
        ids = {m['match_id'] for m in matches}
        by_player = {}
        for r in self._records(team):
            if r['match_id'] in ids:
                by_player.setdefault(r['player_id'], []).append(r)
        videos = {}
        for v in self.db.execute('SELECT video_id,match_id,label,content_kind FROM tm_video WHERE team_id=? AND match_id IS NOT NULL ORDER BY created_at,video_id', (team,)):
            videos.setdefault(v['match_id'], []).append({'video_id': v['video_id'], 'label': v['label'], 'content_kind': v['content_kind']})
        return matches, by_player, videos

    def _cached(self, team, kind, subject, version, compute, reason):
        """One analysis per data version. Returns (body, reused)."""
        key = (team, kind, subject, version)
        row = self.db.execute('SELECT body FROM tm_analysis WHERE team_id=? AND kind=? AND subject_id=? AND data_version=?', key).fetchone()
        if row:
            self.db.execute('UPDATE tm_analysis SET reads=reads+1 WHERE team_id=? AND kind=? AND subject_id=? AND data_version=?', key)
            return json.loads(row['body']), True
        body = compute()
        self.db.execute('INSERT OR IGNORE INTO tm_analysis VALUES (?,?,?,?,?,?,?,?)', (*key, _j(body), reason, self._now(team), 0))
        return body, False

    def _recalculations(self, team, kind, subject, limit=10):
        return [dict(r) for r in self.db.execute('SELECT data_version,reason,computed_at,reads FROM tm_analysis WHERE team_id=? AND kind=? AND subject_id=? '
                                                 'ORDER BY computed_at DESC,rowid DESC LIMIT ?', (team, kind, subject, limit))]

    # ------------------------------------------------------------------ player analysis
    @staticmethod
    def _player_version(player, inputs):
        matches, by_player, videos = inputs
        return digest(['player_skills', A.ENGINE_VERSION, player['actor_id'], player['position'], A.records_version(by_player.get(player['actor_id'], [])),
                       [m['match_id'] for m in matches], sorted((m, [v['video_id'] for v in vs]) for m, vs in videos.items())])[:16]

    def _player_analysis(self, team, player, inputs=None, reason='on_demand'):
        inputs = inputs or self._p4_inputs(team)
        matches, by_player, videos = inputs
        version = self._player_version(player, inputs)

        def compute():
            records = by_player.get(player['actor_id'], [])
            return {'engine_version': A.ENGINE_VERSION, 'data_version': version, 'player_id': player['actor_id'], 'position': player['position'],
                    'metrics': [A.player_metric(records, k, matches, videos) for k in POSITIONS[player['position']]['metrics']]}
        return self._cached(team, 'player_skills', player['actor_id'], version, compute, reason)

    def _skill_view(self, team, player, viewer_role):
        """Analysis block of a skill report. Same numbers for every viewer; only the reference threshold depends on the viewer."""
        if player['position'] not in POSITIONS:
            return None
        inputs = self._p4_inputs(team)
        matches, by_player, _videos = inputs
        body, reused = self._player_analysis(team, player, inputs)
        positions = {p['actor_id']: p['position'] for p in self._players(team)}
        minimum = A.POSITION_GROUP_MIN_STAFF if viewer_role in STAFF else A.POSITION_GROUP_MIN_PLAYER
        metrics = [{'metric': f['value']['metric'], 'fact': f,
                    'reference': A.position_reference(by_player, positions, f['value']['metric'], matches, position=player['position'], min_players=minimum)}
                   for f in body['metrics']]
        return {'engine_version': body['engine_version'], 'data_version': body['data_version'], 'reused': reused, 'metrics': metrics,
                'recalculations': self._recalculations(team, 'player_skills', player['actor_id']), 'usage_policy': USAGE_POLICY}

    # ------------------------------------------------------------------ squad analysis (staff control tower)
    def _squad_analysis(self, team, inputs=None, reason='on_demand'):
        inputs = inputs or self._p4_inputs(team)
        matches, by_player, _videos = inputs
        players = sorted((p for p in self._players(team) if p['position'] in POSITIONS), key=lambda p: p['actor_id'])
        positions = {p['actor_id']: p['position'] for p in players}
        everything = [r for rows in by_player.values() for r in rows]
        version = digest(['squad', A.ENGINE_VERSION, A.records_version(everything), [m['match_id'] for m in matches], sorted(positions.items())])[:16]

        def compute():
            metrics = []
            for key, spec in METRICS.items():
                users = [p for p in players if key in POSITIONS[p['position']]['metrics']]
                rows = []
                for p in users:                                  # stable id order, never by value
                    f = A.player_metric(by_player.get(p['actor_id'], []), key, matches)
                    rows.append({'player_id': p['actor_id'], 'position': p['position'], 'status': f['status'], 'sample_size': f['sample_size'],
                                 'total': f['value']['total'], 'series': [{k: v for k, v in pt.items() if k != 'evidence'} for pt in f['value']['series']]})
                metrics.append({'metric': key, 'ko': spec['ko'], 'formula': spec['formula'], 'higher_is_better': spec['higher_is_better'],
                                'team': A.team_metric(everything, key, matches),
                                'positions': {pos: A.position_reference(by_player, positions, key, matches, position=pos, min_players=A.POSITION_GROUP_MIN_STAFF)
                                              for pos in sorted({p['position'] for p in users})},
                                'players': rows})
            return {'engine_version': A.ENGINE_VERSION, 'data_version': version, 'metrics': metrics}
        return self._cached(team, 'squad', 'team', version, compute, reason)

    def squad_board(self, token):
        """Whole-squad skill graph data (staff only): pooled team line, pooled position lines and each player's own line. Not a ranking."""
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            inputs = self._p4_inputs(team)
            body, reused = self._squad_analysis(team, inputs)
            names = self._names(team)
            for m in body['metrics']:
                for row in m['players']:
                    row['display_name'] = names.get(row['player_id'], row['player_id'])
            return {**body, 'reused': reused, 'usage_policy': USAGE_POLICY, 'recalculations': self._recalculations(team, 'squad', 'team'),
                    'matches': [{'match_id': m['match_id'], 'opponent': m['opponent'], 'starts_at': m['starts_at']} for m in inputs[0]]}

    def skills_version(self, token, player_id=None):
        """Cheap freshness check for an open graph: the client re-reads the graph only when this version changes."""
        with self.wf.lock:
            person = self._auth(token)
            team = person['team_id']
            if person['role'] == 'player':
                if player_id not in (None, person['actor_id']):
                    raise PermissionError('players can only view their own records')
                player_id = person['actor_id']
            inputs = self._p4_inputs(team)
            if player_id:
                player = self._player(team, player_id)
                version = view = None
                if player['position'] in POSITIONS:
                    version = self._player_version(player, inputs)
                    # What this viewer's graph shows also includes the same-position reference line, which moves when a
                    # teammate's record changes. view_version covers exactly what is shown to this viewer (a withheld
                    # reference contributes nothing), so the open graph refreshes without exposing anyone's update.
                    matches, by_player, _v = inputs
                    positions = {p['actor_id']: p['position'] for p in self._players(team)}
                    minimum = A.POSITION_GROUP_MIN_STAFF if person['role'] in STAFF else A.POSITION_GROUP_MIN_PLAYER
                    refs = [A.position_reference(by_player, positions, k, matches, position=player['position'], min_players=minimum)
                            for k in POSITIONS[player['position']]['metrics']]
                    view = digest(['skill-view', version, [[r['status'], (r['value'] or {}).get('total'), (r['value'] or {}).get('series')] for r in refs]])[:16]
                return {'scope': 'player', 'player_id': player_id, 'data_version': version, 'view_version': view, 'now': self._now(team)}
            matches, by_player, _v = inputs
            everything = [r for rows in by_player.values() for r in rows]
            return {'scope': 'squad', 'data_version': digest(['squad-live', A.records_version(everything), [m['match_id'] for m in matches]])[:16], 'now': self._now(team)}

    def _refresh_snapshots(self, team, job):
        """Record update -> recalculation record. Recomputes only the players named by the trigger (all players after a match)."""
        trig = self.db.execute('SELECT kind,payload FROM tm_trigger WHERE team_id=? AND trigger_id=?', (team, job['trigger_id'])).fetchone()
        info = json.loads(trig['payload']) if trig else {}
        people = self._people(team)
        targets = info.get('players') or [p['actor_id'] for p in self._players(team)]
        inputs = self._p4_inputs(team)
        out = []
        for pid in sorted(set(targets)):
            player = people.get(pid)
            if not player or player['role'] != 'player' or player['position'] not in POSITIONS:
                continue
            before = self._recalculations(team, 'player_skills', pid, limit=1)
            body, reused = self._player_analysis(team, player, inputs, reason=trig['kind'] if trig else 'routine')
            out.append({'player_id': pid, 'data_version': body['data_version'], 'previous_version': before[0]['data_version'] if before else None,
                        'recalculated': not reused})
        squad, squad_reused = self._squad_analysis(team, inputs, reason=trig['kind'] if trig else 'routine')
        return {'snapshots': out, 'squad': {'data_version': squad['data_version'], 'recalculated': not squad_reused}}

    # ------------------------------------------------------------------ training outcome -> next work
    def _training_carry(self, team, player_id):
        """Latest coach-recorded result of this player's delivered training task (an input of the next preparation)."""
        row = self.db.execute("SELECT w.work_id,w.payload,o.outcome,o.created_at FROM tm_work_outcome o JOIN tm_work w ON w.team_id=o.team_id AND w.work_id=o.work_id "
                              "WHERE o.team_id=? AND w.player_id=? AND w.routine='training_task' ORDER BY o.created_at DESC,o.rowid DESC LIMIT 1", (team, player_id)).fetchone()
        if not row or row['outcome'] not in CARRY_OUTCOMES:
            return None
        metric = (json.loads(row['payload']).get('details') or {}).get('metric')
        return {'work_id': row['work_id'], 'metric': metric, 'outcome': row['outcome']} if metric in METRICS else None

    def _r_outcome_followup(self, team, job, now):
        work = self._work(team, job['subject_id'])
        outcome = self.db.execute('SELECT outcome,notes,actor_id FROM tm_work_outcome WHERE team_id=? AND work_id=?', (team, work['work_id'])).fetchone()
        if not outcome:
            return {'skipped': 'no outcome'}
        result = {'outcome': outcome['outcome'], **self._refresh_preps(team, job, '훈련 결과 기록')}
        metric = (work['payload'].get('details') or {}).get('metric')
        if work['routine'] != 'training_task' or outcome['outcome'] not in ('partly_done', 'not_done') or metric not in METRICS:
            return result                                         # a finished task needs no new staff work; the next prep already reflects it
        name = self._names(team).get(work['player_id'], work['player_id'])
        ko = OUTCOME_KO[outcome['outcome']]
        pts = [{'text': f"{name} · {METRICS[metric]['ko']} 과제 {ko} — 다음 훈련에 이어서 배정할지 검토", 'refs': [f"work:{work['work_id']}", f'metric:{metric}']},
               {'text': '코치 기록: ' + outcome['notes'], 'refs': [f"work:{work['work_id']}"]},
               {'text': '다음 경기 준비 자료의 중점에 이 결과를 반영했습니다.', 'refs': []}]
        payload = {'title': f'{name} 훈련 과제 후속', 'summary': summary(f'훈련 과제 {ko} — 이어서 진행할지 검토', pts),
                   'details': {'source_work_id': work['work_id'], 'metric': metric, 'outcome': outcome['outcome'], 'recorded_by': outcome['actor_id']}}
        wid, created = self._create_work(team, job, routine='outcome_followup', subject_id=work['work_id'], match_id=work['match_id'], player_id=work['player_id'],
                                         payload=payload, audience='staff', dedupe_key=f"outcome_followup:{work['work_id']}")
        return {**result, 'work_id': wid, 'created': created}

    # ------------------------------------------------------------------ same-position personalization record
    def _personalization(self, team, match_id):
        """For the director brief: do same-position players have different preparation material, and from which sources?"""
        people = self._people(team)
        groups = {}
        for row in self.db.execute("SELECT work_id,player_id,payload,state FROM tm_work WHERE team_id=? AND match_id=? AND routine='player_prep' ORDER BY player_id", (team, match_id)):
            payload = json.loads(row['payload'])
            person = people.get(row['player_id'])
            if not person or row['state'] in ('cancelled', 'rejected'):
                continue
            pts = payload['summary']['points']
            groups.setdefault(person['position'], []).append({
                'player_id': row['player_id'], 'work_id': row['work_id'], 'focus_metric': (payload.get('focus') or {}).get('metric'),
                'focus_reason': (payload.get('focus') or {}).get('reason'), 'material_hash': digest([p['text'] for p in pts])[:12],
                'sources': sorted({s['layer'] for s in (payload.get('details') or {}).get('synthesis', [])})})
        out = []
        for position, rows in sorted(groups.items()):
            hashes = [r['material_hash'] for r in rows]
            out.append({'position': position, 'players': rows, 'compared': len(rows) > 1, 'all_different': len(rows) > 1 and len(set(hashes)) == len(hashes)})
        return out

    # ------------------------------------------------------------------ prepared home blocks
    def _briefing(self, team, person, nxt):
        """The briefing is prepared before anyone asks. Home only points at it; it never starts a new analysis."""
        if not nxt:
            return {'status': 'no_match'}
        base = {'match_id': nxt['match_id'], 'opponent': nxt['opponent'], 'starts_at': nxt['starts_at']}
        if person['role'] == 'player':
            row = self.db.execute("SELECT d.work_id,d.version,d.payload,d.created_at FROM tm_work_delivery d JOIN tm_work w ON w.team_id=d.team_id AND w.work_id=d.work_id "
                                  "WHERE d.team_id=? AND d.recipient_id=? AND w.match_id=? AND w.routine='player_prep' ORDER BY d.version DESC LIMIT 1",
                                  (team, person['actor_id'], nxt['match_id'])).fetchone()
            if not row:
                return {**base, 'status': 'waiting_for_approval'}
            payload = json.loads(row['payload'])
            ack = self.db.execute('SELECT 1 FROM tm_work_ack WHERE team_id=? AND work_id=? AND version=? AND actor_id=?', (team, row['work_id'], row['version'], person['actor_id'])).fetchone()
            return {**base, 'status': 'ready', 'work_id': row['work_id'], 'version': row['version'], 'title': payload.get('title'), 'summary': payload['summary'],
                    'prepared_at': row['created_at'], 'acknowledged': bool(ack)}
        row = self.db.execute("SELECT work_id FROM tm_work WHERE team_id=? AND match_id=? AND routine='prematch_brief' AND state NOT IN ('cancelled','rejected') "
                              'ORDER BY created_at DESC,rowid DESC LIMIT 1', (team, nxt['match_id'])).fetchone()
        if row:
            w = self._work(team, row['work_id'])
            return {**base, 'status': 'ready', 'work_id': w['work_id'], 'state': w['state'], 'version': w['version'], 'title': w['payload'].get('title'),
                    'summary': w['payload']['summary'], 'prepared_at': w['created_at'], 'personalization': (w['payload'].get('details') or {}).get('personalization')}
        job = self.db.execute("SELECT due_at FROM tm_job WHERE team_id=? AND subject_id=? AND routine='prematch_brief' AND state='pending' ORDER BY due_at LIMIT 1",
                              (team, nxt['match_id'])).fetchone()
        return {**base, 'status': 'scheduled', 'due_at': job['due_at']} if job else {**base, 'status': 'not_scheduled'}

    def _home_graph(self, team, person, focus=None):
        """Player: own line for the focus metric. Staff: the pooled squad line that fell most in the latest match (else the first measured one)."""
        if person['role'] == 'player':
            player = self._player(team, person['actor_id'])
            if player['position'] not in POSITIONS:
                return None
            view = self._skill_view(team, player, 'player')
            chosen = next((m for m in view['metrics'] if m['metric'] == focus), None)
            reason = 'focus_metric'
            if chosen is None:
                chosen, reason = next((m for m in view['metrics'] if m['fact']['status'] != 'unmeasured'), view['metrics'][0]), 'first_measured'
            return {'scope': 'player', 'metric': chosen['metric'], 'ko': METRICS[chosen['metric']]['ko'], 'reason': reason, 'fact': chosen['fact'],
                    'reference': chosen['reference'], 'data_version': view['data_version']}
        body, _reused = self._squad_analysis(team)
        measured = [m for m in body['metrics'] if m['team']['status'] != 'unmeasured']
        if not measured:
            return {'scope': 'squad', 'metric': None, 'data_version': body['data_version']}
        declines = []
        for m in measured:
            prev = m['team']['value']['change']['value'].get('previous_match')
            if prev and prev['direction'] == 'worse' and not prev['small_sample']:
                declines.append((abs(prev['delta']), m['metric'], m))
        chosen, reason = (max(declines, key=lambda d: (d[0], d[1]))[2], 'largest_team_decline') if declines else (measured[0], 'first_measured')
        return {'scope': 'squad', 'metric': chosen['metric'], 'ko': chosen['ko'], 'formula': chosen['formula'], 'reason': reason, 'team': chosen['team'],
                'data_version': body['data_version']}

    # ------------------------------------------------------------------ chat from existing analysis
    def _chat_skills(self, team, person):
        """Skill questions are answered from the stored analysis of the current data version; nothing is recomputed for a repeat."""
        if person['role'] == 'player':
            me = self._player(team, person['actor_id'])
            if me['position'] not in POSITIONS:
                return {'answer_source': 'none', 'summary': summary('아직 측정된 기록이 없습니다', [])}
            body, reused = self._player_analysis(team, me)
            pts = []
            for f in sorted(body['metrics'], key=lambda f: _decline_first(f['value']['change']['value'])):
                line = change_text(f['value']['change']['value']) if f['status'] != 'unmeasured' else None
                if line:
                    pts.append({'text': f"{f['value']['ko']}: {line}", 'refs': [f"metric:{f['value']['metric']}", f"analysis:{f['data_version']}"]})
            return {'answer_source': 'skill_engine', 'analysis': {'data_version': body['data_version'], 'reused': reused, 'engine_version': body['engine_version']},
                    'summary': summary(f"{me['display_name']} 님의 최근 기록입니다", pts[:3] or [{'text': '아직 측정된 기록이 없습니다.', 'refs': []}])}
        body, reused = self._squad_analysis(team)
        pts = []
        for m in sorted(body['metrics'], key=lambda m: _decline_first(m['team']['value']['change']['value'])):
            line = change_text(m['team']['value']['change']['value']) if m['team']['status'] != 'unmeasured' else None
            if line:
                pts.append({'text': f"팀 {m['ko']}: {line.replace('내 이전 기록', '이전 기록')}", 'refs': [f"metric:{m['metric']}", f"analysis:{m['team']['data_version']}"]})
        return {'answer_source': 'analysis_engine', 'analysis': {'data_version': body['data_version'], 'reused': reused, 'engine_version': body['engine_version']},
                'summary': summary('팀 기록 요약입니다 (선수단 합산)', pts[:3] or [{'text': '아직 측정된 기록이 없습니다.', 'refs': []}])}

    def _timeline_domains(self, team, work_ids):
        counts = {d: 0 for d in DOMAINS}
        for wid in work_ids:
            row = self.db.execute('SELECT domain FROM tm_work WHERE team_id=? AND work_id=?', (team, wid)).fetchone()
            counts[row['domain']] += 1
        return [{'domain': d, 'ko': DOMAINS[d], 'work_items': n} for d, n in counts.items()]
