"""End-to-end tests for Muse-BugHunter Dual-Transport MCP Server, Guardrails, and Multi-Backend Agent."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "engine")):
    if p not in sys.path:
        sys.path.insert(0, p)

import agent as agent_mod
from mcp.muse_bughunter import server as srv_mod


def _http_req(url, method="GET", body=None, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Accept": "application/json"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, dict(resp.headers), json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else {}
        except Exception:
            parsed = {"raw": raw}
        return e.code, dict(e.headers), parsed


class MuseBridgeUnitAndIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.scope_md = self.tmp_path / "scope.md"
        self.scope_md.write_text(
            "# Acme Scope\n\n## In scope\n- acme.test\n- *.app.acme.test\n\n## Out of scope\n- admin.acme.test\n",
            encoding="utf-8",
        )
        self.audit_log = self.tmp_path / "audit.jsonl"
        self.prev_mem = os.environ.get("BUGHUNTER_MEMORY_DIR")
        os.environ["BUGHUNTER_MEMORY_DIR"] = str(self.tmp_path / "memory")

        def fake_fetch(url):
            if "passwd" in url:
                return (
                    200,
                    {"Content-Type": "text/plain", "Set-Cookie": "session=supersecretcookie123"},
                    None,
                    "root:x:0:0:root:/root:/bin/bash\nAuthorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdef1234567890",
                )
            return (200, {"Content-Type": "text/html"}, None, "<html>ok</html>")

        self.service = srv_mod.MuseBugHunterService(
            repo_root=ROOT,
            default_scope_path=str(self.scope_md),
            rate_rps=50.0,
            rate_burst=50.0,
            audit_path=self.audit_log,
            fetch_once=fake_fetch,
        )

    def tearDown(self):
        if self.prev_mem is None:
            os.environ.pop("BUGHUNTER_MEMORY_DIR", None)
        else:
            os.environ["BUGHUNTER_MEMORY_DIR"] = self.prev_mem
        self.tmp.cleanup()

    def test_mcp_initialize_and_tools_list(self):
        init = self.service.handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "muse-bughunter")
        tl = self.service.handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = {t["name"] for t in tl["result"]["tools"]}
        self.assertEqual(len(names), 14)
        self.assertIn("scope_check", names)
        self.assertIn("triage_finding", names)
        self.assertIn("verify_finding", names)
        self.assertIn("render_report", names)

    def test_scope_check_fail_closed_and_deny_wins(self):
        # Deny wins
        res = self.service.call_tool("scope_check", {"targets": ["https://api.acme.test/v1", "https://admin.acme.test/login"]})
        self.assertFalse(res["all_in_scope"])
        self.assertTrue(res["results"][0]["in_scope"])
        self.assertFalse(res["results"][1]["in_scope"])

        # Fail closed when no scope configured
        bare_svc = srv_mod.MuseBugHunterService(repo_root=ROOT, default_scope_path=None, audit_path=self.audit_log)
        fc = bare_svc.call_tool("scope_check", {"targets": ["https://api.acme.test"]})
        self.assertFalse(fc["all_in_scope"])
        self.assertTrue(fc["fail_closed"])

    def test_skills_and_commands_catalog_and_traversal_guard(self):
        skills = self.service.call_tool("list_skills", {})
        self.assertEqual(skills["count"], 85)
        sk = self.service.call_tool("get_skill", {"name": "hunt-idor", "max_lines": 20})
        self.assertEqual(sk["returned_lines"], 20)
        self.assertTrue(sk["truncated"])
        with self.assertRaises(srv_mod.InvalidParams):
            self.service.call_tool("get_skill", {"name": "../../etc/passwd"})

        cmds = self.service.call_tool("list_commands", {})
        self.assertEqual(cmds["count"], 16)
        hunt_cmd = self.service.call_tool("get_command", {"name": "/hunt"})
        self.assertEqual(hunt_cmd["name"], "hunt")
        self.assertIn("# /hunt", hunt_cmd["content"])

    def test_recommend_classify_triage_verify_report_memory(self):
        rec = self.service.call_tool("recommend_skills", {
            "vuln_class": "idor",
            "tech": ["graphql"],
            "url": "https://api.acme.test/graphql?user_id=42",
        })
        self.assertIn("hunt-idor", rec["recommended_skills"])
        self.assertIn("hunt-graphql", rec["recommended_skills"])
        self.assertTrue(rec["starter_probe"])

        cls = self.service.call_tool("classify_url", {"url": "https://api.acme.test/oauth/callback?redirect_uri=https://x"})
        self.assertIn("hunt-oauth", cls["matches"])

        good_finding = """---
