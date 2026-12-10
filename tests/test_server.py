"""HTTP integration tests, explicitly test-double decision (not agent-quality evidence)."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from crewus.server import Application, build_server


def test_double(context, **kwargs):
    eid = context["evidence"][-1]["evidence_id"]
    analytics = context["analytics"]
    focus = context.get("coach_profile", {}).get("focus", "")
    return {
        "context_hash": context["context_hash"], "decision": "action",
        "reason": "WIRING TEST ONLY: score evidence cannot establish technique.",
        "draft": "WIRING TEST ONLY: review additional footage for coach focus.",
        "evidence_refs": [eid], "stats_refs": [],
        "coach_focus": focus, "trace": [{"tool": "get_review_context", "result": "test-double"}],
        "validation_errors": [], "model": "HTTP-test-double",
        "raw_decision": {"decision": "action"}, "model_status": "wiring_only",
        "resolved_statistics": {}, "elapsed_seconds": 0.0
    }


class HTTPIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        app = Application(self.base/"db.sqlite", self.base/"work", mode="local", model=None, demo=True, allow_test_decisions=True)
        self.server = build_server(app, 0)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def request(self, path, body=None, cookie=None, origin=None, raw=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        headers = {}
        if cookie:
            headers["Cookie"] = cookie
        if origin:
            headers["Origin"] = origin
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
        res = conn.getresponse()
        data = res.read()
        cookie_out = res.getheader("Set-Cookie")
        conn.close()
        return res.status, data if raw else json.loads(data), cookie_out

    def login(self, role):
        status, data, cookie = self.request("/api/demo-login", {"role": role})
        self.assertEqual(status, 200, data)
        return cookie.split(";")[0]

    def test_auth_shell_and_team_isolation(self):
        status, shell, _ = self.request("/", raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b"CREWUS", shell)
        self.assertEqual(self.request("/api/issues")[0], 401)
        self.assertEqual(self.request("/api/demo-login", {"role":"director"}, origin="https://other.invalid")[0],403)
        d = self.login("director")
        other = self.login("other_director")
        p = self.login("player")
        self.assertEqual(self.request("/api/me", cookie=d)[1]["team_id"], "demo-team")
        self.assertEqual(self.request("/api/me", cookie=other)[1]["team_id"], "other-team")
        self.assertEqual(self.request("/api/replay", {}, cookie=p)[0],403)
        self.assertEqual(self.request("/api/inbox", cookie=p)[1],[])
        self.assertEqual(self.request("/api/logout",{},cookie=p)[0],200)
        self.assertEqual(self.request("/api/me",cookie=p)[0],401)

    @patch("crewus.decision.decide", side_effect=test_double)
    def test_replay_issue_proposal_approval_delivery(self, mocked):
        d = self.login("director")
        p = self.login("player")
        p2 = self.login("player2")
        other = self.login("other_director")
        status, data, _ = self.request("/api/replay", {"observation_notes":"Review if useful; one-time only.","review_requested":True}, cookie=d)
        self.assertEqual(status,200,data)
        self.assertEqual(mocked.call_count,1)
        self.assertEqual(mocked.call_args.args[0]["observation_notes"], "Review if useful; one-time only.")
        self.assertEqual(mocked.call_args.args[0]["review_intent"]["authorized_role"], "director")
        issue_id = data["issue_id"]
        status, proposals, _ = self.request("/api/proposals", cookie=d)
        self.assertEqual(status,200,proposals)
        self.assertEqual(len(proposals),1)
        guarded=self.request("/api/decide",{"issue_id":issue_id},cookie=d)
        self.assertEqual(guarded[1]["status"],"guarded_no_execution")
        self.assertEqual(mocked.call_count,1)
        proposal=proposals[0]
        payload=proposal["payload"]
        eid=payload["evidence_refs"][0]
        base={k:proposal[k] for k in ("proposal_id","version","payload_hash")}
        self.assertNotEqual(self.request("/api/evidence/"+eid,cookie=p,raw=True)[0],200)
        self.assertNotEqual(self.request("/api/issues/"+issue_id,cookie=other)[0],200)
        self.assertNotEqual(self.request("/api/deliver",base,cookie=d)[0],200)
        self.assertNotEqual(self.request("/api/review",dict(base,decision="approved"),cookie=p)[0],200)
        self.assertEqual(self.request("/api/review",dict(base,decision="approved"),cookie=d)[0],200)
        self.assertEqual(self.request("/api/deliver",base,cookie=d)[0],200)
        self.assertEqual(self.request("/api/deliver",base,cookie=d)[0],200)
        status, inbox,_=self.request("/api/inbox",cookie=p)
        self.assertEqual(status,200,inbox)
        self.assertEqual(len(inbox),1)
        self.assertEqual(self.request("/api/inbox",cookie=p2)[1],[])
        self.assertEqual(self.request("/api/evidence/"+eid,cookie=p,raw=True)[0],200)
        self.assertNotEqual(self.request("/api/evidence/"+eid,cookie=p2,raw=True)[0],200)
        self.assertEqual(self.request("/api/ack",{"proposal_id":base["proposal_id"],"version":base["version"],"response":"확인"},cookie=p)[0],200)
        self.assertEqual(self.request("/api/followup-replay",{"issue_id":issue_id},cookie=d)[0],200)
        self.assertEqual(self.request("/api/followup",{"issue_id":issue_id,"outcome":"insufficient_evidence","notes":"실제 개선은 미확인"},cookie=d)[0],200)
        self.assertEqual(self.request("/api/replay",{},cookie=d)[0],200)
        self.assertEqual(mocked.call_count,1)


class Phase2HTTP(HTTPIntegration):
    """Phase 2 routes over real HTTP with a declared test double (not model quality)."""
    # Reuse fixtures only; do not re-run the inherited Phase 1 tests.
    test_auth_shell_and_team_isolation = None
    test_replay_issue_proposal_approval_delivery = None

    def test_tokens_preferences_timeline_routes(self):
        status, css, _ = self.request("/tokens.css", raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b"#00B4FF", css)
        d, c, other = self.login("director"), self.login("coach"), self.login("other_director")
        self.assertEqual(self.request("/api/preferences", {"text": "coach cannot"}, cookie=c)[0], 403)
        status, data, _ = self.request("/api/preferences", {"text": "Clip timeline first."}, cookie=d)
        self.assertEqual(status, 200, data)
        pid = data["preference_id"]
        self.assertNotEqual(self.request("/api/preferences/delete", {"preference_id": pid}, cookie=other)[0], 200)
        self.assertEqual(self.request("/api/preferences/update", {"preference_id": pid, "text": "Clip timeline first, always."}, cookie=d)[0], 200)
        profile = self.request("/api/profile", cookie=d)[1]
        self.assertEqual([p["text"] for p in profile["preferences"]], ["Clip timeline first, always."])
        self.assertEqual(self.request("/api/preferences/delete", {"preference_id": pid}, cookie=d)[0], 200)
        mem = self.request("/api/profile", cookie=d)[1]["memory"]
        self.assertEqual(self.request("/api/memory/delete", {"memory_id": mem[0]["id"]}, cookie=d)[0], 200)
        with patch("crewus.decision.decide", side_effect=test_double):
            status, data, _ = self.request("/api/replay", {"our_side": "home"}, cookie=d)
        self.assertEqual(status, 200, data)
        status, t, _ = self.request("/api/issues/" + data["issue_id"] + "/timeline", cookie=d)
        self.assertEqual(status, 200, t)
        self.assertEqual([s["stage"] for s in t["steps"]][:2], ["observation", "agent_decision"])
        self.assertTrue(t["steps"][0]["provenance"]["our_side"] == "home")
        self.assertNotEqual(self.request("/api/issues/" + data["issue_id"] + "/timeline", cookie=other)[0], 200)


class Phase3HTTP(HTTPIntegration):
    """Phase 3 routes over real HTTP: roles, isolation, approval-only delivery (deterministic routines, no model)."""
    test_auth_shell_and_team_isolation = None
    test_replay_issue_proposal_approval_delivery = None

    def test_role_scoped_routes_and_delivery_gate(self):
        d, c, c2, p, p2, other = (self.login(r) for r in ("director", "coach", "coach2", "player", "player2", "other_director"))
        for cookie in (d, c, p):
            status, home, _ = self.request("/api/home", cookie=cookie)
            self.assertEqual(status, 200, home)
            self.assertLessEqual(len(home["summary"]["points"]), 3)
        self.assertEqual(self.request("/api/skills/player2", cookie=p)[0], 403)
        self.assertEqual(self.request("/api/skills", cookie=p)[0], 200)
        self.assertEqual(self.request("/api/work", cookie=p)[0], 403)
        self.assertEqual(self.request("/api/knowledge", cookie=p)[0], 403)
        self.assertEqual(self.request("/api/clock/advance", {"hours": 48}, cookie=c)[0], 403)
        status, ran, _ = self.request("/api/clock/advance", {"hours": 48}, cookie=d)
        self.assertEqual(status, 200, ran)
        work = self.request("/api/work", cookie=d)[1]
        prep = next(w for w in work if w["routine"] == "player_prep" and w["player_id"] == "player")
        base = {"work_id": prep["work_id"], "version": prep["version"], "payload_hash": prep["payload_hash"]}
        self.assertEqual(self.request("/api/work/deliver", base, cookie=d)[0], 400)  # not approved
        self.assertEqual(self.request("/api/work/review", {**base, "decision": "approved"}, cookie=c)[0], 403)
        self.assertEqual(self.request("/api/work/revise", {**base, "conclusion": "x", "reason": "x"}, cookie=c2)[0], 403)
        self.assertEqual(self.request("/api/work/review", {**base, "decision": "approved"}, cookie=d)[0], 200)
        self.assertEqual(self.request("/api/work/deliver", base, cookie=c)[0], 403)
        self.assertEqual(self.request("/api/work/deliver", base, cookie=d)[1]["delivered"], True)
        self.assertEqual(self.request("/api/work/deliver", base, cookie=d)[1]["duplicate"], True)
        self.assertEqual(len(self.request("/api/team-inbox", cookie=p)[1]), 1)
        self.assertEqual(self.request("/api/team-inbox", cookie=p2)[1], [])
        self.assertNotEqual(self.request("/api/work/" + prep["work_id"], cookie=other)[0], 200)
        self.assertEqual(self.request("/api/matches/demo-match-next/timeline", cookie=d)[0], 200)
        status, answer, _ = self.request("/api/chat", {"question": "다음 경기 준비는?"}, cookie=p)
        self.assertEqual((status, answer["answer_source"]), (200, "prepared_material"))
        for path, body in (("/api/work/deliver", {"work_id": [], "version": 1, "payload_hash": "x"}),
                           ("/api/matches/cancel", {"match_id": {"a": 1}, "reason": "x"})):
            self.assertEqual(self.request(path, body, cookie=d)[0], 400)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request("POST", "/api/trainings", '{"starts_at": NaN, "ends_at": 1, "focus": "x"}', {"Cookie": c, "Content-Type": "application/json"})
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()
