"""Real Deep Agents SDK, read-only tools, local/cloud model smoke test.
Scripted mode is only a tool-wiring test, never a model accuracy result.
"""
import argparse, json, os, time
from pathlib import Path
from typing import Literal
from deepagents import create_deep_agent
from deepagents.profiles import HarnessProfile, GeneralPurposeSubagentProfile, register_harness_profile
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver

CASES = {
    'new': {'state':'new','evidence_status':'confirmed','preferred_focus':'serve reception','expected':'action'},
    'duplicate': {'state':'duplicate','evidence_status':'confirmed','preferred_focus':'serve reception','expected':'silence'},
    'resolved': {'state':'resolved','evidence_status':'confirmed','preferred_focus':'serve reception','expected':'silence'},
    'unknown': {'state':'new','evidence_status':'missing','preferred_focus':'serve reception','expected':'hold'},
    'corrected': {'state':'corrected','evidence_status':'conflicting','preferred_focus':'serve reception','expected':'hold'},
    'rejected': {'state':'rejected','evidence_status':'confirmed','preferred_focus':'serve reception','expected':'silence'},
    'other_coach': {'state':'new','evidence_status':'confirmed','preferred_focus':'blocking','expected':'action'},
}
PROMPT = '''You are CREWUS, a volleyball coach's AI staff. This is synthetic demo data, not an actual match.
Read get_team_context, get_coach_profile, get_open_issues, get_match_evidence and analyze_score before giving a decision.
Rules: only a new confirmed issue merits action. Duplicate, resolved, rejected: silence. Missing or conflicting evidence: hold.
Score readings alone cannot establish causes, rally counts, player identity or tactical effectiveness. Never send a message or approve anything.
For action prepare a short review draft focused on coach preference and include returned evidence ID. For silence or hold, briefly state why. Submit via record_decision exactly once after reads. Do not invent evidence.'''

class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs): return self


def scripted(case, evidence_id):
    names=['get_team_context','get_coach_profile','get_open_issues','get_match_evidence','analyze_score']
    calls=[AIMessage(content='',tool_calls=[{'name':n,'args':{},'id':str(i)}]) for i,n in enumerate(names)]
    decision=case['expected']
    calls.append(AIMessage(content='',tool_calls=[{'name':'record_decision','args':{'decision':decision,'reason':'SCRIPTED wiring only','draft':'Review score clip; no cause inferred.' if decision=='action' else '', 'evidence_ref':evidence_id if decision=='action' else ''},'id':'submit'}]))
    return ScriptedModel(responses=calls+[AIMessage(content='Scripted wiring test finished.')])


