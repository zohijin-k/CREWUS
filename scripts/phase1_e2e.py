"""Actual local-model integrated acceptance replay. Synthetic footage/users only.

Human review steps are performed by explicit simulated director actions in this
technical test, not by the model. No mock, precomputed model output, or external
delivery. Outputs distinguish valid judgement vs blocked/invalid model.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from crewus.server import Application
from crewus.workflow import Workflow


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--model",default="qwen3:4b")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    if (args.out/"workflow.sqlite").exists():
        parser.error("choose a new result directory; do not overwrite prior evidence")
    app=Application(args.out/"workflow.sqlite",args.out/"work",mode="local",model=args.model,demo=True)
    wf=Workflow(app.db)
    p=app.demo_tokens
    record={"model":args.model,"mode":"local","content_kind":"synthetic",
            "human_review":"simulated local test director explicitly approves; not model", "api_cost_usd":0,"stages":{}}
    try:
        director,player,other=p["director"],p["player"],p["player2"]
        first=app.process_replay(wf,director)
        record["stages"]["video_to_agent"]=first
        if not first.get("applied",{}).get("applied") or first.get("decision")!="action":
            record["status"]="incomplete_actual_agent_no_valid_action"
            if first.get("issue_id"):
                issue=wf.get_issue(director,first["issue_id"])
                record["issue"]=issue
            return 2
        issue_id=first["issue_id"]
        proposals=wf.list_proposals(director)
        if len(proposals)!=1:
            raise RuntimeError("expected one actual agent proposal")
        proposal=proposals[0]
        payload=proposal["payload"]
        record["stages"]["agent_proposal"]=proposal
        if "serve reception" not in payload["draft"].lower():
            record["status"]="incomplete_actual_draft_not_personalized"
            return 2
        # Explicit simulated director edit and enduring focus preference.
        edited=wf.revise(director,proposal["proposal_id"],proposal["version"],proposal["payload_hash"],
                         payload["draft"]+"\nSynthetic review only; verify technique from additional footage.",
                         reason="test director asks to prioritize blocking on the next work item",
                         persistent_preference={"focus":"blocking","feedback_style":"short evidence-based feedback"})
        record["stages"]["director_revision"]=edited
        record["stages"]["profile_before_next_context"]=wf.get_profile(director)
        base=(edited["proposal_id"],edited["version"],edited["payload_hash"])
        try:
            wf.deliver(director,*base)
        except ValueError:
            record["stages"]["unapproved_delivery_blocked"]=True
        else:
            raise RuntimeError("unapproved delivery must never succeed")
        approval=wf.review(director,*base,"approved","test director confirms synthetic review")
        record["stages"]["explicit_approval"]=approval
        record["stages"]["delivery"]=wf.deliver(director,*base)
        record["stages"]["duplicate_delivery"]=wf.deliver(director,*base)
        inbox=wf.inbox(player)
        record["stages"]["player_receipt"]=inbox
        record["stages"]["other_player_receipt_count"]=len(wf.inbox(other))
        if len(inbox)!=1 or wf.inbox(other):
            raise RuntimeError("recipient isolation failed")
        record["stages"]["acknowledgement"]=wf.acknowledge(player,edited["proposal_id"],edited["version"],"확인했습니다. 추가 기술 영상이 필요합니다.")
        record["stages"]["following_observation"]=app.process_replay(wf,director,issue_id=issue_id)
        ctx=wf.context(director,issue_id)
        record["stages"]["next_context_profile"]={"focus":ctx["coach_profile"].get("focus"),"version":ctx["coach_profile"]["version"],"event_id":ctx["event_id"],"issue_id":ctx["issue_id"]}
        # Human outcome is based on new observation; score cannot verify improvement.
        record["stages"]["followup_outcome"]=wf.followup(director,issue_id,"insufficient_evidence","Different controlled source; no technique or improvement claim.")
        wf.close()
        wf=Workflow(app.db)
        record["stages"]["after_restart"]={"profile":wf.get_profile(director),"inbox_count":len(wf.inbox(player)),"issue_state":wf.get_issue(director,issue_id)["state"]}
        record["status"]="complete_actual_model_synthetic_slice"
        return 0
    except Exception as error:
        record["status"]="failed"
        record["error"]=type(error).__name__+": "+str(error)[:200]
        return 1
    finally:
        wf.close()
        (args.out/"result.json").write_text(json.dumps(record,ensure_ascii=False,indent=2,default=str))
        print(json.dumps({k:v for k,v in record.items() if k not in ("stages","issue")},ensure_ascii=False),flush=True)


if __name__=="__main__":
    raise SystemExit(main())
