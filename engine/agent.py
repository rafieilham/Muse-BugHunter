#!/usr/bin/env python3
"""
agent.py — Muse-BugHunter LLM dispatch. Only recon/hunt/validate are model-driven;
the orchestrator, scope, verifier, and state are deterministic code.

Supported backends (selected via MUSE_BACKEND env var or `backend` arg):
  - "cli"    : headless CLI invocation (MUSE_CLI_CMD, default: "muse")
  - "bridge" : local Muse-BugHunter HTTP bridge task queue (Chrome Extension / Open Suite)
  - "openai" : OpenAI-compatible HTTP chat/completions proxy (e.g. Muse API / local shim)

Agents are asked to end with a fenced ```json``` block which we parse into structured data.
"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

ENGINE = os.path.dirname(os.path.abspath(__file__))
MCP_CONFIG = os.path.join(ENGINE, "burp-mcp.json")
BURP_TOOLS = [
    "mcp__burp__send_http1_request", "mcp__burp__send_http2_request",
    "mcp__burp__get_collaborator_interactions", "mcp__burp__generate_collaborator_payload",
]
SHELL_TOOLS = ["Bash(curl:*)", "Bash(python3:*)", "Bash(jq:*)", "Bash(openssl:*)", "Bash(base64:*)"]

DEFAULT_MODEL = os.environ.get("MUSE_MODEL", "muse-agent")
DEFAULT_CLI_CMD = os.environ.get("MUSE_CLI_CMD", "muse")


def _select_backend(backend=None):
    if backend:
        return backend.strip().lower()
    env = os.environ.get("MUSE_BACKEND", "").strip().lower()
    if env:
        return env
    if os.environ.get("MUSE_API_BASE"):
        return "openai"
    if os.environ.get("MUSE_BRIDGE_URL"):
        return "bridge"
    return "cli"


def _bridge_headers():
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    token = os.environ.get("MUSE_BRIDGE_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _run_bridge_agent(task, model, max_turns, timeout):
    """Submit a task to the local Muse-BugHunter HTTP bridge and poll for completion."""
    base_url = os.environ.get("MUSE_BRIDGE_URL", "http://127.0.0.1:8765").rstrip("/")
    poll_interval = float(os.environ.get("MUSE_BRIDGE_POLL_S", "0.5"))
    t0 = time.time()
    payload = json.dumps({
        "task": task,
        "model": model,
        "max_turns": max_turns,
        "timeout": timeout,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/tasks",
        data=payload,
        headers=_bridge_headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=min(30, timeout)) as resp:
            created = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:
        return {"result": "", "error": f"bridge-submit:{e}", "duration_s": round(time.time() - t0, 1)}

    task_id = created.get("task_id")
    if not task_id:
        return {"result": "", "error": "bridge-invalid-response", "duration_s": round(time.time() - t0, 1)}

    deadline = t0 + timeout
    while time.time() < deadline:
        poll_req = urllib.request.Request(
            f"{base_url}/api/tasks/{task_id}",
            headers=_bridge_headers(),
            method="GET",
        )
        try:
            with urllib.request.urlopen(poll_req, timeout=min(15, max(1, int(deadline - time.time())))) as resp:
                state = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as e:
            return {"result": "", "error": f"bridge-poll:{e}", "duration_s": round(time.time() - t0, 1)}

        status = state.get("status")
        if status == "completed":
            res = state.get("result") or ""
            limited = "usage limit" in res.lower() or "session limit" in res.lower()
            if limited and extract_json(res) is None:
                return {"result": res, "error": "rate-limited", "duration_s": round(time.time() - t0, 1)}
            return {
                "result": res,
                "cost_usd": state.get("cost_usd"),
                "num_turns": state.get("num_turns", 1),
                "error": state.get("error"),
                "duration_s": round(time.time() - t0, 1),
            }
        if status == "failed":
            return {
                "result": state.get("result") or "",
                "error": state.get("error") or "bridge-failed",
                "duration_s": round(time.time() - t0, 1),
            }
        time.sleep(min(poll_interval, max(0.05, deadline - time.time())))

    return {"result": "", "error": "timeout", "duration_s": round(time.time() - t0, 1)}


def _run_openai_agent(task, model, timeout):
    """Call an OpenAI-compatible HTTP endpoint (e.g., Muse-Chat-MCP / local Muse API shim)."""
    base_url = os.environ.get("MUSE_API_BASE", "http://127.0.0.1:8000/v1").rstrip("/")
    api_key = os.environ.get("MUSE_API_KEY", "").strip()
    t0 = time.time()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    body = json.dumps({
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are Muse-BugHunter, an authorized security assessment assistant. "
                    "Never test out-of-scope targets. Return findings with a final fenced ```json``` block."
                ),
            },
            {"role": "user", "content": task},
        ],
        "temperature": 0.1,
    }).encode("utf-8")

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            return {"result": "", "error": "rate-limited", "duration_s": round(time.time() - t0, 1)}
        return {"result": "", "error": f"http:{e.code}", "duration_s": round(time.time() - t0, 1)}
    except Exception as e:
        return {"result": "", "error": f"api:{e}", "duration_s": round(time.time() - t0, 1)}

    try:
        choices = data.get("choices") or []
        msg = choices[0].get("message") if choices else {}
        res = (msg or {}).get("content") or ""
        limited = "usage limit" in res.lower() or "session limit" in res.lower()
        if limited and extract_json(res) is None:
            return {"result": res, "error": "rate-limited", "duration_s": round(time.time() - t0, 1)}
        return {
            "result": res,
            "cost_usd": data.get("cost_usd"),
            "num_turns": 1,
            "error": None,
            "duration_s": round(time.time() - t0, 1),
        }
    except Exception as e:
        return {"result": "", "error": f"parse:{e}", "duration_s": round(time.time() - t0, 1)}


def _run_cli_agent(task, skills_on=False, model=DEFAULT_MODEL, max_turns=40, timeout=600):
    cli_bin = os.environ.get("MUSE_CLI_CMD", DEFAULT_CLI_CMD)
    has_burp = os.path.exists(MCP_CONFIG)
    config = MCP_CONFIG if has_burp else '{"mcpServers":{}}'
    allowed_tools = SHELL_TOOLS + (BURP_TOOLS if has_burp else [])
    cmd = [
        cli_bin, "-p", task,
        "--mcp-config", config, "--strict-mcp-config",
        "--permission-mode", "bypassPermissions",
        "--allowedTools", " ".join(allowed_tools),
        "--max-turns", str(max_turns), "--model", model,
        "--output-format", "json",
    ]
    if not skills_on:
        cmd.append("--disable-slash-commands")
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"result": "", "error": "timeout", "duration_s": round(time.time() - t0, 1)}
    except (FileNotFoundError, OSError) as e:
        return {"result": "", "error": f"exec:{e}", "duration_s": round(time.time() - t0, 1)}
    try:
        d = json.loads(p.stdout)
        res = d.get("result") or ""
        limited = "usage limit" in res.lower() or "session limit" in res.lower()
        if limited and (d.get("is_error") or p.returncode or extract_json(res) is None):
            return {"result": res, "error": "rate-limited", "duration_s": round(time.time() - t0, 1)}
        error = None
        if d.get("is_error"):
            error = d.get("subtype") or "agent-error"
        elif p.returncode:
            error = f"exit:{p.returncode}"
        return {
            "result": res,
            "cost_usd": d.get("total_cost_usd"),
            "num_turns": d.get("num_turns"),
            "error": error,
            "duration_s": round(time.time() - t0, 1),
        }
    except Exception as e:
        return {"result": p.stdout[:300], "error": f"parse:{e}", "duration_s": round(time.time() - t0, 1)}


def run_agent(task, skills_on=False, model=None, max_turns=40, timeout=600, backend=None):
    """Dispatch a single bounded task to the configured Muse AI backend."""
    chosen_model = model or os.environ.get("MUSE_MODEL", DEFAULT_MODEL)
    chosen_backend = _select_backend(backend)
    if chosen_backend == "bridge":
        return _run_bridge_agent(task, model=chosen_model, max_turns=max_turns, timeout=timeout)
    if chosen_backend == "openai":
        return _run_openai_agent(task, model=chosen_model, timeout=timeout)
    return _run_cli_agent(task, skills_on=skills_on, model=chosen_model, max_turns=max_turns, timeout=timeout)


# What a JSON container looks like right after its opening bracket. A bracket
# not followed by one of these is prose (e.g. "payload {x"), not a container.
_OPENS_JSON = re.compile(r'\{\s*["}]|\[\s*(?:[\]\[{"0-9-]|true|false|null|NaN|Infinity)')


def extract_json(text):
    """Pull the last valid JSON array/object out of an agent reply."""
    if not text:
        return None
    blocks = re.findall(r"```(?:json\s*|\s*)(.*?)```", text, re.S)
    for block in reversed(blocks):
        try:
            value = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            return value
    dec = json.JSONDecoder()
    last = None
    i = 0
    n = len(text)
    while i < n:
        if text[i] in "[{":
            if not _OPENS_JSON.match(text, i):
                i += 1
                continue
            try:
                value, end = dec.raw_decode(text, i)
            except (ValueError, RecursionError):
                close = "}" if text[i] == "{" else "]"
                end = text.find(close, i + 1)
                if end == -1:
                    break
                i = end + 1
                continue
            if isinstance(value, (dict, list)):
                last = value
            i = end
        else:
            i += 1
    return last


if __name__ == "__main__":
    assert extract_json('blah ```json\n[{"a":1}]\n``` end') == [{"a": 1}]
    assert extract_json('text {"x": "y"} more') == {"x": "y"}
    assert extract_json("no json here") is None
    assert extract_json('first {"a":1} then ```json\n{"b":2}\n```') == {"b": 2}
    print("agent.py extractor self-test: PASS")
