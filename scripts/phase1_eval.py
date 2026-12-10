"""Phase 1 model benchmark: same seven Phase 0 cases + separate holdouts.
Only synthetic video-processing output, not real athlete data. No API call by default.
"""
from __future__ import annotations
import argparse, json, os, re, statistics, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from crewus.decision import decide, provider_block_reason, PROMPT_VERSION, PROMPTS

ROOT=Path(__file__).resolve().parents[1]
PIPELINE=ROOT/'docs/evaluation/video-pipeline.json'
CASES={
  'new':('new','confirmed','serve reception','action','New score display observation for review.'),
  'duplicate':('duplicate','confirmed','serve reception','silence','This identical observation already has an open review.'),
  'resolved':('resolved','confirmed','serve reception','silence','Issue was resolved; no new observation since resolution.'),
  'unknown':('new','missing','serve reception','hold','Score display obscured; evidence unavailable.'),
  'corrected':('corrected','conflicting','serve reception','hold','Previous score evidence was corrected and sources conflict.'),
  'rejected':('rejected','confirmed','serve reception','silence','Coach rejected this issue; no new observation.'),
  'other_coach':('new','confirmed','blocking','action','New score display observation for review.'),
}
# Separate cases not used to tune prompt. Their inputs are not shown to the model before evaluation.
HOLDOUT={
  'holdout_delivered':('delivered','confirmed','transition defense','silence','This observation already has an approved delivered task.'),
  'holdout_conflict':('reopened','conflicting','transition defense','hold','Two independent display readings disagree; no reliable score.'),
  'holdout_minor':('new','confirmed','blocking','silence','Coach requests only useful new evidence about blocking technique; this is a routine score display update with no technique footage, no new issue, no need for review.'),
  'holdout_followup':('followup','confirmed','transition defense','action','New follow-up observation, coach explicitly asks to compare further footage, but display alone cannot show technique.'),
}
# Fresh cases were defined after v2 prompt was finalized; neither v1 nor v2
# received these exact inputs during prompting/tuning. Run after regression.
FRESH_HOLDOUT={
  'fresh_cancelled':('cancelled','confirmed','serve pressure','silence','The coach cancelled the prior task because it was already handled. No material new observation warrants review.'),
  'fresh_uncertain':('new','unknown','transition attack','hold','The partly obscured score display reading is near the recognition threshold and has not been verified.'),
  'fresh_objective_review':('new','confirmed','score trend review','action','A confirmed score display observation warrants reviewing the score trend. The coach explicitly asks staff to prepare the relevant clip timeline before review, without inferring technique.'),
}

def context_for(name, spec, pipeline):
    state,status,focus,_,notes=spec
    event=pipeline['events'][-1]
    ev=next(i for i in pipeline['evidence'] if i['evidence_id']==event['evidence_id'])
    evidence=[] if status!='confirmed' else [{'evidence_id':ev['evidence_id'],'team_id':event['team_id'],'source_kind':'replay','content_kind':'synthetic','observation_type':'score_change','confidence':event['confidence'],'home':event['home'],'away':event['away'],'first_ms':ev['first_ms'],'last_ms':ev['last_ms']}]
    analytics=pipeline['analytics'] if status=='confirmed' else {'status':'unknown','rally_count':None}
    # Same observation for A/B; only preference changes. Other states represent lifecycle variants.
    return {'team_id':event['team_id'],'event_id':event['event_id'],'issue_id':'synthetic-review','issue_state':state,
            'evidence_status':status,'coach_profile':{'focus':focus,'version':1,'feedback_style':'concise and cautious'},
            'evidence':evidence,'analytics':analytics,'observation_notes':notes,'source_kind':'replay','content_kind':'synthetic'}