title: IDOR on User Export
severity: High
asset: api.acme.test
---
## Summary
Scope: in-scope asset api.acme.test allows any user-role attacker to read other accounts (not duplicate).

## Steps to reproduce
```
GET /api/v1/users/999/export HTTP/1.1
Host: api.acme.test
```
Leaked production admin email and session-id in JSON response.
"""
        tr_pass = self.service.call_tool("triage_finding", {"finding_markdown": good_finding})
        self.assertEqual(tr_pass["verdict"], "PASS")
        self.assertTrue(tr_pass["eligible_for_report"])

        kill_finding = "Asset: out-of-scope. Self-XSS and missing security headers only."
        tr_kill = self.service.call_tool("triage_finding", {"finding_markdown": kill_finding})
        self.assertEqual(tr_kill["verdict"], "KILL")
        self.assertFalse(tr_kill["eligible_for_report"])

        # Verify finding (LFI confirmed + secret redaction)
        vf = self.service.call_tool("verify_finding", {
            "url": "https://api.acme.test/download?file=../../../../etc/passwd",
            "vuln_class": "lfi",
        })
        self.assertEqual(vf["corroboration"], "confirmed")
        self.assertNotIn("supersecretcookie123", json.dumps(vf["exchange"]))
        self.assertNotIn("abcdef1234567890", json.dumps(vf["exchange"]))

        # Verify out-of-scope is skipped
        vf_oos = self.service.call_tool("verify_finding", {
            "url": "https://admin.acme.test/download?file=../../../../etc/passwd",
            "vuln_class": "lfi",
        })
        self.assertEqual(vf_oos["exchange"]["skipped"], "out-of-scope")

        # Report rendering
        rep = self.service.call_tool("render_report", {"finding_markdown": good_finding, "platform": "hackerone"})
        self.assertIn("IDOR on User Export", rep["report_markdown"])

        # Memory record & lookup
        rec_mem = self.service.call_tool("memory_record", {
            "engagement": "acme",
            "host": "api.acme.test",
            "tech_stack": ["node"],
            "finding": {"url": "https://api.acme.test/users/1", "param": "id", "vuln_class": "idor", "severity": "high"},
            "verdict": {"severity": "high", "reason": "verified cross-account read"},
        })
        self.assertTrue(rec_mem["recorded"])
        lk = self.service.call_tool("memory_lookup", {
            "host": "api.acme.test",
            "tech_stack": ["node"],
            "item": {"url": "https://api.acme.test/users/1", "param": "id", "vuln_class": "idor"},
        })
        self.assertTrue(lk["skip_decision"]["skip"])
        self.assertEqual(lk["skip_decision"]["reason"], "known-confirmed")

    def test_scope_import_from_text(self):
        out_file = self.tmp_path / "imported_scope.md"
        res = self.service.call_tool("scope_import", {
            "text": "In scope:\napi.example.org\n*.cdn.example.org\n\nOut of scope:\ninternal.example.org\n",
            "title": "Example Program",
            "output_path": str(out_file),
        })
        self.assertTrue(out_file.is_file())
        self.assertGreaterEqual(res["in_scope_count"], 2)
        self.assertIn("api.example.org", res["markdown"])

    def test_remote_bind_rejected_without_allow_remote_and_token(self):
        with self.assertRaises(ValueError):
            srv_mod.make_http_server(self.service, host="0.0.0.0", port=0, bridge_token="", allow_remote=False)
        with self.assertRaises(ValueError):
            srv_mod.make_http_server(self.service, host="0.0.0.0", port=0, bridge_token="", allow_remote=True)

    def test_live_http_bridge_auth_cors_mcp_and_agent_bridge_backend(self):
        token = "test-secret-bridge-token"
        httpd = srv_mod.make_http_server(self.service, host="127.0.0.1", port=0, bridge_token=token)
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            # 1. /health accessible without auth
            st, _, data = _http_req(f"{base}/health")
            self.assertEqual(st, 200)
            self.assertEqual(data["skills_count"], 85)
            self.assertTrue(data["auth_enabled"])

            # 2. Auth enforcement
            st_noauth, _, _ = _http_req(f"{base}/api/skills")
            self.assertEqual(st_noauth, 401)
            st_bad, _, _ = _http_req(f"{base}/api/skills", headers={"Authorization": "Bearer wrong"})
            self.assertEqual(st_bad, 403)
            st_ok, hdrs, sk_data = _http_req(
                f"{base}/api/skills?query=idor",
                headers={"Authorization": f"Bearer {token}", "Origin": "https://muse.ai"},
            )
            self.assertEqual(st_ok, 200)
            self.assertEqual(hdrs.get("Access-Control-Allow-Origin"), "https://muse.ai")
            self.assertGreaterEqual(sk_data["count"], 1)

            # 3. CORS blocks untrusted origins
            st_cors, _, _ = _http_req(
                f"{base}/api/skills",
                headers={"Authorization": f"Bearer {token}", "Origin": "https://evil.attacker"},
            )
            self.assertEqual(st_cors, 403)

            # 4. Streamable HTTP MCP (/mcp)
            st_mcp, _, mcp_resp = _http_req(
                f"{base}/mcp",
                method="POST",
                body={
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "scope_check", "arguments": {"targets": ["https://api.acme.test"]}},
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_mcp, 200)
            self.assertTrue(mcp_resp["result"]["structuredContent"]["all_in_scope"])

            # 5. End-to-end engine/agent.py with MUSE_BACKEND=bridge
            def worker_complete():
                import time
                for _ in range(40):
                    s, _, nxt = _http_req(f"{base}/api/tasks/next", headers={"Authorization": f"Bearer {token}"})
                    if s == 200 and nxt.get("task"):
                        tid = nxt["task"]["task_id"]
                        _http_req(
                            f"{base}/api/tasks/{tid}/result",
                            method="POST",
                            body={"result": 'Verified.\n```json\n{"vulnerable": true, "severity": "high"}\n```'},
                            headers={"Authorization": f"Bearer {token}"},
                        )
                        return
                    time.sleep(0.05)

            wt = threading.Thread(target=worker_complete, daemon=True)
            wt.start()
            old_env = {k: os.environ.get(k) for k in ("MUSE_BACKEND", "MUSE_BRIDGE_URL", "MUSE_BRIDGE_TOKEN", "MUSE_BRIDGE_POLL_S")}
            try:
                os.environ["MUSE_BACKEND"] = "bridge"
                os.environ["MUSE_BRIDGE_URL"] = base
                os.environ["MUSE_BRIDGE_TOKEN"] = token
                os.environ["MUSE_BRIDGE_POLL_S"] = "0.05"
                r = agent_mod.run_agent("Check IDOR on /api/users/2", timeout=10)
                self.assertIsNone(r["error"])
                self.assertEqual(agent_mod.extract_json(r["result"]), {"vulnerable": True, "severity": "high"})
            finally:
                for k, v in old_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
                wt.join(timeout=3)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_agent_openai_backend_mock(self):
        class MockOpenAI(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                _ = self.rfile.read(length)
                out = json.dumps({
                    "choices": [{"message": {"content": 'Done\n```json\n{"vulnerable": false}\n```'}}]
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAI)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        old_env = {k: os.environ.get(k) for k in ("MUSE_BACKEND", "MUSE_API_BASE", "MUSE_API_KEY")}
        try:
            os.environ["MUSE_BACKEND"] = "openai"
            os.environ["MUSE_API_BASE"] = f"http://127.0.0.1:{port}/v1"
            os.environ["MUSE_API_KEY"] = "test-key"
            r = agent_mod.run_agent("Inspect endpoint", timeout=10)
            self.assertIsNone(r["error"])
            self.assertEqual(agent_mod.extract_json(r["result"]), {"vulnerable": False})
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
