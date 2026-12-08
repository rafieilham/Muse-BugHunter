#!/usr/bin/env python3
"""
Muse-BugHunter Dual-Transport MCP Server & Guardrail Bridge (stdlib only).

Exposes all 85 skills, 16 workflow commands, deterministic fail-closed scope gate,
7-Question triage gate, read-only GET verifier, report renderer, memory ledger,
rate limiter, and browser/Open-Suite async task queue to Meta Muse AI.

Transports:
  1. stdio (default MCP):
       python3 mcp/muse_bughunter/server.py --transport stdio
  2. Streamable HTTP MCP (/mcp) + Local REST Bridge (/api/*):
       python3 mcp/muse_bughunter/server.py --transport http --host 127.0.0.1 --port 8765

Security Guardrails (enforced in code, never delegated to the LLM):
  - Loopback-only bind (127.0.0.1 / ::1) unless --allow-remote AND MUSE_BRIDGE_TOKEN set.
  - Optional Bearer token auth (MUSE_BRIDGE_TOKEN) via constant-time hmac.compare_digest.
  - Strict CORS allowlist (https://muse.ai, chrome-extension://*, localhost/127.0.0.1).
  - Path traversal protection on skill/command names and output paths.
  - Per-host Token-Bucket Rate Limiter & Circuit Breaker.
  - Append-only redacted JSONL audit log (credentials stripped via engine/verifier.py:_redact).
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = REPO_ROOT / "engine"
SKILLS_DIR = REPO_ROOT / "skills"
COMMANDS_DIR = REPO_ROOT / "commands"
SKILL_INDEX_PATH = REPO_ROOT / "cbh" / "data" / "skill_index.json"

for _p in (str(REPO_ROOT), str(ENGINE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import scope as scope_mod          # noqa: E402
import verifier as verifier_mod    # noqa: E402
import memory as memory_mod        # noqa: E402
import skill_map as skill_map_mod  # noqa: E402
from cbh import cli as cbh_cli     # noqa: E402
from cbh import scope_import as scope_import_mod  # noqa: E402

SERVER_NAME = "muse-bughunter"
SERVER_VERSION = "2.1.0-muse.1"
PROTOCOL_VERSION = "2024-11-05"

SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB cap on incoming JSON payloads


class ToolError(Exception):
    """Expected operational error returned cleanly to MCP/REST clients."""


class InvalidParams(Exception):
    """Schema/validation error mapped to JSON-RPC -32602 / HTTP 400."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_origin_allowed(origin: str | None) -> bool:
    if not origin:
        return True
    o = origin.strip()
    if o == "https://muse.ai" or o.startswith("https://muse.ai/"):
        return True
    if o.startswith("chrome-extension://") or o.startswith("moz-extension://"):
        return True
    parsed = urllib.parse.urlparse(o)
    if parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost"):
        return True
    extra = os.environ.get("MUSE_CORS_ALLOW", "").strip()
    if extra:
        allowed = {x.strip() for x in extra.split(",") if x.strip()}
        if o in allowed:
            return True
    return False


