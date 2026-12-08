---
name: remember
description: "Optional manual note on a target or the last confirmed finding. Capture is opt-in (autopilot runs with memory on, `--quick`/`--yolo`); this is for extra context. Usage: /remember"
---

# /remember
> **Adaptation note:** this file ships in the Muse-BugHunter community adaptation of the upstream Claude-BugHunter bundle by Sachin Sharma — see [docs/credits.md](../docs/credits.md) for full attribution.

> **Capture is opt-in.** During an engine/autopilot run started with `--use-memory`,
> every confirmed finding is written to the ledger
> (`~/.Muse/bughunter/memory/findings.jsonl`) with no action from you. **A default
> run (no `--use-memory`) persists nothing target-identifying across engagements** —
> that is the data-isolation default. `/remember` is only for adding an **optional
> manual note** — a technique detail or follow-up idea — that automatic capture would
> not include.

## Usage

```
/remember   # then describe the note; it is appended to the target's rollup
```

## What It Is Not

This is no longer the primary way findings enter memory — the engine captures those
deterministically. Use it sparingly for human context.
