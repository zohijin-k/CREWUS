"""CREWUS Phase 1 durable, tenant-scoped workflow.

The workflow records observations and validated agent proposals, not volleyball
judgements. Authentication, evidence, approval and delivery are server-owned.
No method sends anything outside the CREWUS SQLite inbox.
"""
from contextlib import contextmanager
from dataclasses import fields
from hashlib import sha256
from pathlib import Path
import json
import secrets
import sqlite3
import threading
import time

from .domain import ScoreEvent, digest
from .analytics_phase1 import analyze_observation_sequence
from .staff import ROLE_NAMES, build_work_package, delivery_block_reason, player_view, role_errors


STAFF = ('director', 'coach')
PROFILE_FIELDS = {'focus', 'tactical_philosophy', 'priority_metrics', 'feedback_style', 'intervention_preference'}
DEMO_IDENTITIES = {'director': ('demo-team','director','director'),
                   'coach': ('demo-team','coach','coach'), 'player': ('demo-team','player','player'),
                   'player2': ('demo-team','player2','player'), 'other_director': ('other-team','director','director'),
                   'coach2': ('demo-team','coach2','coach'), 'player3': ('demo-team','player3','player')}
DEMO_LANGUAGES = {'director':'ko','coach':'ko','player':'ko','player2':'en','other_director':'ko','coach2':'ko','player3':'ko'}
PREFERENCE_SOURCES = ('explicit','revision_lesson','rejection_lesson')
READ_TOOLS = ('get_review_context','get_observation','get_coach_context')
DEFAULT_PROFILE = {'focus': 'serve reception', 'tactical_philosophy': '', 'priority_metrics': [],
                   'feedback_style': 'concise, evidence-based', 'intervention_preference': 'important changes only'}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _load(value):
    return json.loads(value)


def _file_hash(path):
    h = sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _text(value, label, *, empty=False, limit=4000):
    if not isinstance(value, str) or (not empty and not value.strip()) or len(value) > limit:
        raise ValueError(f'invalid {label}')
    return value.strip()


