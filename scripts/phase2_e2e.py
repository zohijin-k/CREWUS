"""Phase 2 actual-model work loop on controlled synthetic video (no real match/athletes).

observe -> agent (phase2-staff-v1: observation + coach philosophy reads, role selection)
-> director revision with a remembered reason -> approval -> player delivery (if a player
task) -> player response -> follow-up observation -> outcome -> NEXT observation where the
stored lesson is visible to the agent -> restart recovery and timeline.

The director and player are explicitly simulated test actors. Model output is never
mocked or replaced: an invalid/non-action result is recorded and the run stops.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crewus.server import Application
from crewus.workflow import Workflow

LESSON = 'Attach the clip timeline for the coaching staff, and keep any player task to one short sentence.'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='qwen3:8b')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--repair', action='store_true')
    ap.add_argument('--prompt-version', default='phase2-staff-v1', choices=('phase2-staff-v1', 'phase2-staff-v2', 'phase3-staff-v3'))
    a = ap.parse_args()
    if (a.out / 'workflow.sqlite').exists():
        ap.error('choose a new output directory; never overwrite prior evidence')
    a.out.mkdir(parents=True, exist_ok=True)
    app = Application(a.out / 'workflow.sqlite', a.out / 'work', mode='local', model=a.model, demo=True,
                      prompt_version=a.prompt_version, capture_synthetic_model_output=True, repair=a.repair)
    wf = Workflow(app.db)
    t = app.demo_tokens
    director, player, player2 = t['director'], t['player'], t['player2']
    rec = {'model': a.model, 'mode': 'local', 'contract': a.prompt_version, 'repair': a.repair, 'content_kind': 'synthetic',
           'human_actors': 'simulated test director/player; explicit API calls, not model output', 'api_cost_usd': 0, 'stages': {}}
    code = 2
    try:
        wf.update_profile(director, {'focus': 'serve reception', 'tactical_philosophy': 'Stable reception first; minimize free points.',
                                     'intervention_preference': 'Act when the opponent strings consecutive points; give the receiving player one short review task, sent only after my approval.'},
                          'explicit synthetic test director philosophy')
        first = app.process_replay(wf, director, our_side='home')
        rec['stages']['observe_and_decide'] = first
        if first.get('decision') != 'action' or not first.get('applied', {}).get('applied'):
            rec['status'] = 'stopped_no_valid_agent_action'
            if first.get('issue_id'):
                rec['issue'] = wf.get_issue(director, first['issue_id'])
            return 2
        issue_id = first['issue_id']
        p = first['applied']['proposal']
        rec['stages']['agent_work_package'] = {'roles': p['payload'].get('staff_roles'), 'audience': p['payload']['work_package']['audience'],
                                               'applied_preferences': p['payload'].get('applied_preferences'), 'draft': p['payload']['draft']}
        try:
            wf.deliver(director, p['proposal_id'], p['version'], p['payload_hash'])
            raise RuntimeError('unapproved delivery must never succeed')
        except ValueError as e:
            rec['stages']['unapproved_delivery_blocked'] = str(e)
        sections = p['payload']['work_package']['sections']
        edited = wf.revise(director, p['proposal_id'], p['version'], p['payload_hash'],
                           p['payload']['draft'] + ' 감독 확인: 점수판만으로는 서브 리시브 기술을 판단할 수 없으므로 추가 영상을 함께 본다.',
                           reason=LESSON, remember_reason=True,
                           translation=('Watch the clip with staff; the scoreboard cannot show reception technique.' if 'interpreter' in sections else None))
        rec['stages']['director_revision'] = {'version': edited['version'], 'lesson_stored': wf.get_profile(director)['preferences']}
        approved = wf.review(director, edited['proposal_id'], edited['version'], edited['payload_hash'], 'approved', 'simulated test director approval')
        rec['stages']['approval'] = {'version': approved['version'], 'state': approved['state']}
        base = (approved['proposal_id'], approved['version'], approved['payload_hash'])
        if approved['payload']['work_package']['audience'] == 'player':
            rec['stages']['delivery'] = wf.deliver(director, *base)
            rec['stages']['duplicate_delivery'] = wf.deliver(director, *base)
            inbox = wf.inbox(player)
            rec['stages']['player_view'] = inbox
            rec['stages']['other_player_inbox'] = len(wf.inbox(player2))
            rec['stages']['player_response'] = wf.acknowledge(player, approved['proposal_id'], approved['version'], '확인했습니다.')
        else:
            rec['stages']['delivery'] = 'staff-only work package: approved, no player delivery by design'
        rec['stages']['followup_observation'] = app.process_replay(wf, director, issue_id=issue_id)
        rec['stages']['followup_outcome'] = wf.followup(director, issue_id, 'insufficient_evidence',
                                                       'Controlled follow-up source; score display cannot show reception technique.')['state']
        # Next independent observation, same score trajectory; the stored lesson is now in the coach context.
        from scripts.phase1_video import generate_controlled_video, HOME, AWAY
        from crewus.vision import ReplayAdapter
        from crewus.vision_phase1 import TesseractVision, run
        nxt = a.out / 'next-observation'
        path, _ = generate_controlled_video(nxt / 'input', scenario='workflow_profile_compare')
        with TesseractVision(HOME, AWAY) as r:
            report = run(ReplayAdapter(path), nxt / 'output', 'synthetic', r)
        second_issue = wf.ingest(report, director, artifact_dir=nxt / 'output', our_side='home')['issue_id']
        ctx = wf.context(director, second_issue)
        second = app.run_decision(wf, director, second_issue)
        sp = (second.get('applied') or {}).get('proposal') or {}
        lesson_id = rec['stages']['director_revision']['lesson_stored'][0]['preference_id']
        first_stats = wf.get_issue(director, issue_id)['observations'][0]['analytics']
        omit = {'evidence_refs', 'gap_refs'}
        rec['stages']['next_observation'] = {
            'lesson_in_context': [x['preference_id'] for x in ctx['coach_preferences']] == [lesson_id],
            'same_objective_statistics': {k: v for k, v in first_stats.items() if k not in omit} == {k: v for k, v in ctx['analytics'].items() if k not in omit},
            'result': second, 'roles': (sp.get('payload') or {}).get('staff_roles'),
            'applied_preferences': (sp.get('payload') or {}).get('applied_preferences'),
            'lesson_applied_by_agent': lesson_id in [x['preference_id'] for x in (sp.get('payload') or {}).get('applied_preferences', [])]}
        wf.close()
        wf = Workflow(app.db)  # restart recovery
        rec['stages']['after_restart'] = {'issue_state': wf.get_issue(director, issue_id)['state'], 'inbox_count': len(wf.inbox(player)),
                                          'preferences': len(wf.get_profile(director)['preferences'])}
        rec['timeline'] = wf.timeline(director, issue_id)
        loop = rec['timeline']['loop_complete']
        lesson_used = rec['stages']['next_observation']['lesson_applied_by_agent']
        rec['status'] = ('complete_loop_and_lesson_applied' if loop and lesson_used else
                         'complete_loop_lesson_not_applied' if loop else 'loop_incomplete')
        code = 0 if loop and lesson_used else 2
        return code
    except Exception as e:
        rec['status'] = 'failed'
        rec['error'] = type(e).__name__ + ': ' + str(e)[:200]
        return 1
    finally:
        wf.close()
        (a.out / 'result.json').write_text(json.dumps(rec, ensure_ascii=False, indent=2, default=str))
        print(json.dumps({k: v for k, v in rec.items() if k not in ('stages', 'timeline', 'issue')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