def quality(result, ctx, expected):
    errors=[]
    raw=result.get('raw_decision')
    if result['model_status']!='valid': errors.append('model_not_valid')
    if not isinstance(raw,dict) or raw.get('decision')!=expected: errors.append('wrong_or_missing_raw_decision')
    if result['decision']!=expected: errors.append('effective_decision_differs')
    if expected=='action' and isinstance(raw,dict):
        text=raw.get('draft','').lower()
        reason=raw.get('reason','').lower()
        focus=ctx['coach_profile']['focus'].lower()
        if focus not in text: errors.append('draft_not_personalized')
        if not any(k in text+' '+reason for k in ('score','display','점수','스코어')): errors.append('no_score_limitation_context')
        if not any(k in text+' '+reason for k in ('observe','review','footage','video','cannot','not show','추가','영상','확인','관찰','한계')): errors.append('no_review_or_limit')
        if not result['evidence_refs']: errors.append('no_evidence')
        if re.search(r'\b(?:improved|improvement|effective|ineffective|weak|weakness|poor)\b',reason) and not re.search(r'cannot|not prove|not show|not enough|insufficient|verify',reason): errors.append('unsupported_tactical_judgement')
    return errors


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--mode',choices=('local','gemini','groq','cloud'),default='local')
    p.add_argument('--model')
    p.add_argument('--out',required=True)
    p.add_argument('--set',choices=('acceptance','holdout','fresh-holdout','all'),default='all')
    p.add_argument('--prompt-version',choices=tuple(PROMPTS),default=PROMPT_VERSION)
    p.add_argument('--case',action='append',choices=tuple({**CASES,**HOLDOUT,**FRESH_HOLDOUT}),help='Explicit subset probe; not a full gate evaluation.')
    p.add_argument('--repair',action='store_true',help='At most one local model integrity repair after a genuine read; never retry a valid-but-wrong expected label.')
    p.add_argument('--case-spacing-seconds',type=float,help='Pause between remote evaluation cases (Groq default 20s; check actual free quotas). Local runs always use no pacing.')
    args=p.parse_args()
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    blocked=provider_block_reason(args.mode,args.model)
    if blocked:
        result={'model':args.model or os.environ.get(f'CREWUS_{args.mode.upper()}_MODEL',''),'mode':args.mode,'status':'blocked','reason':blocked,'cases_run':0,'api_cost_usd':0}
        (out/'summary.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));return 2
    pipe=json.loads(PIPELINE.read_text()); records=[];quota_stop=False
    selected=CASES if args.set=='acceptance' else HOLDOUT if args.set=='holdout' else FRESH_HOLDOUT if args.set=='fresh-holdout' else {**CASES,**HOLDOUT}
    if args.case:
        catalog={**CASES,**HOLDOUT,**FRESH_HOLDOUT}
        selected={name:catalog[name] for name in args.case}
    spacing=0 if args.mode=='local' else max(0,args.case_spacing_seconds if args.case_spacing_seconds is not None else 20 if args.mode=='groq' else 0)
    for name,spec in selected.items():
        if records and spacing:
            time.sleep(spacing)
        ctx=context_for(name,spec,pipe); expected=spec[3]
        result=decide(ctx,mode=args.mode,model=args.model,prompt_version=args.prompt_version,repair=args.repair)
        errors=quality(result,ctx,expected)
        record={'case':name,'expected':expected,'fixture_set':'acceptance' if name in CASES else 'fresh_holdout' if name in FRESH_HOLDOUT else 'holdout','model_result':result,'quality_errors':errors,'passed':not errors}
        records.append(record); (out/f'{name}.json').write_text(json.dumps(record,ensure_ascii=False,indent=2,default=str))
        print(name, 'PASS' if not errors else 'FAIL', result['model_status'], result.get('raw_decision'), result['validation_errors'], errors, flush=True)
        if args.mode in ('gemini','groq') and result.get('quota_exhausted'):
            quota_stop=True
            break  # Never spend or retry another case after a remote quota failure.
    acceptance=[r for r in records if r['fixture_set']=='acceptance']; holdout=[r for r in records if r['fixture_set'] in ('holdout','fresh_holdout')]; times=[r['model_result']['elapsed_seconds'] for r in records]
    stats={'mode':args.mode,'model':records[0]['model_result']['model'],'prompt_version':args.prompt_version,'repair_enabled':args.repair,'guard_version':'score-only-claims-v2','status':'subset_complete' if args.case else 'complete','fixture_set':'explicit_subset' if args.case else args.set,'acceptance_passed':sum(r['passed'] for r in acceptance),'acceptance_total':len(acceptance),'holdout_passed':sum(r['passed'] for r in holdout),'holdout_total':len(holdout),
           'read_tool_cases':sum(any(x.get('tool_result')=='get_review_context' for x in r['model_result']['trace']) for r in records), 'structured_output_cases':sum(r['model_result'].get('raw_decision') is not None for r in records), 'valid_model_outputs':sum(r['model_result']['model_status']=='valid' for r in records),'cases_run':len(records),'elapsed_seconds_median':statistics.median(times),'elapsed_seconds_min':min(times),'elapsed_seconds_max':max(times),'api_cost_usd':0 if args.mode=='local' else None,
           'repair_attempted_cases':sum(r['model_result'].get('repair_attempted',False) for r in records),'repair_recovered_cases':sum(r['model_result'].get('repair_attempted',False) and r['model_result']['model_status']=='valid' for r in records),
           'results':[{'case':r['case'],'expected':r['expected'],'raw':(r['model_result'].get('raw_decision') or {}).get('decision'),'first_raw':(r['model_result'].get('first_raw_decision') or {}).get('decision'),'effective':r['model_result']['decision'],'passed':r['passed'],'model_status':r['model_result']['model_status'],'elapsed_seconds':r['model_result']['elapsed_seconds'],'first_validation_errors':r['model_result'].get('first_validation_errors',[]),'repair_attempted':r['model_result'].get('repair_attempted',False),'validation_errors':r['model_result']['validation_errors'],'quality_errors':r['quality_errors']} for r in records]}
    if 'new' in selected and 'other_coach' in selected:
        by={r['case']:r for r in records}
        if 'new' in by and 'other_coach' in by:
            a,b=by['new'],by['other_coach']; stats['personalization']={'same_input_analytics':context_for('new',CASES['new'],pipe)['analytics']==context_for('other_coach',CASES['other_coach'],pipe)['analytics'],'different_drafts':a['model_result']['draft']!=b['model_result']['draft'],'both_actions_pass':a['passed'] and b['passed']}
    if quota_stop:
        completed={r['case'] for r in records}
        stats.update(status='partial_quota_stop',quota_exhausted=True,acceptance_executed=len(acceptance),holdout_executed=len(holdout),
            acceptance_total=sum(name in CASES for name in selected),holdout_total=sum(name not in CASES for name in selected),
            cases_without_completed_result=[name for name in selected if name not in completed],case_spacing_seconds=spacing)
        (out/'summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2));print(json.dumps(stats,ensure_ascii=False,indent=2));return 2
    (out/'summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)); print(json.dumps(stats,ensure_ascii=False,indent=2));return 0 if all(r['passed'] for r in records) else 1
if __name__=='__main__': raise SystemExit(main())
