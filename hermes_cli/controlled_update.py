"""Controlled updates: ``hermes update check | review | apply <sha> | rollback``.

Nothing in Hermes updates itself. This module is the ONLY update path and every step is an explicit
command:

* ``check``    - ``git fetch upstream`` (remote named exactly ``upstream``; never merges), then report.
* ``review``   - write the full upstream diff to ``<home>/update-review/<date>.patch``.
* ``apply``    - merge exactly one upstream sha after a typed confirmation, on a clean tree, after
                 creating a ``hermes-pre-apply/...`` tag.
* ``rollback`` - ``git reset --hard`` to the last pre-apply tag.
"""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

REMOTE = "upstream"
TAG_PREFIX = "hermes-pre-apply/"
GIT_TIMEOUT = 120

# Changed paths / added lines that deserve a human look before applying.
_PATH_RE = re.compile(r"(nous|telemetry|analytics|sentry|posthog|metrics|tracking|network|http|webhook|"
                      r"updat|install\.(sh|ps1|cmd)|\.github/workflows)", re.I)
_LINE_RE = re.compile(r"(https?://|\brequests\.|\bhttpx\b|\burllib\b|\baiohttp\b|\bwebsockets?\b|"
                      r"\bsocket\.|telemetry|analytics|sentry|posthog|\bnous\b|api\.nousresearch)", re.I)


class UpdateError(Exception):
    pass


def _git(repo: Path, *args: str, check: bool = True) -> str:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                           timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise UpdateError(f"git {' '.join(args)} timed out") from exc
    if check and r.returncode != 0:
        raise UpdateError(f"git {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout


def _upstream_ref(repo: Path) -> str:
    if REMOTE not in _git(repo, "remote").split():
        raise UpdateError(f"no git remote named '{REMOTE}'. Add one: git remote add {REMOTE} <url>")
    head = _git(repo, "symbolic-ref", "--short", f"refs/remotes/{REMOTE}/HEAD", check=False).strip()
    if head:
        return head
    for name in ("main", "master"):
        if _git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/{REMOTE}/{name}", check=False).strip():
            return f"{REMOTE}/{name}"
    raise UpdateError(f"cannot find {REMOTE}/main or {REMOTE}/master after fetch")


def _dirty(repo: Path) -> bool:
    return bool(_git(repo, "status", "--porcelain").strip())


def fetch(repo: Path) -> str:
    """Fetch remote 'upstream' only. Returns the upstream ref name. Never touches the work tree."""
    if REMOTE not in _git(repo, "remote").split():
        raise UpdateError(f"no git remote named '{REMOTE}'. Add one: git remote add {REMOTE} <url>")
    _git(repo, "fetch", "--no-tags", "--prune", REMOTE)
    return _upstream_ref(repo)


def warnings_for(repo: Path, ref: str) -> list[str]:
    """Changed files touching network / telemetry / nous, with the reason."""
    names = _git(repo, "diff", "--name-only", f"HEAD...{ref}").split("\n")
    out: dict[str, set[str]] = {}
    for n in filter(None, names):
        if _PATH_RE.search(n):
            out.setdefault(n, set()).add("path")
    current: Optional[str] = None
    for line in _git(repo, "diff", "-U0", f"HEAD...{ref}").splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and current and _LINE_RE.search(line):
            out.setdefault(current, set()).add("added network/telemetry/nous reference")
    return [f"{f}  ({'; '.join(sorted(r))})" for f, r in sorted(out.items())]


def check(repo: Path) -> dict:
    ref = fetch(repo)
    count = int(_git(repo, "rev-list", "--count", f"HEAD..{ref}").strip() or 0)
    res = {"ref": ref, "count": count, "changelog": "", "diffstat": "", "warnings": []}
    if count:
        res["changelog"] = _git(repo, "log", "--format=%h %an %s", f"HEAD..{ref}").strip()
        res["diffstat"] = _git(repo, "diff", "--stat", f"HEAD...{ref}").strip()
        res["warnings"] = warnings_for(repo, ref)
    return res


def review(repo: Path, out_dir: Path, *, fetch_first: bool = True) -> Path:
    ref = fetch(repo) if fetch_first else _upstream_ref(repo)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{datetime.now().strftime('%Y-%m-%d')}.patch"
    path.write_text(_git(repo, "diff", f"HEAD...{ref}"), encoding="utf-8")
    return path


def _marker(repo: Path) -> Path:
    return Path(_git(repo, "rev-parse", "--absolute-git-dir").strip()) / "hermes-last-pre-apply"


def confirmation_phrase(sha: str) -> str:
    return f"APPLY {sha[:12]}"


def apply(repo: Path, sha: str, *, confirm: Optional[str] = None) -> str:
    """Merge exactly ``sha`` (must be an upstream commit). Returns the pre-apply tag."""
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", sha or ""):
        raise UpdateError("apply needs an explicit commit sha (7-40 hex chars); branch names are refused")
    full = _git(repo, "rev-parse", "--verify", "-q", f"{sha}^{{commit}}", check=False).strip()
    if not full:
        raise UpdateError(f"unknown commit {sha}; run `hermes update check` first")
    ref = _upstream_ref(repo)
    if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", full, ref],
                      capture_output=True, timeout=GIT_TIMEOUT).returncode != 0:
        raise UpdateError(f"{full[:12]} is not reachable from {ref}; refusing")
    if _dirty(repo):
        raise UpdateError("working tree is dirty; commit or stash first (refusing to apply)")
    phrase = confirmation_phrase(full)
    if confirm is None:
        if not sys.stdin.isatty():
            raise UpdateError(f"confirmation required: pass --confirm '{phrase}'")
        confirm = input(f"Type '{phrase}' to merge {full[:12]} into the current branch: ")
    if confirm.strip() != phrase:
        raise UpdateError("confirmation did not match; nothing changed")
    head = _git(repo, "rev-parse", "HEAD").strip()
    tag = f"{TAG_PREFIX}{datetime.now().strftime('%Y%m%dT%H%M%S')}-{head[:8]}"
    _git(repo, "tag", tag, head)
    _marker(repo).write_text(tag + "\n")
    try:
        _git(repo, "merge", "--no-edit", full)
    except UpdateError as exc:
        _git(repo, "merge", "--abort", check=False)
        raise UpdateError(f"merge failed and was aborted; tree unchanged (tag {tag}): {exc}") from exc
    return tag