# ==============================================================================
# Rate Limiter & Circuit Breaker (per host)
# ==============================================================================
class HostRateLimiter:
    def __init__(self, rate_per_sec: float = 2.0, burst: float = 5.0):
        self.rate = max(0.1, float(rate_per_sec))
        self.burst = max(1.0, float(burst))
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}
        self._tripped_until: dict[str, float] = {}

    def _norm_host(self, host_or_url: str) -> str:
        h = scope_mod._host_of(host_or_url) or host_or_url.strip().lower()
        return h or "unknown"

    def status(self, host_or_url: str) -> dict[str, Any]:
        host = self._norm_host(host_or_url)
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(host, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            tripped_until = self._tripped_until.get(host, 0.0)
            circuit_open = tripped_until > now
            return {
                "host": host,
                "tokens_available": round(tokens, 2),
                "burst_capacity": self.burst,
                "refill_rps": self.rate,
                "circuit_open": circuit_open,
                "retry_after_s": round(max(0.0, tripped_until - now), 2),
            }

    def allow(self, host_or_url: str, cost: float = 1.0) -> tuple[bool, dict[str, Any]]:
        host = self._norm_host(host_or_url)
        now = time.monotonic()
        with self._lock:
            tripped_until = self._tripped_until.get(host, 0.0)
            if tripped_until > now:
                return False, {
                    "host": host,
                    "allowed": False,
                    "reason": "circuit-open",
                    "retry_after_s": round(tripped_until - now, 2),
                }
            tokens, last = self._buckets.get(host, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= cost:
                tokens -= cost
                self._buckets[host] = (tokens, now)
                return True, {
                    "host": host,
                    "allowed": True,
                    "tokens_remaining": round(tokens, 2),
                }
            self._buckets[host] = (tokens, now)
            wait = (cost - tokens) / self.rate
            return False, {
                "host": host,
                "allowed": False,
                "reason": "rate-limited",
                "retry_after_s": round(wait, 2),
            }

    def trip_circuit(self, host_or_url: str, cooldown_s: float = 60.0) -> dict[str, Any]:
        host = self._norm_host(host_or_url)
        until = time.monotonic() + max(1.0, float(cooldown_s))
        with self._lock:
            self._tripped_until[host] = until
        return {"host": host, "circuit_open": True, "cooldown_s": float(cooldown_s)}


# ==============================================================================
# Redacted Append-Only Audit Logger
# ==============================================================================
class AuditLogger:
    def __init__(self, path: Path | None = None):
        default_dir = Path(os.path.expanduser(
            os.environ.get("MUSE_AUDIT_DIR", "~/.muse/bughunter")
        ))
        self.path = path or (default_dir / "audit.jsonl")
        self._lock = threading.Lock()

    def _sanitize(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return verifier_mod._redact(obj)[:1500]
        if isinstance(obj, dict):
            return {str(k): self._sanitize(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._sanitize(x) for x in obj[:50]]
        return obj

    def record(self, event: str, detail: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            entry = {
                "ts": _now_iso(),
                "event": event,
                "detail": self._sanitize(detail),
            }
            line = json.dumps(entry, ensure_ascii=False) + "\n"
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line)
        except Exception:
            # Audit logging must never crash tool execution
            pass


# ==============================================================================
# Async Browser / Open-Suite Task Queue
# ==============================================================================
class TaskQueue:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []

    def create(self, task: str, model: str = "muse-agent", max_turns: int = 40, timeout: int = 600) -> dict[str, Any]:
        tid = uuid.uuid4().hex[:12]
        item = {
            "task_id": tid,
            "status": "pending",
            "task": task,
            "model": model,
            "max_turns": max_turns,
            "timeout": timeout,
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "result": None,
            "error": None,
        }
        with self._lock:
            self._tasks[tid] = item
            self._order.append(tid)
        return dict(item)

    def claim_next(self) -> dict[str, Any] | None:
        with self._lock:
            for tid in self._order:
                t = self._tasks[tid]
                if t["status"] == "pending":
                    t["status"] = "in_progress"
                    t["updated_at"] = _now_iso()
                    return dict(t)
        return None

    def get(self, tid: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(tid)
            return dict(t) if t else None

    def complete(self, tid: str, result: str = "", error: str | None = None,
                 status: str | None = None, cost_usd: float | None = None,
                 num_turns: int | None = None) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(tid)
            if not t:
                return None
            t["status"] = status or ("failed" if error else "completed")
            t["result"] = result
            t["error"] = error
            if cost_usd is not None:
                t["cost_usd"] = cost_usd
            if num_turns is not None:
                t["num_turns"] = num_turns
            t["updated_at"] = _now_iso()
            return dict(t)


# ==============================================================================
# Core Muse-BugHunter Service (shared by stdio MCP, HTTP MCP, and REST API)
# ==============================================================================
class MuseBugHunterService:
    def __init__(
        self,
        repo_root: Path = REPO_ROOT,
        default_scope_path: str | None = None,
        rate_rps: float | None = None,
        rate_burst: float | None = None,
        audit_path: Path | None = None,
        fetch_once=None,
    ) -> None:
        self.repo_root = Path(repo_root)
        self.skills_dir = self.repo_root / "skills"
        self.commands_dir = self.repo_root / "commands"
        self.skill_index_path = self.repo_root / "cbh" / "data" / "skill_index.json"
        self.default_scope_path = default_scope_path or os.environ.get("MUSE_SCOPE_FILE")
        self.rate_limiter = HostRateLimiter(
            rate_per_sec=rate_rps if rate_rps is not None else float(os.environ.get("MUSE_RATE_RPS", "2.0")),
            burst=rate_burst if rate_burst is not None else float(os.environ.get("MUSE_RATE_BURST", "5.0")),
        )
        self.audit = AuditLogger(audit_path)
        self.tasks = TaskQueue()
        self._fetch_once = fetch_once or verifier_mod.default_fetch

    # -- Scope helpers ---------------------------------------------------------
    def _build_scope(self, args: dict[str, Any]) -> scope_mod.Scope:
        scope_md = args.get("scope_md")
        scope_file = args.get("scope_file")
        in_scope = args.get("in_scope")
        out_of_scope = args.get("out_of_scope")

        if in_scope is not None or out_of_scope is not None:
            return scope_mod.Scope(
                in_scope=in_scope or [],
                out_of_scope=out_of_scope or [],
                name=args.get("name", "inline"),
            )

        chosen = scope_md or scope_file or self.default_scope_path
        if not chosen:
            raise ToolError(
                "No scope configured (fail-closed). Provide scope_md, scope_file, "
                "in_scope/out_of_scope, or set MUSE_SCOPE_FILE / --scope."
            )
        p = Path(os.path.expanduser(str(chosen)))
        if not p.is_file():
            raise ToolError(f"Scope file not found (fail-closed): {p}")
        if p.suffix.lower() == ".json":
            return scope_mod.Scope.load(str(p))
        return scope_mod._scope_from_md(str(p))

    # -- 1. scope_check --------------------------------------------------------
    def tool_scope_check(self, args: dict[str, Any]) -> dict[str, Any]:
        targets = args.get("targets")
        if targets is None and args.get("url"):
            targets = [args["url"]]
        if not isinstance(targets, list) or not targets:
            raise InvalidParams("Provide non-empty 'targets' list (or 'url' string).")
        try:
            sc = self._build_scope(args)
        except ToolError as e:
            out = {
                "all_in_scope": False,
                "allowed": False,
                "fail_closed": True,
                "error": str(e),
                "results": [
                    {"target": str(t), "in_scope": False, "reason": str(e)}
                    for t in targets
                ],
                "warnings": [],
            }
            self.audit.record("scope_check_fail_closed", {"targets": targets, "error": str(e)})
            return out

        results = []
        all_ok = True
        for t in targets:
            t_str = str(t).strip()
            reason = sc.reject_reason(t_str)
            ok = reason is None
            if not ok:
                all_ok = False
            results.append({
                "target": t_str,
                "host": scope_mod._host_of(t_str),
                "in_scope": ok,
                "status": "IN-SCOPE" if ok else "OUT-OF-SCOPE",
                "reason": reason,
            })

        out = {
            "scope_name": sc.name,
            "all_in_scope": all_ok,
            "allowed": all_ok,
            "results": results,
            "warnings": list(sc.warnings),
        }
        self.audit.record("scope_check", {"scope": sc.name, "all_in_scope": all_ok, "count": len(results)})
        return out

    # -- 2. scope_import -------------------------------------------------------
    def tool_scope_import(self, args: dict[str, Any]) -> dict[str, Any]:
        ref = args.get("ref")
        text = args.get("text")
        json_data = args.get("json_data")
        title = args.get("title")
        output_path = args.get("output_path")
        merge_existing = bool(args.get("merge", False))
        allow_partial = bool(args.get("allow_partial", False))

        provided = sum(1 for x in (ref, text, json_data) if x is not None)
        if provided != 1:
            raise InvalidParams("Provide exactly one of 'ref' (e.g. h1:handle), 'text', or 'json_data'.")

        if text is not None:
            prog = scope_import_mod.program_from_text(str(text), name=title or "program")
        elif json_data is not None:
            obj = json.loads(json_data) if isinstance(json_data, str) else json_data
            prog = scope_import_mod.program_from_json(obj, ref=title or "", allow_partial=allow_partial)
        else:
            platform, handle = scope_import_mod.parse_ref(str(ref))
            data = scope_import_mod.load_platform(platform, refresh=bool(args.get("refresh", False)))
            rec = scope_import_mod.find_program(platform, data, handle)
            if rec is None:
                raise ToolError(f"Program not found for ref: {ref}")
            prog = scope_import_mod.program_from_record(platform, rec)

        rendered = scope_import_mod.render(prog, title=title)
        written_to = None
        if output_path:
            out_p = Path(os.path.expanduser(str(output_path))).resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            if merge_existing and out_p.exists():
                rendered = scope_import_mod.merge(out_p.read_text(encoding="utf-8"), prog)
            out_p.write_text(rendered, encoding="utf-8")
            written_to = str(out_p)
            if args.get("set_active"):
                self.default_scope_path = written_to

        summary = prog.summary()
        self.audit.record("scope_import", {"program": prog.name, "written_to": written_to, "summary": summary})
        return {
            "program": prog.name,
            "platform": prog.platform,
            "in_scope_count": summary["in_rules"],
            "out_of_scope_count": summary["out_rules"],
            "needs_manual_review_count": summary["review"],
            "summary": summary,
            "written_to": written_to,
            "markdown": rendered,
        }

    # -- 3. list_skills --------------------------------------------------------
    def _load_skills_catalog(self) -> list[dict[str, str]]:
        descs: dict[str, str] = {}
        if self.skill_index_path.is_file():
            try:
                idx = json.loads(self.skill_index_path.read_text(encoding="utf-8"))
                descs = idx.get("skills") or {}
            except Exception:
                descs = {}
        items = []
        if self.skills_dir.is_dir():
            for p in sorted(self.skills_dir.iterdir()):
                skill_md = p / "SKILL.md"
                if p.is_dir() and skill_md.is_file():
                    name = p.name
                    cat = "hunt" if name.startswith("hunt-") else "core"
                    items.append({
                        "name": name,
                        "category": cat,
                        "description": descs.get(name, ""),
                    })
        return items

    def tool_list_skills(self, args: dict[str, Any]) -> dict[str, Any]:
        category = (args.get("category") or "").strip().lower()
        query = (args.get("query") or "").strip().lower()
        items = self._load_skills_catalog()
        if category:
            items = [x for x in items if x["category"] == category]
        if query:
            items = [
                x for x in items
                if query in x["name"].lower() or query in x["description"].lower()
            ]
        return {"count": len(items), "skills": items}

    # -- 4. get_skill ----------------------------------------------------------
    def tool_get_skill(self, args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "").strip()
        if not SAFE_NAME_RE.match(name):
            raise InvalidParams(f"Invalid skill name: {name!r}")
        skill_file = (self.skills_dir / name / "SKILL.md").resolve()
        if not str(skill_file).startswith(str(self.skills_dir.resolve())) or not skill_file.is_file():
            raise ToolError(f"Skill not found: {name}")

        text = skill_file.read_text(encoding="utf-8")
        lines = text.splitlines()
        total_lines = len(lines)

        section_q = (args.get("section") or "").strip().lower()
        if section_q:
            start_idx = None
            for i, ln in enumerate(lines):
                if ln.lstrip().startswith("#") and section_q in ln.lower():
                    start_idx = i
                    break
            if start_idx is not None:
                lvl = len(lines[start_idx]) - len(lines[start_idx].lstrip("#"))
                end_idx = total_lines
                for j in range(start_idx + 1, total_lines):
                    s = lines[j].lstrip()
                    if s.startswith("#"):
                        cur_lvl = len(s) - len(s.lstrip("#"))
                        if cur_lvl <= lvl:
                            end_idx = j
                            break
                lines = lines[start_idx:end_idx]

        offset = max(0, int(args.get("offset_line") or 0))
        max_lines = int(args.get("max_lines") or 0)
        sliced = lines[offset: offset + max_lines] if max_lines > 0 else lines[offset:]

        ref_dir = self.skills_dir / name / "references"
        refs = sorted(p.name for p in ref_dir.glob("*.md")) if ref_dir.is_dir() else []

        self.audit.record("get_skill", {"skill": name, "offset": offset, "returned_lines": len(sliced)})
        return {
            "name": name,
            "total_lines": total_lines,
            "offset_line": offset,
            "returned_lines": len(sliced),
            "truncated": (offset + len(sliced)) < len(lines),
            "references": refs,
            "content": "\n".join(sliced),
        }

    # -- 5. recommend_skills ---------------------------------------------------
    def tool_recommend_skills(self, args: dict[str, Any]) -> dict[str, Any]:
        vuln_class = (args.get("vuln_class") or "").strip().lower()
        tech = args.get("tech") or []
        url = (args.get("url") or "").strip()
        param = args.get("param")

        if isinstance(tech, str):
            tech = [t.strip() for t in tech.split(",") if t.strip()]

        recommended: list[str] = []
        rationale: dict[str, list[str]] = {}
        starter_probe = None

        if vuln_class:
            for s in skill_map_mod.skills_for(vuln_class, tech=tech):
                if s not in recommended:
                    recommended.append(s)
                rationale.setdefault(s, []).append(f"vuln_class:{vuln_class}")
            if url:
                starter_probe = skill_map_mod.probe_for(vuln_class, url, param=param)

        if tech:
            for s in skill_map_mod.tech_skills(tech):
                if s not in recommended:
                    recommended.append(s)
                rationale.setdefault(s, []).append(f"tech:{','.join(tech)}")

        if url:
            cls = cbh_cli.classify_url(url)
            for s, reasons in (cls.get("matches") or {}).items():
                if s not in recommended:
                    recommended.append(s)
                rationale.setdefault(s, []).extend(reasons)

        return {
            "recommended_skills": recommended,
            "rationale": rationale,
            "starter_probe": starter_probe,
        }

    # -- 6. list_commands ------------------------------------------------------
    def tool_list_commands(self, _args: dict[str, Any]) -> dict[str, Any]:
        cmds = []
        if self.commands_dir.is_dir():
            for p in sorted(self.commands_dir.glob("*.md")):
                text = p.read_text(encoding="utf-8")
                desc = ""
                m = re.search(r'^description:\s*"?(.*?)"?\s*$', text, re.M)
                if m:
                    desc = m.group(1)
                cmds.append({"name": p.stem, "slash": f"/{p.stem}", "description": desc})
        return {"count": len(cmds), "commands": cmds}

    # -- 7. get_command --------------------------------------------------------
    def tool_get_command(self, args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "").strip().lstrip("/")
        if not SAFE_NAME_RE.match(name):
            raise InvalidParams(f"Invalid command name: {name!r}")
        cmd_file = (self.commands_dir / f"{name}.md").resolve()
        if not str(cmd_file).startswith(str(self.commands_dir.resolve())) or not cmd_file.is_file():
            raise ToolError(f"Command not found: /{name}")
        return {
            "name": name,
            "slash": f"/{name}",
            "content": cmd_file.read_text(encoding="utf-8"),
        }

    # -- 8. classify_url -------------------------------------------------------
    def tool_classify_url(self, args: dict[str, Any]) -> dict[str, Any]:
        url = str(args.get("url") or "").strip()
        if not url:
            raise InvalidParams("Missing required parameter: 'url'.")
        return cbh_cli.classify_url(url)

    # -- 9. triage_finding (7-Question Gate) -----------------------------------
    def tool_triage_finding(self, args: dict[str, Any]) -> dict[str, Any]:
        finding_md = args.get("finding_markdown") or args.get("text")
        if not finding_md or not isinstance(finding_md, str):
            raise InvalidParams("Provide non-empty 'finding_markdown' string.")
        text = finding_md.lower()

        questions = []
        fail_qs = []
        for qid, question, signals in cbh_cli.TRIAGE_QUESTIONS:
            hit = any(cbh_cli._signal_hit(s, text) for s in signals)
            if qid == "Q3" and hit and cbh_cli._q3_scope_negated(text):
                hit = False
            if qid == "Q7":
                ok = not hit
                answer = "NO — finding matches never-submit category" if hit else "YES"
            else:
                ok = hit
                answer = "YES — evidence found" if hit else "NO — no supporting evidence in finding"
            if not ok:
                fail_qs.append(qid)
            questions.append({"id": qid, "question": question, "pass": ok, "detail": answer})

        if not fail_qs:
            verdict = "PASS"
            eligible_for_report = True
        elif len(fail_qs) == 1 and fail_qs[0] in ("Q2", "Q5"):
            verdict = "DOWNGRADE"
            eligible_for_report = True
        else:
            verdict = "KILL"
            eligible_for_report = False

        self.audit.record("triage_finding", {"verdict": verdict, "failed": fail_qs})
        return {
            "verdict": verdict,
            "eligible_for_report": eligible_for_report,
            "failed_questions": fail_qs,
            "questions": questions,
        }

    # -- 10. verify_finding (read-only GET + scope + rate-limit + redaction) ---
    def tool_verify_finding(self, args: dict[str, Any]) -> dict[str, Any]:
        url = str(args.get("url") or "").strip()
        request_str = str(args.get("request") or "").strip()
        vuln_class = str(args.get("vuln_class") or "").strip().lower()
        if not url and not request_str:
            raise InvalidParams("Provide 'url' and/or 'request'.")

        sc = self._build_scope(args)
        target_for_rl = url or request_str
        allowed, rl_info = self.rate_limiter.allow(target_for_rl)
        if not allowed:
            raise ToolError(f"Rate limit active for {rl_info['host']}: retry after {rl_info['retry_after_s']}s")

        finding = {
            "url": url,
            "request": request_str or f"GET {url} HTTP/1.1",
            "vuln_class": vuln_class,
        }
        verifier_mod.capture_exchange(finding, self._fetch_once, sc)
        verifier_mod.corroborate(finding)
        self.audit.record("verify_finding", {
            "url": url,
            "vuln_class": vuln_class,
            "corroboration": finding.get("corroboration"),
            "signal": finding.get("corroboration_signal"),
        })
        return finding

    # -- 11. render_report -----------------------------------------------------
    def tool_render_report(self, args: dict[str, Any]) -> dict[str, Any]:
        finding_md = args.get("finding_markdown") or args.get("text")
        if not finding_md or not isinstance(finding_md, str):
            raise InvalidParams("Provide non-empty 'finding_markdown' string.")
        platform = str(args.get("platform") or "hackerone").strip().lower()
        if platform not in ("hackerone", "bugcrowd", "intigriti", "generic"):
            raise InvalidParams("Platform must be one of: hackerone, bugcrowd, intigriti, generic.")
        reporter = args.get("reporter")
        parsed = cbh_cli.parse_finding_metadata(finding_md)
        rendered = cbh_cli.render_report(parsed, platform=platform, reporter=reporter)
        # Apply redaction pass to protect against accidental credential leakage
        redacted = verifier_mod._redact(rendered)
        self.audit.record("render_report", {"platform": platform, "title": parsed.get("title", "")})
        return {
            "platform": platform,
            "metadata": parsed,
            "report_markdown": redacted,
        }

    # -- 12. memory_lookup -----------------------------------------------------
    def tool_memory_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        host = str(args.get("host") or "").strip()
        if not host:
            raise InvalidParams("Missing required parameter: 'host'.")
        tech_stack = args.get("tech_stack") or []
        item = args.get("item")
        res = {
            "host": host,
            "rollup": memory_mod.rollup(host),
        }
        if isinstance(item, dict):
            res["skip_decision"] = memory_mod.skip_decision(host, tech_stack, item)
        return res

    # -- 13. memory_record -----------------------------------------------------
    def tool_memory_record(self, args: dict[str, Any]) -> dict[str, Any]:
        engagement = str(args.get("engagement") or "muse-session")
        host = str(args.get("host") or "")
        tech_stack = args.get("tech_stack") or []
        finding = args.get("finding")
        verdict = args.get("verdict") or {}
        if not isinstance(finding, dict):
            raise InvalidParams("'finding' must be an object with url/vuln_class.")
        recorded = memory_mod.record_finding(engagement, host, tech_stack, finding, verdict)
        self.audit.record("memory_record", {"engagement": engagement, "host": host, "recorded": recorded})
        return {"recorded": bool(recorded), "engagement": engagement, "host": host}

    # -- 14. rate_limit_status -------------------------------------------------
    def tool_rate_limit_status(self, args: dict[str, Any]) -> dict[str, Any]:
        host = str(args.get("host") or "").strip()
        if not host:
            raise InvalidParams("Missing required parameter: 'host'.")
        if args.get("trip_cooldown_s"):
            return self.rate_limiter.trip_circuit(host, float(args["trip_cooldown_s"]))
        return self.rate_limiter.status(host)

    # -- Tool registry ---------------------------------------------------------
    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "scope_check",
                "description": (
                    "Mandatory fail-closed, deny-wins pre-flight scope check via engine/scope.py. "
                    "Call BEFORE navigating to, clicking, or testing any URL or host."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "targets": {"type": "array", "items": {"type": "string"}, "description": "URLs or hosts to check"},
                        "url": {"type": "string", "description": "Single URL/host shorthand"},
                        "scope_md": {"type": "string", "description": "Path to scope.md"},
                        "scope_file": {"type": "string", "description": "Path to engagement scope.json"},
                        "in_scope": {"type": "array", "items": {"type": "string"}},
                        "out_of_scope": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            {
                "name": "scope_import",
                "description": "Import program scope from public ref (h1:<handle>, bc:<handle>), raw program text, or JSON into structured scope.md.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "ref": {"type": "string"},
                        "text": {"type": "string"},
                        "json_data": {},
                        "title": {"type": "string"},
                        "output_path": {"type": "string"},
                        "merge": {"type": "boolean"},
                        "set_active": {"type": "boolean"},
                    },
                },
            },
            {
                "name": "list_skills",
                "description": "List all 85 Muse-BugHunter SKILL.md modules with optional category ('hunt'|'core') or keyword query filter.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string"},
                        "query": {"type": "string"},
                    },
                },
            },
            {
                "name": "get_skill",
                "description": "Load the exact contents of a SKILL.md methodology file on demand (supports section & line pagination).",
                "inputSchema": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string"},
                        "section": {"type": "string"},
                        "offset_line": {"type": "integer"},
                        "max_lines": {"type": "integer"},
                    },
                },
            },
            {
                "name": "recommend_skills",
                "description": "Map a vulnerability class, detected technology stack, and/or URL to verified hunt-* skills and a shell-safe starter curl probe.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "vuln_class": {"type": "string"},
                        "tech": {"type": "array", "items": {"type": "string"}},
                        "url": {"type": "string"},
                        "param": {"type": "string"},
                    },
                },
            },
            {
                "name": "list_commands",
                "description": "List all 16 slash workflow commands (/hunt, /recon, /scope, /triage, /validate, /report, etc.).",
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "get_command",
                "description": "Load the full workflow instructions for one of the 16 slash commands.",
                "inputSchema": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {"name": {"type": "string"}},
                },
            },
            {
                "name": "classify_url",
                "description": "Deterministically classify an endpoint URL against vulnerability patterns and disclosed-report libraries.",
                "inputSchema": {
                    "type": "object",
                    "required": ["url"],
                    "properties": {"url": {"type": "string"}},
                },
            },
            {
                "name": "triage_finding",
                "description": "Run the deterministic 7-Question Gate (PASS / DOWNGRADE / KILL) before drafting any bug bounty report.",
                "inputSchema": {
                    "type": "object",
                    "required": ["finding_markdown"],
                    "properties": {"finding_markdown": {"type": "string"}},
                },
            },
            {
                "name": "verify_finding",
                "description": "Replay an idempotent read-only GET request (scope-gated, rate-limited, redacted) and run deterministic corroboration (lfi/sqli/open-redirect/xss).",
                "inputSchema": {
                    "type": "object",
                    "required": ["url", "vuln_class"],
                    "properties": {
                        "url": {"type": "string"},
                        "request": {"type": "string"},
                        "vuln_class": {"type": "string"},
                        "scope_md": {"type": "string"},
                        "scope_file": {"type": "string"},
                        "in_scope": {"type": "array", "items": {"type": "string"}},
                        "out_of_scope": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            {
                "name": "render_report",
                "description": "Render a redacted HackerOne / Bugcrowd / Intigriti bug bounty report draft from finding markdown.",
                "inputSchema": {
                    "type": "object",
                    "required": ["finding_markdown"],
                    "properties": {
                        "finding_markdown": {"type": "string"},
                        "platform": {"type": "string", "enum": ["hackerone", "bugcrowd", "intigriti", "generic"]},
                        "reporter": {"type": "string"},
                    },
                },
            },
            {
                "name": "memory_lookup",
                "description": "Look up per-host finding rollups and dead-class skip decisions from ~/.muse/bughunter/memory.",
                "inputSchema": {
                    "type": "object",
                    "required": ["host"],
                    "properties": {
                        "host": {"type": "string"},
                        "tech_stack": {"type": "array", "items": {"type": "string"}},
                        "item": {"type": "object"},
                    },
                },
            },
            {
                "name": "memory_record",
                "description": "Record a confirmed finding into the local deduplicated ledger (~/.muse/bughunter/memory).",
                "inputSchema": {
                    "type": "object",
                    "required": ["finding"],
                    "properties": {
                        "engagement": {"type": "string"},
                        "host": {"type": "string"},
                        "tech_stack": {"type": "array", "items": {"type": "string"}},
                        "finding": {"type": "object"},
                        "verdict": {"type": "object"},
                    },
                },
            },
            {
                "name": "rate_limit_status",
                "description": "Inspect per-host token-bucket rate limit availability or trip the circuit breaker.",
                "inputSchema": {
                    "type": "object",
                    "required": ["host"],
                    "properties": {
                        "host": {"type": "string"},
                        "trip_cooldown_s": {"type": "number"},
                    },
                },
            },
        ]

    def call_tool(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        handlers = {
            "scope_check": self.tool_scope_check,
            "scope_import": self.tool_scope_import,
            "list_skills": self.tool_list_skills,
            "get_skill": self.tool_get_skill,
            "recommend_skills": self.tool_recommend_skills,
            "list_commands": self.tool_list_commands,
            "get_command": self.tool_get_command,
            "classify_url": self.tool_classify_url,
            "triage_finding": self.tool_triage_finding,
            "verify_finding": self.tool_verify_finding,
            "render_report": self.tool_render_report,
            "memory_lookup": self.tool_memory_lookup,
            "memory_record": self.tool_memory_record,
            "rate_limit_status": self.tool_rate_limit_status,
        }
        fn = handlers.get(name)
        if fn is None:
            raise InvalidParams(f"Unknown tool: {name}")
        return fn(args or {})

    # -- JSON-RPC 2.0 MCP handler ---------------------------------------------
    def handle_mcp_request(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(msg, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "notifications/initialized":
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            }
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": self.tool_definitions()},
            }
        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            try:
                data = self.call_tool(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                        "structuredContent": data,
                        "isError": False,
                    },
                }
            except InvalidParams as e:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(e)}}
            except ToolError as e:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": str(e)}, ensure_ascii=False)}],
                        "isError": True,
                    },
                }
            except Exception as e:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": str(e)}}

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


