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
    parser.add_argument("--model",default="qwen3:4b-instruct")
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--prompt-version", default="phase1-review-v3", choices=["phase1-review-v1","phase1-review-v2","phase1-review-v3"])
    parser.add_argument("--repair", action="store_true")
    parser.add_argument("--resume-review", action="store_true", help="Explicit test-director correction of an existing valid draft; preserve original failed quality result.")
    parser.add_argument("--initial-focus",default="serve reception")
    parser.add_argument("--next-focus",default="blocking")
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    prior=None
    if args.resume_review:
        if not (args.out/"workflow.sqlite").exists() or not (args.out/"result.json").exists() or (args.out/"resume-result.json").exists():
            parser.error("resume requires original result and DB, and no prior resume record")
        prior=json.loads((args.out/"result.json").read_text())
        if prior.get("status")!="incomplete_actual_draft_not_personalized" or prior.get("model")!=args.model or prior.get("initial_focus")!=args.initial_focus or prior.get("next_focus")!=args.next_focus:
            parser.error("resume only the exact prior model's valid draft stopped at literal focus test")
    elif (args.out/"workflow.sqlite").exists():
        parser.error("choose a new result directory; do not overwrite prior evidence")
    app=Application(args.out/"workflow.sqlite",args.out/"work",mode="local",model=args.model,demo=True,prompt_version=args.prompt_version,capture_synthetic_model_output=True,repair=args.repair)
    wf=Workflow(app.db)
    p=app.demo_tokens
    record={"model":args.model,"mode":"local","content_kind":"synthetic","prompt_version":args.prompt_version,"repair":args.repair,
            "human_review":"simulated local test director explicitly approves; not model", "api_cost_usd":0,"initial_focus":args.initial_focus,"next_focus":args.next_focus,"stages":{}}
    try:
        director,player,other=p["director"],p["player"],p["player2"]
        if prior:
            record["original_status"]=prior["status"]
            record["resumed_from"]="result.json"
            first=prior["stages"]["video_to_agent"]
            if first.get("status")!="valid" or first.get("decision")!="action" or wf.get_profile(director)["focus"]!=args.initial_focus:
                raise RuntimeError("prior result/profile not eligible for review")
        else:
            if args.initial_focus!=wf.get_profile(director)["focus"]:
                wf.update_profile(director,{"focus":args.initial_focus},"explicit synthetic director test preference")
            first=app.process_replay(wf,director,review_requested=True,observation_notes="Director requests review of this new score-display observation in light of the explicit coaching focus; decide if an evidence-based review request is useful. Do not infer technique from the scoreboard.")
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
        literal_focus=args.initial_focus.lower() in payload["draft"].lower()
        record["strict_initial_literal_focus"]=literal_focus
        if not literal_focus and not prior:
            record["status"]="incomplete_actual_draft_not_personalized"
            return 2
        if proposal["state"]!="draft" or payload.get("model_status")!="valid":
            raise RuntimeError("only a real validated pending model draft can be reviewed")
        # Explicit simulated director edit and enduring focus preference; this is not model output.
        edited=wf.revise(director,proposal["proposal_id"],proposal["version"],proposal["payload_hash"],
                         payload["draft"]+"\nDirector clarification: focus on "+args.initial_focus+". Synthetic score-display evidence only; do not infer technique, causes, or tactical effectiveness. Collect additional footage if technique review is needed.",
                         reason="test director clarifies the focus and asks to prioritize a new focus on the next work item",
                         persistent_preference={"focus":args.next_focus,"feedback_style":"short evidence-based feedback"})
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
        # A second, explicitly synthetic source with the same score trajectory and
        # different title pixels. Recompute OCR; don't reuse prior model results.
        from scripts.phase1_video import generate_controlled_video,HOME,AWAY
        from crewus.vision import ReplayAdapter
        from crewus.vision_phase1 import TesseractVision,run
        compare=args.out/"personalization-compare"
        path,_=generate_controlled_video(compare/"input",scenario="workflow_profile_compare")
        with TesseractVision(HOME,AWAY) as recognizer:
            second_report=run(ReplayAdapter(path),compare/"output","synthetic",recognizer)
        second=wf.ingest(second_report,director,artifact_dir=compare/"output",
                         observation_notes="Director requests review of a separate controlled observation with the same score trajectory; respect the updated coaching focus.",review_requested=True)
        second_id=second["issue_id"]
        ctx2=wf.context(director,second_id)
        initial_stats=wf.get_issue(director,issue_id)["observations"][0]["analytics"]
        omit={"evidence_refs","gap_refs"}
        same_stats={k:v for k,v in initial_stats.items() if k not in omit}=={k:v for k,v in ctx2["analytics"].items() if k not in omit}
        second_result=app.run_decision(wf,director,second_id)
        second_proposal=second_result.get("applied",{}).get("proposal") or {}
        second_draft=(second_proposal.get("payload") or {}).get("draft","")
        personalized=bool(same_stats and second_result.get("decision")=="action" and args.next_focus.lower() in second_draft.lower()
                          and payload["draft"]!=second_draft and ctx2["coach_profile"]["focus"]==args.next_focus)
        record["stages"]["personalization_model_replay"]={"same_objective_statistics":same_stats,"updated_profile_version":ctx2["coach_profile"]["version"],
                                                      "updated_focus":ctx2["coach_profile"]["focus"],"second_result":second_result,
                                                      "draft_appropriate_to_focus":personalized}
        record["status"]="complete_reviewed_synthetic_slice_with_director_correction" if prior and personalized else ("complete_actual_model_synthetic_slice" if personalized else "complete_delivery_slice_personalization_unverified")
        return 0 if personalized and literal_focus else 2
    except Exception as error:
        record["status"]="failed"
        record["error"]=type(error).__name__+": "+str(error)[:200]
        return 1
    finally:
        wf.close()
        (args.out/("resume-result.json" if prior else "result.json")).write_text(json.dumps(record,ensure_ascii=False,indent=2,default=str))
        print(json.dumps({k:v for k,v in record.items() if k not in ("stages","issue")},ensure_ascii=False),flush=True)


if __name__=="__main__":
    raise SystemExit(main())
