---
title: Home
layout: home
nav_order: 1
description: A Muse skill bundle that turns Muse into a senior bug-hunting researcher and external red-team operator.
permalink: /
---

<!-- The landing page is rendered by docs/_layouts/home.html (bespoke hero).
     The content below is a no-JS / crawler fallback only. -->

# Muse-BugHunter
{: .fs-9 }
> **Adaptation note:** this file ships in the Muse-BugHunter community adaptation of the upstream Claude-BugHunter bundle by Sachin Sharma — see [docs/credits.md](credits.md) for full attribution.

A drop-in [Muse skill](https://code.claude.com/docs/en/skills)
bundle that makes Muse behave like a senior bug-hunting researcher or red-team
operator — it knows the techniques, the chain templates, the VRT mappings, the
platform CVE chains, and the hygiene, and it stays in scope.
{: .fs-6 .fw-300 }

[Get started](#quickstart){: .btn .btn-primary .mr-2 }
[Browse the skill catalog](./skills.html){: .btn }
[View on GitHub](https://github.com/rafieilham/Muse-BugHunter){: .btn }

---

## What you get

- **85 skills** across recon, 58 web-app vuln-class + framework skills, enterprise
  platform attack, red-team tradecraft, and reporting — all **auto-loading by topic**,
  no invocation by name.
- **681 disclosed-report patterns** curated from public HackerOne reports — 633 now individually cited & auditable.
- **Enterprise attack matrices** — M365/Entra, Okta, SharePoint, vCenter, SSL-VPN,
  Android APK, supply-chain — with current 2024–2026 CVE chains.
- **Reporting + validation** — 7-Question Gate, VRT mapping, evidence hygiene,
  and a client-facing red-team deliverable format.
- **Burp MCP integration** and an engagement-folder scaffold.

## Quickstart

```bash
# macOS / Linux — clone and install into ~/.Muse/
git clone https://github.com/rafieilham/Muse-BugHunter.git
cd Muse-BugHunter
bash scripts/install.sh
```

```powershell
# Windows (PowerShell)
git clone https://github.com/rafieilham/Muse-BugHunter.git
cd Muse-BugHunter
pwsh ./scripts/install.ps1
```

Then open Muse and describe what you're testing in plain English —
the relevant skill loads automatically:

```
> I'm testing acme.com, an in-scope HackerOne target. Start recon and
  rank the attack surface.
```

See the full [Installation guide](https://github.com/rafieilham/Muse-BugHunter/blob/main/INSTALL.md)
and [Usage guide](https://github.com/rafieilham/Muse-BugHunter/blob/main/USAGE.md).

## Stay in scope

This bundle is for assets you **own** or are **authorized to assess** (in-scope
bug-bounty programs, signed-RoE pentests, CTFs, your own lab). It ships
validation gates that auto-trigger on ambiguity. See the
[Security policy](https://github.com/rafieilham/Muse-BugHunter/blob/main/SECURITY.md).

---

## Sponsored by

[ApiSmart](https://www.apismart.ai/) unifies leading LLM, image, and video models
through one OpenAI-compatible API. Use one key to switch models, simplify billing,
and improve reliability with automatic failover.