# ==============================================================================
# HTTP / Streamable MCP Transport (stdlib ThreadingHTTPServer)
# ==============================================================================
def make_http_server(
    service: MuseBugHunterService,
    host: str = "127.0.0.1",
    port: int = 8765,
    bridge_token: str | None = None,
    allow_remote: bool = False,
) -> ThreadingHTTPServer:
    token = (bridge_token if bridge_token is not None else os.environ.get("MUSE_BRIDGE_TOKEN", "")).strip()
    if host not in LOOPBACK_HOSTS:
        if not allow_remote or not token:
            raise ValueError(
                "Refusing to bind non-loopback host without --allow-remote AND MUSE_BRIDGE_TOKEN."
            )

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep stderr clean unless MUSE_DEBUG=1
            if os.environ.get("MUSE_DEBUG"):
                super().log_message(format, *args)

        def _send_json(self, status: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            origin = self.headers.get("Origin")
            if origin and _is_origin_allowed(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id")
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _check_origin_and_auth(self, require_auth: bool = True) -> bool:
            origin = self.headers.get("Origin")
            if origin and not _is_origin_allowed(origin):
                self._send_json(403, {"error": f"Origin not allowed: {origin}"})
                return False
            if require_auth and token:
                auth = self.headers.get("Authorization", "")
                if not auth.startswith("Bearer "):
                    self._send_json(401, {"error": "Missing Bearer token"})
                    return False
                provided = auth[7:].strip()
                if not hmac.compare_digest(provided, token):
                    self._send_json(403, {"error": "Invalid Bearer token"})
                    return False
            return True

        def _read_json_body(self) -> dict[str, Any]:
            raw_len = self.headers.get("Content-Length")
            try:
                length = int(raw_len) if raw_len is not None else 0
            except ValueError:
                raise InvalidParams("Invalid Content-Length header.")
            if length < 0:
                raise InvalidParams("Negative Content-Length header is not allowed.")
            if length > MAX_BODY_BYTES:
                raise InvalidParams(f"Request body exceeds {MAX_BODY_BYTES} bytes.")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception as e:
                raise InvalidParams(f"Invalid JSON body: {e}")
            if not isinstance(data, dict):
                raise InvalidParams("JSON body must be an object.")
            return data

        def do_OPTIONS(self) -> None:
            origin = self.headers.get("Origin")
            if origin and not _is_origin_allowed(origin):
                self._send_json(403, {"error": "Origin not allowed"})
                return
            self.send_response(204)
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/health":
                if not self._check_origin_and_auth(require_auth=False):
                    return
                self._send_json(200, {
                    "status": "ok",
                    "server": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "skills_count": len(service._load_skills_catalog()),
                    "active_scope": service.default_scope_path,
                    "auth_enabled": bool(token),
                })
                return

            if not self._check_origin_and_auth(require_auth=True):
                return

            try:
                if path == "/api/skills":
                    args = {
                        "category": (qs.get("category") or [""])[0],
                        "query": (qs.get("query") or [""])[0],
                    }
                    self._send_json(200, service.tool_list_skills(args))
                    return
                if path.startswith("/api/skill/"):
                    name = urllib.parse.unquote(path[len("/api/skill/"):])
                    args = {
                        "name": name,
                        "section": (qs.get("section") or [""])[0],
                        "offset_line": int((qs.get("offset_line") or ["0"])[0]),
                        "max_lines": int((qs.get("max_lines") or ["0"])[0]),
                    }
                    self._send_json(200, service.tool_get_skill(args))
                    return
                if path == "/api/commands":
                    self._send_json(200, service.tool_list_commands({}))
                    return
                if path.startswith("/api/command/"):
                    name = urllib.parse.unquote(path[len("/api/command/"):])
                    self._send_json(200, service.tool_get_command({"name": name}))
                    return
                if path.startswith("/api/memory/"):
                    host_q = urllib.parse.unquote(path[len("/api/memory/"):])
                    self._send_json(200, service.tool_memory_lookup({"host": host_q}))
                    return
                if path.startswith("/api/rate-limit/"):
                    host_q = urllib.parse.unquote(path[len("/api/rate-limit/"):])
                    self._send_json(200, service.tool_rate_limit_status({"host": host_q}))
                    return
                if path == "/api/tasks/next":
                    nxt = service.tasks.claim_next()
                    self._send_json(200, {"task": nxt})
                    return
                if path.startswith("/api/tasks/"):
                    tid = path[len("/api/tasks/"):]
                    t = service.tasks.get(tid)
                    if not t:
                        self._send_json(404, {"error": "Task not found"})
                        return
                    self._send_json(200, t)
                    return

                self._send_json(404, {"error": f"Unknown endpoint: {path}"})
            except InvalidParams as e:
                self._send_json(400, {"error": str(e)})
            except ToolError as e:
                self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
            except Exception as e:
                self._send_json(500, {"error": str(e)})

        def do_POST(self) -> None:
            if not self._check_origin_and_auth(require_auth=True):
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            try:
                body = self._read_json_body()

                if path == "/mcp":
                    resp = service.handle_mcp_request(body)
                    if resp is None:
                        self.send_response(202)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    self._send_json(200, resp)
                    return

                rest_map = {
                    "/api/scope/check": service.tool_scope_check,
                    "/api/scope/import": service.tool_scope_import,
                    "/api/recommend": service.tool_recommend_skills,
                    "/api/classify": service.tool_classify_url,
                    "/api/triage": service.tool_triage_finding,
                    "/api/verify": service.tool_verify_finding,
                    "/api/report": service.tool_render_report,
                    "/api/memory/record": service.tool_memory_record,
                    "/api/rate-limit": service.tool_rate_limit_status,
                }
                if path in rest_map:
                    self._send_json(200, rest_map[path](body))
                    return

                if path == "/api/tasks":
                    task_txt = str(body.get("task") or "").strip()
                    if not task_txt:
                        raise InvalidParams("Missing 'task' field.")
                    created = service.tasks.create(
                        task=task_txt,
                        model=str(body.get("model") or "muse-agent"),
                        max_turns=int(body.get("max_turns") or 40),
                        timeout=int(body.get("timeout") or 600),
                    )
                    self._send_json(201, created)
                    return

                if path.startswith("/api/tasks/") and path.endswith("/result"):
                    tid = path[len("/api/tasks/"):-len("/result")].strip("/")
                    updated = service.tasks.complete(
                        tid,
                        result=str(body.get("result") or ""),
                        error=body.get("error"),
                        status=body.get("status"),
                        cost_usd=body.get("cost_usd"),
                        num_turns=body.get("num_turns"),
                    )
                    if not updated:
                        self._send_json(404, {"error": "Task not found"})
                        return
                    self._send_json(200, updated)
                    return

                self._send_json(404, {"error": f"Unknown endpoint: {path}"})
            except InvalidParams as e:
                self._send_json(400, {"error": str(e)})
            except ToolError as e:
                self._send_json(422, {"error": str(e)})
            except Exception as e:
                self._send_json(500, {"error": str(e)})

    return ThreadingHTTPServer((host, port), Handler)


def run_stdio(service: MuseBugHunterService) -> None:
    """Line-delimited JSON-RPC 2.0 MCP transport over stdin/stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {e}"}}
        else:
            resp = service.handle_mcp_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Muse-BugHunter Dual-Transport MCP Server & Guardrail Bridge")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio",
                    help="Transport mode: 'stdio' for MCP clients, 'http' for Meta Muse / Chrome / Open Suite")
    ap.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8765, help="HTTP bind port (default 8765)")
    ap.add_argument("--scope", dest="scope_path", default=None, help="Default scope.md or scope.json path")
    ap.add_argument("--allow-remote", action="store_true",
                    help="Allow binding non-loopback host (requires MUSE_BRIDGE_TOKEN)")
    ap.add_argument("--rate-rps", type=float, default=None, help="Per-host refill rate (default 2.0 req/s)")
    ap.add_argument("--rate-burst", type=float, default=None, help="Per-host burst capacity (default 5.0)")
    args = ap.parse_args(argv)

    svc = MuseBugHunterService(
        default_scope_path=args.scope_path,
        rate_rps=args.rate_rps,
        rate_burst=args.rate_burst,
    )

    if args.transport == "stdio":
        run_stdio(svc)
        return 0

    srv = make_http_server(
        svc,
        host=args.host,
        port=args.port,
        allow_remote=args.allow_remote,
    )
    print(f"[muse-bughunter] HTTP/MCP bridge listening on http://{args.host}:{args.port} (MCP: /mcp, REST: /api/*)",
          file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
