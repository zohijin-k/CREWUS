"""Loopback-only Phase 1 technical application. Never exposes a real demo login externally.

Usage: python -m crewus.server --demo --db artifacts/phase1.sqlite --mode local
"""
from __future__ import annotations
import argparse
import json
import mimetypes
import os
import re
import secrets
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

from .vision import ReplayAdapter

WEB = Path(__file__).parent / "web"
MAX_BODY = 64 * 1024
STATIC = {
    "/": "index.html", "/tokens.css": "tokens.css", "/app.css": "app.css", "/app.js": "app.js",
    "/manifest.webmanifest": "manifest.webmanifest", "/sw.js": "sw.js"
}
DEMO_ROLES = {"director", "coach", "coach2", "player", "player2", "player3", "other_director"}


def load_env(path: Path) -> None:
    """Read only explicitly allowed setting names; never shell-source or print secrets."""
    allowed = {"GEMINI_API_KEY", "GROQ_API_KEY", "CREWUS_GEMINI_MODEL", "CREWUS_GROQ_MODEL", "CREWUS_LOCAL_MODEL", "CREWUS_FREE_PROVIDER_CONFIRMED"}
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        if line.strip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key in allowed and value.strip():
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


def demo_video(base: Path, followup: bool = False) -> Path:
    """Independent rendered source; distinct follow-up is not an improvement measure."""
    from scripts.phase1_video import generate_controlled_video
    path, _labels = generate_controlled_video(base, calibration=followup, scenario=None if followup else "workflow")
    return path


class Application:
    def __init__(self, db: Path, work_dir: Path, *, mode: str, model: str | None, demo: bool, allow_test_decisions: bool = False, prompt_version: str | None = None, capture_synthetic_model_output: bool = False, repair: bool = False, team_agent: dict | None = None):
        from .workflow import Workflow
        self.db = db
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.mode, self.model, self.demo = mode, model, demo
        self.allow_test_decisions = allow_test_decisions
        self.prompt_version = prompt_version
        self.capture_synthetic_model_output = capture_synthetic_model_output
        self.repair = repair
        self.team_agent = team_agent   # None: per-player preparation stays the deterministic template
        self.model_lock = threading.Lock()
        self.db.parent.mkdir(parents=True, exist_ok=True)
        wf = Workflow(self.db)
        try:
            self.demo_tokens = wf.seed_demo() if demo else {}
            if demo:
                from .team import TeamOps
                TeamOps(wf).seed_demo_team()
        finally:
            self.close(wf)

    @staticmethod
    def close(wf):
        if hasattr(wf, "close"):
            wf.close()

    def run_decision(self, wf, token, issue_id):
        from .decision import decide
        # Lock the read/decide/apply flow so simultaneous requests cannot repeat
        # an already-applied decision. The DB also verifies exact context revision.
        # This protects lifecycle state, not the model's professional judgement.
        with self.model_lock:
            ctx = wf.context(token, issue_id)
            if ctx["issue_state"] not in ("new", "followup", "corrected"):
                return {"issue_id": issue_id, "status": "guarded_no_execution",
                        "decision": None, "applied": {"applied": False},
                        "validation_errors": ["lifecycle_state_does_not_permit_model_execution"]}
            kwargs = {"prompt_version": self.prompt_version} if self.prompt_version else {}
            if self.repair: kwargs["repair"] = True
            if (self.prompt_version or "").startswith(("phase4-", "phase5-", "phase6-", "phase7-", "phase8-")):
                kwargs["use_pregate"] = True  # server guards first: no model is asked about facts the server already knows
            result = decide(ctx, mode=self.mode, model=self.model, **kwargs)
            result["context_hash"] = ctx["context_hash"]
            if result.get("model_status") == "server_guard":
                applied = wf.record_guard(token, issue_id, result["server_guard"])
            else:
                applied = wf.apply_decision(token, issue_id, result)
        # Three outcomes are reported apart (Phase 4): an Agent decision that passed every check, a server guard
        # that needed no model, and a model output held because it failed validation. Only the first is Agent judgment.
        if applied.get("applied"):
            outcome = "agent_decision_applied"
        elif applied.get("server_guard"):
            outcome = "server_guard_" + applied["server_guard"]
        else:
            outcome = "safe_hold_model_validation_failed"
        response = {"issue_id": issue_id, "status": result.get("model_status"), "service_outcome": outcome, "decision": result.get("decision"),
                    "validation_errors": result.get("validation_errors", []), "applied": applied,
                    "model": result.get("model"), "prompt_version": result.get("prompt_version"),
                    "elapsed_seconds": result.get("elapsed_seconds"), "usage": result.get("usage", {}),
                    "server_guard": result.get("server_guard"), "judgment": result.get("judgment")}
        if self.capture_synthetic_model_output and ctx.get("content_kind") == "synthetic":
            # Explicit offline benchmark only; never expose invalid raw model prose in the app API.
            response["raw_model_decision"] = result.get("raw_decision")
            response["first_raw_decision"] = result.get("first_raw_decision")
            response["first_validation_errors"] = result.get("first_validation_errors")
            response["repair_raw_decision"] = result.get("repair_raw_decision")
            response["repair_validation_errors"] = result.get("repair_validation_errors")
        return response

    def process_replay(self, wf, token, *, issue_id=None, observation_notes="", review_requested=False, our_side=None):
        identity = wf.authenticate(token)
        if identity["role"] != "director":
            raise PermissionError("감독 권한이 필요합니다.")
        if not self.demo or identity["team_id"] != "demo-team":
            raise PermissionError("통제 영상은 데모 팀에서만 사용합니다.")
        work = self.work_dir / secrets.token_hex(8)
        path = demo_video(work / "input", followup=bool(issue_id))
        output = work / "output"
        from .vision_phase1 import TesseractVision, run as run_ocr
        from scripts.phase1_video import HOME, AWAY
        with TesseractVision(HOME, AWAY) as recognizer:
            report = run_ocr(ReplayAdapter(path), output, "synthetic", recognizer, team_id=identity["team_id"], match_id="demo-match")
        if issue_id:
            res = wf.followup_observation(token, issue_id, report, artifact_dir=output)
            return {"issue_id": issue_id, "status": "후속 관찰 기록 (개선 판정 아님)", "result": res}
        ingest = wf.ingest(report, token, artifact_dir=output, observation_notes=observation_notes, review_requested=review_requested, our_side=our_side)
        if ingest.get("duplicate"):
            return {"issue_id": ingest.get("issue_id"), "status": "중복 이벤트 차단", "result": ingest}
        result = self.run_decision(wf, token, ingest["issue_id"])
        result["warning"] = "통제 합성 영상에서 실제 프레임 처리"
        return result