class Workflow:
    def __init__(self, path, *, allow_test_decisions=False):
        self.allow_test_decisions = allow_test_decisions
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA busy_timeout=10000')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS wf_member(team_id TEXT,actor_id TEXT,role TEXT NOT NULL CHECK(role IN ('director','coach','player')),
            PRIMARY KEY(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_session(token_hash TEXT PRIMARY KEY,team_id TEXT NOT NULL,actor_id TEXT NOT NULL,expires REAL NOT NULL,
            FOREIGN KEY(team_id,actor_id) REFERENCES wf_member(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_profile(team_id TEXT,actor_id TEXT,version INTEGER NOT NULL,body TEXT NOT NULL,
            PRIMARY KEY(team_id,actor_id),FOREIGN KEY(team_id,actor_id) REFERENCES wf_member(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_memory(team_id TEXT,actor_id TEXT,id INTEGER PRIMARY KEY AUTOINCREMENT,
            version INTEGER NOT NULL,persistent INTEGER NOT NULL,changes TEXT NOT NULL,reason TEXT NOT NULL,
            proposal_id TEXT,created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS wf_event(team_id TEXT,event_id TEXT,body TEXT NOT NULL,
            PRIMARY KEY(team_id,event_id));
        CREATE TABLE IF NOT EXISTS wf_evidence(team_id TEXT,evidence_id TEXT,event_id TEXT NOT NULL,body TEXT NOT NULL,
            clip_path TEXT,artifact_dir TEXT,PRIMARY KEY(team_id,evidence_id),
            FOREIGN KEY(team_id,event_id) REFERENCES wf_event(team_id,event_id));
        CREATE TABLE IF NOT EXISTS wf_issue(team_id TEXT,issue_id TEXT,recipient_id TEXT NOT NULL,coach_id TEXT NOT NULL,
            state TEXT NOT NULL,version INTEGER NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,
            PRIMARY KEY(team_id,issue_id),FOREIGN KEY(team_id,recipient_id) REFERENCES wf_member(team_id,actor_id),
            FOREIGN KEY(team_id,coach_id) REFERENCES wf_member(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_observation(team_id TEXT,issue_id TEXT,event_id TEXT,kind TEXT NOT NULL,
            analytics TEXT NOT NULL,evidence_refs TEXT NOT NULL,provenance TEXT NOT NULL,unknowns TEXT NOT NULL,created_at REAL NOT NULL,
            PRIMARY KEY(team_id,event_id),FOREIGN KEY(team_id,issue_id) REFERENCES wf_issue(team_id,issue_id),
            FOREIGN KEY(team_id,event_id) REFERENCES wf_event(team_id,event_id));
        CREATE INDEX IF NOT EXISTS wf_observation_issue ON wf_observation(team_id,issue_id,created_at);
        CREATE TABLE IF NOT EXISTS wf_observation_note(team_id TEXT,issue_id TEXT,event_id TEXT,actor_id TEXT NOT NULL,note TEXT NOT NULL,
            PRIMARY KEY(team_id,event_id),FOREIGN KEY(team_id,event_id) REFERENCES wf_observation(team_id,event_id));
        CREATE TABLE IF NOT EXISTS wf_review_intent(team_id TEXT,event_id TEXT,actor_id TEXT NOT NULL,purpose TEXT NOT NULL,
            PRIMARY KEY(team_id,event_id),FOREIGN KEY(team_id,event_id) REFERENCES wf_observation(team_id,event_id));
        CREATE TABLE IF NOT EXISTS wf_decision(team_id TEXT,issue_id TEXT,event_id TEXT,body TEXT NOT NULL,created_at REAL NOT NULL,
            PRIMARY KEY(team_id,issue_id,event_id),FOREIGN KEY(team_id,issue_id) REFERENCES wf_issue(team_id,issue_id));
        CREATE TABLE IF NOT EXISTS wf_attempt(team_id TEXT,issue_id TEXT,event_id TEXT,id INTEGER PRIMARY KEY AUTOINCREMENT,
            body TEXT NOT NULL,created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS wf_proposal(team_id TEXT,proposal_id TEXT,issue_id TEXT NOT NULL,event_id TEXT NOT NULL,
            recipient_id TEXT NOT NULL,state TEXT NOT NULL,version INTEGER NOT NULL,payload_hash TEXT NOT NULL,payload TEXT NOT NULL,
            PRIMARY KEY(team_id,proposal_id),UNIQUE(team_id,issue_id,event_id),
            FOREIGN KEY(team_id,issue_id) REFERENCES wf_issue(team_id,issue_id),
            FOREIGN KEY(team_id,recipient_id) REFERENCES wf_member(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_revision(team_id TEXT,proposal_id TEXT,version INTEGER,payload_hash TEXT NOT NULL,payload TEXT NOT NULL,
            actor_id TEXT NOT NULL,reason TEXT NOT NULL,created_at REAL NOT NULL,
            PRIMARY KEY(team_id,proposal_id,version),FOREIGN KEY(team_id,proposal_id) REFERENCES wf_proposal(team_id,proposal_id));
        CREATE TABLE IF NOT EXISTS wf_approval(team_id TEXT,proposal_id TEXT,version INTEGER,payload_hash TEXT NOT NULL,
            actor_id TEXT NOT NULL,decision TEXT NOT NULL,reason TEXT NOT NULL,created_at REAL NOT NULL,
            PRIMARY KEY(team_id,proposal_id,version),FOREIGN KEY(team_id,proposal_id) REFERENCES wf_proposal(team_id,proposal_id));
        CREATE TABLE IF NOT EXISTS wf_delivery(team_id TEXT,proposal_id TEXT,version INTEGER,payload_hash TEXT NOT NULL,
            recipient_id TEXT NOT NULL,payload TEXT NOT NULL,created_at REAL NOT NULL,
            PRIMARY KEY(team_id,proposal_id,version),FOREIGN KEY(team_id,proposal_id) REFERENCES wf_proposal(team_id,proposal_id));
        CREATE TABLE IF NOT EXISTS wf_feedback(team_id TEXT,proposal_id TEXT,version INTEGER,actor_id TEXT,response TEXT NOT NULL,created_at REAL NOT NULL,
            PRIMARY KEY(team_id,proposal_id,version,actor_id),FOREIGN KEY(team_id,proposal_id,version) REFERENCES wf_delivery(team_id,proposal_id,version));
        CREATE TABLE IF NOT EXISTS wf_preference(team_id TEXT,preference_id TEXT,actor_id TEXT NOT NULL,text TEXT NOT NULL,
            source TEXT NOT NULL CHECK(source IN ('explicit','revision_lesson','rejection_lesson')),proposal_id TEXT,
            created_at REAL NOT NULL,updated_at REAL NOT NULL,PRIMARY KEY(team_id,preference_id),
            FOREIGN KEY(team_id,actor_id) REFERENCES wf_member(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_member_locale(team_id TEXT,actor_id TEXT,language TEXT NOT NULL,
            PRIMARY KEY(team_id,actor_id),FOREIGN KEY(team_id,actor_id) REFERENCES wf_member(team_id,actor_id));
        CREATE TABLE IF NOT EXISTS wf_followup(team_id TEXT,issue_id TEXT,event_id TEXT,outcome TEXT NOT NULL,notes TEXT NOT NULL,
            actor_id TEXT NOT NULL,created_at REAL NOT NULL,PRIMARY KEY(team_id,issue_id,event_id),
            FOREIGN KEY(team_id,issue_id) REFERENCES wf_issue(team_id,issue_id));
        ''')

    @contextmanager
    def _tx(self):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                yield
            except BaseException:
                self.db.rollback()
                raise
            else:
                self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    def _member(self, team, actor, allowed):
        row = self.db.execute('SELECT * FROM wf_member WHERE team_id=? AND actor_id=?', (team, actor)).fetchone()
        if not row or row['role'] not in allowed:
            raise PermissionError('not authorized')
        return dict(row)

    def _auth(self, token, allowed=('director', 'coach', 'player')):
        if not isinstance(token, str) or len(token) > 200 or not token:
            raise PermissionError('authentication required')
        hashed = sha256(token.encode()).hexdigest()
        row = self.db.execute('''SELECT m.team_id,m.actor_id,m.role FROM wf_session s JOIN wf_member m
            ON s.team_id=m.team_id AND s.actor_id=m.actor_id WHERE s.token_hash=? AND s.expires>?''',
            (hashed, time.time())).fetchone()
        if not row:
            raise PermissionError('authentication required')
        if row['role'] not in allowed:
            raise PermissionError('not authorized')
        return dict(row)

    def authenticate(self, token):
        with self.lock:
            return self._auth(token)

    def _session(self, team, actor, ttl=8*3600):
        self._member(team, actor, ('director','coach','player'))
        token = secrets.token_urlsafe(32)
        self.db.execute('INSERT INTO wf_session VALUES (?,?,?,?)', (sha256(token.encode()).hexdigest(), team, actor, time.time()+ttl))
        return token

    def _seed_demo_members(self):
        for team, actor, role in DEMO_IDENTITIES.values():
            self.db.execute('INSERT OR IGNORE INTO wf_member VALUES (?,?,?)', (team, actor, role))
            self.db.execute('INSERT OR IGNORE INTO wf_member_locale VALUES (?,?,?)', (team, actor, DEMO_LANGUAGES.get(actor, 'ko')))
            if role == 'director':
                self.db.execute('INSERT OR IGNORE INTO wf_profile VALUES (?,?,?,?)', (team, actor, 1, _json(DEFAULT_PROFILE)))

    def seed_demo(self):
        """Trusted server bootstrap ONLY. Never expose as non-demo/public login."""
        with self._tx():
            self._seed_demo_members()
            return {name: self._session(team, actor) for name,(team,actor,_) in DEMO_IDENTITIES.items()}

    def demo_login(self, role):
        """Issue a fresh server-identified loopback demo session. Not production auth."""
        if not isinstance(role,str) or role not in DEMO_IDENTITIES:
            raise PermissionError('invalid demo identity')
        team,actor,_=DEMO_IDENTITIES[role]
        with self._tx():
            self._seed_demo_members()
            return self._session(team,actor)

    def revoke(self, token):
        with self._tx():
            self._auth(token)
            self.db.execute('DELETE FROM wf_session WHERE token_hash=?', (sha256(token.encode()).hexdigest(),))

    def _profile(self, team, actor):
        row = self.db.execute('SELECT * FROM wf_profile WHERE team_id=? AND actor_id=?', (team, actor)).fetchone()
        if not row:
            raise PermissionError('profile unavailable')
        return {**_load(row['body']), 'version': row['version'], 'actor_id': actor, 'team_id': team, 'explicit': True}

    def _update_profile(self, person, changes, reason, proposal_id=None, *, persistent=True):
        team, actor = person['team_id'],person['actor_id']
        if not isinstance(changes, dict) or not changes or not changes.keys() <= PROFILE_FIELDS:
            raise ValueError('invalid profile changes')
        reason = _text(reason, 'profile reason', empty=True)
        for key, value in changes.items():
            if value is None:
                continue  # explicit removal
            if key == 'priority_metrics':
                if not isinstance(value,list) or len(value)>20 or any(not isinstance(v,str) or not v.strip() or len(v)>160 for v in value):
                    raise ValueError('invalid priority metrics')
            else:
                _text(value,key,empty=True,limit=1200)
        current=self._profile(team,actor)
        version=current['version'] + int(persistent)
        if persistent:
            body={key:current[key] for key in PROFILE_FIELDS if key in current}
            for key,value in changes.items():
                if value is None: body.pop(key,None)
                else: body[key]=value
            self.db.execute('UPDATE wf_profile SET version=?,body=? WHERE team_id=? AND actor_id=?', (version,_json(body),team,actor))
        self.db.execute('INSERT INTO wf_memory(team_id,actor_id,version,persistent,changes,reason,proposal_id,created_at) VALUES (?,?,?,?,?,?,?,?)',
                        (team,actor,version,int(persistent),_json(changes),reason,proposal_id,time.time()))
        return self._profile(team,actor)

    def update_profile(self, token, changes, reason=''):
        with self._tx():
            return self._update_profile(self._auth(token,('director',)),changes,reason)

    def get_profile(self, token):
        with self.lock:
            person=self._auth(token,('director',)); team,actor=person['team_id'],person['actor_id']
            result=self._profile(team,actor)
            result['preferences']=self._preferences(team,actor)
            result['language']=self._language(team,actor)
            result['memory']=[{**dict(r),'changes':_load(r['changes']),'persistent':bool(r['persistent'])} for r in self.db.execute(
                'SELECT id,version,persistent,changes,reason,proposal_id,created_at FROM wf_memory WHERE team_id=? AND actor_id=? ORDER BY id',(team,actor))]
            return result

    def _preferences(self, team, actor):
        return [dict(r) for r in self.db.execute('SELECT preference_id,text,source,proposal_id,created_at,updated_at FROM wf_preference '
                                                 'WHERE team_id=? AND actor_id=? ORDER BY created_at,preference_id',(team,actor))]

    def _add_preference(self, person, text, source, proposal_id=None):
        if source not in PREFERENCE_SOURCES:
            raise ValueError('invalid preference source')
        text=_text(text,'preference',limit=600)
        team,actor=person['team_id'],person['actor_id']
        pid='pref-'+secrets.token_hex(6)
        now=time.time()
        self.db.execute('INSERT INTO wf_preference VALUES (?,?,?,?,?,?,?,?)',(team,pid,actor,text,source,proposal_id,now,now))
        version=self._profile(team,actor)['version']
        self.db.execute('INSERT INTO wf_memory(team_id,actor_id,version,persistent,changes,reason,proposal_id,created_at) VALUES (?,?,?,?,?,?,?,?)',
                        (team,actor,version,1,_json({'preference_added':pid,'source':source}),'',proposal_id,now))
        return pid

    def add_preference(self, token, text):
        """An explicit standing preference written by the director. Never created from model output."""
        with self._tx():
            person=self._auth(token,('director',))
            pid=self._add_preference(person,text,'explicit')
            return {'preference_id':pid,'preferences':self._preferences(person['team_id'],person['actor_id'])}

    def update_preference(self, token, preference_id, text):
        with self._tx():
            person=self._auth(token,('director',)); team,actor=person['team_id'],person['actor_id']
            text=_text(text,'preference',limit=600)
            cur=self.db.execute('UPDATE wf_preference SET text=?,updated_at=? WHERE team_id=? AND actor_id=? AND preference_id=?',(text,time.time(),team,actor,preference_id))
            if cur.rowcount!=1: raise KeyError('preference not found')
            self.db.execute('INSERT INTO wf_memory(team_id,actor_id,version,persistent,changes,reason,proposal_id,created_at) VALUES (?,?,?,?,?,?,?,?)',
                            (team,actor,self._profile(team,actor)['version'],1,_json({'preference_updated':preference_id}),'',None,time.time()))
            return self._preferences(team,actor)

    def delete_preference(self, token, preference_id):
        """Hard delete: the text is removed; history keeps only the id. Approved payload snapshots stay immutable."""
        with self._tx():
            person=self._auth(token,('director',)); team,actor=person['team_id'],person['actor_id']
            cur=self.db.execute('DELETE FROM wf_preference WHERE team_id=? AND actor_id=? AND preference_id=?',(team,actor,preference_id))
            if cur.rowcount!=1: raise KeyError('preference not found')
            self.db.execute('INSERT INTO wf_memory(team_id,actor_id,version,persistent,changes,reason,proposal_id,created_at) VALUES (?,?,?,?,?,?,?,?)',
                            (team,actor,self._profile(team,actor)['version'],1,_json({'preference_deleted':preference_id}),'',None,time.time()))
            return self._preferences(team,actor)

    def delete_memory(self, token, memory_id):
        """The director may erase their own personalization history entry.

        Not erased: work records that must stay intact for approval integrity
        (wf_revision/wf_approval reasons, applied_preferences snapshots in proposal payloads)."""
        with self._tx():
            person=self._auth(token,('director',))
            if type(memory_id) is not int: raise ValueError('invalid memory id')
            cur=self.db.execute('DELETE FROM wf_memory WHERE team_id=? AND actor_id=? AND id=?',(person['team_id'],person['actor_id'],memory_id))
            if cur.rowcount!=1: raise KeyError('memory not found')
            return {'deleted':memory_id}

    def _language(self, team, actor):
        row=self.db.execute('SELECT language FROM wf_member_locale WHERE team_id=? AND actor_id=?',(team,actor)).fetchone()
        return row['language'] if row else 'unknown'

    def _normalize_report(self, report, team, artifact_dir):
        if not isinstance(report,dict) or not isinstance(report.get('events'),list) or not report['events']:
            raise ValueError('no normalized score event; unknown recognition cannot create a fabricated event')
        raw=report['events']; allowed={f.name for f in fields(ScoreEvent)}
        events=[]
        for event in raw:
            try:
                row=ScoreEvent(**{k:event[k] for k in allowed})
            except (KeyError,TypeError,ValueError,AttributeError) as ex:
                raise ValueError('invalid score event') from ex
            if row.team_id!=team:
                raise PermissionError('event belongs to another team')
            if row.event_id!=event.get('event_id'):
                raise ValueError('event identity does not match normalized content')
            events.append(row)
        if any(e.source_kind!=events[0].source_kind or e.content_kind!=events[0].content_kind for e in events):
            raise ValueError('mixed source provenance')
        if len({e.event_id for e in events}) != len(events) or len({e.evidence_id for e in events}) != len(events):
            raise ValueError('duplicate event or evidence inside report')
        stats=analyze_observation_sequence(events,team)
        events.sort(key=lambda e:e.timestamp_ms)
        if any(a.timestamp_ms==b.timestamp_ms for a,b in zip(events,events[1:])):
            raise ValueError('conflicting same-timestamp observations')
        latest=events[-1]
        metadata={}
        for meta in report.get('evidence',[]):
            if not isinstance(meta,dict) or meta.get('evidence_id') in metadata:
                raise ValueError('invalid/duplicate evidence metadata')
            metadata[meta.get('evidence_id')]=meta
        if set(metadata) - {e.evidence_id for e in events}:
            raise ValueError('unbound evidence metadata')
        directory=Path(artifact_dir).resolve(strict=True) if artifact_dir is not None else None
        checked=[]
        for event in events:
            meta=metadata.get(event.evidence_id)
            if meta is None:
                continue
            first,last=meta.get('first_ms'),meta.get('last_ms')
            if not isinstance(first,int) or not isinstance(last,int) or not 0<=first<=event.timestamp_ms<=last or not isinstance(meta.get('sha256'),str):
                raise ValueError('invalid evidence bounds or hash')
            if len(meta['sha256'])!=64 or any(c not in '0123456789abcdef' for c in meta['sha256']):
                raise ValueError('invalid evidence sha256')
            clip=None
            if directory is not None:
                filename=meta.get('file')
                if not isinstance(filename,str) or Path(filename).is_absolute():
                    raise ValueError('invalid relative clip path')
                try:
                    path=(directory/filename).resolve(strict=True)
                    path.relative_to(directory)
                except (OSError,ValueError) as exc:
                    raise ValueError('clip outside or missing from artifact directory') from exc
                if not path.is_file() or path.suffix.lower()!='.mp4' or _file_hash(path)!=meta['sha256']:
                    raise ValueError('clip content hash mismatch')
                clip=str(path)
            body={key:meta[key] for key in ('evidence_id','first_ms','last_ms','sha256','frames','decoded_frames') if key in meta}
            body.update(event_id=event.event_id,timestamp_ms=event.timestamp_ms,home=event.home,away=event.away,confidence=event.confidence,
                        source_kind=event.source_kind,content_kind=event.content_kind,observation_type=event.observation_type)
            checked.append((event.evidence_id,event.event_id,body,clip,str(directory) if directory else None))
        unknowns=report.get('unknown_observations',[])
        if not isinstance(unknowns,list) or any(not isinstance(u,dict) or not isinstance(u.get('timestamp_ms'),int) or u.get('observation') is not None for u in unknowns):
            raise ValueError('invalid unknown observation list')
        provenance={'source_id':latest.source_id,'source_kind':latest.source_kind,'content_kind':latest.content_kind,'match_id':latest.match_id,
                    'is_real_match_verified':False,'observation_type':latest.observation_type,
                    'input_kind':'controlled_video' if latest.content_kind=='synthetic' else 'consented_video'}
        # Source labels describe acquisition, not independent match authenticity.
        metrics=report.get('metrics') if isinstance(report.get('metrics'),dict) else {}
        if str(metrics.get('reader_version','')).startswith('broadcast-board'):
            # Phase 5 broadcast display record: the displayed set label travels with each observation and the
            # analysis engine applies its published correction rule (crewus.analysis.broadcast_score_facts).
            sets={e['evidence_id']:e['set_number'] for e in raw if isinstance(e,dict) and type(e.get('set_number')) is int and 1<=e['set_number']<=9}
            rights=metrics.get('rights') if isinstance(metrics.get('rights'),dict) else {}
            provenance.update(score_policy='broadcast_display',set_numbers=sets,input_kind='licensed_broadcast_video',
                              rights_basis=str(rights.get('basis',''))[:80],reader_version=str(metrics['reader_version'])[:40])
        return events,latest,stats,checked,unknowns,provenance

    def _insert_report(self, team, normalized):
        events,latest,stats,checked,unknowns,provenance=normalized
        added=0
        for event in events:
            body=_json(event.to_dict())
            old=self.db.execute('SELECT body FROM wf_event WHERE team_id=? AND event_id=?',(team,event.event_id)).fetchone()
            if old and old['body']!=body:
                raise ValueError('event identity conflict')
            if not old:
                self.db.execute('INSERT INTO wf_event VALUES (?,?,?)',(team,event.event_id,body)); added+=1
        for evidence_id,event_id,body,clip,directory in checked:
            body_json=_json(body)
            old=self.db.execute('SELECT * FROM wf_evidence WHERE team_id=? AND evidence_id=?',(team,evidence_id)).fetchone()
            if old and (old['event_id']!=event_id or old['body']!=body_json):
                raise ValueError('evidence identity conflict')
            if old is None:
                self.db.execute('INSERT INTO wf_evidence VALUES (?,?,?,?,?,?)',(team,evidence_id,event_id,body_json,clip,directory))
            elif clip is not None and old['clip_path'] is None:
                self.db.execute('UPDATE wf_evidence SET clip_path=?,artifact_dir=? WHERE team_id=? AND evidence_id=?',(clip,directory,team,evidence_id))
        return added

    def _attach(self, team, issue_id, normalized, kind, our_side=None):
        events,latest,stats,checked,unknowns,provenance=normalized
        if our_side is not None:
            if our_side not in ('home','away'): raise ValueError('our_side must be home or away')
            provenance={**provenance,'our_side':our_side}
        refs=[e.evidence_id for e in events]
        self.db.execute('INSERT INTO wf_observation VALUES (?,?,?,?,?,?,?,?,?)',
                        (team,issue_id,latest.event_id,kind,_json(stats),_json(refs),_json(provenance),_json(unknowns),time.time()))

    def ingest(self, report, token, *, recipient_id='player', artifact_dir=None, observation_notes='', review_requested=False, our_side=None):
        """Server-side pipeline ingestion. Never accept an unauthenticated report."""
        with self._tx():
            person=self._auth(token,STAFF); team=person['team_id']
            if type(review_requested) is not bool:
                raise ValueError('typed director review intent must be boolean')
            if review_requested and person['role']!='director':
                raise PermissionError('only the director may add a review request')
            self._member(team,recipient_id,('player',))
            director=self.db.execute("SELECT actor_id FROM wf_member WHERE team_id=? AND role='director' ORDER BY actor_id LIMIT 1",(team,)).fetchone()
            if director is None:
                raise ValueError('team director unavailable')
            normalized=self._normalize_report(report,team,artifact_dir); latest=normalized[1]
            added=self._insert_report(team,normalized)
            existing=self.db.execute('SELECT issue_id FROM wf_observation WHERE team_id=? AND event_id=?',(team,latest.event_id)).fetchone()
            if existing:
                return {'ingested':added,'duplicate':True,'issue_id':existing['issue_id'],'event_id':latest.event_id}
            # A different batch containing previously observed latest event cannot reopen a resolved/rejected issue.
            issue_id=digest([team,latest.event_id,'review'])
            now=time.time()
            self.db.execute('INSERT INTO wf_issue VALUES (?,?,?,?,?,?,?,?)',(team,issue_id,recipient_id,director['actor_id'],'observed',1,now,now))
            self._attach(team,issue_id,normalized,'initial',our_side)
            observation_notes=_text(observation_notes,'observation note',empty=True,limit=1200)
            if observation_notes:
                self.db.execute('INSERT INTO wf_observation_note VALUES (?,?,?,?,?)',(team,issue_id,latest.event_id,person['actor_id'],observation_notes))
            if review_requested:
                self.db.execute('INSERT INTO wf_review_intent VALUES (?,?,?,?)',(team,latest.event_id,person['actor_id'],'evidence_collection_review'))
            return {'ingested':added,'duplicate':False,'issue_id':issue_id,'event_id':latest.event_id}

    def _issue(self, team, issue_id):
        issue=self.db.execute('SELECT * FROM wf_issue WHERE team_id=? AND issue_id=?',(team,issue_id)).fetchone()
        if issue is None:
            raise KeyError('issue not found')
        return dict(issue)

    def _set_state(self, team, issue_id, state):
        self.db.execute('UPDATE wf_issue SET state=?,version=version+1,updated_at=? WHERE team_id=? AND issue_id=?',(state,time.time(),team,issue_id))

    def followup_observation(self, token, issue_id, report, artifact_dir=None):
        with self._tx():
            person=self._auth(token,STAFF); team=person['team_id']; issue=self._issue(team,issue_id)
            # Staff-only work ends at approval; allow follow-up only when EVERY approved proposal is staff-only,
            # so an approved-but-undelivered player task is never bypassed (review finding 3).
            approved=[self._proposal(team,r['proposal_id'])['payload'] for r in self.db.execute(
                "SELECT proposal_id FROM wf_proposal WHERE team_id=? AND issue_id=? AND state='approved'",(team,issue_id))]
            staff_only=issue['state']=='approved' and bool(approved) and all((x.get('work_package') or {}).get('audience')=='staff' for x in approved)
            if issue['state'] not in ('delivered','followup','ongoing','insufficient_evidence','hold') and not staff_only:
                raise ValueError('delivery or prior followup required')
            normalized=self._normalize_report(report,team,artifact_dir); latest=normalized[1]
            previous=self.db.execute('SELECT issue_id FROM wf_observation WHERE team_id=? AND event_id=?',(team,latest.event_id)).fetchone()
            if previous:
                if previous['issue_id']!=issue_id:
                    raise ValueError('observation belongs to a different issue')
                return {'ingested':0,'duplicate':True,'issue_id':issue_id,'event_id':latest.event_id}
            added=self._insert_report(team,normalized)
            self._attach(team,issue_id,normalized,'followup'); self._set_state(team,issue_id,'followup_observed')
            return {'ingested':added,'duplicate':False,'issue_id':issue_id,'event_id':latest.event_id}

    def correct_observation(self, token, issue_id, report, artifact_dir=None):
        """Link correction evidence and supersede any unexecuted proposal atomically.

        Does not retract a prior delivery or silently reopen a rejected/resolved issue.
        New conflicting observation requires a fresh model/human review.
        """
        with self._tx():
            person=self._auth(token,STAFF); team=person['team_id']; issue=self._issue(team,issue_id)
            if issue['state'] not in ('observed','draft','approved','hold','silent','corrected'):
                raise ValueError('cannot correct an executed/closed issue')
            normalized=self._normalize_report(report,team,artifact_dir); latest=normalized[1]
            previous=self.db.execute('SELECT issue_id FROM wf_observation WHERE team_id=? AND event_id=?',(team,latest.event_id)).fetchone()
            if previous:
                if previous['issue_id']!=issue_id: raise ValueError('observation belongs to a different issue')
                return {'ingested':0,'duplicate':True,'issue_id':issue_id,'event_id':latest.event_id}
            added=self._insert_report(team,normalized)
            self._attach(team,issue_id,normalized,'correction')
            self.db.execute("UPDATE wf_proposal SET state='superseded' WHERE team_id=? AND issue_id=? AND state IN ('draft','approved')",(team,issue_id))
            self._set_state(team,issue_id,'corrected')
            return {'ingested':added,'duplicate':False,'issue_id':issue_id,'event_id':latest.event_id}

    def _observations(self, team, issue_id):
        rows=[]
        for row in self.db.execute('SELECT * FROM wf_observation WHERE team_id=? AND issue_id=? ORDER BY created_at,rowid',(team,issue_id)):
            value=dict(row)
            for field in ('analytics','evidence_refs','provenance','unknowns'):
                value[field]=_load(value[field])
            value['event']=_load(self.db.execute('SELECT body FROM wf_event WHERE team_id=? AND event_id=?',(team,value['event_id'])).fetchone()['body'])
            note=self.db.execute('SELECT note,actor_id FROM wf_observation_note WHERE team_id=? AND event_id=?',(team,value['event_id'])).fetchone()
            value['observation_notes']=note['note'] if note else ''
            intent=self.db.execute('SELECT purpose FROM wf_review_intent WHERE team_id=? AND event_id=?',(team,value['event_id'])).fetchone()
            value['review_intent']={'kind':'director_evidence_review','requested':True,'authorized_role':'director'} if intent else None
            rows.append(value)
        return rows

    def _evidence(self, team, ref, require_file=False):
        row=self.db.execute('SELECT * FROM wf_evidence WHERE team_id=? AND evidence_id=?',(team,ref)).fetchone()
        if row is None:
            return None
        result=_load(row['body']); path=None
        if row['clip_path'] and row['artifact_dir']:
            try:
                candidate=Path(row['clip_path']).resolve(strict=True)
                candidate.relative_to(Path(row['artifact_dir']).resolve(strict=True))
                if candidate.is_file() and _file_hash(candidate)==result['sha256']:
                    path=str(candidate)
            except (OSError,ValueError):
                pass
        if require_file and path is None:
            raise ValueError('clip unavailable or altered')
        result['available']=path is not None
        result['path']=path
        return result

    def _context(self, team, issue_id):
        issue=self._issue(team,issue_id)
        observations=self._observations(team,issue_id); latest=observations[-1]
        # Recent actual clips are supplied to the model; aggregate stats carry their own full source references.
        evidence=[]
        for ref in latest['evidence_refs'][-5:]:
            item=self._evidence(team,ref)
            if item and item['available']:
                evidence.append({k:v for k,v in item.items() if k!='path'})
        latest_ref=latest['event']['evidence_id']
        state={'observed':'new','followup_observed':'followup','silent':'duplicate'}.get(issue['state'],issue['state'])
        evidence_status='confirmed' if any(e['evidence_id']==latest_ref for e in evidence) else 'missing'
        if issue['state']=='corrected': evidence_status='conflicting'
        context={'team_id':team,'issue_id':issue_id,'event_id':latest['event_id'],'issue_state':state,
                 'evidence_status':evidence_status,
                 'coach_profile':self._profile(team,issue['coach_id']),'evidence':evidence,'analytics':latest['analytics'],
                 'event':latest['event'],'provenance':latest['provenance'],'issue_version':issue['version'],
                 'source_kind':latest['provenance']['source_kind'],'content_kind':latest['provenance']['content_kind'],
                 'observation_notes':latest.get('observation_notes',''),'review_intent':latest.get('review_intent'),
                 'prior_observation_count':len(observations)-1,
                 'coach_preferences':[{k:p[k] for k in ('preference_id','text','source')} for p in self._preferences(team,issue['coach_id'])],
                 'recipient':{'actor_id':issue['recipient_id'],'language':self._language(team,issue['recipient_id']),'coach_language':self._language(team,issue['coach_id'])},
                 'our_side':latest['provenance'].get('our_side','unknown'),
                 'score_sequence':self._score_sequence(team,latest)}
        if latest['provenance'].get('score_policy'):
            context['score_policy']=latest['provenance']['score_policy']   # only present for a broadcast display record
        context['context_hash']=digest(context)
        return context

    def _score_sequence(self, team, observation):
        """Display observations of exactly this observation's report, in time order (input of crewus.analysis)."""
        refs=set(observation['evidence_refs']); rows=[]; sets=observation['provenance'].get('set_numbers') or {}
        for r in self.db.execute("SELECT body FROM wf_event WHERE team_id=? AND json_extract(body,'$.source_id')=?",(team,observation['provenance']['source_id'])):
            e=_load(r['body'])
            if e['evidence_id'] in refs:
                row={k:e[k] for k in ('timestamp_ms','home','away','confidence','evidence_id')}
                if e['evidence_id'] in sets: row['set_number']=sets[e['evidence_id']]
                rows.append(row)
        return sorted(rows,key=lambda e:(e['timestamp_ms'],e['evidence_id']))

    def record_guard(self, token, issue_id, guard):
        """Phase 4 server guard (no model asked): recorded as a guard row, never as an Agent decision.
        No proposal and no delivery; the guard is recomputed here from the stored facts. Unusable evidence moves an
        undecided issue to 'hold', the same state a held judgment reaches, so a later observation or a staff outcome
        can continue it instead of leaving it stuck. An already-handled issue keeps its state."""
        from .judgment import pregate
        with self._tx():
            team=self._auth(token,STAFF)['team_id']; issue=self._issue(team,issue_id); context=self._context(team,issue_id)
            expected=pregate(context)
            if not expected or not isinstance(guard,dict) or guard.get('guard')!=expected['guard']:
                raise ValueError('server guard does not match the current verified facts')
            last=self.db.execute('SELECT body FROM wf_attempt WHERE team_id=? AND issue_id=? AND event_id=? ORDER BY id DESC LIMIT 1',(team,issue_id,context['event_id'])).fetchone()
            duplicate=bool(last) and _load(last['body']).get('server_guard')==expected['guard']   # same guard on the same observation: one row (the hold itself changes the lifecycle fact)
            if not duplicate:
                self.db.execute('INSERT INTO wf_attempt(team_id,issue_id,event_id,body,created_at) VALUES (?,?,?,?,?)',
                                (team,issue_id,context['event_id'],_json({'server_guard':expected['guard'],'decision':expected['decision'],'ko':expected['ko'],
                                    'facts':expected['facts'],'fact_sheet_hash':expected['fact_sheet_hash'],'error':'server guard: '+expected['guard'],
                                    'model':None,'validation_errors':[],'trace':[]}),time.time()))
            held=expected['guard']=='evidence_not_usable' and issue['state'] in ('observed','followup_observed','corrected')
            if held: self._set_state(team,issue_id,'hold')
            return {'applied':False,'issue_id':issue_id,'event_id':context['event_id'],'server_guard':expected['guard'],'decision':expected['decision'],
                    'duplicate':duplicate,'state':'hold' if held else issue['state']}

    def context(self, token, issue_id):
        with self.lock:
            team=self._auth(token,STAFF)['team_id']
            return self._context(team,issue_id)

    @staticmethod
    def _decision_trace(result):
        # Preserve observed calls, results and structured references without raw provider
        # messages, private profile prose, arbitrary model output, or hidden reasoning.
        rows=result.get('trace',[])
        if not isinstance(rows,list):
            raise ValueError('trace must be a list')
        trace=[]
        for row in rows[:100]:
            if not isinstance(row,dict): continue
            item={k:v for k,v in row.items() if k in ('tool','tool_result','name','id','status','elapsed_seconds')}
            if row.get('stage')=='provider_native_retry':
                item['stage']='provider_native_retry'
                item['reason']='read completed; structured tool output missing'
            if row.get('tool') in READ_TOOLS: item['args']={}
            if row.get('tool_result') in READ_TOOLS:
                try:
                    scoped=_load(row.get('result','')) if isinstance(row.get('result'),str) else row.get('result')
                    if isinstance(scoped,dict):
                        item['result']={k:scoped[k] for k in ('team','event','issue','issue_state','evidence_status','source_kind','content_kind','statistics','evidence','review_intent','refused') if k in scoped}
                        version=(scoped.get('coach_profile') or {}).get('version') if 'coach_profile' in scoped else scoped.get('profile_version')
                        if version is not None or row.get('tool_result')!='get_observation': item['result']['profile_version']=version
                        if 'standing_preferences' in scoped:
                            item['result']['preference_refs']=[p.get('ref') for p in scoped['standing_preferences'] if isinstance(p,dict)]
                except (ValueError,TypeError): item['result_status']='unparseable'
            trace.append(item)
        return trace

    def _validate_decision(self,context,result):
        if not isinstance(result,dict) or result.get('context_hash')!=context['context_hash']:
            raise ValueError('decision context changed or missing')
        if result.get('validation_errors') != []:
            raise ValueError('agent decision failed validation')
        allowed_status=('valid','wiring_only') if self.allow_test_decisions else ('valid',)
        if result.get('model_status') not in allowed_status:
            raise ValueError('actual validated model decision required')
        choice=result.get('decision')
        if choice not in ('action','silence','hold'):
            raise ValueError('invalid agent decision enum')
        reason=_text(result.get('reason'),'decision reason')
        draft=_text(result.get('draft',''),'draft',empty=True)
        refs=result.get('evidence_refs',[])
        if not isinstance(refs,list) or not all(isinstance(r,str) for r in refs) or len(refs)!=len(set(refs)):
            raise ValueError('invalid evidence reference list')
        if not set(refs)<={e['evidence_id'] for e in context['evidence']}:
            raise ValueError('evidence ID is not a validated clip in decision context')
        if choice=='action' and (context['evidence_status']!='confirmed' or not refs or not draft):
            raise ValueError('action lacks grounded draft/evidence')
        stat_refs=result.get('stats_refs',[])
        if not isinstance(stat_refs,list) or not all(isinstance(k,str) for k in stat_refs) or len(stat_refs)!=len(set(stat_refs)) or not set(stat_refs)<=set(context['analytics']):
            raise ValueError('invalid statistic references')
        unsupported={'evidence_refs','gap_refs','warnings','note','source_kind','content_kind','status','player','rotation','rally_count','set'}
        if any(k in unsupported or context['analytics'][k] is None for k in stat_refs):
            raise ValueError('unsupported or unknown statistic')
        resolved_stats={k:context['analytics'][k] for k in stat_refs}
        if result.get('resolved_statistics')!=resolved_stats:
            raise ValueError('statistic values do not match independent analysis')
        if choice in ('silence','hold') and (refs or draft or stat_refs):
            raise ValueError('non-action cannot generate work or claim evidence/statistics')
        phase2='staff_roles' in result
        roles,pref_ids=[],[]
        if phase2:
            roles=result.get('staff_roles')
            if not isinstance(roles,list) or not all(isinstance(r,str) for r in roles):
                raise ValueError('invalid staff roles')
            errors=role_errors(roles,decision=choice,evidence_refs=refs,stats_refs=stat_refs,draft=draft,recipient=context.get('recipient'))
            if errors: raise ValueError('staff role precondition failed: '+','.join(errors))
            pref_ids=result.get('applied_preference_ids',[])
            known={p['preference_id'] for p in context.get('coach_preferences',[])}
            if not isinstance(pref_ids,list) or len(pref_ids)!=len(set(pref_ids)) or not set(pref_ids)<=known:
                raise ValueError('preference reference is not a stored coach preference')
            if choice!='action' and pref_ids:
                raise ValueError('non-action cannot claim applied preferences')
        judgment=None
        if result.get('judgment') is not None:
            from .judgment import PHASE4_V4, LIMITATION_KO, fact_sheet, public_facts, sheet_hash
            from .decision import _focus   # the same derivation the verifier uses: a profile that states its focus under another field is not shown as empty
            from .judgment5 import PHASE5_V5, coach_relation as relation_v5, scope_v5
            from .judgment6 import PHASE6_V6, derived_bearings, evaluate as evaluate_condition, needs_check
            from .judgment7 import PHASE7_V7, threshold_ok
            from .judgment8 import PHASE8_V8
            j=result['judgment']; sheet=fact_sheet(context)
            if not isinstance(j,dict) or j.get('contract') not in (PHASE4_V4,PHASE5_V5,PHASE6_V6,PHASE7_V7,PHASE8_V8) or j.get('fact_sheet_hash')!=sheet_hash(sheet):
                raise ValueError('verified facts do not match independent analysis')
            v5=j['contract'] in (PHASE5_V5,PHASE6_V6,PHASE7_V7,PHASE8_V8)
            fact_refs=j.get('fact_refs')
            # v5 lets a hold cite the withheld-facts row; an action still needs a fact that can back it.
            if not isinstance(fact_refs,list) or len(fact_refs)!=len(set(fact_refs)) or not set(fact_refs)<={f['ref'] for f in sheet if v5 or f['cite']}:
                raise ValueError('fact reference is not a server-verified fact')
            if choice=='action' and not set(fact_refs)&{f['ref'] for f in sheet if f['cite']}:
                raise ValueError('action lacks a verified fact reference')
            guidance_rows=[]
            if v5:
                guidance={g['ref']:g for g in scope_v5(context)[4]}
                supports,against=j.get('supports_action_refs'),j.get('against_action_refs')
                if not all(isinstance(v,list) and len(v)==len(set(v)) and set(v)<=set(guidance) for v in (supports,against)) or set(supports)&set(against):
                    raise ValueError('guidance reference is not written coach guidance')
                if choice=='action' and not supports:
                    raise ValueError('action lacks supporting coach guidance')
                if j.get('coach_relation')!=relation_v5(supports,against):
                    raise ValueError('invalid judgment fields')
                guidance_rows=[{**guidance[r],'bearing':'supports' if r in supports else 'against'} for r in guidance if r in set(supports)|set(against)]
            if j.get('coach_relation') not in ('calls_for_action','calls_for_no_action','not_addressed') or j.get('importance') not in ('high','medium','low'):
                raise ValueError('invalid judgment fields')
            if choice=='action' and j['coach_relation']=='calls_for_no_action':
                raise ValueError('action contradicts the agent own assessment')
            lesson_ids=j.get('preference_ids',[])
            if not isinstance(lesson_ids,list) or len(lesson_ids)!=len(set(lesson_ids)) or not set(lesson_ids)<={p['preference_id'] for p in context.get('coach_preferences',[])}:
                raise ValueError('preference reference is not a stored coach preference')
            judgment={'contract':j['contract'],'coach_relation':j['coach_relation'],'importance':j['importance'],'fact_refs':fact_refs,
                      'preference_ids':lesson_ids,'facts':public_facts(sheet,set(fact_refs)),'fact_sheet_hash':sheet_hash(sheet),
                      'coach_focus':_focus(context['coach_profile']) if choice=='action' else '','limitation':LIMITATION_KO if choice=='action' else None,
                      'server_attached':['coach_focus','evidence_refs','limitation','verified_facts'] if choice=='action' else ['verified_facts']}
            if v5:
                judgment.update(supports_action_refs=list(supports),against_action_refs=list(against),guidance=guidance_rows)
            if j['contract'] in (PHASE6_V6,PHASE7_V7,PHASE8_V8):
                # The stored condition checks are recomputed from the verified facts: a check the engine would answer
                # differently, or a judgment that does not follow its own checks, is not stored.
                checks=j.get('condition_checks')
                if not isinstance(checks,list) or len(checks)>16:
                    raise ValueError('invalid condition checks')
                clean=[]
                for c in checks:
                    if not isinstance(c,dict) or c.get('ref') not in guidance:
                        raise ValueError('condition check is not about written coach guidance')
                    if c.get('bearing')=='not_a_condition':
                        clean.append({'ref':c['ref'],'bearing':'not_a_condition'}); continue
                    if c.get('bearing')=='closed':   # v7: on a handled issue the tool evaluates nothing; such a row is only possible there
                        from .judgment import issue_open as _open
                        if j['contract'] not in (PHASE7_V7,PHASE8_V8) or _open(context):
                            raise ValueError('invalid condition checks')
                        clean.append({'ref':c['ref'],'bearing':'closed'}); continue
                    try:
                        again=evaluate_condition(sheet,c.get('quantity'),c.get('comparison'),int(c.get('value')),c.get('guidance_says'))
                    except (KeyError,TypeError,ValueError):
                        raise ValueError('invalid condition checks') from None
                    if again['bearing']!=c.get('bearing') or again.get('value_now')!=c.get('value_now'):
                        raise ValueError('condition check does not match independent analysis')
                    if j['contract'] in (PHASE7_V7,PHASE8_V8) and not threshold_ok(guidance[c['ref']]['text'],int(c['value'])):
                        raise ValueError('condition check uses a number the guidance does not state')
                    clean.append({'ref':c['ref'],'quantity':c['quantity'],'comparison':c['comparison'],'value':int(c['value']),'guidance_says':c['guidance_says'],
                                  'value_now':again.get('value_now'),'met':again.get('met'),'bearing':again['bearing'],'fact_ref':again.get('fact_ref')})
                for ref,bearing in derived_bearings(clean).items():
                    if (bearing=='against' and ref not in against) or (bearing=='neutral' and ref in supports) or (bearing in ('supports','permits') and ref in against):
                        raise ValueError('judgment does not follow its own condition checks')
                from .judgment import evidence_usable, issue_open
                if issue_open(context) and evidence_usable(context) and set(needs_check(list(guidance.values())))-{c['ref'] for c in clean}:
                    raise ValueError('a written score condition was not checked')
                judgment['condition_checks']=clean
        model=_text(result.get('model'),'model identifier',limit=200)
        trace=Workflow._decision_trace(result)
        if result['model_status']=='valid':
            # Actual model results must include a corresponding successful SDK read;
            # a client-supplied decision or model text alone is not execution evidence.
            read_ids={row.get('id') for row in trace if row.get('tool') in READ_TOOLS and row.get('id')}
            reads=[row.get('result') for row in trace if row.get('tool_result') in READ_TOOLS and row.get('id') in read_ids]
            reads=[r for r in reads if isinstance(r,dict) and 'refused' not in r]
            expected={'team':context['team_id'],'event':context['event_id'],'issue':context['issue_id'],
                      'issue_state':context['issue_state'],'evidence_status':context['evidence_status'],
                      'source_kind':context['source_kind'],'content_kind':context['content_kind'],
                      'profile_version':context['coach_profile']['version']}
            if context.get('review_intent') is not None:
                expected['review_intent']=context['review_intent']
            if phase2:
                # Observation and coach context are two reads; together they must match this exact context.
                merged={}
                for read in reads: merged.update(read)
                if 'profile_version' not in merged and choice!='action':
                    expected.pop('profile_version'); expected.pop('review_intent',None)
                reads=[merged]
            if not any(isinstance(read,dict) and all(read.get(k)==v for k,v in expected.items()) for read in reads):
                raise ValueError('actual decision missing matching SDK context read trace')
            for read in reads:
                if isinstance(read,dict):
                    for item in read.get('statistics',[]):
                        if not isinstance(item,dict) or item.get('metric') not in context['analytics'] or item.get('value')!=context['analytics'][item['metric']]:
                            raise ValueError('SDK trace statistics do not match independent analysis')
        return {'decision':choice,'reason':reason,'draft':draft,'evidence_refs':refs,'stats_refs':stat_refs,'resolved_statistics':resolved_stats,
                'model':model,'model_status':result['model_status'],'prompt_version':str(result.get('prompt_version','unspecified'))[:100],'trace':trace,'context_hash':context['context_hash'],'validation_errors':[],
                'profile_version':context['coach_profile']['version'],
                **({'staff_roles':[r for r in ROLE_NAMES if r in roles],'applied_preference_ids':pref_ids} if phase2 else {}),
                **({'judgment':judgment} if judgment else {})}

    def apply_decision(self, token, issue_id, result):
        """Internal after server-side actual decide call. Never expose a client-supplied decision endpoint."""
        with self._tx():
            person=self._auth(token,STAFF); team=person['team_id']; issue=self._issue(team,issue_id); context=self._context(team,issue_id)
            event_id=context['event_id']
            existing=self.db.execute('SELECT 1 FROM wf_decision WHERE team_id=? AND issue_id=? AND event_id=?',(team,issue_id,event_id)).fetchone()
            if existing:
                raise ValueError('decision already applied for observational event')
            if issue['state'] not in ('observed','followup_observed','corrected'):
                raise ValueError('issue state does not permit a new agent decision')
            try:
                verified=self._validate_decision(context,result)
            except ValueError as e:
                # Fail closed; persistent attempt record is committed, no proposal/delivery/state mutation.
                self.db.execute('INSERT INTO wf_attempt(team_id,issue_id,event_id,body,created_at) VALUES (?,?,?,?,?)',
                                (team,issue_id,event_id,_json({'error':str(e),'model':result.get('model') if isinstance(result,dict) else None,
                                    'decision':result.get('decision') if isinstance(result,dict) else None,
                                    'raw_decision_label':(result.get('raw_decision') or {}).get('decision') if isinstance(result,dict) and isinstance(result.get('raw_decision'),dict) else None,
                                    'prompt_version':str(result.get('prompt_version','unspecified'))[:100] if isinstance(result,dict) else None,
                                    'validation_errors':result.get('validation_errors',[]) if isinstance(result,dict) else [],
                                    'trace':self._decision_trace(result) if isinstance(result,dict) and isinstance(result.get('trace'),list) else []}),time.time()))
                return {'applied':False,'issue_id':issue_id,'event_id':event_id,'validation_errors':[str(e)]}
            self.db.execute('INSERT INTO wf_decision VALUES (?,?,?,?,?)',(team,issue_id,event_id,_json(verified),time.time()))
            choice=verified['decision']
            proposal_id=None
            if choice=='action':
                proposal_id=digest([team,issue_id,event_id,'proposal'])
                payload={'issue_id':issue_id,'event_id':event_id,'recipient_id':issue['recipient_id'],'draft':verified['draft'],
                         'reason':verified['reason'],'evidence_refs':verified['evidence_refs'],'stats_refs':verified['stats_refs'],
                         'model':verified['model'],'model_status':verified['model_status'],'prompt_version':verified['prompt_version'],'profile_version':verified['profile_version'],'provenance':context['provenance'],
                         'analytics':verified['resolved_statistics']}
                if 'staff_roles' in verified:
                    prefs={p['preference_id']:p for p in context['coach_preferences']}
                    payload['staff_roles']=verified['staff_roles']
                    payload['work_package']=build_work_package(verified['staff_roles'],draft=verified['draft'],evidence=context['evidence'],
                        evidence_refs=verified['evidence_refs'],resolved_statistics=verified['resolved_statistics'],recipient=context['recipient'])
                    # Snapshot of the explicit preferences the agent says it applied: shows the director how past corrections were used.
                    payload['applied_preferences']=[{'preference_id':i,'text':prefs[i]['text'],'source':prefs[i]['source']} for i in verified['applied_preference_ids']]
                if 'judgment' in verified:
                    # Server-attached, server-computed block: verified facts, coach focus and the score-display limitation.
                    payload['judgment']=verified['judgment']
                hashed=digest(payload)
                self.db.execute('INSERT INTO wf_proposal VALUES (?,?,?,?,?,?,?,?,?)',(team,proposal_id,issue_id,event_id,issue['recipient_id'],'draft',1,hashed,_json(payload)))
                self.db.execute('INSERT INTO wf_revision VALUES (?,?,?,?,?,?,?,?)',(team,proposal_id,1,hashed,_json(payload),person['actor_id'],'agent draft',time.time()))
                self._set_state(team,issue_id,'draft')
            else:
                self._set_state(team,issue_id,'silent' if choice=='silence' else 'hold')
            return {'applied':True,'issue_id':issue_id,'event_id':event_id,'decision':choice,'proposal_id':proposal_id,
                    'proposal': self._proposal(team,proposal_id) if proposal_id else None}

    def _proposal(self,team,proposal_id):
        row=self.db.execute('SELECT * FROM wf_proposal WHERE team_id=? AND proposal_id=?',(team,proposal_id)).fetchone()
        if not row: raise KeyError('proposal not found')
        value=dict(row); value['payload']=_load(value['payload'])
        value['revisions']=[{**dict(r),'payload':_load(r['payload'])} for r in self.db.execute('SELECT version,payload_hash,payload,actor_id,reason,created_at FROM wf_revision WHERE team_id=? AND proposal_id=? ORDER BY version',(team,proposal_id))]
        value['approvals']=[dict(r) for r in self.db.execute('SELECT version,payload_hash,actor_id,decision,reason,created_at FROM wf_approval WHERE team_id=? AND proposal_id=? ORDER BY version',(team,proposal_id))]
        return value

    def list_proposals(self,token):
        with self.lock:
            team=self._auth(token,STAFF)['team_id']
            ids=[r['proposal_id'] for r in self.db.execute('SELECT proposal_id FROM wf_proposal WHERE team_id=? ORDER BY rowid DESC',(team,))]
            return [self._proposal(team,p) for p in ids]

    def get_proposal(self,token,proposal_id):
        with self.lock:
            return self._proposal(self._auth(token,STAFF)['team_id'],proposal_id)

    def _get_issue(self,team,issue_id):
        issue=self._issue(team,issue_id); observations=self._observations(team,issue_id); latest=observations[-1]
        issue.update(event=latest['event'],event_id=latest['event_id'],analytics=latest['analytics'],provenance=latest['provenance'],
                     unknowns=latest['unknowns'],observations=observations,
                     decisions=[{**_load(r['body']),'event_id':r['event_id'],'created_at':r['created_at']} for r in self.db.execute('SELECT * FROM wf_decision WHERE team_id=? AND issue_id=? ORDER BY created_at',(team,issue_id))],
                     attempts=[{**_load(r['body']),'event_id':r['event_id'],'created_at':r['created_at']} for r in self.db.execute('SELECT * FROM wf_attempt WHERE team_id=? AND issue_id=? ORDER BY id',(team,issue_id))],
                     followup=[dict(r) for r in self.db.execute('SELECT * FROM wf_followup WHERE team_id=? AND issue_id=? ORDER BY created_at',(team,issue_id))])
        issue['proposals']=[self._proposal(team,r['proposal_id']) for r in self.db.execute('SELECT proposal_id FROM wf_proposal WHERE team_id=? AND issue_id=? ORDER BY rowid',(team,issue_id))]
        issue['trace']=[item for decision in issue['decisions'] for item in decision.get('trace',[])]
        # Distinguish a model failure (safe hold: nothing drafted or delivered) from a model-chosen hold.
        latest_decided=any(d['event_id']==latest['event_id'] for d in issue['decisions'])
        latest_failed=[a for a in issue['attempts'] if a['event_id']==latest['event_id']]
        guarded=bool(latest_failed) and bool(latest_failed[-1].get('server_guard'))
        issue['agent_status']='decided' if latest_decided else ('server_guard_hold' if guarded else ('model_failed_safe_hold' if latest_failed else 'awaiting_decision'))
        issue['feedback']=[{**dict(r),'response':_load(r['response'])} for r in self.db.execute('''SELECT f.* FROM wf_feedback f JOIN wf_proposal p
                    ON f.team_id=p.team_id AND f.proposal_id=p.proposal_id WHERE f.team_id=? AND p.issue_id=? ORDER BY f.created_at''',(team,issue_id))]
        issue['evidence_refs']=latest['evidence_refs']
        issue['evidence']=[{k:v for k,v in item.items() if k!='path'} for ref in latest['evidence_refs'] if (item:=self._evidence(team,ref))]
        return issue

    def get_issue(self,token,issue_id):
        with self.lock:
            return self._get_issue(self._auth(token,STAFF)['team_id'],issue_id)

    def list_issues(self,token):
        with self.lock:
            team=self._auth(token,STAFF)['team_id']
            ids=[r['issue_id'] for r in self.db.execute('SELECT issue_id FROM wf_issue WHERE team_id=? ORDER BY updated_at DESC',(team,))]
            return [self._get_issue(team,i) for i in ids]

    @staticmethod
    def _version(proposal,version,payload_hash):
        if type(version) is not int or version!=proposal['version'] or payload_hash!=proposal['payload_hash'] or digest(proposal['payload'])!=payload_hash:
            raise ValueError('stale or altered proposal version/hash')

    def revise(self,token,proposal_id,version,payload_hash,draft,*,reason='',persistent_preference=None,remember_reason=False,translation=None):
        with self._tx():
            person=self._auth(token,STAFF); team=person['team_id']; p=self._proposal(team,proposal_id); self._version(p,version,payload_hash)
            if p['state'] not in ('draft','approved'):
                raise ValueError('cannot revise rejected/cancelled/delivered proposal')
            draft=_text(draft,'draft'); reason=_text(reason,'revision reason',empty=True)
            payload={**p['payload'],'draft':draft}
            package=payload.get('work_package')
            if package is not None:
                package=json.loads(_json(package))
                if 'position_coach_assistant' in package['sections']:
                    package['sections']['position_coach_assistant']['player_task']=draft
                interp=package['sections'].get('interpreter')
                if translation is not None:
                    if interp is None: raise ValueError('no interpreter role in this work package')
                    if person['role']!='director': raise PermissionError('only the director can provide the translation')
                    interp.update(translation=_text(translation,'translation'),status='director_provided',translated_by=person['actor_id'])
                elif interp is not None and draft!=p['payload'].get('draft'):
                    # A changed task invalidates the old translation; delivery is blocked until a new one (review finding 1).
                    interp.update(translation=None,status='needs_director_translation',translated_by=None)
                payload['work_package']=package
            elif translation is not None:
                raise ValueError('no interpreter role in this work package')
            version+=1; hashed=digest(payload)
            if type(remember_reason) is not bool: raise ValueError('remember_reason must be boolean')
            if remember_reason:
                if person['role']!='director': raise PermissionError('only the director can store a standing lesson')
                self._add_preference(person,reason,'revision_lesson',proposal_id)
            if persistent_preference is not None:
                if person['role']!='director': raise PermissionError('only the director can change their preferences')
                self._update_profile(person,persistent_preference,reason,proposal_id)
            elif person['role']=='director':
                # A textual correction is a one-time instruction, not a lasting inferred preference.
                profile=self._profile(team,person['actor_id'])
                self.db.execute('INSERT INTO wf_memory(team_id,actor_id,version,persistent,changes,reason,proposal_id,created_at) VALUES (?,?,?,?,?,?,?,?)',
                                (team,person['actor_id'],profile['version'],0,_json({'draft_revision':draft}),reason,proposal_id,time.time()))
            self.db.execute("UPDATE wf_proposal SET version=?,payload_hash=?,payload=?,state='draft' WHERE team_id=? AND proposal_id=?",(version,hashed,_json(payload),team,proposal_id))
            self.db.execute('INSERT INTO wf_revision VALUES (?,?,?,?,?,?,?,?)',(team,proposal_id,version,hashed,_json(payload),person['actor_id'],reason,time.time()))
            self._set_state(team,p['issue_id'],'draft')
            return self._proposal(team,proposal_id)

    def review(self,token,proposal_id,version,payload_hash,decision,reason='',*,remember_reason=False):
        with self._tx():
            person=self._auth(token,('director',)); team=person['team_id']; p=self._proposal(team,proposal_id); self._version(p,version,payload_hash)
            if decision not in ('approved','rejected','cancelled') or p['state']!='draft':
                raise ValueError('invalid review transition')
            reason=_text(reason,'review reason',empty=True)
            if type(remember_reason) is not bool: raise ValueError('remember_reason must be boolean')
            if remember_reason:
                if decision!='rejected': raise ValueError('only a rejection reason can become a standing lesson here')
                self._add_preference(person,reason,'rejection_lesson',proposal_id)
            self.db.execute('INSERT INTO wf_approval VALUES (?,?,?,?,?,?,?,?)',(team,proposal_id,version,payload_hash,person['actor_id'],decision,reason,time.time()))
            self.db.execute('UPDATE wf_proposal SET state=? WHERE team_id=? AND proposal_id=?',(decision,team,proposal_id))
            self._set_state(team,p['issue_id'],decision)
            return self._proposal(team,proposal_id)

    def deliver(self,token,proposal_id,version,payload_hash):
        with self._tx():
            person=self._auth(token,('director',)); team=person['team_id']; p=self._proposal(team,proposal_id); self._version(p,version,payload_hash)
            existing=self.db.execute('SELECT 1 FROM wf_delivery WHERE team_id=? AND proposal_id=? AND version=?',(team,proposal_id,version)).fetchone()
            if existing: return {'delivered':False,'duplicate':True,'proposal_id':proposal_id,'version':version}
            if p['state']!='approved': raise ValueError('not approved for delivery')
            approval=self.db.execute("SELECT 1 FROM wf_approval WHERE team_id=? AND proposal_id=? AND version=? AND payload_hash=? AND decision='approved'",(team,proposal_id,version,payload_hash)).fetchone()
            if not approval: raise ValueError('current exact approval missing')
            blocked=delivery_block_reason(p['payload'])
            if blocked: raise ValueError(blocked)
            self._member(team,p['recipient_id'],('player',))
            for ref in p['payload']['evidence_refs']:
                if not self._evidence(team,ref,require_file=True): raise ValueError('evidence unavailable')
            self.db.execute('INSERT INTO wf_delivery VALUES (?,?,?,?,?,?,?)',(team,proposal_id,version,payload_hash,p['recipient_id'],_json(p['payload']),time.time()))
            self.db.execute("UPDATE wf_proposal SET state='delivered' WHERE team_id=? AND proposal_id=?",(team,proposal_id))
            self._set_state(team,p['issue_id'],'delivered')
            return {'delivered':True,'duplicate':False,'proposal_id':proposal_id,'version':version}

    def inbox(self,token):
        with self.lock:
            person=self._auth(token,('player',)); team,actor=person['team_id'],person['actor_id']
            rows=[]
            for row in self.db.execute('SELECT * FROM wf_delivery WHERE team_id=? AND recipient_id=? ORDER BY created_at DESC',(team,actor)):
                item=dict(row); item['payload']=player_view(_load(row['payload']))
                feedback=self.db.execute('SELECT response,created_at FROM wf_feedback WHERE team_id=? AND proposal_id=? AND version=? AND actor_id=?',(team,row['proposal_id'],row['version'],actor)).fetchone()
                item['feedback']={**dict(feedback),'response':_load(feedback['response'])} if feedback else None
                rows.append(item)
            return rows

    def acknowledge(self,token,proposal_id,version,response):
        with self._tx():
            person=self._auth(token,('player',)); team,actor=person['team_id'],person['actor_id']
            delivery=self.db.execute('SELECT 1 FROM wf_delivery WHERE team_id=? AND proposal_id=? AND version=? AND recipient_id=?',(team,proposal_id,version,actor)).fetchone()
            if not delivery: raise PermissionError('not authorized recipient')
            if isinstance(response,str): response={'message':_text(response,'response',empty=True)}
            if not isinstance(response,dict) or not response.keys() <= {'message','received','question'} or len(_json(response))>4000:
                raise ValueError('invalid feedback')
            existing=self.db.execute('SELECT response FROM wf_feedback WHERE team_id=? AND proposal_id=? AND version=? AND actor_id=?',(team,proposal_id,version,actor)).fetchone()
            if existing:
                if existing['response']!=_json(response): raise ValueError('feedback already recorded')
                return {'acknowledged':False,'duplicate':True}
            self.db.execute('INSERT INTO wf_feedback VALUES (?,?,?,?,?,?)',(team,proposal_id,version,actor,_json(response),time.time()))
            p=self._proposal(team,proposal_id)
            if p['state']=='delivered':
                self.db.execute("UPDATE wf_proposal SET state='followup' WHERE team_id=? AND proposal_id=?",(team,proposal_id))
                if self._issue(team,p['issue_id'])['state']=='delivered': self._set_state(team,p['issue_id'],'followup')
            return {'acknowledged':True,'duplicate':False}

    def followup(self,token,issue_id,outcome,notes=''):
        with self._tx():
            person=self._auth(token,('director',)); team=person['team_id']; issue=self._issue(team,issue_id)
            if outcome not in ('resolved','ongoing','insufficient_evidence') or issue['state'] not in ('followup_observed','hold','silent'):
                raise ValueError('followup outcome requires a new linked observation')
            latest=self._observations(team,issue_id)[-1]
            if latest['kind']!='followup': raise ValueError('followup observation missing')
            notes=_text(notes,'followup notes',empty=False)
            if outcome=='resolved' and self._context(team,issue_id)['evidence_status']!='confirmed':
                raise ValueError('cannot resolve without an available followup clip')
            self.db.execute('INSERT INTO wf_followup VALUES (?,?,?,?,?,?,?)',(team,issue_id,latest['event_id'],outcome,notes,person['actor_id'],time.time()))
            self._set_state(team,issue_id,outcome)
            return self._get_issue(team,issue_id)

    def timeline(self,token,issue_id):
        """Work completion record assembled from durable rows: observe -> decide -> review -> deliver -> respond -> follow up."""
        with self.lock:
            team=self._auth(token,STAFF)['team_id']; issue=self._get_issue(team,issue_id)
            steps=[]
            for o in issue['observations']:
                steps.append({'at':o['created_at'],'stage':'observation','kind':o['kind'],'event_id':o['event_id'],
                              'display_score':[o['event']['home'],o['event']['away']],'provenance':o['provenance'],
                              'one_time_instruction':bool(o['observation_notes']),'director_review_request':o['review_intent'] is not None})
            for d in issue['decisions']:
                steps.append({'at':d['created_at'],'stage':'agent_decision','decision':d['decision'],'model':d['model'],'prompt_version':d['prompt_version'],
                              'staff_roles':d.get('staff_roles'),'applied_preference_ids':d.get('applied_preference_ids'),'profile_version':d.get('profile_version'),
                              'tools_read':[t.get('tool') for t in d.get('trace',[]) if t.get('tool')],
                              'judgment':{k:d['judgment'][k] for k in ('importance','coach_relation','fact_refs')} if d.get('judgment') else None})
            for a in issue['attempts']:
                steps.append({'at':a['created_at'],'stage':'server_guard' if a.get('server_guard') else 'agent_attempt_blocked','error':a.get('error'),
                              'validation_errors':a.get('validation_errors',[]),'server_guard':a.get('server_guard')})
            for p in issue['proposals']:
                for r in p['revisions']:
                    steps.append({'at':r['created_at'],'stage':'proposal_version','proposal_id':p['proposal_id'],'version':r['version'],'actor_id':r['actor_id'],
                                  'reason':r['reason'],'roles':r['payload'].get('staff_roles'),'applied_preferences':r['payload'].get('applied_preferences')})
                for a in p['approvals']:
                    steps.append({'at':a['created_at'],'stage':'director_review','proposal_id':p['proposal_id'],'version':a['version'],'decision':a['decision'],'reason':a['reason']})
                for d in self.db.execute('SELECT version,recipient_id,created_at FROM wf_delivery WHERE team_id=? AND proposal_id=?',(team,p['proposal_id'])):
                    steps.append({'at':d['created_at'],'stage':'delivered_to_player','proposal_id':p['proposal_id'],'version':d['version'],'recipient_id':d['recipient_id']})
            for f in issue['feedback']:
                steps.append({'at':f['created_at'],'stage':'player_response','proposal_id':f['proposal_id'],'version':f['version'],'actor_id':f['actor_id']})
            for f in issue['followup']:
                steps.append({'at':f['created_at'],'stage':'followup_outcome','outcome':f['outcome'],'notes':f['notes'],'actor_id':f['actor_id']})
            order={'observation':0,'agent_decision':1,'agent_attempt_blocked':1,'server_guard':1,'proposal_version':2,'director_review':3,'delivered_to_player':4,'player_response':5,'followup_outcome':6}
            steps.sort(key=lambda s:(s['at'],order[s['stage']]))
            stages={s['stage'] for s in steps}
            complete=all(x in stages for x in ('observation','agent_decision','director_review','followup_outcome')) and (
                'delivered_to_player' in stages or any(p['payload'].get('work_package',{}).get('audience')=='staff' and p['state']=='approved' for p in issue['proposals']))
            return {'issue_id':issue_id,'state':issue['state'],'steps':steps,'loop_complete':complete}

    def get_evidence(self,token,evidence_id):
        with self.lock:
            person=self._auth(token); team,actor,role=person['team_id'],person['actor_id'],person['role']
            if role=='player':
                permitted=any(evidence_id in _load(r['payload']).get('evidence_refs',[]) for r in self.db.execute('SELECT payload FROM wf_delivery WHERE team_id=? AND recipient_id=?',(team,actor)))
                if not permitted: raise PermissionError('not authorized evidence')
            value=self._evidence(team,evidence_id,require_file=True)
            if not value: raise KeyError('not found')
            return value