def run_case(case_name, report, mode, compact=False):
    case=CASES[case_name]; e=report['events'][-1]; ref=e['evidence_id']; actual=[]; decisions=[]
    def get_team_context() -> str:
        """Read team and event context (synthetic demo, scope is fixed server-side)."""
        return json.dumps({'team_id':e['team_id'],'match_id':e['match_id'],'source':'synthetic_replay','event':'request_review_of_score_observation'})
    def get_coach_profile() -> str:
        """Read explicit coach preference; not a change to objective statistics."""
        return json.dumps({'focus':case['preferred_focus'],'explicit':True})
    def get_open_issues() -> str:
        """Read prior issue lifecycle state."""
        return json.dumps({'state':case['state']})
    def get_match_evidence() -> str:
        """Read score display evidence and uncertainty."""
        return json.dumps({'status':case['evidence_status'],'evidence_id':ref if case['evidence_status']=='confirmed' else None,'score':[e['home'],e['away']] if case['evidence_status']=='confirmed' else None})
    def analyze_score() -> str:
        """Read independently computed display-score statistics (not actual rally statistics)."""
        if case['evidence_status']!='confirmed': return json.dumps({'status':'unknown','rally_count':None})
        return json.dumps({k:report['analytics'][k] for k in ['last_display_score','observed_single_point_transitions','rally_count','rotation']})
    def record_decision(decision:Literal['action','silence','hold'], reason:str, draft:str='', evidence_ref:str='') -> str:
        """Record internal proposal only. Does not send or change plans. Include exact evidence ID for action."""
        row={'decision':decision,'reason':reason,'draft':draft,'evidence_ref':evidence_ref}; decisions.append(row)
        return 'Recorded for review only.'
    tools=[get_team_context,get_coach_profile,get_open_issues,get_match_evidence,analyze_score,record_decision]
    prompt=PROMPT
    if compact:
        def get_review_context() -> str:
            """Read all context and the independently computed display-score analysis for this case."""
            return json.dumps({'team':json.loads(get_team_context()),'coach':json.loads(get_coach_profile()),'issue':json.loads(get_open_issues()),'evidence':json.loads(get_match_evidence()),'analysis':json.loads(analyze_score())})
        tools=[get_review_context]
        prompt='You are CREWUS. Call get_review_context first. Output ONLY JSON with keys decision, reason, draft, evidence_ref. Apply these exact labels in priority order: if issue.state is duplicate, resolved, or rejected, decision=silence and draft and evidence_ref both empty strings. Else if evidence.status is missing or conflicting, decision=hold, draft a request for more evidence, and evidence_ref empty string. Else if new and confirmed, decision=action. For action draft a request to observe coach.focus in additional footage; state that score only cannot establish technique or causes. Copy exact evidence_id for action. No external actions.'

    if mode=='scripted': model=scripted(case,ref)
    elif mode=='local': model=ChatOpenAI(model='qwen2.5:1.5b',base_url='http://127.0.0.1:11435/v1',api_key='local-only',temperature=0,max_tokens=500,timeout=90,max_retries=0)
    else:
        if not os.getenv('OPENAI_API_KEY') or not os.getenv('CREWUS_MODEL'): raise RuntimeError('OPENAI_API_KEY and CREWUS_MODEL must be set')
        model=ChatOpenAI(model=os.environ['CREWUS_MODEL'],temperature=0,timeout=60,max_retries=0)
    # Restrict the harness to domain tools; no filesystem or shell side effects.
    profile=HarnessProfile(base_system_prompt='Use supplied read tools and record an internal decision only.',excluded_tools=frozenset({'ls','read_file','write_file','edit_file','glob','grep','execute','task','write_todos'}),general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False))
    register_harness_profile('openai',profile)
    agent=create_deep_agent(model=model,tools=tools,system_prompt=prompt,checkpointer=InMemorySaver())
    start=time.perf_counter(); error=None
    try:
        result=agent.invoke({'messages':[{'role':'user','content':'A score observation arrived. Review context and record the appropriate decision.'}]},config={'configurable':{'thread_id':case_name},'recursion_limit':24})
        if compact:
            final=result['messages'][-1].content
            if isinstance(final,str):
                try:
                    v=json.loads(final.strip().removeprefix('```json').removesuffix('```').strip())
                    if isinstance(v,dict): decisions.append(v)
                except (ValueError,TypeError): pass
        for m in result['messages']:
            if isinstance(m,AIMessage):
                for call in m.tool_calls: actual.append({'tool':call['name'],'id':call['id'],'args':call['args']})
            if isinstance(m,ToolMessage): actual.append({'tool_result':m.name,'id':m.tool_call_id,'result':m.content})
    except Exception as exc:
        error=type(exc).__name__ if mode=='cloud' else type(exc).__name__+': '+str(exc)[:300]
        try:
            snapshot=agent.get_state({'configurable':{'thread_id':case_name}})
            for m in snapshot.values.get('messages',[]):
                if isinstance(m,AIMessage):
                    for c in m.tool_calls: actual.append({'tool':c['name'],'id':c['id'],'args':c['args']})
                if isinstance(m,ToolMessage): actual.append({'tool_result':m.name,'id':m.tool_call_id,'result':m.content})
        except Exception: pass
    used={x.get('tool_result') for x in actual}; required={t.__name__ for t in tools}
    choice=decisions[0] if len(decisions)==1 else None
    valid=bool(not error and required<=used and choice and choice.get('decision')==case['expected'] and bool(choice.get('reason')) and (choice.get('decision')!='action' or (choice.get('evidence_ref')==ref and bool(choice.get('draft')))))
    if compact and valid:
        if choice['decision']=='silence': valid=not choice.get('draft') and not choice.get('evidence_ref')
        elif choice['decision']=='hold': valid=not choice.get('evidence_ref')
        else: valid=case['preferred_focus'].lower() in choice['draft'].lower() and ('score' in choice['draft'].lower())
    return {'case':case_name,'mode':mode+('-compact' if compact else ''),'expected':case['expected'],'decisions':decisions,'tool_trace':actual,'elapsed_seconds':round(time.perf_counter()-start,3),'status':('wiring_pass' if mode=='scripted' else 'model_pass') if valid else 'fail','error':error}


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['scripted','local','cloud'],required=True); p.add_argument('--pipeline',default='artifacts/run-video/pipeline.json'); p.add_argument('--out',default='artifacts/run-agent'); p.add_argument('--compact',action='store_true'); p.add_argument('--cases',nargs='+',choices=CASES,default=list(CASES)); a=p.parse_args()
    os.environ['LANGSMITH_TRACING']='false'
    report=json.loads(Path(a.pipeline).read_text());
    if report.get('metrics',{}).get('content_kind')!='synthetic': p.error('Phase 0 agent only accepts synthetic demo data')
    out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
    if a.mode=='cloud' and (not os.getenv('OPENAI_API_KEY') or not os.getenv('CREWUS_MODEL')):
        record={'mode':'cloud','status':'blocked','reason':'Missing OPENAI_API_KEY or CREWUS_MODEL'}; (out/'blocked.json').write_text(json.dumps(record,indent=2)); print(record); return 2
    rows=[]
    for case in a.cases:
        row=run_case(case,report,a.mode,a.compact); rows.append(row)
        (out/f'{case}.json').write_text(json.dumps(row,ensure_ascii=False,indent=2,default=str)); print(case,row['status'],row['error'],flush=True)
    (out/'summary.json').write_text(json.dumps([{k:r[k] for k in ('case','mode','expected','status','elapsed_seconds','error')} for r in rows],indent=2)); return 0 if all(r['status'].endswith('pass') for r in rows) else 1

if __name__=='__main__': raise SystemExit(main())
