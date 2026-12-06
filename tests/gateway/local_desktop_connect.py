"""Shared connection helper for gateway session tests (extracted from the removed welcome-trial identity tests)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import pytest
from persistence_assembly import store_location
from tests.fixtures.storage_holder import policy_key, raw_holder
from tests.waiting import async_wait_until


class _Transport:
    def __init__(self, identity):
        self.frames = []
        self.auth_identity = identity
        self.desktop_local = False

    def write(self, frame):
        self.frames.append(frame)
        return True

    def close(self):
        pass


async def _connect(tmp_path, monkeypatch, *, native=True, config=None):
    from gateway.config import GatewayConfig
    from gateway.session import SessionStore
    from gateway.session_authority import initialize_session_authority
    from gateway.session_controls import AuthorityConnection
    from tui_gateway import server

    home = tmp_path / ".hermes"
    home.mkdir()
    if config:
        (home / "config.yaml").write_text(config, encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(server, "_hermes_home", str(home))
    monkeypatch.setattr(server, "_db", None)
    monkeypatch.setattr("gateway.run._hermes_home", home)
    for name in ("HERMES_DESKTOP", "HERMES_DASHBOARD_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    store = SessionStore(home / "sessions", GatewayConfig())
    runner = SimpleNamespace(_session_db=store.persistence, session_store=store, _draining=False, adapters={},
                             _evict_cached_agent=lambda route: None, _cached_agent_for=lambda route: None,
                             _peek_session_state=lambda key: None)
    runner._adapter_for_source = lambda source: runner.adapters.get(source.platform)
    authority = await initialize_session_authority(runner, profile_id=str(home), instance_id="owner")
    identity: dict = {"user_id": "uid:1", "provider": "local", "profile_id": str(home), "instance_id": "owner"}
    if native:
        identity["native_bootstrap"] = True
    transport = _Transport(identity)
    connection = AuthorityConnection(authority, transport, identity, operator=True)
    from gateway.session_local_migration import bind_native_transport
    bind_native_transport(authority, connection.actor, identity)
    return SimpleNamespace(authority=authority, connection=connection, transport=transport, runner=runner, home=home)
