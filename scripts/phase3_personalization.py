"""Phase 3 personalization evaluation (deterministic generator, synthetic demo season).

A. Same position, different players (선수 A vs 선수 B, both OH): material must differ in focus,
   knowledge used and key points, while each holds only its own, engine-identical numbers.
B. Same player, different team knowledge (two teams identical except the director's written
   philosophy and opponent note): material differs; objective metrics are byte-identical.
C. Private note and open-conflict exclusion.
Measures what the generated material actually contains, not any self-report.
"""
from __future__ import annotations
import argparse, json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.team import TeamOps
from crewus.workflow import Workflow


def fresh(tmp: Path, name: str):
    wf = Workflow(tmp / f'{name}.sqlite')
    wf.seed_demo()
    t = TeamOps(wf)
    t.seed_demo_team()
    tok = {r: wf.demo_login(r) for r in ('director', 'coach', 'coach2', 'player', 'player2', 'player3')}
    return wf, t, tok


def preps(t, tok):
    t.run_due(tok['director'])
    t.advance_clock(tok['director'], 48)
    return {w['player_id']: w['payload'] for w in t.list_work(tok['director']) if w['routine'] == 'player_prep'}


def jaccard(a, b):
    a, b = set(a), set(b)
    return round(len(a & b) / len(a | b), 3) if a | b else 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='docs/evaluation/phase3-personalization/result.json')
    args = ap.parse_args()
    out = {'generator': 'deterministic_template_v1', 'data': 'synthetic demo season; no real athlete', 'model_calls': 0}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        wf, t, tok = fresh(tmp, 'a')
        p = preps(t, tok)
        a, b = p['player'], p['player2']
        pts = lambda x: [q['text'] for q in x['summary']['points']]
        kid = lambda x: sorted(k['knowledge_id'] for k in x['details']['knowledge_used'])
        engine_a = t.skill_report(tok['director'], 'player')['metrics']
        engine_b = t.skill_report(tok['director'], 'player2')['metrics']
        out['A_same_position'] = {
            'position': [a['details']['position'], b['details']['position']],
            'focus': [a['focus'], b['focus']], 'conclusions': [a['summary']['conclusion'], b['summary']['conclusion']],
            'points': [pts(a), pts(b)], 'knowledge_used': [kid(a), kid(b)],
            'point_jaccard': jaccard(pts(a), pts(b)), 'knowledge_jaccard': jaccard(kid(a), kid(b)),
            'metrics_equal_engine': [a['details']['metrics'] == engine_a, b['details']['metrics'] == engine_b],
            'pass': a['details']['position'] == b['details']['position'] and a['focus']['metric'] != b['focus']['metric']
                    and jaccard(pts(a), pts(b)) < 0.5 and a['details']['metrics'] == engine_a and b['details']['metrics'] == engine_b}
        private = '개인 면담 메모(비공개)'
        conflict_wf, ct, ctok = fresh(tmp, 'c')
        added = ct.add_knowledge(ctok['coach2'], kind='coaching_method', text='OH는 리시브보다 공격 준비를 우선한다.', scope_type='position', scope_id='OH',
                                 topic='reception', stance='limit')
        cp = preps(ct, ctok)
        out['C_privacy_and_conflicts'] = {
            'private_note_in_any_material': any(private in json.dumps(x, ensure_ascii=False) for x in p.values()),
            'conflicts_opened': len(added['conflicts']),
            'conflicting_item_used': any(added['knowledge_id'] in kid(x) for x in cp.values()),
            'excluded_count_player_A': cp['player']['details']['excluded_open_conflicts']}
        out['C_privacy_and_conflicts']['pass'] = (not out['C_privacy_and_conflicts']['private_note_in_any_material']
                                                  and not out['C_privacy_and_conflicts']['conflicting_item_used'] and bool(added['conflicts']))
        conflict_wf.close()
        wf2, t2, tok2 = fresh(tmp, 'b')
        with wf2._tx():  # Team B: same data, a different director's written philosophy and opponent note
            wf2.db.execute("UPDATE tm_knowledge SET text='리시브는 완벽보다 높이. 공을 띄우면 세터가 해결한다.' WHERE knowledge_id='demo-k-00'")
            wf2.db.execute("UPDATE tm_knowledge SET text='상대 D는 강한 점프 서브로 리베로 쪽을 피한다.' WHERE knowledge_id='demo-k-05'")
        p2 = preps(t2, tok2)
        c1, c2 = p['player3'], p2['player3']
        out['B_different_director_knowledge_same_player'] = {
            'player': 'player3', 'points': [pts(c1), pts(c2)], 'point_jaccard': jaccard(pts(c1), pts(c2)),
            'metrics_identical': c1['details']['metrics'] == c2['details']['metrics'],
            'pass': pts(c1) != pts(c2) and c1['details']['metrics'] == c2['details']['metrics']}
        wf.close(); wf2.close()
    out['passed'] = all(v['pass'] for k, v in out.items() if isinstance(v, dict) and 'pass' in v)
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(json.dumps({k: (v['pass'] if isinstance(v, dict) and 'pass' in v else v) for k, v in out.items() if k != 'generator'}, ensure_ascii=False, indent=2))
    return 0 if out['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
