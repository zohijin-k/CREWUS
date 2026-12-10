"""Local CLI to ingest the actual processed video pipeline and run a real decision.

Only explicitly seeded demo users are supported. Never sends consented data to a cloud model
without the explicit additional flag. No approval or delivery is automatic.
"""
from pathlib import Path
import argparse
import json
from crewus.server import Application, load_env
from crewus.workflow import Workflow


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pipeline", required=True, type=Path)
    p.add_argument("--db", type=Path, default=Path("artifacts/phase1.sqlite"))
    p.add_argument("--mode", choices=["local", "gemini", "groq"], default="local")
    p.add_argument("--model")
    p.add_argument("--prompt-version", choices=["phase1-review-v1", "phase1-review-v2", "phase1-review-v3"])
    p.add_argument("--repair", action="store_true")
    p.add_argument("--consent", action="store_true")
    p.add_argument("--followup-issue")
    p.add_argument("--request-review", action="store_true")
    args = p.parse_args()
    report = json.loads(args.pipeline.read_text())
    kind = report.get("metrics", {}).get("content_kind")
    if kind != "synthetic":
        if not args.consent:
            p.error("non-synthetic input requires explicit data permission")
        if args.mode != "local":
            p.error("Phase 1 does not support cloud processing of consented footage")
    load_env(Path(".env"))
    app = Application(args.db, args.db.parent / "phase1-work", mode=args.mode, model=args.model, demo=True, prompt_version=args.prompt_version,repair=args.repair)
    token = app.demo_tokens["director"]
    wf = Workflow(args.db)
    try:
        if args.followup_issue:
            result = wf.followup_observation(token, args.followup_issue, report, artifact_dir=args.pipeline.parent)
        else:
            ingested = wf.ingest(report, token, artifact_dir=args.pipeline.parent, review_requested=args.request_review)
            result = {"ingest": ingested}
            if not ingested.get("duplicate"):
                result["decision"] = app.run_decision(wf, token, ingested["issue_id"])
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    finally:
        app.close(wf)


if __name__ == "__main__":
    main()
