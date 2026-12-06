# Handoff — Nekojin Agent (2026-12-06)

Fork of NousResearch/hermes-agent at https://github.com/Xanmal877/Nekojin-Agent (fork base `f7c9305385`).
Rules: Framework pinned in `.nekojin/repo.json`; project rules `PROJECT-RULES.md` (owner's keep/remove table quoted).

## Owner orders
- 2026-12-05: fork Hermes; keep orchestration, delegation, skills+memory, local history, OpenAI, Anthropic,
  llama.cpp, SSH/terminal, sandboxing, knowledge guard; remove Nous Portal, Nous telemetry, external
  knowledge-sharing, Nous-hosted accounts; controlled updates; block unapproved external transmission.
- 2026-12-06: "take what rules could apply form the Xanrean Framework and drag them over ... refactor the
  codebase over time. But the top things still need doing."

## Branches (all pushed, none landed on Alpha-1 yet)
| Branch | Head | State | Verified (lead, real venv) |
|---|---|---|---|
| `Alpha-1` | `f7c9305385` | milestone, = upstream base | — |
| `adopt/framework` | this commit | nk-adopt CHECK PASS (8 pass, 0 fail, 6 blocked, 2 untested) | `nk-repo validate` OK |
| `strip/controlled-updates` | `8bfe8551c8` | done | 9/9 `tests/test_controlled_update.py`, NA-GATE READY |
| `strip/egress-guard` | `ca407551b1` | done (telemetry sender disabled, not deleted) | 27/27 `tests/test_egress_guard.py`, NA-GATE READY |
| `strip/nous-portal` | `bbf762eac5` | mostly done, 659 files, -86k lines | NA-GATE READY; keep-list modules import; pytest NOT green |

Gate: `NA_PYTHON=~/XT/work/na-venv/bin/python scripts/nk-launch-gate.sh <worktree>` (venv: Python 3.14,
copied interpreter, all deps; missing `anthropic`, `keyring` -> ~16 test files fail collection).

## Honest verification gaps
- `strip/nous-portal`: serial pytest not run for tests/hermes_cli, agent, gateway, tui_gateway; tests/tools
  stops at `test_browser_config_effective.py` (stale `_use_gateway`); more stale tests likely.
- ~850 "nous" mentions remain in 338 .py files (docs/update URLs, "built by Nous Research" prompts,
  NOUS_API_KEY in iron_proxy/dump/local_env_policy, tui contracts NousUsageBar/free_tier_control).
- Frontends untouched (apps/desktop ~120 Nous files, web, ui-tui, website), incl. nous-girl assets.
- Three branches not merged together yet; conflicts between them untested.

## Parked for owner (development/adoption/OWNER-STEPS.md)
1. Create Gitea repo Nekojin-Interactive-LLC/Nekojin-Agent (bot refused: not org owner) — no tracker until then.
2. GitHub default branch -> Alpha-1. 3. Branch protection master/main/Alpha-*. 4. Keep `main` as upstream mirror.

## Resume first
1. Install `anthropic keyring` into na-venv; serial pytest per dir on strip/nous-portal; fix stale tests.
2. Sweep remaining Python Nous mentions (NOUS_API_KEY paths, contracts, prompts, URLs -> fork).
3. Delete the dead telemetry sender and old `update_cmd*` modules (cut-over, no stubs).
4. Merge the 4 branches into one batch, gate, land on Alpha-1 (batch >= 20 changes: currently ~12).
5. Frontend strip (apps/desktop, web, ui-tui) as its own lane.
6. Refactor issue #1: map Data/Logic/Visual for an agent codebase (NA-REFACTOR-01), once the tracker exists.
