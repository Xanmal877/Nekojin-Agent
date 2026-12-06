# Project rules — Nekojin Agent

Project-only rules and owner-authorized exceptions (see the Framework `docs/PROJECT-CONFIG.md`).
The universal rules live in the Framework `docs/rules/RULES.md` (pinned in `.nekojin/repo.json`
`framework.pin`); this file never restates them.

Each entry is a `### <ID>` heading followed by one of:
- `Specializes: <RULE-ID>` and only the project value the rule lets a project set;
- `Project-only:` the requirement, with `Owner:` the owner's words, date and source;
- `Exception: <RULE-ID>` with `Owner:` the owner's words, date and source.

Owner source for every 2026-12-05 entry: the keep/remove table in the owner's fork order
("I want you to use my github to fork hermes agent. What I would keep and remove …").

## Entries

### NA-KEEP-01
Project-only: these capabilities are kept working through every removal and refactor: agent
orchestration, subagent delegation, skills and memory, local session history, the OpenAI,
Anthropic and local llama.cpp integrations, SSH and terminal tools, sandboxing and permissions,
and the knowledge guard.
Owner: "Agent orchestration Keep / Subagent delegation Keep / Skills and memory Keep / Local
session history Keep / OpenAI integration Keep / Anthropic integration Keep / Local llama.cpp
integration Keep / SSH and terminal tools Keep / Sandboxing and permissions Keep / Your knowledge
guard Keep" (2026-12-05, fork order).

### NA-NOUS-REMOVE-01
Project-only: Nous Portal integration, Nous telemetry, external knowledge-sharing features and
Nous-hosted account dependencies are deleted, not disabled behind a flag (CUT-OVER-01 applies:
no stub modules standing in for deleted ones).
Owner: "Nous Portal integration Remove / Nous telemetry Remove / External knowledge-sharing
features Remove / Nous-hosted account dependencies Remove" (2026-12-05, fork order).

### NA-UPDATES-01
Project-only: nothing fetches or installs upstream code without an explicit command; upstream
arrives only through `hermes update check|review|apply <sha>|rollback`. Branch `main` is the
clean upstream mirror that feeds this flow and is never an integration branch.
Owner: "Automatic upstream updates Replace with controlled updates" (2026-12-05, fork order).

### NA-EGRESS-01
Project-only: outbound network traffic is deny-by-default; only allowlisted hosts are reachable
(`hermes_cli/egress_guard.py`, `hermes egress list|allow|deny|log`); a block is logged without
payload. User-directed SSH and terminal subprocesses are outside the guard.
Owner: "Unapproved external data transmission Block" (2026-12-05, fork order).

### NA-REFACTOR-01
Project-only: the inherited codebase is brought onto the Framework rules over time by issue-sized
refactors under the debt ratchet (VERIFY-DEBT-RATCHET-01); the removal work above lands first.
The first refactor issue maps the Data/Logic/Visual layers for an agent codebase
(`.nekojin/adopt.json` `layers` is null until then).
Owner: "Maybe a revamp of the codebase is in order! ... Why not take what rules could apply form
the Xanrean Framework and drag them over? Then we can refactor the codebase over time. But the top
things still need doing." (2026-12-06, chat).

### NA-GATE-01
Specializes: LAUNCH-GATE-01 — launch command `scripts/nk-launch-gate.sh <worktree>` (compile,
import `run_agent, cli, hermes_cli.main`, boot the CLI); ready marker `NA-GATE READY`; run host:
any host with the project's Python 3.14 environment (`NA_PYTHON`); launch time limit 10 minutes.

### NA-MILESTONE-01
Specializes: MILESTONE-INTEGRATION-01 — current milestone branch `Alpha-1`, pattern
`(Alpha|Beta)-N`.