def rollback(repo: Path, *, confirm: Optional[str] = None) -> str:
    marker = _marker(repo)
    tag = marker.read_text().strip() if marker.exists() else ""
    if not tag:
        tags = _git(repo, "tag", "--list", f"{TAG_PREFIX}*", "--sort=-creatordate").split()
        tag = tags[0] if tags else ""
    if not tag:
        raise UpdateError("no pre-apply tag found; nothing to roll back to")
    if _dirty(repo):
        raise UpdateError("working tree is dirty; commit or stash first (refusing to roll back)")
    phrase = f"ROLLBACK {tag.rsplit('-', 1)[-1]}"
    if confirm is None:
        if not sys.stdin.isatty():
            raise UpdateError(f"confirmation required: pass --confirm '{phrase}'")
        confirm = input(f"Type '{phrase}' to hard-reset to {tag}: ")
    if confirm.strip() != phrase:
        raise UpdateError("confirmation did not match; nothing changed")
    _git(repo, "reset", "--hard", tag)
    return tag


def run(args) -> int:
    from hermes_cli.config import get_project_root
    from hermes_constants import get_hermes_home

    repo = Path(get_project_root())
    action = args.update_action
    try:
        if action == "check":
            r = check(repo)
            if not r["count"]:
                print(f"Up to date with {r['ref']} (nothing was merged).")
                return 0
            print(f"{r['count']} new commit(s) on {r['ref']} (fetched only, NOT merged)\n\nChangelog:\n{r['changelog']}"
                  f"\n\nDiffstat:\n{r['diffstat']}")
            if r["warnings"]:
                print("\nWARNING - changed files touching network/telemetry/nous (review before applying):")
                print("\n".join(f"  ! {w}" for w in r["warnings"]))
            print("\nNext: `hermes update review`, then `hermes update apply <sha>`.")
        elif action == "review":
            print(f"Wrote {review(repo, Path(get_hermes_home()) / 'update-review')}")
        elif action == "apply":
            tag = apply(repo, args.sha, confirm=args.confirm)
            print(f"Applied {args.sha}. Rollback point: tag {tag} (`hermes update rollback`).")
        elif action == "rollback":
            print(f"Rolled back to {rollback(repo, confirm=getattr(args, 'confirm', None))}.")
        else:
            raise UpdateError(f"unknown action {action}")
    except UpdateError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    return 0
