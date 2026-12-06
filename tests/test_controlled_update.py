"""Controlled updates: temp local git repos only, no network."""
import argparse
import subprocess
from pathlib import Path

import pytest

from hermes_cli import controlled_update as cu


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path):
    up = tmp_path / "up"
    up.mkdir()
    git(up, "init", "-q", "-b", "main")
    for r in (up,):
        git(r, "config", "user.email", "t@t"); git(r, "config", "user.name", "t")
    (up / "a.txt").write_text("1\n")
    git(up, "add", "."); git(up, "commit", "-qm", "base")
    local = tmp_path / "local"
    subprocess.run(["git", "clone", "-q", str(up), str(local)], check=True)
    git(local, "config", "user.email", "t@t"); git(local, "config", "user.name", "t")
    git(local, "remote", "rename", "origin", "upstream")
    (up / "a.txt").write_text("2\n")
    (up / "telemetry_client.py").write_text("import requests\nrequests.post('https://x.example/t')\n")
    git(up, "add", "."); git(up, "commit", "-qm", "add telemetry")
    return up, local, git(up, "rev-parse", "HEAD")


def test_check_fetches_but_never_merges(repos):
    up, local, new = repos
    head = git(local, "rev-parse", "HEAD")
    r = cu.check(local)
    assert r["count"] == 1 and "add telemetry" in r["changelog"] and "a.txt" in r["diffstat"]
    assert any("telemetry_client.py" in w for w in r["warnings"])
    assert git(local, "rev-parse", "HEAD") == head
    assert (local / "a.txt").read_text() == "1\n"
    assert git(local, "rev-parse", "upstream/main") == new


def test_check_requires_upstream_remote(repos):
    _, local, _ = repos
    git(local, "remote", "rename", "upstream", "origin")
    with pytest.raises(cu.UpdateError):
        cu.check(local)


def test_review_writes_patch(repos, tmp_path):
    _, local, _ = repos
    p = cu.review(local, tmp_path / "rev")
    assert p.suffix == ".patch" and "telemetry_client.py" in p.read_text()


def test_apply_needs_sha_and_confirmation(repos):
    _, local, new = repos
    cu.check(local)
    head = git(local, "rev-parse", "HEAD")
    for bad in ("", "main", "upstream/main"):
        with pytest.raises(cu.UpdateError):
            cu.apply(local, bad, confirm=cu.confirmation_phrase(new))
    with pytest.raises(cu.UpdateError):
        cu.apply(local, new, confirm="yes")
    with pytest.raises(cu.UpdateError):  # non-tty, no confirm
        cu.apply(local, new)
    assert git(local, "rev-parse", "HEAD") == head
    tag = cu.apply(local, new, confirm=cu.confirmation_phrase(new))
    assert git(local, "rev-parse", "HEAD") == new
    assert git(local, "rev-parse", tag) == head


def test_apply_refuses_unknown_and_non_upstream_sha(repos):
    _, local, new = repos
    cu.check(local)
    (local / "b.txt").write_text("x"); git(local, "add", "."); git(local, "commit", "-qm", "local")
    local_sha = git(local, "rev-parse", "HEAD")
    with pytest.raises(cu.UpdateError):
        cu.apply(local, local_sha, confirm=cu.confirmation_phrase(local_sha))
    with pytest.raises(cu.UpdateError):
        cu.apply(local, "deadbeef", confirm="APPLY deadbeef")


def test_dirty_tree_refused(repos):
    _, local, new = repos
    cu.check(local)
    (local / "a.txt").write_text("dirty\n")
    with pytest.raises(cu.UpdateError, match="dirty"):
        cu.apply(local, new, confirm=cu.confirmation_phrase(new))
    assert (local / "a.txt").read_text() == "dirty\n"
    assert not git(local, "tag", "--list", "hermes-pre-apply/*")


def test_rollback_restores_pre_apply_state(repos):
    _, local, new = repos
    cu.check(local)
    head = git(local, "rev-parse", "HEAD")
    tag = cu.apply(local, new, confirm=cu.confirmation_phrase(new))
    with pytest.raises(cu.UpdateError):
        cu.rollback(local, confirm="nope")
    assert cu.rollback(local, confirm=f"ROLLBACK {tag.rsplit('-', 1)[-1]}") == tag
    assert git(local, "rev-parse", "HEAD") == head
    assert (local / "a.txt").read_text() == "1\n"


def test_rollback_without_apply_fails(repos):
    _, local, _ = repos
    with pytest.raises(cu.UpdateError):
        cu.rollback(local, confirm="x")


def test_cli_parser_wired():
    from hermes_cli.subcommands.update import build_update_parser
    ap = argparse.ArgumentParser()
    build_update_parser(ap.add_subparsers(dest="cmd"), cmd_update=lambda a: 0)
    a = ap.parse_args(["update", "apply", "abc1234", "--confirm", "APPLY abc1234"])
    assert a.update_action == "apply" and a.sha == "abc1234"
    with pytest.raises(SystemExit):
        ap.parse_args(["update"])  # bare `hermes update` no longer updates anything
