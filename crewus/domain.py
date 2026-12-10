from dataclasses import dataclass, asdict
from hashlib import sha256
import json


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class ScoreEvent:
    team_id: str
    match_id: str
    source_id: str
    source_kind: str  # replay / camera
    content_kind: str  # synthetic / consented
    timestamp_ms: int  # media offset, not wall time
    home: int
    away: int
    confidence: float  # template similarity, not calibrated probability
    evidence_id: str
    observation_type: str = 'score_change'

    def __post_init__(self):
        if not all((self.team_id,self.match_id,self.source_id,self.evidence_id)) or self.source_kind not in ('replay','camera') or self.content_kind not in ('synthetic','consented'):
            raise ValueError('invalid provenance or scope')
        if self.timestamp_ms<0 or min(self.home,self.away)<0 or max(self.home,self.away)>99 or not 0<=self.confidence<=1:
            raise ValueError('invalid score observation')

    @property
    def event_id(self):
        return digest([self.team_id, self.match_id, self.source_id, self.timestamp_ms, self.home, self.away])

    def to_dict(self):
        return dict(asdict(self), event_id=self.event_id)


def analyze(events, team_id, match_id=None):
    """Score display observations only; don't infer individual rallies or rotations."""
    unique = {e.event_id: e for e in events if e.team_id == team_id and (match_id is None or e.match_id == match_id)}
    rows = sorted(unique.values(), key=lambda e:e.timestamp_ms)
    if len({(e.match_id,e.source_id) for e in rows}) > 1:
        raise ValueError('separate matches/sources before comparing')
    valid, gaps = [], []
    for prev, cur in zip(rows, rows[1:]):
        delta = (cur.home-prev.home, cur.away-prev.away)
        if delta in ((1,0),(0,1)):
            valid.append(delta)
        else:
            gaps.append(cur.event_id)
    home = sum(d[0] for d in valid)
    away = sum(d[1] for d in valid)
    return {'observations': len(rows), 'last_display_score': [rows[-1].home, rows[-1].away] if rows else None,
            'observed_single_point_transitions': {'home':home,'away':away,'denominator':len(valid)},
            'unknown_or_discontinuous_transitions':len(gaps), 'set':None,'rotation':None,'player':None,
            'rally_count':None,'warnings':['Display score only, not official rally or set statistics.', 'Small sample.' if len(valid)<20 else 'Coverage limited to visible display.'],
            'evidence_refs':[e.evidence_id for e in rows], 'gap_refs':gaps}