def _check_body(value, key=""):
    """Phase 3 request shape guard: identifiers are strings and numbers are finite, so malformed input is a 400, never a 500."""
    import math
    if isinstance(value, dict):
        for k, v in value.items():
            _check_body(v, k)
    elif isinstance(value, list):
        for v in value:
            _check_body(v, key)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("숫자 값이 올바르지 않습니다.")
    if (key.endswith("_id") or key == "keep") and value is not None and not isinstance(value, str):
        raise ValueError(key + " 형식이 올바르지 않습니다.")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: Application
    server_version = "CREWUS/0.1"

    def log_message(self, fmt, *args):
        # No sensitive payload, cookies, or request query in log.
        return

    def _headers(self, status, length, mime, *, cookie=None, cache="no-store", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        for key, value in (extra or {}).items():
            self.send_header(key, str(value))
        self.end_headers()

    def _json(self, status, value, *, cookie=None):
        body = json.dumps(value, ensure_ascii=False, default=str).encode()
        self._headers(status, len(body), "application/json; charset=utf-8", cookie=cookie)
        self.wfile.write(body)

    def _token(self):
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            return cookies["crewus_session"].value if "crewus_session" in cookies else ""
        except Exception:
            return ""

    def _body(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise ValueError("JSON 요청만 허용합니다.")
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= MAX_BODY:
            raise ValueError("잘못된 요청 크기")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("JSON 객체가 필요합니다.")
        return data

    def _trusted_host(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _check_origin(self):
        port = self.server.server_address[1]
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}:
            raise PermissionError("다른 출처의 요청은 허용되지 않습니다.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise PermissionError("다른 출처의 요청은 허용되지 않습니다.")

    def _static(self, path):
        data = (WEB / STATIC[path]).read_bytes()
        mime = mimetypes.guess_type(path)[0] or "text/html"
        if path == "/manifest.webmanifest":
            mime = "application/manifest+json"
        if path == "/":
            mime = "text/html"
        self._headers(200, len(data), mime + "; charset=utf-8", cache="no-cache")
        self.wfile.write(data)

    def _evidence(self, wf, token, eid):
        meta = wf.get_evidence(token, eid)
        path = Path(meta.get("clip_path") or meta.get("path") or meta.get("file_path") or meta.get("file"))
        if not path.is_file():
            raise FileNotFoundError("근거 영상 없음")
        size = path.stat().st_size
        start, end = 0, size - 1
        status = 200
        request_range = self.headers.get("Range")
        if request_range:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", request_range)
            if not match:
                self._headers(416, 0, "video/mp4", extra={"Content-Range": f"bytes */{size}"})
                return
            start = int(match.group(1))
            end = min(size - 1, int(match.group(2))) if match.group(2) else size - 1
            if start > end:
                self._headers(416, 0, "video/mp4", extra={"Content-Range": f"bytes */{size}"})
                return
            status = 206
        extra = {"Accept-Ranges": "bytes"}
        if status == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._headers(status, end-start+1, "video/mp4", extra=extra)
        with path.open("rb") as file:
            file.seek(start)
            remaining = end-start+1
            while remaining:
                chunk = file.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _team_route(self, wf, token, route, body, post):
        """Phase 3 routes. Returns None when the route is not a Phase 3 route."""
        from .team import TeamOps
        t = TeamOps(wf, agent=self.app.team_agent)
        if not post:
            if route == "agent-runs": return t.agent_runs(token)
            if route.startswith("agent-runs/"): return t.agent_runs(token, unquote(route[11:]))
            if route == "home": return t.home(token)
            if route == "roster": return t.roster(token)
            if route == "schedule": return t.schedule(token)
            if route == "clock": return t.clock(token)
            if route == "work": return t.list_work(token)
            if route.startswith("work/"): return t.get_work(token, unquote(route[5:]))
            if route == "knowledge": return t.list_knowledge(token)
            if route.startswith("knowledge/") and route.endswith("/history"): return t.knowledge_history(token, unquote(route[10:-8]))
            if route == "goals": return t.goals(token)
            if route == "skills": return t.skill_report(token)
            if route.startswith("skills/"): return t.skill_report(token, unquote(route[7:]))
            if route.startswith("board/"): return t.team_board(token, unquote(route[6:]))
            if route == "squad": return t.squad_board(token)
            if route == "skills-version": return t.skills_version(token)
            if route.startswith("skills-version/"): return t.skills_version(token, unquote(route[15:]))
            if route == "team-inbox": return t.inbox(token)
            if route == "chat": return t.chat_history(token)
            if route.startswith("matches/") and route.endswith("/timeline"): return t.match_timeline(token, unquote(route[8:-9]))
            return None
        routes = {
            "clock/advance": lambda: t.advance_clock(token, body["hours"]),
            "routines/run": lambda: t.run_due(token),
            "matches": lambda: t.schedule_match(token, body["opponent"], body["starts_at"], body.get("venue", ""), request_id=body.get("request_id")),
            "matches/reschedule": lambda: t.reschedule_match(token, body["match_id"], body["starts_at"]),
            "matches/cancel": lambda: t.cancel_match(token, body["match_id"], body["reason"]),
            "matches/status": lambda: t.set_match_status(token, body["match_id"], body["status"]),
            "trainings": lambda: t.add_training(token, body["starts_at"], body["ends_at"], body["focus"], request_id=body.get("request_id")),
            "trainings/end": lambda: t.end_training(token, body["session_id"]),
            "videos": lambda: t.register_video(token, body["label"], body["content_kind"], body["rights_note"], match_id=body.get("match_id"), request_id=body.get("request_id")),
            "stats": lambda: t.add_stats(token, body["rows"]),
            "stats/correct": lambda: t.correct_stat(token, body["record_id"], body["count"], body["reason"], outcome=body.get("outcome")),
            "knowledge": lambda: t.add_knowledge(token, kind=body["kind"], text=body["text"], scope_type=body.get("scope_type", "team"),
                                                 scope_id=body.get("scope_id", "team"), persistence=body.get("persistence", "standing"),
                                                 visibility=body.get("visibility", "team_staff"), topic=body.get("topic"), stance=body.get("stance"),
                                                 request_id=body.get("request_id")),
            "knowledge/update": lambda: t.update_knowledge(token, body["knowledge_id"], text=body.get("text"), topic=body.get("topic"), stance=body.get("stance")),
            "knowledge/share": lambda: t.share_knowledge(token, body["knowledge_id"]),
            "knowledge/archive": lambda: t.archive_knowledge(token, body["knowledge_id"]),
            "conflicts/resolve": lambda: t.resolve_conflict(token, body["conflict_id"], body["keep"]),
            "goals": lambda: t.propose_goal(token, body["player_id"], body["text"], body.get("metric"), request_id=body.get("request_id")),
            "goals/decide": lambda: t.decide_goal(token, body["goal_id"], body["decision"]),
            "work/revise": lambda: t.revise_work(token, body["work_id"], body["version"], body["payload_hash"], conclusion=body.get("conclusion"),
                                                 points=body.get("points"), translation=body.get("translation"), reason=body.get("reason", "")),
            "work/review": lambda: t.review_work(token, body["work_id"], body["version"], body["payload_hash"], body["decision"], body.get("reason", "")),
            "work/revoke": lambda: t.revoke_approval(token, body["work_id"], body["version"], body["payload_hash"], body["reason"]),
            "work/deliver": lambda: t.deliver_work(token, body["work_id"], body["version"], body["payload_hash"]),
            "work/ack": lambda: t.acknowledge(token, body["work_id"], body["version"], body.get("message", "")),
            "work/outcome": lambda: t.record_outcome(token, body["work_id"], body["outcome"], body["notes"]),
            "chat": lambda: t.chat(token, body["question"], forward=body.get("forward", False)),
        }
        if route not in routes:
            return None
        _check_body(body)
        return routes[route]()

    def _handle(self, post=False):
        from .workflow import Workflow
        wf = None
        try:
            if not self._trusted_host():
                raise PermissionError("검증 앱은 loopback에서만 이용할 수 있습니다.")
            path = urlsplit(self.path).path
            if not post and path in STATIC:
                return self._static(path)
            if not path.startswith("/api/"):
                return self._json(404, {"error": "찾을 수 없습니다."})
            if post:
                self._check_origin()
                body = self._body()
            else:
                body = {}
            route = path[5:]
            token = self._token()
            if post and route == "demo-login":
                if not self.app.demo or body.get("role") not in DEMO_ROLES:
                    raise PermissionError("데모 로그인이 비활성화되었습니다.")
                wf = Workflow(self.app.db, allow_test_decisions=self.app.allow_test_decisions)
                token = wf.demo_login(body["role"])
                return self._json(200, {"ok": True}, cookie=f"crewus_session={token}; HttpOnly; SameSite=Strict; Path=/")
            if post and route == "logout":
                wf = Workflow(self.app.db, allow_test_decisions=self.app.allow_test_decisions)
                if token:
                    try: wf.revoke(token)
                    except (PermissionError, ValueError, KeyError): pass
                return self._json(200, {"ok": True}, cookie="crewus_session=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/")
            wf = Workflow(self.app.db, allow_test_decisions=self.app.allow_test_decisions)
            try:
                identity = wf.authenticate(token)
            except (PermissionError, KeyError, ValueError):
                return self._json(401, {"error": "로그인이 필요합니다."})
            team_data = self._team_route(wf, token, route, body, post)
            if team_data is not None:
                return self._json(200, team_data)
            if not post:
                if route == "me":
                    data = identity
                elif route == "issues":
                    data = wf.list_issues(token)
                elif route.startswith("issues/") and route.endswith("/timeline"):
                    data = wf.timeline(token, unquote(route[7:-9]))
                elif route.startswith("issues/"):
                    data = wf.get_issue(token, unquote(route[7:]))
                elif route == "proposals":
                    data = wf.list_proposals(token)
                elif route == "inbox":
                    data = wf.inbox(token)
                elif route == "profile":
                    data = wf.get_profile(token)
                elif route.startswith("evidence/"):
                    return self._evidence(wf, token, unquote(route[9:]))
                else:
                    return self._json(404, {"error": "찾을 수 없습니다."})
            else:
                # Identity and role are derived exclusively from opaque server-issued token.
                if route == "replay":
                    data = self.app.process_replay(wf, token, observation_notes=body.get("observation_notes", ""), review_requested=body.get("review_requested", False), our_side=body.get("our_side"))
                elif route == "followup-replay":
                    data = self.app.process_replay(wf, token, issue_id=body["issue_id"])
                elif route == "decide":
                    if identity["role"] != "director":
                        raise PermissionError("감독 권한이 필요합니다.")
                    data = self.app.run_decision(wf, token, body["issue_id"])
                elif route == "revise":
                    data = wf.revise(token, body["proposal_id"], body["version"], body["payload_hash"], body["draft"], reason=body.get("reason", ""), persistent_preference=body.get("persistent_preference"), remember_reason=body.get("remember_reason", False), translation=body.get("translation"))
                elif route == "review":
                    data = wf.review(token, body["proposal_id"], body["version"], body["payload_hash"], body["decision"], body.get("reason", ""), remember_reason=body.get("remember_reason", False))
                elif route == "deliver":
                    data = wf.deliver(token, body["proposal_id"], body["version"], body["payload_hash"])
                elif route == "ack":
                    data = wf.acknowledge(token, body["proposal_id"], body["version"], body["response"])
                elif route == "followup":
                    data = wf.followup(token, body["issue_id"], body["outcome"], body.get("notes", ""))
                elif route == "profile":
                    data = wf.update_profile(token, body["changes"], body.get("reason", ""))
                elif route == "preferences":
                    data = wf.add_preference(token, body["text"])
                elif route == "preferences/update":
                    data = wf.update_preference(token, body["preference_id"], body["text"])
                elif route == "preferences/delete":
                    data = wf.delete_preference(token, body["preference_id"])
                elif route == "memory/delete":
                    data = wf.delete_memory(token, body["memory_id"])
                else:
                    return self._json(404, {"error": "찾을 수 없습니다."})
            return self._json(200, data)
        except PermissionError as error:
            return self._json(403, {"error": str(error) or "권한이 없습니다."})
        except FileNotFoundError:
            return self._json(404, {"error": "근거를 찾을 수 없습니다."})
        except (ValueError, KeyError, TypeError) as error:
            return self._json(400, {"error": "요청을 검증할 수 없습니다: " + str(error)[:160]})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error:
            # Error type only; no credentials, traces or request payload.
            return self._json(500, {"error": "작업 실패: " + type(error).__name__})
        finally:
            if wf is not None:
                self.app.close(wf)

    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)


def build_server(app: Application, port: int = 8787):
    class AppHandler(Handler):
        pass
    AppHandler.app = app
    return ThreadingHTTPServer(("127.0.0.1", port), AppHandler)


def build_parser():
    from .staff_agent import PHASE2_VERSION
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="artifacts/phase1.sqlite")
    p.add_argument("--work-dir", default="artifacts/phase1-work")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--mode", choices=["local", "gemini", "groq"], default="local")
    p.add_argument("--model")
    # The operating default is the Phase 2 baseline, stated here explicitly. Until Phase 4 the flag had no default, so an
    # unset flag silently fell through to the library default (the Phase 1 single-review contract) while the reports said v1.
    p.add_argument("--prompt-version", default=PHASE2_VERSION,
                   choices=["phase1-review-v1", "phase1-review-v2", "phase1-review-v3", "phase2-staff-v1", "phase2-staff-v2", "phase3-staff-v3", "phase4-staff-v4", "phase5-staff-v5", "phase6-staff-v6", "phase7-staff-v7", "phase8-staff-v8"],
                   help="Default: the Phase 2 baseline contract phase2-staff-v1. phase4-staff-v4 is opt-in: server-verified facts + model judgment.")
    p.add_argument("--repair", action="store_true", help="Experimental one bounded local repair, only on invalid structured output.")
    p.add_argument("--demo", action="store_true", help="Explicitly enable local synthetic demo accounts.")
    p.add_argument("--team-agent", action="store_true", help="Per-player preparation is judged by the local Deep Agent instead of the fixed template. Local model only.")
    p.add_argument("--prep-contract", choices=["crew-prep-v1", "crew-prep-v2"], default="crew-prep-v1", help="Contract of the per-player preparation Agent (with --team-agent).")
    return p


def main():
    p = build_parser()
    a = p.parse_args()
    load_env(Path(".env"))
    if not a.demo:
        p.error("Phase 1 is a loopback demo only; pass --demo. No production authentication is configured.")
    app = Application(Path(a.db), Path(a.work_dir), mode=a.mode, model=a.model, demo=a.demo, prompt_version=a.prompt_version, repair=a.repair,
                      team_agent={'mode': 'local', 'model': a.model, 'prep_contract': a.prep_contract} if a.team_agent else None)
    server = build_server(app, a.port)
    print(f"CREWUS local demo: http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
