"""CREWUS Phase 3: team intelligence, skill records, proactive routines and staff work items.

One agent, six work domains (see `crewus.routines.DOMAINS`). This module shares the Phase 1/2
SQLite database, sessions and transaction lock with `crewus.workflow.Workflow`; it never opens
a second connection. Guarantees enforced here, independent of any language model:
  - nothing reaches a player without the director's approval of that exact version + hash;
  - one delivery per work version; a stale, revoked or cancelled item cannot be delivered;
  - a player only ever reads their own records, goals and delivered work;
  - private notes are visible to their author only and never enter generated work, until the
    author explicitly shares them;
  - jobs and work items have unique dedupe keys, so replays, double clicks and restarts do not
    duplicate work; running jobs carry a lease and are recovered after a crash;
  - every row records origin: 'demo_replay' (virtual clock / fixtures) vs 'operational'.
P0 work text is produced by deterministic templates (generator recorded in each payload).
"""
from __future__ import annotations

import csv
import io
import json
import math
import secrets
import time
from hashlib import sha256
from pathlib import Path

from .domain import digest
from .prep import applicable_knowledge, compose_player_prep, select_focus
from .report import summary, summary_errors
from .routines import DOMAINS, LEASE_SECONDS, MAX_ATTEMPTS, ROUTINES, TRIGGER_KO, planned_jobs
from .skills import METRICS, POSITIONS, SKILLS, USAGE_POLICY, compute, pct, player_report, record_errors, series
from .team4 import SCHEMA as P4_SCHEMA, Phase4Mixin

STAFF = ('director', 'coach')
SYSTEM = 'crewus'
KNOWLEDGE_KINDS = ('philosophy', 'coaching_method', 'player_note', 'team_principle', 'opponent_note')
SCOPES = ('team', 'position', 'player', 'opponent', 'match')
TOPICS = tuple(SKILLS) + ('workload', 'communication')
STANCES = ('emphasize', 'avoid', 'limit')
WORK_STATES = ('draft', 'approved', 'stale', 'rejected', 'cancelled', 'delivered', 'acknowledged', 'completed')
DEMO_PEOPLE = {
    'director': ('감독', None, None, 'ko'), 'coach': ('리시브·수비 코치', None, 'reception', 'ko'),
    'coach2': ('공격 코치', None, 'attack', 'ko'), 'player': ('선수 A', 'OH', None, 'ko'),
    'player2': ('선수 B', 'OH', None, 'en'), 'player3': ('선수 C', 'L', None, 'ko'),
}
DEMO_ASSIGNMENTS = (('coach', 'player'), ('coach', 'player3'), ('coach2', 'player2'))


def _j(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _t(value, label, *, limit=600, empty=False):
    if not isinstance(value, str) or (not empty and not value.strip()) or len(value) > limit:
        raise ValueError(f'invalid {label}')
    return value.strip()


def _id(prefix):
    return f'{prefix}-{secrets.token_hex(6)}'


def _time(value, label='time'):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'invalid {label}')
    return float(value)


def _ref(value, label='id'):
    if not isinstance(value, str) or not value or len(value) > 120:
        raise ValueError(f'invalid {label}')
    return value


