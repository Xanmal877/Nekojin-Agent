# Owner steps — Nekojin Agent adoption

The one place where this project's owner-only steps wait. Everything else proceeds without them.

| # | Step | Why it is yours | Recommendation |
|---|---|---|---|
| 1 | Create Gitea repo `Nekojin-Interactive-LLC/Nekojin-Agent` (pull mirror of `https://github.com/Xanmal877/Nekojin-Agent.git`, issues on) | Bot `Saki` got "Given user is not owner of organization" | Pull mirror, interval 1h; gives the one tracker (ISSUE-TRACKER-GITEA-01) and code browsing on the LAN |
| 2 | GitHub default branch → `Alpha-1` | Repo setting on your account | Keeps `main` as the plain upstream mirror (NA-UPDATES-01) |
| 3 | Branch protection on GitHub for `master`, `main`, `Alpha-*` (no force-push, no delete) | Admin setting (C-BRANCH-PROTECTION) | Turn on |
| 4 | Branch decision for `main` in `.nekojin/adopt.json` `branch_decisions` | Adoption needs owner words for a branch kept without an archive tag (C-HISTORICAL-BRANCHES) | Keep `main` as upstream mirror |
| 5 | Forge hooks / tag protection | Not a Gitea-hosted code repo; owner confirms or waives (C-FORGE-HOOKS, C-TAG-PROTECTION) | Waive while code lives on GitHub |
