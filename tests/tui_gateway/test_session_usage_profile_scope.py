"""``session.usage`` fetches Nous credits in the session's profile scope once the process multiplexes (#141859).

The credits fetch reads the Portal override and auth. Unscoped, a secondary profile's session read the
launch profile's (or hit ``UnscopedSecretError``, swallowed fail-open, so the fetch fell back to defaults).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from tui_gateway import launch_profile_policy as lpp
from tui_gateway import server

LAUNCH_PORTAL = "https://launch-portal.example.invalid"
B_PORTAL = "https://b-portal.example.invalid"


@pytest.fixture
def two_homes(tmp_path, monkeypatch):
    """Launch home (root) + secondary ``profiles/b``, each with its own Portal override, multiplexing on."""
    root = tmp_path / "hermes_home"
    b = root / "profiles" / "b"
    b.mkdir(parents=True)
    (root / ".env").write_text(f"HERMES_PORTAL_BASE_URL={LAUNCH_PORTAL}\n", encoding="utf-8")
    (b / ".env").write_text(f"HERMES_PORTAL_BASE_URL={B_PORTAL}\n", encoding="utf-8")
    for home, token in ((root, "tok-launch"), (b, "tok-b")):
        (home / "config.yaml").write_text("{}\n", encoding="utf-8")
        (home / "auth.json").write_text(
            json.dumps({"version": 1, "providers": {"nous": {"access_token": token}}}), encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("HERMES_PORTAL_BASE_URL", LAUNCH_PORTAL)  # the launch process loaded its own .env
    monkeypatch.setattr(server, "_hermes_home", root)
    monkeypatch.setattr(server, "_served_profile_homes", set())
    monkeypatch.setattr(lpp, "_snapshot", None)
    from agent import secret_scope
    monkeypatch.setattr(secret_scope, "_MULTIPLEX_ACTIVE", False)
    server._cfg_cache = server._cfg_mtime = server._cfg_path = None
    lpp.activate_multi_profile_hosting()
    return root, b


def _session(profile_home):
    return {"agent": None, "session_key": "sess", "profile_home": profile_home,
            "history": [], "history_lock": threading.Lock()}