class TeamOps(Phase4Mixin):
    def __init__(self, wf, agent=None):
        """`agent` turns on the Deep Agents pass for per-player preparation: {'mode': 'local', 'model': ..., 'model_instance': None}.
        Without it every routine is the deterministic template (Phase 3/4 behaviour, unchanged)."""
        self.wf, self.db, self.agent = wf, wf.db, agent
        with wf.lock:
            self.db.executescript('''
            CREATE TABLE IF NOT EXISTS tm_person(team_id TEXT,actor_id TEXT,display_name TEXT NOT NULL,position TEXT,specialty TEXT,
                origin TEXT NOT NULL,PRIMARY KEY(team_id,actor_id),FOREIGN KEY(team_id,actor_id) REFERENCES wf_member(team_id,actor_id));
            CREATE TABLE IF NOT EXISTS tm_assignment(team_id TEXT,coach_id TEXT,player_id TEXT,PRIMARY KEY(team_id,coach_id,player_id));
            CREATE TABLE IF NOT EXISTS tm_clock(team_id TEXT PRIMARY KEY,mode TEXT NOT NULL CHECK(mode IN ('real','virtual')),now REAL);
            CREATE TABLE IF NOT EXISTS tm_match(team_id TEXT,match_id TEXT,opponent TEXT NOT NULL,starts_at REAL NOT NULL,venue TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('scheduled','live','final','cancelled')),version INTEGER NOT NULL,origin TEXT NOT NULL,
                created_by TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,PRIMARY KEY(team_id,match_id));
            CREATE TABLE IF NOT EXISTS tm_training(team_id TEXT,session_id TEXT,starts_at REAL NOT NULL,ends_at REAL NOT NULL,focus TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('scheduled','ended','cancelled')),origin TEXT NOT NULL,created_by TEXT NOT NULL,
                PRIMARY KEY(team_id,session_id));
            CREATE TABLE IF NOT EXISTS tm_video(team_id TEXT,video_id TEXT,match_id TEXT,label TEXT NOT NULL,
                content_kind TEXT NOT NULL CHECK(content_kind IN ('synthetic','consented')),sha256 TEXT,rights_note TEXT NOT NULL,
                origin TEXT NOT NULL,registered_by TEXT NOT NULL,created_at REAL NOT NULL,PRIMARY KEY(team_id,video_id));
            CREATE TABLE IF NOT EXISTS tm_stat(team_id TEXT,record_id TEXT,player_id TEXT NOT NULL,match_id TEXT NOT NULL,skill TEXT NOT NULL,
                outcome TEXT NOT NULL,count INTEGER NOT NULL,source TEXT NOT NULL CHECK(source IN ('manual','verified_file','demo_fixture')),
                source_ref TEXT NOT NULL,entered_by TEXT NOT NULL,created_at REAL NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('active','superseded')),superseded_by TEXT,correction_reason TEXT,
                PRIMARY KEY(team_id,record_id));
            CREATE INDEX IF NOT EXISTS tm_stat_player ON tm_stat(team_id,player_id,status);
            CREATE TABLE IF NOT EXISTS tm_knowledge(team_id TEXT,knowledge_id TEXT,author_id TEXT NOT NULL,author_role TEXT NOT NULL,kind TEXT NOT NULL,
                scope_type TEXT NOT NULL,scope_id TEXT NOT NULL,text TEXT NOT NULL,
                persistence TEXT NOT NULL CHECK(persistence IN ('standing','one_time')),
                visibility TEXT NOT NULL CHECK(visibility IN ('team_staff','private')),
                status TEXT NOT NULL CHECK(status IN ('active','archived')),topic TEXT,stance TEXT,version INTEGER NOT NULL,
                source TEXT NOT NULL,source_ref TEXT,origin TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,
                PRIMARY KEY(team_id,knowledge_id));
            CREATE TABLE IF NOT EXISTS tm_knowledge_version(team_id TEXT,knowledge_id TEXT,version INTEGER,body TEXT NOT NULL,actor_id TEXT NOT NULL,
                change TEXT NOT NULL,at REAL NOT NULL,PRIMARY KEY(team_id,knowledge_id,version,change));
            CREATE TABLE IF NOT EXISTS tm_knowledge_conflict(team_id TEXT,conflict_id TEXT,a_id TEXT NOT NULL,b_id TEXT NOT NULL,topic TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('open','resolved')),resolution TEXT,resolved_by TEXT,created_at REAL NOT NULL,resolved_at REAL,
                PRIMARY KEY(team_id,conflict_id));
            CREATE TABLE IF NOT EXISTS tm_request(team_id TEXT,request_id TEXT,actor_id TEXT NOT NULL,kind TEXT NOT NULL,result TEXT NOT NULL,
                created_at REAL NOT NULL,PRIMARY KEY(team_id,request_id));
            CREATE TABLE IF NOT EXISTS tm_goal(team_id TEXT,goal_id TEXT,player_id TEXT NOT NULL,metric TEXT,text TEXT NOT NULL,proposed_by TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('proposed','approved','rejected','archived')),decided_by TEXT,version INTEGER NOT NULL,
                origin TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,PRIMARY KEY(team_id,goal_id));
            CREATE TABLE IF NOT EXISTS tm_trigger(team_id TEXT,trigger_id TEXT,kind TEXT NOT NULL,subject_id TEXT NOT NULL,payload TEXT NOT NULL,
                origin TEXT NOT NULL,actor_id TEXT NOT NULL,occurred_at REAL NOT NULL,idem_key TEXT NOT NULL,
                PRIMARY KEY(team_id,trigger_id),UNIQUE(team_id,idem_key));
            CREATE TABLE IF NOT EXISTS tm_job(team_id TEXT,job_id TEXT,routine TEXT NOT NULL,subject_id TEXT NOT NULL,due_at REAL NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','running','done','cancelled','failed')),dedupe_key TEXT NOT NULL,trigger_id TEXT NOT NULL,
                lease_until REAL,attempts INTEGER NOT NULL,result TEXT,origin TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,
                PRIMARY KEY(team_id,job_id),UNIQUE(team_id,dedupe_key));
            CREATE TABLE IF NOT EXISTS tm_work(team_id TEXT,work_id TEXT,domain TEXT NOT NULL,routine TEXT NOT NULL,subject_id TEXT NOT NULL,
                match_id TEXT,player_id TEXT,audience TEXT NOT NULL CHECK(audience IN ('staff','director','player')),state TEXT NOT NULL,
                version INTEGER NOT NULL,payload TEXT NOT NULL,payload_hash TEXT NOT NULL,origin TEXT NOT NULL,dedupe_key TEXT NOT NULL,
                job_id TEXT,created_at REAL NOT NULL,updated_at REAL NOT NULL,PRIMARY KEY(team_id,work_id),UNIQUE(team_id,dedupe_key));
            CREATE TABLE IF NOT EXISTS tm_work_revision(team_id TEXT,work_id TEXT,version INTEGER,payload_hash TEXT NOT NULL,payload TEXT NOT NULL,
                actor_id TEXT NOT NULL,reason TEXT NOT NULL,created_at REAL NOT NULL,PRIMARY KEY(team_id,work_id,version));
            CREATE TABLE IF NOT EXISTS tm_work_review(id INTEGER PRIMARY KEY AUTOINCREMENT,team_id TEXT,work_id TEXT,version INTEGER,payload_hash TEXT NOT NULL,
                actor_id TEXT NOT NULL,decision TEXT NOT NULL CHECK(decision IN ('approved','rejected','cancelled','revoked','stale')),
                reason TEXT NOT NULL,created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS tm_work_delivery(team_id TEXT,work_id TEXT,version INTEGER,payload_hash TEXT NOT NULL,recipient_id TEXT NOT NULL,
                payload TEXT NOT NULL,created_at REAL NOT NULL,PRIMARY KEY(team_id,work_id,version));
            CREATE TABLE IF NOT EXISTS tm_work_ack(team_id TEXT,work_id TEXT,version INTEGER,actor_id TEXT,response TEXT NOT NULL,created_at REAL NOT NULL,
                PRIMARY KEY(team_id,work_id,version,actor_id));
            CREATE TABLE IF NOT EXISTS tm_work_outcome(team_id TEXT,work_id TEXT,outcome TEXT NOT NULL,notes TEXT NOT NULL,actor_id TEXT NOT NULL,
                created_at REAL NOT NULL,PRIMARY KEY(team_id,work_id));
            CREATE TABLE IF NOT EXISTS tm_chat(team_id TEXT,chat_id TEXT,actor_id TEXT NOT NULL,question TEXT NOT NULL,answer TEXT NOT NULL,
                created_at REAL NOT NULL,PRIMARY KEY(team_id,chat_id));
            CREATE TABLE IF NOT EXISTS ag_run(team_id TEXT,run_id TEXT,kind TEXT NOT NULL,subject_id TEXT NOT NULL,player_id TEXT,scope_hash TEXT NOT NULL,
                status TEXT NOT NULL,model TEXT,contract TEXT NOT NULL,elapsed_seconds REAL,record TEXT NOT NULL,origin TEXT NOT NULL,created_at REAL NOT NULL,
                wall_at REAL NOT NULL,PRIMARY KEY(team_id,run_id));
            CREATE INDEX IF NOT EXISTS ag_run_scope ON ag_run(team_id,kind,subject_id,player_id,scope_hash);
            ''' + P4_SCHEMA)

    # ------------------------------------------------------------------ basics
    def _tx(self):
        return self.wf._tx()

    def _auth(self, token, allowed=('director', 'coach', 'player')):
        return self.wf._auth(token, allowed)

    def _now(self, team):
        row = self.db.execute('SELECT mode,now FROM tm_clock WHERE team_id=?', (team,)).fetchone()
        return row['now'] if row and row['mode'] == 'virtual' else time.time()

    def _origin(self, team):
        row = self.db.execute('SELECT mode FROM tm_clock WHERE team_id=?', (team,)).fetchone()
        return 'demo_replay' if row and row['mode'] == 'virtual' else 'operational'

    def _people(self, team):
        rows = self.db.execute('''SELECT m.actor_id,m.role,p.display_name,p.position,p.specialty,l.language FROM wf_member m
            LEFT JOIN tm_person p ON p.team_id=m.team_id AND p.actor_id=m.actor_id
            LEFT JOIN wf_member_locale l ON l.team_id=m.team_id AND l.actor_id=m.actor_id WHERE m.team_id=? ORDER BY m.actor_id''', (team,))
        return {r['actor_id']: {**dict(r), 'display_name': r['display_name'] or r['actor_id'], 'language': r['language'] or 'ko'} for r in rows}

    def _names(self, team):
        return {k: v['display_name'] for k, v in self._people(team).items()}

    def _players(self, team):
        return [p for p in self._people(team).values() if p['role'] == 'player']

    def _assigned(self, team, coach):
        return {r['player_id'] for r in self.db.execute('SELECT player_id FROM tm_assignment WHERE team_id=? AND coach_id=?', (team, coach))}

    def _coaches_of(self, team, player):
        return {r['coach_id'] for r in self.db.execute('SELECT coach_id FROM tm_assignment WHERE team_id=? AND player_id=?', (team, player))}

    def _player(self, team, player_id):
        person = self._people(team).get(player_id)
        if not person or person['role'] != 'player':
            raise KeyError('player not found')
        return person

    def _replayed(self, team, person, request_id, kind):
        """Client request id: a repeated submit (double click, retry) returns the first result instead of new work."""
        if request_id is None:
            return None
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 80:
            raise ValueError('invalid request id')
        row = self.db.execute('SELECT * FROM tm_request WHERE team_id=? AND request_id=?', (team, request_id)).fetchone()
        if row is None:
            return None
        if row['actor_id'] != person['actor_id'] or row['kind'] != kind:
            raise ValueError('request id already used for another request')
        return {**json.loads(row['result']), 'duplicate': True}

    def _remember(self, team, person, request_id, kind, result):
        if request_id is not None:
            self.db.execute('INSERT INTO tm_request VALUES (?,?,?,?,?,?)', (team, request_id, person['actor_id'], kind, _j(result), self._now(team)))
        return result

    def _can_write_player(self, person, player_id):
        if person['role'] == 'director':
            return True
        return person['role'] == 'coach' and player_id in self._assigned(person['team_id'], person['actor_id'])

    # ------------------------------------------------------------------ demo bootstrap
    def seed_demo_team(self, *, now=None):
        """Synthetic demo season for the loopback demo team only. Pseudonymous people, fictional opponents."""
        team = 'demo-team'
        with self._tx():
            if self.db.execute("SELECT 1 FROM tm_clock WHERE team_id=?", (team,)).fetchone():
                return False
            for actor, (name, position, specialty, language) in DEMO_PEOPLE.items():
                role = 'director' if actor == 'director' else ('coach' if actor.startswith('coach') else 'player')
                self.db.execute('INSERT OR IGNORE INTO wf_member VALUES (?,?,?)', (team, actor, role))
                self.db.execute('INSERT OR IGNORE INTO wf_member_locale VALUES (?,?,?)', (team, actor, language))
                self.db.execute('INSERT OR IGNORE INTO tm_person VALUES (?,?,?,?,?,?)', (team, actor, name, position, specialty, 'demo_fixture'))
            for coach, player in DEMO_ASSIGNMENTS:
                self.db.execute('INSERT OR IGNORE INTO tm_assignment VALUES (?,?,?)', (team, coach, player))
            start = float(now if now is not None else 1_797_000_000)  # fixed virtual epoch so demo runs are reproducible
            self.db.execute('INSERT INTO tm_clock VALUES (?,?,?)', (team, 'virtual', start))
            from .demo_season import FINAL_MATCHES, STAT_LINES, KNOWLEDGE, GOALS, NEXT_MATCH
            for i, (mid, opponent, days_ago) in enumerate(FINAL_MATCHES):
                at = start - days_ago * 86400
                self.db.execute('INSERT INTO tm_match VALUES (?,?,?,?,?,?,?,?,?,?,?)', (team, mid, opponent, at, '데모 체육관', 'final', 1, 'demo_replay', 'director', at, at))
            for n, (player, mid, skill, outcome, count) in enumerate(STAT_LINES):
                self.db.execute('INSERT INTO tm_stat VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (team, f'demo-stat-{n:04d}', player, mid, skill, outcome, count, 'demo_fixture', 'crewus/demo_season.py', 'director', start, 'active', None, None))
            for n, k in enumerate(KNOWLEDGE):
                kid = f'demo-k-{n:02d}'
                body = {**k, 'version': 1}
                self.db.execute('INSERT INTO tm_knowledge VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (team, kid, k['author_id'], k['author_role'], k['kind'], k['scope_type'], k['scope_id'], k['text'], k['persistence'],
                                 k['visibility'], 'active', k.get('topic'), k.get('stance'), 1, 'explicit', None, 'demo_replay', start, start))
                self.db.execute('INSERT INTO tm_knowledge_version VALUES (?,?,?,?,?,?,?)', (team, kid, 1, _j(body), k['author_id'], 'created', start))
            for n, g in enumerate(GOALS):
                self.db.execute('INSERT INTO tm_goal VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (team, f'demo-goal-{n}', g['player_id'], g['metric'], g['text'],
                                g['proposed_by'], 'approved', 'director', 1, 'demo_replay', start, start))
            opponent, days = NEXT_MATCH
            at = start + days * 86400
            self.db.execute('INSERT INTO tm_match VALUES (?,?,?,?,?,?,?,?,?,?,?)', (team, 'demo-match-next', opponent, at, '데모 체육관', 'scheduled', 1,
                                                                                  'demo_replay', 'director', start, start))
            self._emit(team, {'actor_id': 'director'}, 'match_scheduled', 'demo-match-next', {'opponent': opponent, 'starts_at': at, 'version': 1},
                       'demo-seed-next-match')
            return True

    # ------------------------------------------------------------------ clock & schedule
    def clock(self, token):
        with self.wf.lock:
            person = self._auth(token)
            team = person['team_id']
            row = self.db.execute('SELECT mode FROM tm_clock WHERE team_id=?', (team,)).fetchone()
            return {'now': self._now(team), 'mode': row['mode'] if row else 'real', 'origin': self._origin(team)}

    def advance_clock(self, token, hours):
        """Virtual-time demo only. Real teams use wall-clock time."""
        if type(hours) not in (int, float) or not 0 < hours <= 24 * 14:
            raise ValueError('invalid hours')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            row = self.db.execute('SELECT mode,now FROM tm_clock WHERE team_id=?', (team,)).fetchone()
            if not row or row['mode'] != 'virtual':
                raise PermissionError('virtual clock is available only for the demo replay team')
            self.db.execute('UPDATE tm_clock SET now=? WHERE team_id=?', (row['now'] + hours * 3600, team))
        return self.run_due(token)

    def _match(self, team, match_id):
        row = self.db.execute('SELECT * FROM tm_match WHERE team_id=? AND match_id=?', (team, match_id)).fetchone()
        if not row:
            raise KeyError('match not found')
        return dict(row)

    def _matches(self, team, *, status=None, before=None):
        rows = [dict(r) for r in self.db.execute('SELECT * FROM tm_match WHERE team_id=? ORDER BY starts_at,match_id', (team,))]
        return [m for m in rows if (status is None or m['status'] == status) and (before is None or m['starts_at'] < before)]

    def schedule(self, token):
        with self.wf.lock:
            person = self._auth(token)
            team = person['team_id']
            out = {'now': self._now(team), 'origin': self._origin(team), 'matches': self._matches(team),
                   'trainings': [dict(r) for r in self.db.execute('SELECT * FROM tm_training WHERE team_id=? ORDER BY starts_at', (team,))]}
            if person['role'] in STAFF:
                out['jobs'] = [self._job_view(r) for r in self.db.execute('SELECT * FROM tm_job WHERE team_id=? ORDER BY due_at,routine', (team,))]
                out['triggers'] = [{**dict(r), 'payload': json.loads(r['payload']), 'ko': TRIGGER_KO.get(r['kind'], r['kind'])}
                                   for r in self.db.execute('SELECT * FROM tm_trigger WHERE team_id=? ORDER BY occurred_at,rowid', (team,))]
            return out

    @staticmethod
    def _job_view(r):
        value = dict(r)
        value['result'] = json.loads(value['result']) if value['result'] else None
        value['label'] = ROUTINES[value['routine']][2]
        value['domain'] = ROUTINES[value['routine']][0]
        return value

    def schedule_match(self, token, opponent, starts_at, venue='', *, request_id=None):
        opponent = _t(opponent, 'opponent', limit=80)
        venue = _t(venue, 'venue', limit=80, empty=True)
        starts_at = _time(starts_at, 'start time')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            replay = self._replayed(team, person, request_id, 'schedule_match')
            if replay:
                return replay
            now = self._now(team)
            if starts_at <= now:
                raise ValueError('match must start in the future')
            match_id = _id('match')
            self.db.execute('INSERT INTO tm_match VALUES (?,?,?,?,?,?,?,?,?,?,?)', (team, match_id, opponent, starts_at, venue, 'scheduled', 1,
                                                                                  self._origin(team), person['actor_id'], now, now))
            self._emit(team, person, 'match_scheduled', match_id, {'opponent': opponent, 'starts_at': starts_at, 'version': 1}, digest(['match', team, match_id]))
            return self._remember(team, person, request_id, 'schedule_match', {'match_id': match_id, 'duplicate': False})

    def reschedule_match(self, token, match_id, starts_at):
        starts_at = _time(starts_at, 'start time')
        match_id = _ref(match_id, 'match id')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            match = self._match(team, match_id)
            now = self._now(team)
            if match['status'] != 'scheduled' or starts_at <= now:
                raise ValueError('only a future scheduled match can be moved')
            if starts_at == match['starts_at']:
                return {'match_id': match_id, 'changed': False}
            version = match['version'] + 1
            self.db.execute('UPDATE tm_match SET starts_at=?,version=?,updated_at=? WHERE team_id=? AND match_id=?', (float(starts_at), version, now, team, match_id))
            cancelled = self._cancel_jobs(team, match_id)
            # Briefs and live-support items are tied to the old time; they are cancelled and prepared again for the new version.
            for row in self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND match_id=? AND routine IN ('prematch_brief','live_window') AND state IN ('draft','approved','stale')",
                                       (team, match_id)).fetchall():
                self._review_row(team, row['work_id'], row['version'], row['payload_hash'], person['actor_id'], 'cancelled', '일정 변경: 새 일정으로 다시 준비')
                self._set_work_state(team, row['work_id'], 'cancelled')
            self._emit(team, person, 'match_rescheduled', match_id, {'from': match['starts_at'], 'to': starts_at, 'version': version,
                                                                     'cancelled_jobs': cancelled}, digest(['reschedule', team, match_id, version]))
            return {'match_id': match_id, 'changed': True, 'version': version, 'cancelled_jobs': cancelled}

    def cancel_match(self, token, match_id, reason):
        reason = _t(reason, 'cancel reason', limit=300)
        match_id = _ref(match_id, 'match id')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            match = self._match(team, match_id)
            if match['status'] not in ('scheduled', 'live'):
                raise ValueError('match cannot be cancelled')
            now = self._now(team)
            self.db.execute("UPDATE tm_match SET status='cancelled',version=version+1,updated_at=? WHERE team_id=? AND match_id=?", (now, team, match_id))
            jobs = self._cancel_jobs(team, match_id)
            works = 0
            for row in self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND (match_id=? OR subject_id=?) AND state IN ('draft','approved','stale')", (team, match_id, match_id)).fetchall():
                self._review_row(team, row['work_id'], row['version'], row['payload_hash'], person['actor_id'], 'cancelled', '경기 취소: ' + reason)
                self._set_work_state(team, row['work_id'], 'cancelled')
                works += 1
            self._emit(team, person, 'match_cancelled', match_id, {'reason': reason, 'cancelled_jobs': jobs, 'cancelled_work': works, 'version': match['version'] + 1},
                       digest(['cancel', team, match_id]))
            return {'match_id': match_id, 'cancelled_jobs': jobs, 'cancelled_work': works}

    def set_match_status(self, token, match_id, status):
        if status not in ('live', 'final'):
            raise ValueError('invalid match status')
        match_id = _ref(match_id, 'match id')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            match = self._match(team, match_id)
            allowed = {'live': ('scheduled',), 'final': ('scheduled', 'live')}[status]
            if match['status'] == status:
                return {'match_id': match_id, 'status': status, 'duplicate': True}
            if match['status'] not in allowed:
                raise ValueError('invalid match transition')
            self.db.execute('UPDATE tm_match SET status=?,updated_at=? WHERE team_id=? AND match_id=?', (status, self._now(team), team, match_id))
            kind = 'match_started' if status == 'live' else 'match_ended'
            self._emit(team, person, kind, match_id, {'version': match['version']}, digest([kind, team, match_id]))
            return {'match_id': match_id, 'status': status, 'duplicate': False}

    def add_training(self, token, starts_at, ends_at, focus, *, request_id=None):
        focus = _t(focus, 'training focus', limit=200)
        starts_at, ends_at = _time(starts_at, 'training time'), _time(ends_at, 'training time')
        if ends_at <= starts_at:
            raise ValueError('invalid training time')
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            replay = self._replayed(team, person, request_id, 'add_training')
            if replay:
                return replay
            sid = _id('training')
            self.db.execute('INSERT INTO tm_training VALUES (?,?,?,?,?,?,?,?)', (team, sid, starts_at, ends_at, focus, 'scheduled',
                                                                               self._origin(team), person['actor_id']))
            return self._remember(team, person, request_id, 'add_training', {'session_id': sid, 'duplicate': False})

    def end_training(self, token, session_id):
        session_id = _ref(session_id, 'session id')
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            row = self.db.execute('SELECT * FROM tm_training WHERE team_id=? AND session_id=?', (team, session_id)).fetchone()
            if not row:
                raise KeyError('training not found')
            if row['status'] == 'ended':
                return {'session_id': session_id, 'duplicate': True}
            if row['status'] != 'scheduled':
                raise ValueError('training cannot end')
            self.db.execute("UPDATE tm_training SET status='ended' WHERE team_id=? AND session_id=?", (team, session_id))
            self._emit(team, person, 'training_ended', session_id, {'focus': row['focus']}, digest(['training_ended', team, session_id]))
            return {'session_id': session_id, 'duplicate': False}

    def register_video(self, token, label, content_kind, rights_note, *, match_id=None, sha=None, request_id=None):
        label = _t(label, 'video label', limit=120)
        rights_note = _t(rights_note, 'rights note', limit=300)
        if content_kind not in ('synthetic', 'consented'):
            raise ValueError('content kind must be synthetic or consented; unverified broadcast footage is not accepted')
        if sha is not None and (not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha)):
            raise ValueError('invalid sha256')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            replay = self._replayed(team, person, request_id, 'register_video')
            if replay:
                return replay
            if match_id is not None:
                self._match(team, _ref(match_id, 'match id'))
            vid = _id('video')
            self.db.execute('INSERT INTO tm_video VALUES (?,?,?,?,?,?,?,?,?,?)', (team, vid, match_id, label, content_kind, sha, rights_note,
                                                                                 self._origin(team), person['actor_id'], self._now(team)))
            self._emit(team, person, 'video_registered', vid, {'match_id': match_id, 'content_kind': content_kind}, digest(['video', team, vid]))
            return self._remember(team, person, request_id, 'register_video', {'video_id': vid, 'duplicate': False})

    # ------------------------------------------------------------------ triggers & jobs
    def _emit(self, team, person, kind, subject_id, payload, idem_key):
        if self.db.execute('SELECT 1 FROM tm_trigger WHERE team_id=? AND idem_key=?', (team, idem_key)).fetchone():
            return None
        now = self._now(team)
        trigger_id = _id('trg')
        origin = self._origin(team)
        self.db.execute('INSERT INTO tm_trigger VALUES (?,?,?,?,?,?,?,?,?)', (team, trigger_id, kind, subject_id, _j(payload), origin,
                                                                             person['actor_id'] if person else SYSTEM, now, idem_key))
        start = None
        if kind.startswith('match_'):
            start = self._match(team, subject_id)['starts_at']
        version = payload.get('version', 1) if isinstance(payload, dict) else 1
        for routine, due in planned_jobs(kind, now=now, match_start=start):
            key = f'{routine}:{subject_id}:v{version}' if kind.startswith('match_') else f'{routine}:{subject_id}:{idem_key}'
            if kind == 'match_rescheduled' and routine == 'schedule_change':
                key = f'schedule_change:{subject_id}:v{version}'
            self.db.execute('INSERT OR IGNORE INTO tm_job VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (team, _id('job'), routine, subject_id, due, 'pending', key, trigger_id, None, 0, None, origin, now, now))
        return trigger_id

    def _cancel_jobs(self, team, subject_id):
        cur = self.db.execute("UPDATE tm_job SET state='cancelled',updated_at=? WHERE team_id=? AND subject_id=? AND state='pending'",
                              (self._now(team), team, subject_id))
        return cur.rowcount

    def recover(self, team, wall=None):
        """Restart recovery: a job whose lease expired while 'running' (crash) goes back to pending, or fails after MAX_ATTEMPTS.
        Leases use wall-clock time, so moving the virtual demo clock never expires a job another request is running."""
        with self._tx():
            wall = time.time() if wall is None else wall
            now = self._now(team)
            rows = self.db.execute("SELECT * FROM tm_job WHERE team_id=? AND state='running' AND lease_until<?", (team, wall)).fetchall()
            for r in rows:
                state = 'failed' if r['attempts'] >= MAX_ATTEMPTS else 'pending'
                self.db.execute('UPDATE tm_job SET state=?,lease_until=NULL,updated_at=?,result=? WHERE team_id=? AND job_id=?',
                                (state, now, _j({'recovered_after_lease_expiry': True}), team, r['job_id']))
            return len(rows)

    def _claim(self, team, now, limit=50, wall=None):
        wall = time.time() if wall is None else wall
        with self._tx():
            rows = self.db.execute("SELECT * FROM tm_job WHERE team_id=? AND state='pending' AND due_at<=? ORDER BY due_at,rowid LIMIT ?",
                                   (team, now, limit)).fetchall()
            claimed = []
            for r in rows:
                cur = self.db.execute("UPDATE tm_job SET state='running',lease_until=?,attempts=attempts+1,updated_at=? WHERE team_id=? AND job_id=? AND state='pending'",
                                      (wall + LEASE_SECONDS, now, team, r['job_id']))
                if cur.rowcount == 1:
                    claimed.append(dict(r))
            return claimed

    def run_due(self, token):
        with self.wf.lock:
            person = self._auth(token, STAFF)
        return self.run_team(person['team_id'])

    def run_team(self, team, now=None, wall=None):
        """Scheduler tick for one team. Each job's work and its completion commit atomically."""
        now = self._now(team) if now is None else now
        self.recover(team, wall)
        if self.agent:
            self._agent_prep_pass(team, now)     # model calls happen here, outside any transaction; the jobs below only read the verified selections
        done = []
        for job in self._claim(team, now, wall=wall):
            try:
                with self._tx():
                    current = self.db.execute('SELECT state FROM tm_job WHERE team_id=? AND job_id=?', (team, job['job_id'])).fetchone()
                    if current['state'] != 'running':
                        continue  # cancelled while queued
                    result = getattr(self, '_r_' + job['routine'])(team, job, now)
                    self.db.execute("UPDATE tm_job SET state='done',lease_until=NULL,result=?,updated_at=? WHERE team_id=? AND job_id=?",
                                    (_j(result), now, team, job['job_id']))
                done.append({'job_id': job['job_id'], 'routine': job['routine'], 'result': result})
            except Exception as exc:  # recorded by type; the job retries via lease recovery, then fails visibly
                with self._tx():
                    state = 'failed' if job['attempts'] + 1 >= MAX_ATTEMPTS else 'pending'
                    self.db.execute('UPDATE tm_job SET state=?,lease_until=NULL,result=?,updated_at=? WHERE team_id=? AND job_id=?',
                                    (state, _j({'error': type(exc).__name__}), now, team, job['job_id']))
                done.append({'job_id': job['job_id'], 'routine': job['routine'], 'error': type(exc).__name__})
        return {'now': now, 'ran': done}

    # ------------------------------------------------------------------ work items
    def _create_work(self, team, job, *, routine, subject_id, payload, audience, dedupe_key, match_id=None, player_id=None):
        existing = self.db.execute('SELECT work_id FROM tm_work WHERE team_id=? AND dedupe_key=?', (team, dedupe_key)).fetchone()
        if existing:
            return existing['work_id'], False
        domain, caps, label = ROUTINES[routine]
        payload = {'domain': domain, 'domain_ko': DOMAINS[domain], 'routine': routine, 'routine_ko': label,
                   'capabilities': payload.pop('capabilities', caps), 'generator': payload.pop('generator', 'deterministic_template_v1'),
                   'origin': self._origin(team), **payload}
        errors = summary_errors(payload.get('summary'))
        if errors:
            raise ValueError('report contract: ' + ','.join(errors))
        now = self._now(team)
        wid = _id('work')
        hashed = digest(payload)
        self.db.execute('INSERT INTO tm_work VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (team, wid, domain, routine, subject_id, match_id, player_id, audience,
                                                                                         'draft', 1, _j(payload), hashed, self._origin(team), dedupe_key,
                                                                                         job['job_id'] if job else None, now, now))
        self.db.execute('INSERT INTO tm_work_revision VALUES (?,?,?,?,?,?,?,?)', (team, wid, 1, hashed, _j(payload), SYSTEM, 'CREWUS 초안', now))
        return wid, True

    def _work(self, team, work_id):
        row = self.db.execute('SELECT * FROM tm_work WHERE team_id=? AND work_id=?', (team, work_id)).fetchone()
        if not row:
            raise KeyError('work not found')
        value = dict(row)
        value['payload'] = json.loads(value['payload'])
        return value

    def _work_full(self, team, work_id):
        value = self._work(team, work_id)
        value['revisions'] = [{**dict(r), 'payload': None} for r in self.db.execute(
            'SELECT version,payload_hash,actor_id,reason,created_at FROM tm_work_revision WHERE team_id=? AND work_id=? ORDER BY version', (team, work_id))]
        value['reviews'] = [dict(r) for r in self.db.execute('SELECT version,payload_hash,actor_id,decision,reason,created_at FROM tm_work_review WHERE team_id=? AND work_id=? ORDER BY id', (team, work_id))]
        value['deliveries'] = [dict(r) for r in self.db.execute('SELECT version,recipient_id,created_at FROM tm_work_delivery WHERE team_id=? AND work_id=? ORDER BY version', (team, work_id))]
        value['acks'] = [{**dict(r), 'response': json.loads(r['response'])} for r in self.db.execute('SELECT version,actor_id,response,created_at FROM tm_work_ack WHERE team_id=? AND work_id=?', (team, work_id))]
        outcome = self.db.execute('SELECT outcome,notes,actor_id,created_at FROM tm_work_outcome WHERE team_id=? AND work_id=?', (team, work_id)).fetchone()
        value['outcome'] = dict(outcome) if outcome else None
        return value

    def _set_work_state(self, team, work_id, state):
        assert state in WORK_STATES
        self.db.execute('UPDATE tm_work SET state=?,updated_at=? WHERE team_id=? AND work_id=?', (state, self._now(team), team, work_id))

    def _review_row(self, team, work_id, version, payload_hash, actor, decision, reason):
        self.db.execute('INSERT INTO tm_work_review(team_id,work_id,version,payload_hash,actor_id,decision,reason,created_at) VALUES (?,?,?,?,?,?,?,?)',
                        (team, work_id, version, payload_hash, actor, decision, reason, self._now(team)))

    def _new_version(self, team, work, payload, actor, reason, state='draft'):
        version = work['version'] + 1
        hashed = digest(payload)
        self.db.execute('UPDATE tm_work SET version=?,payload=?,payload_hash=?,state=?,updated_at=? WHERE team_id=? AND work_id=?',
                        (version, _j(payload), hashed, state, self._now(team), team, work['work_id']))
        self.db.execute('INSERT INTO tm_work_revision VALUES (?,?,?,?,?,?,?,?)', (team, work['work_id'], version, hashed, _j(payload), actor, reason, self._now(team)))
        return version

    def _check_version(self, work, version, payload_hash):
        if type(version) is not int or version != work['version'] or payload_hash != work['payload_hash'] or digest(work['payload']) != payload_hash:
            raise ValueError('stale or altered work version/hash')

    def _can_edit_work(self, person, work):
        if person['role'] == 'director':
            return True
        if person['role'] != 'coach' or work['audience'] == 'director':
            return False
        return work['player_id'] is None or work['player_id'] in self._assigned(person['team_id'], person['actor_id'])

    def list_work(self, token, *, state=None):
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            rows = [r['work_id'] for r in self.db.execute('SELECT work_id FROM tm_work WHERE team_id=? ORDER BY updated_at DESC,rowid DESC', (team,))]
            items = [self._work(team, w) for w in rows]
            return [i for i in items if state is None or i['state'] == state]

    def get_work(self, token, work_id):
        with self.wf.lock:
            person = self._auth(token, STAFF)
            return self._work_full(person['team_id'], work_id)

    def revise_work(self, token, work_id, version, payload_hash, *, conclusion=None, points=None, translation=None, reason=''):
        reason = _t(reason, 'revision reason', limit=600, empty=True)
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            work = self._work(team, work_id)
            self._check_version(work, version, payload_hash)
            if work['state'] not in ('draft', 'approved', 'stale'):
                raise ValueError('work cannot be revised in this state')
            if not self._can_edit_work(person, work):
                raise PermissionError('not authorized for this player')
            payload = json.loads(_j(work['payload']))
            if conclusion is not None or points is not None:
                new_points = payload['summary']['points'] if points is None else [{'text': _t(p, 'point', limit=160), 'refs': []} for p in points]
                payload['summary'] = summary(_t(conclusion, 'conclusion', limit=90) if conclusion is not None else payload['summary']['conclusion'],
                                             new_points)
                payload.setdefault('edited_by', []).append(person['actor_id'])
                if payload.get('interpreter') and translation is None:
                    payload['interpreter'] = {**payload['interpreter'], 'translation': None, 'status': 'needs_director_translation', 'translated_by': None}
            if translation is not None:
                if not payload.get('interpreter'):
                    raise ValueError('no interpreter capability in this work')
                if person['role'] != 'director':
                    raise PermissionError('only the director can provide the translation')
                payload['interpreter'] = {**payload['interpreter'], 'translation': _t(translation, 'translation', limit=2000),
                                          'status': 'director_provided', 'translated_by': person['actor_id']}
            if payload == work['payload']:
                return self._work_full(team, work_id)
            self._new_version(team, work, payload, person['actor_id'], reason or '수정')
            return self._work_full(team, work_id)

    def review_work(self, token, work_id, version, payload_hash, decision, reason=''):
        reason = _t(reason, 'review reason', limit=600, empty=True)
        if decision not in ('approved', 'rejected', 'cancelled'):
            raise ValueError('invalid review decision')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            work = self._work(team, work_id)
            self._check_version(work, version, payload_hash)
            if work['state'] != 'draft':
                raise ValueError('only a current draft can be reviewed')
            if work['routine'] == 'knowledge_conflict':
                raise ValueError('resolve a knowledge conflict by choosing which knowledge to keep')
            self._review_row(team, work_id, version, payload_hash, person['actor_id'], decision, reason)
            self._set_work_state(team, work_id, decision)
            if decision == 'approved' and work['routine'] == 'training_plan':
                self._spawn_training_tasks(team, work)
            elif work['routine'] == 'training_plan':
                self._cancel_children(team, work_id, person['actor_id'], '훈련 개선안 ' + ('거절' if decision == 'rejected' else '취소'))
            return self._work_full(team, work_id)

    def _cancel_children(self, team, plan_id, actor, reason):
        for row in self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND routine='training_task' AND subject_id=? AND state IN ('draft','approved','stale')",
                                   (team, plan_id)).fetchall():
            self._review_row(team, row['work_id'], row['version'], row['payload_hash'], actor, 'cancelled', reason)
            self._set_work_state(team, row['work_id'], 'cancelled')

    def revoke_approval(self, token, work_id, version, payload_hash, reason):
        """Approval cancellation before delivery: the item returns to draft and needs a fresh approval."""
        reason = _t(reason, 'revoke reason', limit=600)
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            work = self._work(team, work_id)
            self._check_version(work, version, payload_hash)
            if work['state'] != 'approved':
                raise ValueError('only an approved, undelivered item can be revoked')
            self._review_row(team, work_id, version, payload_hash, person['actor_id'], 'revoked', reason)
            self._set_work_state(team, work_id, 'draft')
            if work['routine'] == 'training_plan':
                self._cancel_children(team, work_id, person['actor_id'], '훈련 개선안 승인 취소')
            return self._work_full(team, work_id)

    def _approved_exact(self, team, work):
        last = self.db.execute('SELECT decision,payload_hash FROM tm_work_review WHERE team_id=? AND work_id=? AND version=? ORDER BY id DESC LIMIT 1',
                               (team, work['work_id'], work['version'])).fetchone()
        return bool(last) and last['decision'] == 'approved' and last['payload_hash'] == work['payload_hash']

    def deliver_work(self, token, work_id, version, payload_hash):
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            work = self._work(team, work_id)
            self._check_version(work, version, payload_hash)
            if self.db.execute('SELECT 1 FROM tm_work_delivery WHERE team_id=? AND work_id=? AND version=?', (team, work_id, version)).fetchone():
                return {'delivered': False, 'duplicate': True, 'work_id': work_id, 'version': version}
            if work['audience'] != 'player' or not work['player_id']:
                raise ValueError('staff work has no player delivery')
            if work['state'] != 'approved' or not self._approved_exact(team, work):
                raise ValueError('current exact approval missing')
            if work['routine'] == 'player_prep':
                match = self._match(team, work['match_id'])
                if match['status'] != 'scheduled':
                    raise ValueError('match is no longer scheduled')
                fresh = self._prep_payload(team, self._player(team, work['player_id']), match)
                if fresh['source_hash'] != work['payload'].get('source_hash'):
                    # Inputs changed after approval: never deliver the old content; prepare a new draft that needs a new approval.
                    new_version = self._regenerate_prep(team, work, fresh, person['actor_id'], '전달 직전 입력 변경 확인')
                    return {'delivered': False, 'duplicate': False, 'regenerated': True, 'work_id': work_id, 'version': new_version,
                            'reason': 'inputs changed since approval; a new draft version needs approval'}
            interp = work['payload'].get('interpreter')
            if interp and not (isinstance(interp.get('translation'), str) and interp['translation'].strip()):
                raise ValueError('interpreter translation required before delivery')
            self.wf._member(team, work['player_id'], ('player',))
            self.db.execute('INSERT INTO tm_work_delivery VALUES (?,?,?,?,?,?,?)', (team, work_id, version, payload_hash, work['player_id'],
                                                                                   _j(self.player_view(work['payload'])), self._now(team)))
            self._set_work_state(team, work_id, 'delivered')
            return {'delivered': True, 'duplicate': False, 'work_id': work_id, 'version': version}

    @staticmethod
    def player_view(payload):
        """What a player receives: the approved summary and only their own figures. No staff notes, authors' private ids or other players."""
        s = payload.get('summary', {})
        view = {'title': payload.get('title'), 'domain_ko': payload.get('domain_ko'), 'routine': payload.get('routine'),
                'summary': {'conclusion': s.get('conclusion'), 'points': [{'text': p['text'], 'refs': [r for r in p.get('refs', []) if not r.startswith('knowledge:')]}
                                                                           for p in s.get('points', [])]},
                'origin': payload.get('origin')}
        details = payload.get('details') or {}
        if 'metrics' in details:
            view['metrics'] = details['metrics']
            view['usage_policy'] = details.get('usage_policy')
        if 'goals' in details:
            view['goals'] = details['goals']
        interp = payload.get('interpreter')
        if interp and interp.get('translation'):
            view['translation'] = {'language': interp['target_language'], 'text': interp['translation']}
        return view

    def inbox(self, token):
        with self.wf.lock:
            person = self._auth(token, ('player',))
            team, actor = person['team_id'], person['actor_id']
            out = []
            for r in self.db.execute('SELECT * FROM tm_work_delivery WHERE team_id=? AND recipient_id=? ORDER BY created_at DESC', (team, actor)):
                ack = self.db.execute('SELECT response,created_at FROM tm_work_ack WHERE team_id=? AND work_id=? AND version=? AND actor_id=?',
                                      (team, r['work_id'], r['version'], actor)).fetchone()
                out.append({'work_id': r['work_id'], 'version': r['version'], 'delivered_at': r['created_at'], 'payload': json.loads(r['payload']),
                            'ack': {**dict(ack), 'response': json.loads(ack['response'])} if ack else None})
            return out

    def acknowledge(self, token, work_id, version, message):
        message = _t(message, 'response', limit=1000, empty=True)
        with self._tx():
            person = self._auth(token, ('player',))
            team, actor = person['team_id'], person['actor_id']
            if not self.db.execute('SELECT 1 FROM tm_work_delivery WHERE team_id=? AND work_id=? AND version=? AND recipient_id=?', (team, work_id, version, actor)).fetchone():
                raise PermissionError('not authorized recipient')
            if self.db.execute('SELECT 1 FROM tm_work_ack WHERE team_id=? AND work_id=? AND version=? AND actor_id=?', (team, work_id, version, actor)).fetchone():
                return {'acknowledged': False, 'duplicate': True}
            self.db.execute('INSERT INTO tm_work_ack VALUES (?,?,?,?,?,?)', (team, work_id, version, actor, _j({'message': message or '확인했습니다.'}), self._now(team)))
            if self._work(team, work_id)['state'] == 'delivered':
                self._set_work_state(team, work_id, 'acknowledged')
            return {'acknowledged': True, 'duplicate': False}

    def record_outcome(self, token, work_id, outcome, notes):
        if outcome not in ('done', 'partly_done', 'not_done', 'no_longer_needed'):
            raise ValueError('invalid outcome')
        notes = _t(notes, 'outcome notes', limit=1000)
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            work = self._work(team, work_id)
            if not self._can_edit_work(person, work):
                raise PermissionError('not authorized for this player')
            allowed = ('delivered', 'acknowledged') if work['audience'] == 'player' else ('approved', 'delivered', 'acknowledged')
            if work['state'] not in allowed:
                raise ValueError('outcome requires delivered player work or approved staff work')
            if self.db.execute('SELECT 1 FROM tm_work_outcome WHERE team_id=? AND work_id=?', (team, work_id)).fetchone():
                raise ValueError('outcome already recorded')
            self.db.execute('INSERT INTO tm_work_outcome VALUES (?,?,?,?,?,?)', (team, work_id, outcome, notes, person['actor_id'], self._now(team)))
            self._set_work_state(team, work_id, 'completed')
            if work['routine'] in ('training_task', 'player_prep'):   # a recorded result is an input of the next work, not a dead end
                self._emit(team, person, 'work_outcome_recorded', work_id, {'routine': work['routine'], 'player_id': work['player_id'], 'outcome': outcome,
                                                                          'match_id': work['match_id']}, digest(['outcome', team, work_id]))
            return self._work_full(team, work_id)

    # ------------------------------------------------------------------ skill records
    def _records(self, team, player_id=None):
        q = "SELECT * FROM tm_stat WHERE team_id=? AND status='active'" + (' AND player_id=?' if player_id else '')
        return [dict(r) for r in self.db.execute(q, (team, player_id) if player_id else (team,))]

    def _report(self, team, player, before=None):
        matches = self._matches(team, status='final', before=before)
        return player_report(self._records(team, player['actor_id']), player['position'], matches)

    def _insert_stats(self, team, person, rows, source, source_ref):
        if not isinstance(rows, list) or not rows or len(rows) > 2000:
            raise ValueError('stat rows required')
        finals = {m['match_id']: m for m in self._matches(team)}
        seen = set()
        clean = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('invalid stat row')
            errors = record_errors(row)
            if errors:
                raise ValueError('invalid stat row: ' + ','.join(errors))
            player, match = row.get('player_id'), row.get('match_id')
            self._player(team, player)
            if match not in finals or finals[match]['status'] == 'cancelled':
                raise ValueError('stats need an existing, not cancelled match')
            if not self._can_write_player(person, player):
                raise PermissionError('not authorized for this player')
            key = (player, match, row['skill'], row['outcome'])
            if key in seen:
                raise ValueError('duplicate stat line in one submission')
            if self.db.execute("SELECT 1 FROM tm_stat WHERE team_id=? AND player_id=? AND match_id=? AND skill=? AND outcome=? AND status='active'", (team, *key)).fetchone():
                raise ValueError('stat line already exists; use correction')
            seen.add(key)
            clean.append(row)
        now = self._now(team)
        ids = []
        for row in clean:
            rid = _id('stat')
            self.db.execute('INSERT INTO tm_stat VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (team, rid, row['player_id'], row['match_id'], row['skill'], row['outcome'],
                                                                                        row['count'], source, source_ref, person['actor_id'], now, 'active', None, None))
            ids.append(rid)
        players = sorted({r['player_id'] for r in clean})
        self._emit(team, person, 'stats_updated', ','.join(players), {'players': players, 'records': ids}, digest(['stats', team, ids]))
        return ids

    def add_stats(self, token, rows):
        """Authorized manual entry (director: any player; coach: assigned players)."""
        with self._tx():
            person = self._auth(token, STAFF)
            return {'record_ids': self._insert_stats(person['team_id'], person, rows, 'manual', 'manual-entry:' + person['actor_id'])}

    def import_stats_csv(self, token, path):
        """Verified file import: header player_id,match_id,skill,outcome,count; all-or-nothing; file sha256 kept as source."""
        data = Path(path).read_bytes()
        if len(data) > 512 * 1024:
            raise ValueError('file too large')
        text = data.decode('utf-8')
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames != ['player_id', 'match_id', 'skill', 'outcome', 'count']:
            raise ValueError('unexpected header')
        rows = []
        for line in reader:
            if not line['count'].isdigit():
                raise ValueError('invalid count')
            rows.append({**line, 'count': int(line['count'])})
        with self._tx():
            person = self._auth(token, STAFF)
            ids = self._insert_stats(person['team_id'], person, rows, 'verified_file', 'sha256:' + sha256(data).hexdigest())
            return {'record_ids': ids, 'sha256': sha256(data).hexdigest()}

    def correct_stat(self, token, record_id, count, reason, *, outcome=None):
        reason = _t(reason, 'correction reason', limit=300)
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            old = self.db.execute("SELECT * FROM tm_stat WHERE team_id=? AND record_id=?", (team, record_id)).fetchone()
            if not old:
                raise KeyError('record not found')
            if old['status'] != 'active':
                raise ValueError('record already superseded')
            if not self._can_write_player(person, old['player_id']):
                raise PermissionError('not authorized for this player')
            new = {'skill': old['skill'], 'outcome': outcome or old['outcome'], 'count': count}
            errors = record_errors(new)
            if errors:
                raise ValueError('invalid correction: ' + ','.join(errors))
            if new['outcome'] != old['outcome'] and self.db.execute(
                    "SELECT 1 FROM tm_stat WHERE team_id=? AND player_id=? AND match_id=? AND skill=? AND outcome=? AND status='active'",
                    (team, old['player_id'], old['match_id'], old['skill'], new['outcome'])).fetchone():
                raise ValueError('a line for that outcome already exists; correct that line instead')
            rid = _id('stat')
            now = self._now(team)
            self.db.execute("UPDATE tm_stat SET status='superseded',superseded_by=?,correction_reason=? WHERE team_id=? AND record_id=?", (rid, reason, team, record_id))
            self.db.execute('INSERT INTO tm_stat VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (team, rid, old['player_id'], old['match_id'], old['skill'], new['outcome'], count,
                                                                                        'manual', 'correction-of:' + record_id, person['actor_id'], now, 'active', None, None))
            self._emit(team, person, 'stats_updated', old['player_id'], {'players': [old['player_id']], 'records': [rid], 'corrected': record_id},
                       digest(['correct', team, record_id]))
            return {'record_id': rid, 'superseded': record_id}

    def skill_report(self, token, player_id=None):
        """A player reads only their own; staff read any player of their team. Same numbers for every viewer."""
        with self.wf.lock:
            person = self._auth(token)
            team = person['team_id']
            if person['role'] == 'player':
                if player_id not in (None, person['actor_id']):
                    raise PermissionError('players can only view their own records')
                player_id = person['actor_id']
            player = self._player(team, player_id)
            report = self._report(team, player)
            history = [dict(r) for r in self.db.execute('SELECT record_id,match_id,skill,outcome,count,source,source_ref,status,superseded_by,correction_reason,created_at '
                                                         'FROM tm_stat WHERE team_id=? AND player_id=? ORDER BY created_at,record_id', (team, player_id))]
            return {'player_id': player_id, 'display_name': player['display_name'], **report,
                    'analysis': self._skill_view(team, player, person['role']),
                    'records': history if person['role'] in STAFF else None}

    def team_board(self, token, metric):
        """Control-tower data contract: several players' series for one metric (staff only). Not a ranking."""
        if metric not in METRICS:
            raise ValueError('unknown metric')
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            matches = self._matches(team, status='final')
            rows = []
            for p in self._players(team):
                if not p['position'] or metric not in POSITIONS[p['position']]['metrics']:
                    continue
                recs = self._records(team, p['actor_id'])
                rows.append({'player_id': p['actor_id'], 'display_name': p['display_name'], 'position': p['position'],
                             'total': compute([r for r in recs if r['match_id'] in {m['match_id'] for m in matches}], metric),
                             'series': series(recs, metric, matches)})
            rows.sort(key=lambda r: r['player_id'])  # stable, never by value
            return {'metric': metric, 'ko': METRICS[metric]['ko'], 'formula': METRICS[metric]['formula'], 'usage_policy': USAGE_POLICY,
                    'matches': [{'match_id': m['match_id'], 'opponent': m['opponent'], 'starts_at': m['starts_at']} for m in matches], 'players': rows}

    # ------------------------------------------------------------------ team intelligence
    def _knowledge(self, team, *, viewer=None):
        rows = [dict(r) for r in self.db.execute('SELECT * FROM tm_knowledge WHERE team_id=? ORDER BY created_at,knowledge_id', (team,))]
        conflicted = {x for r in self.db.execute("SELECT a_id,b_id FROM tm_knowledge_conflict WHERE team_id=? AND status='open'", (team,)) for x in (r['a_id'], r['b_id'])}
        for r in rows:
            r['in_open_conflict'] = r['knowledge_id'] in conflicted
        if viewer is not None:
            rows = [r for r in rows if r['visibility'] == 'team_staff' or r['author_id'] == viewer]
        return rows

    def _validate_scope(self, team, person, scope_type, scope_id, persistence):
        if scope_type not in SCOPES:
            raise ValueError('invalid scope')
        if persistence not in ('standing', 'one_time'):
            raise ValueError('invalid persistence')
        if (persistence == 'one_time') != (scope_type == 'match'):
            raise ValueError('a one-time instruction is scoped to exactly one match, and match-scoped knowledge is one-time')
        if scope_type == 'team':
            return 'team'
        scope_id = _t(scope_id, 'scope id', limit=80)
        if scope_type == 'position' and scope_id not in POSITIONS:
            raise ValueError('unknown position')
        if scope_type == 'player':
            self._player(team, scope_id)
            if not self._can_write_player(person, scope_id):
                raise PermissionError('not authorized for this player')
        if scope_type == 'match':
            match = self._match(team, scope_id)
            if match['status'] in ('final', 'cancelled'):
                raise ValueError('match already closed')
        return scope_id

    def add_knowledge(self, token, *, kind, text, scope_type='team', scope_id='team', persistence='standing', visibility='team_staff', topic=None, stance=None,
                      request_id=None):
        if kind not in KNOWLEDGE_KINDS:
            raise ValueError('invalid knowledge kind')
        if visibility not in ('team_staff', 'private'):
            raise ValueError('invalid visibility')
        if (topic is None) != (stance is None) or (topic is not None and (topic not in TOPICS or stance not in STANCES)):
            raise ValueError('topic and stance go together and must be known values')
        text = _t(text, 'knowledge text')
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            if kind in ('philosophy', 'team_principle') and person['role'] != 'director':
                raise PermissionError('team philosophy and principles are written by the director')
            replay = self._replayed(team, person, request_id, 'add_knowledge')
            if replay:
                return replay
            scope_id = self._validate_scope(team, person, scope_type, scope_id, persistence)
            kid = _id('k')
            now = self._now(team)
            self.db.execute('INSERT INTO tm_knowledge VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (team, kid, person['actor_id'], person['role'], kind, scope_type, scope_id, text, persistence, visibility, 'active',
                             topic, stance, 1, 'explicit', None, self._origin(team), now, now))
            self._knowledge_version(team, kid, person['actor_id'], 'created')
            conflicts = self._detect_conflicts(team, kid)
            if visibility == 'team_staff':
                self._emit(team, person, 'coach_feedback_changed', kid, {'knowledge_id': kid, 'version': 1}, digest(['k', team, kid, 1]))
            return self._remember(team, person, request_id, 'add_knowledge', {'knowledge_id': kid, 'conflicts': conflicts, 'duplicate': False})

    def _close_conflicts(self, team, actor, knowledge_id, resolution, *, exclude=None):
        """Close open conflicts that involve this item and complete their director review items (no orphaned drafts)."""
        rows = self.db.execute("SELECT conflict_id FROM tm_knowledge_conflict WHERE team_id=? AND status='open' AND (a_id=? OR b_id=?) AND conflict_id<>?",
                               (team, knowledge_id, knowledge_id, exclude or '')).fetchall()
        for r in rows:
            self.db.execute("UPDATE tm_knowledge_conflict SET status='resolved',resolution=?,resolved_by=?,resolved_at=? WHERE team_id=? AND conflict_id=?",
                            (resolution, actor, self._now(team), team, r['conflict_id']))
            for w in self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND dedupe_key=? AND state='draft'", (team, f"conflict:{r['conflict_id']}")).fetchall():
                self._review_row(team, w['work_id'], w['version'], w['payload_hash'], actor, 'cancelled', 'conflict closed: ' + resolution)
                self._set_work_state(team, w['work_id'], 'completed')
        return len(rows)

    def _knowledge_version(self, team, kid, actor, change):
        row = dict(self.db.execute('SELECT * FROM tm_knowledge WHERE team_id=? AND knowledge_id=?', (team, kid)).fetchone())
        body = {k: row[k] for k in ('text', 'kind', 'scope_type', 'scope_id', 'persistence', 'visibility', 'status', 'topic', 'stance', 'version')}
        self.db.execute('INSERT INTO tm_knowledge_version VALUES (?,?,?,?,?,?,?)', (team, kid, row['version'], _j(body), actor, change, self._now(team)))

    def _own_knowledge(self, team, person, kid):
        row = self.db.execute('SELECT * FROM tm_knowledge WHERE team_id=? AND knowledge_id=?', (team, kid)).fetchone()
        if not row or (row['visibility'] == 'private' and row['author_id'] != person['actor_id']):
            raise KeyError('knowledge not found')
        if row['author_id'] != person['actor_id']:
            raise PermissionError('only the author can change this knowledge')
        return dict(row)

    def update_knowledge(self, token, knowledge_id, *, text=None, topic=None, stance=None):
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            row = self._own_knowledge(team, person, knowledge_id)
            if row['status'] != 'active':
                raise ValueError('archived knowledge cannot change')
            new_text = _t(text, 'knowledge text') if text is not None else row['text']
            new_topic, new_stance = (topic, stance) if topic is not None or stance is not None else (row['topic'], row['stance'])
            if (new_topic is None) != (new_stance is None) or (new_topic is not None and (new_topic not in TOPICS or new_stance not in STANCES)):
                raise ValueError('topic and stance go together and must be known values')
            self.db.execute('UPDATE tm_knowledge SET text=?,topic=?,stance=?,version=version+1,updated_at=? WHERE team_id=? AND knowledge_id=?',
                            (new_text, new_topic, new_stance, self._now(team), team, knowledge_id))
            self._knowledge_version(team, knowledge_id, person['actor_id'], 'updated')
            conflicts = []
            if (new_topic, new_stance) != (row['topic'], row['stance']):
                # Only a changed directive is re-evaluated; a wording fix never reopens a decided conflict.
                self._close_conflicts(team, person['actor_id'], knowledge_id, 'superseded_by_edit')
                conflicts = self._detect_conflicts(team, knowledge_id)
            version = row['version'] + 1
            if row['visibility'] == 'team_staff':
                self._emit(team, person, 'coach_feedback_changed', knowledge_id, {'knowledge_id': knowledge_id, 'version': version}, digest(['k', team, knowledge_id, version]))
            return {'knowledge_id': knowledge_id, 'version': version, 'conflicts': conflicts}

    def share_knowledge(self, token, knowledge_id):
        """Explicit author action: a private note becomes team knowledge. Never automatic."""
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            row = self._own_knowledge(team, person, knowledge_id)
            if row['visibility'] != 'private':
                raise ValueError('already shared')
            self.db.execute("UPDATE tm_knowledge SET visibility='team_staff',version=version+1,updated_at=? WHERE team_id=? AND knowledge_id=?", (self._now(team), team, knowledge_id))
            self._knowledge_version(team, knowledge_id, person['actor_id'], 'shared_by_author')
            conflicts = self._detect_conflicts(team, knowledge_id)
            self._emit(team, person, 'coach_feedback_changed', knowledge_id, {'knowledge_id': knowledge_id, 'version': row['version'] + 1},
                       digest(['k', team, knowledge_id, row['version'] + 1]))
            return {'knowledge_id': knowledge_id, 'conflicts': conflicts}

    def archive_knowledge(self, token, knowledge_id):
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            row = self.db.execute('SELECT * FROM tm_knowledge WHERE team_id=? AND knowledge_id=?', (team, knowledge_id)).fetchone()
            if not row or (row['visibility'] == 'private' and row['author_id'] != person['actor_id']):
                raise KeyError('knowledge not found')
            if row['author_id'] != person['actor_id'] and not (person['role'] == 'director' and row['visibility'] == 'team_staff'):
                raise PermissionError('not authorized')
            if row['status'] == 'archived':
                return {'knowledge_id': knowledge_id, 'duplicate': True}
            self.db.execute("UPDATE tm_knowledge SET status='archived',version=version+1,updated_at=? WHERE team_id=? AND knowledge_id=?", (self._now(team), team, knowledge_id))
            self._knowledge_version(team, knowledge_id, person['actor_id'], 'archived')
            self._close_conflicts(team, person['actor_id'], knowledge_id, 'archived')
            if row['visibility'] == 'team_staff':
                self._emit(team, person, 'coach_feedback_changed', knowledge_id, {'knowledge_id': knowledge_id, 'version': row['version'] + 1},
                           digest(['k', team, knowledge_id, row['version'] + 1]))
            return {'knowledge_id': knowledge_id, 'duplicate': False}

    def list_knowledge(self, token):
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            rows = self._knowledge(team, viewer=person['actor_id'])
            conflicts = [dict(r) for r in self.db.execute('SELECT * FROM tm_knowledge_conflict WHERE team_id=? ORDER BY created_at', (team,))]
            return {'knowledge': rows, 'conflicts': conflicts, 'names': self._names(team)}

    def knowledge_history(self, token, knowledge_id):
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            row = self.db.execute('SELECT visibility,author_id FROM tm_knowledge WHERE team_id=? AND knowledge_id=?', (team, knowledge_id)).fetchone()
            if not row or (row['visibility'] == 'private' and row['author_id'] != person['actor_id']):
                raise KeyError('knowledge not found')
            return [{**dict(r), 'body': json.loads(r['body'])} for r in self.db.execute(
                'SELECT version,body,actor_id,change,at FROM tm_knowledge_version WHERE team_id=? AND knowledge_id=? ORDER BY at,rowid', (team, knowledge_id))]

    def _overlap(self, team, a, b):
        players = {p['actor_id']: p for p in self._players(team)}

        def covered(k):
            if k['scope_type'] == 'team':
                return set(players)
            if k['scope_type'] == 'position':
                return {p for p, v in players.items() if v['position'] == k['scope_id']}
            if k['scope_type'] == 'player':
                return {k['scope_id']}
            return {'scope:' + k['scope_type'] + ':' + k['scope_id']}
        return bool(covered(a) & covered(b))

    def _detect_conflicts(self, team, kid):
        """Only structured directives are compared (same topic, opposite stance, overlapping scope, different authors).
        Free text is never interpreted, so no contradiction is inferred from prose."""
        rows = {r['knowledge_id']: r for r in self._knowledge(team)}
        new = rows[kid]
        if new['status'] != 'active' or new['visibility'] != 'team_staff' or not new['topic']:
            return []
        found = []
        for other in rows.values():
            if (other['knowledge_id'] == kid or other['status'] != 'active' or other['visibility'] != 'team_staff' or other['topic'] != new['topic']
                    or other['stance'] == new['stance'] or other['author_id'] == new['author_id'] or not self._overlap(team, new, other)):
                continue
            a, b = sorted((kid, other['knowledge_id']))
            if self.db.execute("SELECT 1 FROM tm_knowledge_conflict WHERE team_id=? AND a_id=? AND b_id=? AND status='open'", (team, a, b)).fetchone():
                continue
            cid = _id('conflict')
            self.db.execute('INSERT INTO tm_knowledge_conflict VALUES (?,?,?,?,?,?,?,?,?,?)', (team, cid, a, b, new['topic'], 'open', None, None, self._now(team), None))
            names = self._names(team)
            payload = {'summary': summary(f"{SKILLS.get(new['topic'], {}).get('ko', new['topic'])} 지도 방향이 서로 다릅니다 — 감독 검토 필요",
                                          [{'text': f"{names.get(k['author_id'], k['author_id'])} ({k['stance']}): {k['text']}", 'refs': [f"knowledge:{k['knowledge_id']}@v{k['version']}"]}
                                           for k in (rows[a], rows[b])]),
                       'title': '감독·코치 지식 충돌 검토', 'details': {'conflict_id': cid, 'knowledge_ids': [a, b], 'topic': new['topic'],
                                                                   'effect': 'Both items are excluded from generated player material until the director resolves this.'}}
            self._create_work(team, None, routine='knowledge_conflict', subject_id=cid, payload=payload, audience='director', dedupe_key=f'conflict:{cid}')
            found.append(cid)
        return found

    def resolve_conflict(self, token, conflict_id, keep):
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            c = self.db.execute('SELECT * FROM tm_knowledge_conflict WHERE team_id=? AND conflict_id=?', (team, conflict_id)).fetchone()
            if not c:
                raise KeyError('conflict not found')
            if c['status'] != 'open':
                raise ValueError('conflict already resolved')
            if keep not in (c['a_id'], c['b_id'], 'both'):
                raise ValueError('keep must be one of the two items or both')
            now = self._now(team)
            if keep != 'both':
                drop = c['b_id'] if keep == c['a_id'] else c['a_id']
                self.db.execute("UPDATE tm_knowledge SET status='archived',version=version+1,updated_at=? WHERE team_id=? AND knowledge_id=?", (now, team, drop))
                self._knowledge_version(team, drop, person['actor_id'], 'archived_by_conflict_resolution')
                self._close_conflicts(team, person['actor_id'], drop, 'archived', exclude=conflict_id)
            self.db.execute("UPDATE tm_knowledge_conflict SET status='resolved',resolution=?,resolved_by=?,resolved_at=? WHERE team_id=? AND conflict_id=?",
                            ('kept:' + keep, person['actor_id'], now, team, conflict_id))
            for w in self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND dedupe_key=? AND state='draft'", (team, f'conflict:{conflict_id}')).fetchall():
                self._review_row(team, w['work_id'], w['version'], w['payload_hash'], person['actor_id'], 'approved', 'resolved: ' + keep)
                self._set_work_state(team, w['work_id'], 'completed')
            self._emit(team, person, 'coach_feedback_changed', conflict_id, {'conflict_id': conflict_id, 'keep': keep}, digest(['resolve', team, conflict_id]))
            return {'conflict_id': conflict_id, 'kept': keep}

    # ------------------------------------------------------------------ goals
    def propose_goal(self, token, player_id, text, metric=None, *, request_id=None):
        text = _t(text, 'goal', limit=300)
        if metric is not None and metric not in METRICS:
            raise ValueError('unknown metric')
        with self._tx():
            person = self._auth(token, STAFF)
            team = person['team_id']
            replay = self._replayed(team, person, request_id, 'propose_goal')
            if replay:
                return replay
            player = self._player(team, _ref(player_id, 'player id'))
            if metric is not None and metric not in POSITIONS[player['position']]['metrics']:
                raise ValueError('metric is not part of this position set')
            if not self._can_write_player(person, player_id):
                raise PermissionError('not authorized for this player')
            gid = _id('goal')
            now = self._now(team)
            status = 'approved' if person['role'] == 'director' else 'proposed'
            self.db.execute('INSERT INTO tm_goal VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (team, gid, player_id, metric, text, person['actor_id'], status,
                                                                                    person['actor_id'] if status == 'approved' else None, 1, self._origin(team), now, now))
            if status == 'approved':
                self._emit(team, person, 'coach_feedback_changed', gid, {'goal_id': gid, 'player_id': player_id}, digest(['goal', team, gid, 'approved']))
            return self._remember(team, person, request_id, 'propose_goal', {'goal_id': gid, 'status': status, 'duplicate': False})

    def decide_goal(self, token, goal_id, decision):
        if decision not in ('approved', 'rejected', 'archived'):
            raise ValueError('invalid goal decision')
        with self._tx():
            person = self._auth(token, ('director',))
            team = person['team_id']
            g = self.db.execute('SELECT * FROM tm_goal WHERE team_id=? AND goal_id=?', (team, goal_id)).fetchone()
            if not g:
                raise KeyError('goal not found')
            allowed = {'approved': ('proposed',), 'rejected': ('proposed',), 'archived': ('approved', 'proposed')}[decision]
            if g['status'] not in allowed:
                raise ValueError('invalid goal transition')
            self.db.execute('UPDATE tm_goal SET status=?,decided_by=?,version=version+1,updated_at=? WHERE team_id=? AND goal_id=?',
                            (decision, person['actor_id'], self._now(team), team, goal_id))
            self._emit(team, person, 'coach_feedback_changed', goal_id, {'goal_id': goal_id, 'player_id': g['player_id']}, digest(['goal', team, goal_id, decision]))
            return {'goal_id': goal_id, 'status': decision}

    def _goals(self, team, player_id, *, approved_only=False):
        rows = [dict(r) for r in self.db.execute('SELECT * FROM tm_goal WHERE team_id=? AND player_id=? ORDER BY updated_at DESC,goal_id', (team, player_id))]
        return [g for g in rows if g['status'] == 'approved'] if approved_only else rows

    def goals(self, token, player_id=None):
        with self.wf.lock:
            person = self._auth(token)
            team = person['team_id']
            if person['role'] == 'player':
                if player_id not in (None, person['actor_id']):
                    raise PermissionError('players can only view their own goals')
                return self._goals(team, person['actor_id'], approved_only=True)
            if player_id:
                self._player(team, player_id)
                return self._goals(team, player_id)
            return [g for p in self._players(team) for g in self._goals(team, p['actor_id'])]

    # ------------------------------------------------------------------ roster
    def roster(self, token):
        with self.wf.lock:
            person = self._auth(token)
            team = person['team_id']
            people = self._people(team)
            if person['role'] == 'player':
                me = people[person['actor_id']]
                return {'players': [{k: me[k] for k in ('actor_id', 'display_name', 'position')}], 'staff': []}
            players = []
            for p in self._players(team):
                report = self._report(team, p) if p['position'] else None
                focus = select_focus(report, self._goals(team, p['actor_id'], approved_only=True), self._training_carry(team, p['actor_id'])) if report else (None, 'no_position', None)
                players.append({k: p[k] for k in ('actor_id', 'display_name', 'position', 'language')} |
                               {'position_ko': POSITIONS.get(p['position'], {}).get('ko'), 'coaches': sorted(self._coaches_of(team, p['actor_id'])),
                                'focus_metric': focus[0], 'focus_reason': focus[1],
                                'measured_metrics': sum(1 for m in (report or {}).get('metrics', []) if m['status'] == 'measured')})
            staff = [{k: v[k] for k in ('actor_id', 'display_name', 'role', 'specialty')} | {'assigned': sorted(self._assigned(team, v['actor_id']))}
                     for v in people.values() if v['role'] in STAFF]
            return {'players': players, 'staff': staff}

    # ------------------------------------------------------------------ routine handlers (P0 deterministic templates)
    def _r_opponent_check(self, team, job, now):
        match = self._match(team, job['subject_id'])
        notes = [k for k in self._knowledge(team) if k['status'] == 'active' and k['visibility'] == 'team_staff'
                 and k['scope_type'] == 'opponent' and k['scope_id'] == match['opponent']]
        points = [{'text': f"상대 메모 {len(notes)}건 확인", 'refs': [f"knowledge:{k['knowledge_id']}@v{k['version']}" for k in notes]}]
        if not notes:
            points.append({'text': '등록된 상대 자료가 없습니다. 전력분석 메모를 등록하면 선수별 자료에 반영됩니다.', 'refs': []})
        else:
            points.append({'text': '최신 메모: ' + notes[-1]['text'], 'refs': [f"knowledge:{notes[-1]['knowledge_id']}@v{notes[-1]['version']}"]})
        payload = {'title': f"{match['opponent']}전 상대 자료 확인", 'summary': summary(f"{match['opponent']}전 준비 시작 — 상대 자료 {len(notes)}건", points),
                   'details': {'match': match}}
        wid, created = self._create_work(team, job, routine='opponent_check', subject_id=match['match_id'], match_id=match['match_id'],
                                         payload=payload, audience='staff', dedupe_key=f"opponent_check:{match['match_id']}")
        return {'work_id': wid, 'created': created}

    def _r_player_prep(self, team, job, now):
        match = self._match(team, job['subject_id'])
        if match['status'] != 'scheduled':
            return {'skipped': 'match not scheduled'}
        out = []
        for player in self._players(team):
            if not player['position']:
                continue
            payload = self._prep_payload(team, player, match)
            wid, created = self._create_work(team, job, routine='player_prep', subject_id=match['match_id'], match_id=match['match_id'], player_id=player['actor_id'],
                                             payload=payload, audience='player', dedupe_key=f"player_prep:{match['match_id']}:{player['actor_id']}")
            out.append({'player_id': player['actor_id'], 'work_id': wid, 'created': created})
        return {'preps': out}

    def _prep_inputs(self, team, player, match):
        knowledge = self._knowledge(team)
        conflicted = {k['knowledge_id'] for k in knowledge if k['in_open_conflict']}
        excluded = sum(1 for k in applicable_knowledge([{**k, 'in_open_conflict': False} for k in knowledge], player=player, match=match)
                       if k['knowledge_id'] in conflicted)
        return {'player': player, 'match': match, 'report': self._report(team, player, before=match['starts_at']),
                'goals': self._goals(team, player['actor_id'], approved_only=True), 'knowledge': knowledge,
                'assigned_coaches': self._coaches_of(team, player['actor_id']), 'names': self._names(team),
                'excluded_conflicts': excluded, 'coach_language': 'ko', 'carry': self._training_carry(team, player['actor_id'])}

    def _prep_scope(self, inputs):
        from .crew_agent import prep_scope
        return prep_scope(player=inputs['player'], match=inputs['match'], report=inputs['report'], goals=inputs['goals'],
                          knowledge=applicable_knowledge(inputs['knowledge'], player=inputs['player'], match=inputs['match']), carry=inputs['carry'])

    def _prep_payload(self, team, player, match):
        inputs = self._prep_inputs(team, player, match)
        selection = held = None
        if self.agent:
            # The Agent's verified selection for exactly these inputs, if a run exists. No run is started here (this is inside a transaction).
            row = self.db.execute("SELECT run_id,status,model,contract,record FROM ag_run WHERE team_id=? AND kind='player_prep' AND subject_id=? AND player_id=? AND scope_hash=? "
                                  "AND contract=? ORDER BY wall_at DESC LIMIT 1",
                                  (team, match['match_id'], player['actor_id'], self._prep_scope(inputs)['scope_hash'], self._prep_contract())).fetchone()
            if row and row['status'] in ('valid', 'wiring_only'):
                selection = {**json.loads(row['record'])['selection'], 'run_id': row['run_id'], 'model': row['model'], 'contract': row['contract']}
            elif row:
                held = {'run_id': row['run_id'], 'contract': row['contract'], 'model': row['model'], 'status': 'held',
                        'errors': json.loads(row['record']).get('validation_errors', [])}
        payload = compose_player_prep(**inputs, selection=selection)
        if held:
            payload['agent'] = held      # the Agent's output did not pass the integrity check: the template below is shown, and labelled as such
        payload['source_hash'] = digest(payload)  # identifies the inputs; a refresh compares this, so human edits are never silently replaced
        return payload

    def _prep_contract(self):
        from .crew_agent import PREP_V1
        return (self.agent or {}).get('prep_contract') or PREP_V1

    def _agent_prep_pass(self, team, now):
        """Run the Deep Agent for every player preparation that is due or whose inputs changed, once per distinct input.
        Reads under the lock, calls the model without it, stores the run record in its own short transaction."""
        from .crew_agent import decide_prep
        todo = []
        with self.wf.lock:
            due = {r['subject_id'] for r in self.db.execute("SELECT subject_id FROM tm_job WHERE team_id=? AND routine='player_prep' AND state='pending' AND due_at<=?", (team, now))}
            existing = {r['match_id'] for r in self.db.execute("SELECT DISTINCT match_id FROM tm_work WHERE team_id=? AND routine='player_prep' AND state IN ('draft','approved','stale')", (team,))}
            for match_id in sorted(due | existing):
                try:
                    match = self._match(team, match_id)
                except KeyError:
                    continue
                if match['status'] != 'scheduled':
                    continue
                for player in self._players(team):
                    if not player['position']:
                        continue
                    scope = self._prep_scope(self._prep_inputs(team, player, match))
                    seen = self.db.execute("SELECT 1 FROM ag_run WHERE team_id=? AND kind='player_prep' AND subject_id=? AND player_id=? AND scope_hash=? AND contract=?",
                                           (team, match_id, player['actor_id'], scope['scope_hash'], self._prep_contract())).fetchone()
                    if not seen:
                        todo.append((match, player, scope))
        runs = []
        for match, player, scope in todo:
            factory = self.agent.get('model_factory')      # tests only: a scripted chat model per run (wiring, never model quality)
            run = decide_prep(scope, mode=self.agent.get('mode', 'local'), model=self.agent.get('model'),
                              model_instance=factory(scope) if factory else None, usage_label='player_prep', contract=self._prep_contract())
            run['input_event'] = {'kind': 'player_prep_due', 'match_id': match['match_id'], 'opponent': match['opponent'], 'player_id': player['actor_id']}
            run['scope'] = scope
            with self._tx():
                self.db.execute('INSERT INTO ag_run VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (team, run['run_id'], 'player_prep', match['match_id'], player['actor_id'], scope['scope_hash'], run['model_status'], run['model'],
                                 run['contract'], run['elapsed_seconds'], _j(run), self._origin(team), now, time.time()))
            runs.append({'run_id': run['run_id'], 'player_id': player['actor_id'], 'match_id': match['match_id'], 'status': run['model_status']})
        return runs

    def agent_runs(self, token, run_id=None):
        """Execution records of the Agent in the team loop. Staff only; a coach sees runs for assigned players."""
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            allowed = None if person['role'] == 'director' else self._assigned(team, person['actor_id'])
            rows = self.db.execute('SELECT * FROM ag_run WHERE team_id=? ORDER BY wall_at', (team,)).fetchall()
            rows = [r for r in rows if allowed is None or r['player_id'] in allowed]
            if run_id is not None:
                row = next((r for r in rows if r['run_id'] == run_id), None)
                if row is None:
                    raise KeyError('run not found')
                work = self.db.execute("SELECT work_id,state,version FROM tm_work WHERE team_id=? AND routine='player_prep' AND match_id=? AND player_id=?",
                                       (team, row['subject_id'], row['player_id'])).fetchone()
                return {**{k: row[k] for k in ('run_id', 'kind', 'subject_id', 'player_id', 'status', 'model', 'contract', 'elapsed_seconds', 'origin', 'created_at', 'wall_at')},
                        'record': json.loads(row['record']), 'work': dict(work) if work else None}
            return [{k: r[k] for k in ('run_id', 'kind', 'subject_id', 'player_id', 'status', 'model', 'contract', 'elapsed_seconds', 'created_at')} for r in rows]

    def _r_prematch_brief(self, team, job, now):
        match = self._match(team, job['subject_id'])
        if match['status'] != 'scheduled':
            return {'skipped': 'match not scheduled'}
        preps = [dict(r) for r in self.db.execute("SELECT state,player_id FROM tm_work WHERE team_id=? AND match_id=? AND routine='player_prep'", (team, match['match_id']))]
        conflicts = self.db.execute("SELECT COUNT(*) n FROM tm_knowledge_conflict WHERE team_id=? AND status='open'", (team,)).fetchone()['n']
        names = self._names(team)
        focus = []
        for p in self._players(team):
            if p['position']:
                f, why, _g = select_focus(self._report(team, p, before=match['starts_at']), self._goals(team, p['actor_id'], approved_only=True),
                                           self._training_carry(team, p['actor_id']))   # same focus rule as the player's own prep
                if f:
                    focus.append(f"{names[p['actor_id']]} {METRICS[f]['ko']}")
        ready = sum(1 for p in preps if p['state'] in ('approved', 'delivered', 'acknowledged', 'completed'))
        points = [{'text': f"선수별 준비 자료 {len(preps)}건 중 승인·전달 {ready}건", 'refs': []},
                  {'text': '선수별 중점: ' + (', '.join(focus) if focus else '측정된 하락 지표 없음'), 'refs': []},
                  {'text': f"미해결 지식 충돌 {conflicts}건" + (' — 해당 지식은 자료에서 제외됨' if conflicts else ''), 'refs': []}]
        payload = {'title': f"{match['opponent']}전 감독 브리핑", 'summary': summary(f"{match['opponent']}전 브리핑 — 승인 대기 {len(preps) - ready}건", points),
                   'details': {'match': match, 'preps': preps, 'personalization': self._personalization(team, match['match_id'])}}
        wid, created = self._create_work(team, job, routine='prematch_brief', subject_id=match['match_id'], match_id=match['match_id'],
                                         payload=payload, audience='director', dedupe_key=job['dedupe_key'])
        return {'work_id': wid, 'created': created}

    def _match_issues(self, team, match_id):
        rows = self.db.execute('SELECT DISTINCT o.issue_id,i.state FROM wf_observation o JOIN wf_issue i ON i.team_id=o.team_id AND i.issue_id=o.issue_id '
                               "WHERE o.team_id=? AND json_extract(o.provenance,'$.match_id')=?", (team, match_id)).fetchall()
        return [dict(r) for r in rows]

    def _r_live_window(self, team, job, now):
        match = self._match(team, job['subject_id'])
        if match['status'] == 'cancelled':
            return {'skipped': 'match cancelled'}
        issues = self._match_issues(team, match['match_id'])
        points = [{'text': '경기 중 점수 변화 관찰은 기존 관찰→판단→감독 승인 루프로 처리합니다.', 'refs': []},
                  {'text': f"이 경기에 연결된 관찰 이슈 {len(issues)}건", 'refs': [f"issue:{i['issue_id']}" for i in issues]}]
        payload = {'title': f"{match['opponent']}전 실시간 지원 준비", 'summary': summary(f"{match['opponent']}전 실시간 지원 대기 — 중요한 변화만 보고", points),
                   'details': {'match_id': match['match_id'], 'issues': issues}}
        wid, created = self._create_work(team, job, routine='live_window', subject_id=match['match_id'], match_id=match['match_id'],
                                         payload=payload, audience='staff', dedupe_key=f"live_window:{match['match_id']}:v{match['version']}")
        return {'work_id': wid, 'created': created}

    def _r_postmatch_review(self, team, job, now):
        match = self._match(team, job['subject_id'])
        names = self._names(team)
        lines, missing = [], []
        for p in self._players(team):
            if not p['position']:
                continue
            recs = [r for r in self._records(team, p['actor_id']) if r['match_id'] == match['match_id']]
            if not recs:
                missing.append(names[p['actor_id']])
                continue
            report = self._report(team, p)
            worse = [m for m in report['metrics'] if m['change']['status'] == 'compared' and m['change'].get('latest_match_id') == match['match_id']
                     and m['change']['direction'] == 'worse' and not m['change']['small_sample']]
            if worse:
                m = max(worse, key=lambda x: abs(x['change']['delta']))
                c = m['change']
                lines.append({'player_id': p['actor_id'], 'metric': m['metric'],
                              'text': f"{names[p['actor_id']]} {m['ko']} {pct(c['previous']['value'])} → {pct(c['latest']['value'])} ({c['latest']['numerator']}/{c['latest']['denominator']})"})
        issues = self._match_issues(team, match['match_id'])
        points = [{'text': '다음 훈련 후보 · ' + l['text'], 'refs': [f"metric:{l['metric']}", f"player:{l['player_id']}"]} for l in lines[:2]]
        points.append({'text': (f"기록 미입력 선수: {', '.join(missing)}" if missing else '모든 선수 기록 입력 완료') + f" · 관찰 이슈 {len(issues)}건", 'refs': []})
        payload = {'title': f"{match['opponent']}전 사후 분석", 'summary': summary(f"{match['opponent']}전 사후 분석 — 하락 지표 {len(lines)}건", points),
                   'details': {'declines': lines, 'missing_records': missing, 'issues': issues, 'usage_policy': USAGE_POLICY}}
        wid, created = self._create_work(team, job, routine='postmatch_review', subject_id=match['match_id'], match_id=match['match_id'],
                                         payload=payload, audience='staff', dedupe_key=job['dedupe_key'])
        return {'work_id': wid, 'created': created}

    def _r_training_plan(self, team, job, now):
        match = self._match(team, job['subject_id'])
        names = self._names(team)
        items = []
        for p in self._players(team):
            if not p['position']:
                continue
            report = self._report(team, p)
            focus, why, goal = select_focus(report, self._goals(team, p['actor_id'], approved_only=True), self._training_carry(team, p['actor_id']))
            if not focus:
                continue
            usable = [k for k in applicable_knowledge(self._knowledge(team), player=p, match=None)
                      if k['kind'] in ('coaching_method', 'player_note') and k.get('topic') == METRICS[focus]['skill']]
            usable.sort(key=lambda k: (k['author_id'] not in self._coaches_of(team, p['actor_id']), -k['updated_at']))
            method = usable[0] if usable else None
            items.append({'player_id': p['actor_id'], 'metric': focus, 'reason': why, 'knowledge': f"knowledge:{method['knowledge_id']}@v{method['version']}" if method else None,
                          'text': f"{names[p['actor_id']]}: {METRICS[focus]['ko']} 집중 블록" + (f" — {method['text']}" if method else '')})
        points = [{'text': i['text'], 'refs': [f"metric:{i['metric']}"] + ([i['knowledge']] if i['knowledge'] else [])} for i in items[:3]]
        if not points:
            points = [{'text': '측정된 하락 지표가 없어 개인 집중 블록을 제안하지 않습니다.', 'refs': []}]
        payload = {'title': f"{match['opponent']}전 이후 훈련 개선안", 'summary': summary(f"다음 훈련 개선안 — 선수별 집중 블록 {len(items)}개", points),
                   'details': {'items': items, 'note': 'Approval creates one draft training task per player; each still needs approval before delivery.'}}
        wid, created = self._create_work(team, job, routine='training_plan', subject_id=match['match_id'], match_id=match['match_id'],
                                         payload=payload, audience='staff', dedupe_key=job['dedupe_key'])
        return {'work_id': wid, 'created': created}

    def _spawn_training_tasks(self, team, plan):
        for item in plan['payload']['details'].get('items', []):
            player = self._player(team, item['player_id'])
            points = [{'text': item['text'], 'refs': [f"metric:{item['metric']}"]},
                      {'text': '훈련 후 코치에게 느낀 점을 한 줄로 알려 주세요.', 'refs': []}]
            payload = {'title': f"{player['display_name']} 훈련 과제", 'summary': summary(f"다음 훈련 과제 — {METRICS[item['metric']]['ko']}", points),
                       'details': {'plan_work_id': plan['work_id'], 'metric': item['metric']}}
            if player['language'] != 'ko':
                payload['capabilities'] = ['position_coach_assistant', 'interpreter']
                payload['interpreter'] = {'source_language': 'ko', 'target_language': player['language'], 'translation': None, 'status': 'needs_director_translation'}
            self._create_work(team, None, routine='training_task', subject_id=plan['work_id'], match_id=plan['match_id'], player_id=item['player_id'],
                              payload=payload, audience='player', dedupe_key=f"training_task:{plan['work_id']}:{item['player_id']}")

    def _r_task_check(self, team, job, now):
        names = self._names(team)
        rows = self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND routine IN ('training_task','player_prep') AND state IN ('delivered','acknowledged')", (team,)).fetchall()
        acked = [r for r in rows if r['state'] == 'acknowledged']
        waiting = [names.get(r['player_id'], r['player_id']) for r in rows if r['state'] == 'delivered']
        points = [{'text': f"전달된 과제 {len(rows)}건 중 선수 확인 {len(acked)}건", 'refs': [f"work:{r['work_id']}" for r in rows]},
                  {'text': ('확인 대기: ' + ', '.join(waiting)) if waiting else '모든 선수가 확인했습니다.', 'refs': []},
                  {'text': '코치가 과제별 결과(완료·일부·미완료)를 기록하면 다음 자료에 반영됩니다.', 'refs': []}]
        payload = {'title': '훈련 과제 결과 확인', 'summary': summary(f"훈련 종료 — 과제 확인 {len(acked)}/{len(rows)}", points),
                   'details': {'work_ids': [r['work_id'] for r in rows]}}
        wid, created = self._create_work(team, job, routine='task_check', subject_id=job['subject_id'], payload=payload, audience='staff', dedupe_key=job['dedupe_key'])
        return {'work_id': wid, 'created': created}

    def _refresh_preps(self, team, job, reason):
        """Re-render undelivered preps for upcoming matches. A changed prep becomes a new draft version: its old approval no longer applies."""
        changed, notices = [], []
        players = {p['actor_id']: p for p in self._players(team)}
        for row in self.db.execute("SELECT * FROM tm_work WHERE team_id=? AND routine='player_prep'", (team,)).fetchall():
            work = self._work(team, row['work_id'])
            match = self._match(team, work['match_id'])
            if match['status'] != 'scheduled' or work['player_id'] not in players:
                continue
            payload = self._prep_payload(team, players[work['player_id']], match)
            if payload['source_hash'] == work['payload'].get('source_hash'):
                continue  # inputs unchanged: keep the current (possibly human-edited) version
            if work['state'] in ('draft', 'approved', 'stale'):
                self._regenerate_prep(team, work, payload, SYSTEM, reason)
                changed.append(work['work_id'])
            elif work['state'] in ('delivered', 'acknowledged'):
                p = {'title': '전달된 준비 자료 재검토 필요', 'summary': summary('전달 후 입력이 바뀌었습니다 — 보완 자료가 필요한지 검토',
                                                                         [{'text': f"{players[work['player_id']]['display_name']} · {reason}", 'refs': [f"work:{work['work_id']}"]}]),
                     'details': {'work_id': work['work_id'], 'reason': reason}}
                nid, created = self._create_work(team, job, routine='prep_review', subject_id=work['work_id'], player_id=work['player_id'], payload=p,
                                                 audience='director', dedupe_key=f"prep_review:{work['work_id']}:v{work['version']}")  # one notice per delivered version
                if created:
                    notices.append(nid)
        return {'regenerated': changed, 'notices': notices}

    def _regenerate_prep(self, team, work, fresh, actor, reason):
        """Inputs changed: a fresh draft from the new inputs. Any approval of the old version is marked stale; translation must be redone."""
        payload = {**{k: work['payload'][k] for k in ('domain', 'domain_ko', 'routine', 'routine_ko', 'origin')}, **fresh}
        if work['state'] == 'approved':
            self._review_row(team, work['work_id'], work['version'], work['payload_hash'], actor, 'stale', reason)
        return self._new_version(team, work, payload, actor, '입력 변경 반영: ' + reason)

    def _r_prep_review(self, team, job, now):
        return self._refresh_preps(team, job, f"팀 지식 변경 ({job['subject_id']})")

    def _r_skill_refresh(self, team, job, now):
        return {**self._refresh_preps(team, job, '경기 기록 갱신'), **self._refresh_snapshots(team, job)}

    def _r_video_intake(self, team, job, now):
        video = dict(self.db.execute('SELECT * FROM tm_video WHERE team_id=? AND video_id=?', (team, job['subject_id'])).fetchone())
        kind = '통제 합성 영상' if video['content_kind'] == 'synthetic' else '권한 확인 영상'
        points = [{'text': f"출처 구분: {kind} · 권한 메모: {video['rights_note']}", 'refs': [f"video:{video['video_id']}"]},
                  {'text': '점수판 관찰은 OCR 파이프라인으로, 기술 판단은 코치 검토로 진행합니다.', 'refs': []}]
        payload = {'title': f"영상 분석 시작 · {video['label']}", 'summary': summary(f"새 영상 등록 — 분석 대기 ({kind})", points), 'details': {'video': video}}
        wid, created = self._create_work(team, job, routine='video_intake', subject_id=video['video_id'], match_id=video['match_id'],
                                         payload=payload, audience='staff', dedupe_key=job['dedupe_key'])
        return {'work_id': wid, 'created': created}

    def _r_schedule_change(self, team, job, now):
        match = self._match(team, job['subject_id'])
        trig = self.db.execute('SELECT kind,payload FROM tm_trigger WHERE team_id=? AND trigger_id=?', (team, job['trigger_id'])).fetchone()
        info = json.loads(trig['payload'])
        affected = [dict(r) for r in self.db.execute('SELECT work_id,state,player_id FROM tm_work WHERE team_id=? AND match_id=?', (team, match['match_id']))]
        names = self._names(team)
        delivered = [names.get(w['player_id'], w['player_id']) for w in affected if w['state'] in ('delivered', 'acknowledged') and w['player_id']]
        if trig['kind'] == 'match_cancelled':
            head = f"{match['opponent']}전 취소 — 대기 업무 {info.get('cancelled_jobs', 0)}건·미전달 업무 {info.get('cancelled_work', 0)}건 취소"
        else:
            head = f"{match['opponent']}전 일정 변경 — 준비 일정 재계산"
        points = [{'text': '이미 자료를 받은 선수: ' + (', '.join(delivered) if delivered else '없음'), 'refs': []},
                  {'text': '선수 안내는 감독 승인 후에만 전달됩니다.', 'refs': []}]
        payload = {'title': '일정 변경 영향 확인', 'summary': summary(head, points), 'details': {'trigger': trig['kind'], 'info': info, 'affected': affected}}
        wid, created = self._create_work(team, job, routine='schedule_change', subject_id=match['match_id'], match_id=match['match_id'],
                                         payload=payload, audience='director', dedupe_key=job['dedupe_key'])
        return {'work_id': wid, 'created': created}

    # ------------------------------------------------------------------ timeline, home, chat
    def match_timeline(self, token, match_id):
        """Connected work chain for one match: triggers -> jobs -> work -> review -> delivery -> response -> outcome."""
        with self.wf.lock:
            person = self._auth(token, STAFF)
            team = person['team_id']
            match = self._match(team, match_id)
            steps = []
            for t in self.db.execute('SELECT * FROM tm_trigger WHERE team_id=? AND subject_id=?', (team, match_id)):
                steps.append({'at': t['occurred_at'], 'stage': 'trigger', 'kind': t['kind'], 'ko': TRIGGER_KO.get(t['kind']), 'origin': t['origin']})
            for j in self.db.execute('SELECT * FROM tm_job WHERE team_id=? AND subject_id=?', (team, match_id)):
                steps.append({'at': j['updated_at'], 'stage': 'job', 'routine': j['routine'], 'label': ROUTINES[j['routine']][2], 'state': j['state'], 'due_at': j['due_at']})
            work_ids = [r['work_id'] for r in self.db.execute('SELECT work_id FROM tm_work WHERE team_id=? AND match_id=?', (team, match_id))]
            for wid in work_ids:   # events and routines that hang off this match's work (e.g. a recorded training result)
                for t in self.db.execute('SELECT * FROM tm_trigger WHERE team_id=? AND subject_id=?', (team, wid)):
                    steps.append({'at': t['occurred_at'], 'stage': 'trigger', 'kind': t['kind'], 'ko': TRIGGER_KO.get(t['kind']), 'origin': t['origin'], 'work_id': wid})
                for j in self.db.execute('SELECT * FROM tm_job WHERE team_id=? AND subject_id=?', (team, wid)):
                    steps.append({'at': j['updated_at'], 'stage': 'job', 'routine': j['routine'], 'label': ROUTINES[j['routine']][2], 'state': j['state'], 'due_at': j['due_at'], 'work_id': wid})
            for wid in work_ids:
                w = self._work_full(team, wid)
                for r in w['revisions']:
                    steps.append({'at': r['created_at'], 'stage': 'work_version', 'work_id': wid, 'routine': w['routine'], 'player_id': w['player_id'], 'version': r['version'], 'actor_id': r['actor_id'], 'reason': r['reason']})
                for r in w['reviews']:
                    steps.append({'at': r['created_at'], 'stage': 'review', 'work_id': wid, 'routine': w['routine'], 'player_id': w['player_id'], 'version': r['version'], 'decision': r['decision']})
                for d in w['deliveries']:
                    steps.append({'at': d['created_at'], 'stage': 'delivered', 'work_id': wid, 'routine': w['routine'], 'player_id': w['player_id'], 'version': d['version']})
                for a in w['acks']:
                    steps.append({'at': a['created_at'], 'stage': 'player_response', 'work_id': wid, 'routine': w['routine'], 'player_id': a['actor_id'], 'version': a['version']})
                if w['outcome']:
                    steps.append({'at': w['outcome']['created_at'], 'stage': 'outcome', 'work_id': wid, 'routine': w['routine'], 'player_id': w['player_id'], 'outcome': w['outcome']['outcome']})
            order = {'trigger': 0, 'job': 1, 'work_version': 2, 'review': 3, 'delivered': 4, 'player_response': 5, 'outcome': 6}
            steps.sort(key=lambda s: (s['at'], order[s['stage']]))
            stages = {(s['stage'], s.get('routine')) for s in steps}
            chain = {'prep_delivered': ('delivered', 'player_prep') in stages, 'prep_acknowledged': ('player_response', 'player_prep') in stages,
                     'postmatch': any(s['stage'] == 'work_version' and s.get('routine') == 'postmatch_review' for s in steps),
                     'training_task_delivered': ('delivered', 'training_task') in stages, 'outcome_recorded': any(s['stage'] == 'outcome' for s in steps)}
            domains = self._timeline_domains(team, work_ids)
            return {'match': match, 'steps': steps, 'chain': chain, 'connected': all(chain.values()), 'domains': domains,
                    'domains_covered': sum(1 for d in domains if d['work_items'])}

    def home(self, token):
        """Conclusion-first home: what needs attention now. Short and role-specific."""
        with self.wf.lock:
            person = self._auth(token)
            team, actor, role = person['team_id'], person['actor_id'], person['role']
            now = self._now(team)
            upcoming = [m for m in self._matches(team, status='scheduled') if m['starts_at'] >= now] + self._matches(team, status='live')
            nxt = min(upcoming, key=lambda m: m['starts_at']) if upcoming else None
            out = {'now': now, 'origin': self._origin(team), 'role': role, 'next_match': nxt, 'briefing': self._briefing(team, person, nxt)}
            if role == 'player':
                me = self._player(team, actor)
                inbox = self.inbox(token)
                pending = [i for i in inbox if not i['ack']]
                report = self._report(team, me) if me['position'] else None
                focus = select_focus(report, self._goals(team, actor, approved_only=True), self._training_carry(team, actor))[0] if report else None
                out['graph'] = self._home_graph(team, person, focus)
                points = [{'text': f"새 자료 {len(pending)}건 — 확인이 필요합니다" if pending else '새로 받은 자료가 없습니다', 'refs': []}]
                if focus:
                    m = next(x for x in report['metrics'] if x['metric'] == focus)
                    figure = f"누적 {pct(m['value'])} ({m['numerator']}/{m['denominator']})" if m['status'] == 'measured' else '아직 측정 기록 없음'
                    points.append({'text': f"내 중점: {m['ko']} · {figure}", 'refs': [f'metric:{focus}']})
                if nxt:
                    points.append({'text': f"다음 경기: {nxt['opponent']}", 'refs': []})
                out['summary'] = summary(f"{me['display_name']} 님, 확인할 자료 {len(pending)}건", points)
                out['pending'] = pending
                return out
            drafts = self.db.execute("SELECT COUNT(*) n FROM tm_work WHERE team_id=? AND state='draft'", (team,)).fetchone()['n']
            approved = self.db.execute("SELECT COUNT(*) n FROM tm_work WHERE team_id=? AND state='approved' AND audience='player'", (team,)).fetchone()['n']
            conflicts = self.db.execute("SELECT COUNT(*) n FROM tm_knowledge_conflict WHERE team_id=? AND status='open'", (team,)).fetchone()['n']
            due = self.db.execute("SELECT COUNT(*) n FROM tm_job WHERE team_id=? AND state='pending' AND due_at<=?", (team, now)).fetchone()['n']
            issues = self.db.execute("SELECT COUNT(*) n FROM wf_issue WHERE team_id=? AND state IN ('draft','observed','followup_observed')", (team,)).fetchone()['n']
            points = [{'text': f"검토 대기 업무 {drafts}건 · 승인 후 미전달 {approved}건", 'refs': []},
                      {'text': f"감독·코치 지식 충돌 {conflicts}건" if conflicts else '지식 충돌 없음', 'refs': []},
                      {'text': f"다음 경기 {nxt['opponent']}" + (f" · 실행 대기 루틴 {due}건" if due else '') if nxt else (f"실행 대기 루틴 {due}건" if due else '예정된 경기 없음'), 'refs': []}]
            if role == 'coach':
                mine = self._assigned(team, actor)
                coach_drafts = self.db.execute("SELECT COUNT(*) n FROM tm_work WHERE team_id=? AND state='draft' AND player_id IN (%s)" % ','.join('?' * len(mine)), (team, *mine)).fetchone()['n'] if mine else 0
                points[0] = {'text': f"담당 선수 자료 검토 {coach_drafts}건 (승인은 감독)", 'refs': []}
            out['summary'] = summary(f"오늘 확인할 업무 {drafts + conflicts}건" + (f" · 관찰 이슈 {issues}건" if issues else ''), points)
            out['graph'] = self._home_graph(team, person)
            out['counts'] = {'drafts': drafts, 'approved_undelivered': approved, 'conflicts': conflicts, 'due_jobs': due, 'open_issues': issues}
            out['top_work'] = [{k: w[k] for k in ('work_id', 'routine', 'state', 'player_id', 'audience')} | {'summary': w['payload']['summary'], 'title': w['payload'].get('title')}
                               for w in self.list_work(token, state='draft')[:3]]
            return out

    CHAT_INTENTS = (('skills', ('기량', '지표', '리시브', '공격', '서브', '블로킹', '디그', '기록', '성공률', '효율')),
                    ('match', ('경기', '준비', '상대', '브리핑')), ('training', ('훈련', '과제')), ('schedule', ('일정', '언제', '시간')),
                    ('review', ('승인', '검토', '대기', '충돌')))

    def chat(self, token, question, *, forward=False):
        """Staff chat answers from prepared, approved material first; it does not run a new analysis.
        Messages stay private to the asker and are never turned into team knowledge."""
        question = _t(question, 'question', limit=500)
        if type(forward) is not bool:
            raise ValueError('forward must be boolean')
        intent = next((name for name, words in self.CHAT_INTENTS if any(w in question for w in words)), None)
        with self._tx():
            person = self._auth(token)
            team, actor, role = person['team_id'], person['actor_id'], person['role']
            answer = self._chat_answer(team, person, intent)
            if forward and role == 'player':
                base = f"player_question:{actor}:{digest([question])[:16]}"
                asked = self.db.execute("SELECT work_id,state FROM tm_work WHERE team_id=? AND dedupe_key LIKE ? ORDER BY created_at DESC,rowid DESC", (team, base + '%')).fetchall()
                still_open = next((r['work_id'] for r in asked if r['state'] in ('draft', 'approved', 'stale')), None)
                if still_open:      # the same question is already waiting for a coach: do not create it twice
                    answer['forwarded_work_id'], answer['forward_reused'] = still_open, True
                else:
                    p = {'title': '선수 질문', 'summary': summary('선수 질문이 도착했습니다 — 코치 답변 필요', [{'text': question, 'refs': [f'player:{actor}']}]),
                         'details': {'question': question}}
                    wid, _ = self._create_work(team, None, routine='player_question', subject_id=actor, player_id=actor, payload=p, audience='staff',
                                               dedupe_key=f"{base}:{len(asked)}")
                    answer['forwarded_work_id'] = wid
            last = self.db.execute('SELECT chat_id,question,answer FROM tm_chat WHERE team_id=? AND actor_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1', (team, actor)).fetchone()
            comparable = lambda a: _j({k: v for k, v in a.items() if k not in ('analysis', 'forward_reused')})
            if last and last['question'] == question and comparable(json.loads(last['answer'])) == comparable(answer):
                return {'chat_id': last['chat_id'], **answer, 'repeated': True}   # same question, same data: the earlier answer stands
            cid = _id('chat')
            self.db.execute('INSERT INTO tm_chat VALUES (?,?,?,?,?,?)', (team, cid, actor, question, _j(answer), self._now(team)))
            return {'chat_id': cid, **answer}

    def _chat_answer(self, team, person, intent):
        actor, role = person['actor_id'], person['role']
        names = self._names(team)
        if role == 'player':
            if intent == 'skills':
                return self._chat_skills(team, person)
            if intent in ('match', 'training'):
                routines = ('player_prep',) if intent == 'match' else ('training_task',)
                rows = [r for r in self.db.execute('SELECT d.work_id,d.version,d.payload FROM tm_work_delivery d JOIN tm_work w ON w.team_id=d.team_id AND w.work_id=d.work_id '
                                                   'WHERE d.team_id=? AND d.recipient_id=? ORDER BY d.created_at DESC', (team, actor)) if json.loads(r['payload']).get('routine') in routines]
                if rows:
                    p = json.loads(rows[0]['payload'])
                    return {'answer_source': 'prepared_material', 'work_id': rows[0]['work_id'], 'summary': p['summary']}
                return {'answer_source': 'none', 'summary': summary('아직 승인되어 전달된 자료가 없습니다', [{'text': '질문을 코치에게 전달할 수 있습니다.', 'refs': []}])}
        else:
            if intent == 'review':
                drafts = [self._work(team, r['work_id']) for r in self.db.execute(
                    "SELECT work_id FROM tm_work WHERE team_id=? AND state='draft' ORDER BY updated_at DESC LIMIT 3", (team,))]
                pts = [{'text': (w['payload'].get('title') or w['routine']) + ' — ' + w['payload']['summary']['conclusion'], 'refs': [f"work:{w['work_id']}"]} for w in drafts]
                return {'answer_source': 'prepared_material', 'summary': summary(f"검토 대기 업무 {len(pts)}건 (최신순)", pts or [{'text': '검토 대기 업무가 없습니다.', 'refs': []}])}
            if intent in ('match', 'skills', 'training'):
                routine = {'match': 'prematch_brief', 'skills': 'postmatch_review', 'training': 'training_plan'}[intent]
                row = self.db.execute('SELECT work_id FROM tm_work WHERE team_id=? AND routine=? ORDER BY created_at DESC LIMIT 1', (team, routine)).fetchone()
                if row:
                    w = self._work(team, row['work_id'])
                    return {'answer_source': 'prepared_material', 'work_id': w['work_id'], 'summary': w['payload']['summary']}
                if intent == 'skills':
                    return self._chat_skills(team, person)   # no prepared review yet: the stored squad analysis, never a fresh model call
                return {'answer_source': 'none', 'summary': summary('준비된 자료가 아직 없습니다', [{'text': '해당 루틴이 실행되면 자료가 준비됩니다.', 'refs': []}])}
        if intent == 'schedule':
            now = self._now(team)
            items = [m for m in self._matches(team, status='scheduled') if m['starts_at'] >= now][:3]
            pts = [{'text': f"{m['opponent']}전 · {time.strftime('%m-%d %H:%M', time.gmtime(m['starts_at'] + 9 * 3600))} KST", 'refs': [f"match:{m['match_id']}"]} for m in items]
            return {'answer_source': 'prepared_material', 'summary': summary(f"예정 경기 {len(pts)}건", pts or [{'text': '예정된 경기가 없습니다.', 'refs': []}])}
        return {'answer_source': 'none', 'summary': summary('준비된 자료에서 답을 찾지 못했습니다',
                                                           [{'text': '기량·경기·훈련·일정·검토에 대해 물어보세요.' + (' 코치에게 질문을 전달할 수도 있습니다.' if role == 'player' else ''), 'refs': []}])}

    def chat_history(self, token):
        with self.wf.lock:
            person = self._auth(token)
            return [{**dict(r), 'answer': json.loads(r['answer'])} for r in self.db.execute(
                'SELECT chat_id,question,answer,created_at FROM tm_chat WHERE team_id=? AND actor_id=? ORDER BY created_at DESC LIMIT 20', (person['team_id'], person['actor_id']))]
