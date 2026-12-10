"""Local SQLite Phase 0 authority/approval contract. No external delivery."""
import sqlite3, json
from contextlib import contextmanager
from .domain import digest

class Store:
    def __init__(self,path):
        self.db=sqlite3.connect(path); self.db.row_factory=sqlite3.Row; self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS membership(team TEXT, actor TEXT, role TEXT CHECK(role IN ('director','coach','player')), PRIMARY KEY(team,actor));
        CREATE TABLE IF NOT EXISTS event(team TEXT, id TEXT, body TEXT, PRIMARY KEY(team,id));
        CREATE TABLE IF NOT EXISTS proposal(team TEXT,id TEXT,recipient TEXT,version INTEGER,body TEXT,hash TEXT,state TEXT,PRIMARY KEY(team,id));
        CREATE TABLE IF NOT EXISTS approval(team TEXT,id TEXT,version INTEGER,hash TEXT,actor TEXT,decision TEXT, reason TEXT,PRIMARY KEY(team,id,version));
        CREATE TABLE IF NOT EXISTS delivery(team TEXT,id TEXT,version INTEGER,recipient TEXT,body TEXT,PRIMARY KEY(team,id,version));
        CREATE TABLE IF NOT EXISTS feedback(team TEXT,id TEXT,version INTEGER,actor TEXT,body TEXT,PRIMARY KEY(team,id,version,actor));
        ''')
    def seed_member(self,team,actor,role):
        with self.db: self.db.execute('INSERT OR IGNORE INTO membership VALUES (?,?,?)',(team,actor,role))
    def role(self,team,actor,allowed):
        row=self.db.execute('SELECT role FROM membership WHERE team=? AND actor=?',(team,actor)).fetchone()
        if not row or row['role'] not in allowed: raise PermissionError('not authorized')
    def ingest(self,event):
        body=event.to_dict()
        with self.db:
            cur=self.db.execute('INSERT OR IGNORE INTO event VALUES (?,?,?)',(event.team_id,event.event_id,json.dumps(body,sort_keys=True)))
            saved=self.db.execute('SELECT body FROM event WHERE team=? AND id=?',(event.team_id,event.event_id)).fetchone()[0]
            if json.loads(saved)!=body: raise ValueError('event identity conflict')
            return cur.rowcount==1
    def proposal(self,team,actor,id,recipient,body):
        self.role(team,actor,('director','coach')); self.role(team,recipient,('player',))
        with self.db:
            self.db.execute('INSERT INTO proposal VALUES (?,?,?,?,?,?,?)',(team,id,recipient,1,json.dumps(body),digest(body),'draft'))
        return self.get(team,id)
    def get(self,team,id):
        row=self.db.execute('SELECT * FROM proposal WHERE team=? AND id=?',(team,id)).fetchone()
        if not row: raise KeyError('proposal missing')
        return dict(row)
    def revise(self,team,actor,id,body):
        self.role(team,actor,('director','coach'))
        with self.db:
            row=self.get(team,id)
            if row['state'] not in ('draft','approved','rejected'): raise ValueError('cannot revise state')
            self.db.execute('UPDATE proposal SET version=version+1,body=?,hash=?,state=? WHERE team=? AND id=?',(json.dumps(body),digest(body),'draft',team,id))
        return self.get(team,id)
    def review(self,team,actor,id,version,sha,decision,reason=''):
        # Phase 0: director only; delegated coach approvals deferred.
        self.role(team,actor,('director',))
        if decision not in ('approved','rejected','cancelled'): raise ValueError('bad decision')
        with self.db:
            row=self.get(team,id)
            if row['state']!='draft' or (row['version'],row['hash'])!=(version,sha): raise ValueError('not current draft')
            self.db.execute('INSERT INTO approval VALUES (?,?,?,?,?,?,?)',(team,id,version,sha,actor,decision,reason))
            self.db.execute('UPDATE proposal SET state=? WHERE team=? AND id=?',(decision,team,id))
    def deliver(self,team,actor,id,version,sha):
        self.role(team,actor,('director',))
        with self.db:
            row=self.get(team,id)
            if (row['version'],row['hash'])!=(version,sha): raise ValueError('stale version')
            if row['state'] in ('delivered','followup'): return False
            if row['state']!='approved': raise ValueError('not approved')
            approved=self.db.execute("SELECT 1 FROM approval WHERE team=? AND id=? AND version=? AND hash=? AND decision='approved'",(team,id,version,sha)).fetchone()
            if not approved: raise ValueError('approval missing')
            self.db.execute('INSERT INTO delivery VALUES (?,?,?,?,?)',(team,id,version,row['recipient'],row['body']))
            self.db.execute("UPDATE proposal SET state='delivered' WHERE team=? AND id=?",(team,id))
            return True
    def inbox(self,team,actor):
        self.role(team,actor,('player',))
        return [dict(row) for row in self.db.execute('SELECT * FROM delivery WHERE team=? AND recipient=?',(team,actor))]
    def acknowledge(self,team,actor,id,version,body):
        self.role(team,actor,('player',))
        with self.db:
            row=self.db.execute('SELECT 1 FROM delivery WHERE team=? AND id=? AND version=? AND recipient=?',(team,id,version,actor)).fetchone()
            if not row: raise PermissionError('not recipient')
            self.db.execute('INSERT OR IGNORE INTO feedback VALUES (?,?,?,?,?)',(team,id,version,actor,json.dumps(body)))
            self.db.execute("UPDATE proposal SET state='followup' WHERE team=? AND id=? AND version=? AND state='delivered'",(team,id,version))
    def close(self): self.db.close()
