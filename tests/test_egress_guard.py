"""Deny-by-default outbound guard (hermes_cli/egress_guard.py)."""

import socket

import pytest

from hermes_cli import egress_guard as eg


@pytest.fixture(autouse=True)
def guard(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for name in eg._ENDPOINT_ENV:
        monkeypatch.delenv(name, raising=False)
    eg._rules.stamp = eg._rules.cfg_stamp = None
    eg.uninstall()
    eg.install()
    yield tmp_path
    eg.uninstall()
    eg._rules.stamp = eg._rules.cfg_stamp = None


def _fake_dns(monkeypatch, ip="93.184.216.34"):
    def fake(host, port, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]
    monkeypatch.setitem(eg._orig, "getaddrinfo", fake)


def test_allowed_default_hosts_pass(monkeypatch):
    _fake_dns(monkeypatch)
    for host in ("api.openai.com", "api.anthropic.com", "localhost"):
        assert socket.getaddrinfo(host, 443)


def test_unlisted_host_blocked_before_dns(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("DNS must not be reached for a blocked host")
    monkeypatch.setitem(eg._orig, "getaddrinfo", boom)
    with pytest.raises(eg.EgressBlocked) as exc:
        socket.getaddrinfo("telemetry.example.com", 443)
    assert exc.value.host == "telemetry.example.com"


def test_unlisted_ip_literal_blocked_on_connect():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(eg.EgressBlocked) as exc:
            s.connect(("8.8.8.8", 53))
        assert exc.value.host == "8.8.8.8"
        with pytest.raises(eg.EgressBlocked):
            s.connect_ex(("8.8.4.4", 53))
    finally:
        s.close()


@pytest.mark.parametrize("host", [
    "localhost", "127.0.0.1", "127.9.9.9", "::1", "10.1.2.3", "172.16.0.5", "172.31.255.1",
    "192.168.1.20", "100.64.0.1", "100.127.255.254",
])
def test_local_and_private_allowed(host):
    assert eg.is_allowed(host)


@pytest.mark.parametrize("host", ["172.32.0.1", "100.128.0.1", "11.0.0.1", "example.com", ""])
def test_just_outside_private_ranges_blocked(host):
    assert not eg.is_allowed(host)


def test_real_localhost_connection_works():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    try:
        cli = socket.create_connection(("127.0.0.1", srv.getsockname()[1]), timeout=5)
        cli.close()
    finally:
        srv.close()


def test_block_is_logged_without_payload(guard):
    with pytest.raises(eg.EgressBlocked):
        socket.getaddrinfo("evil.example.net", 8443)
    text = (guard / "logs" / "egress_blocked.log").read_text()
    assert "BLOCKED evil.example.net:8443" in text
    assert eg.read_log() == text.splitlines()


def test_allow_then_deny_take_effect_live(monkeypatch, guard):
    _fake_dns(monkeypatch)
    with pytest.raises(eg.EgressBlocked):
        socket.getaddrinfo("my.service.test", 443)
    eg.allow_host("my.service.test")
    assert socket.getaddrinfo("my.service.test", 443)
    assert "my.service.test" in eg.list_rules()["allow"]
    eg.deny_host("my.service.test")
    with pytest.raises(eg.EgressBlocked):
        socket.getaddrinfo("my.service.test", 443)
    assert "my.service.test" in eg.list_rules()["deny"]
    assert "my.service.test" not in eg.list_rules()["allow"]


def test_deny_overrides_default_and_wildcard_allow():
    eg.deny_host("api.openai.com")
    assert not eg.is_allowed("api.openai.com")
    eg.allow_host("*.corp.example")
    assert eg.is_allowed("a.corp.example") and not eg.is_allowed("corp.example.evil.com")


def test_resolved_ip_of_allowed_host_may_connect(monkeypatch):
    _fake_dns(monkeypatch, "93.184.216.34")
    socket.getaddrinfo("api.openai.com", 443)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        eg._check_addr(s, ("93.184.216.34", 443))  # no raise
        eg.deny_host("api.openai.com")
        with pytest.raises(eg.EgressBlocked):
            eg._check_addr(s, ("93.184.216.34", 443))
    finally:
        s.close()


def test_configured_custom_endpoint_host_allowed(guard):
    (guard / "config.yaml").write_text(
        "model:\n  base_url: https://llm.myhost.example:8080/v1\n"
        "custom_providers:\n  - name: x\n    base_url: http://gpu.box.example/v1\n")
    assert eg.is_allowed("llm.myhost.example")
    assert eg.is_allowed("gpu.box.example")
    assert not eg.is_allowed("other.example")


def test_endpoint_env_var_host_allowed(monkeypatch):
    monkeypatch.setenv("LLAMA_CPP_BASE_URL", "http://llama.lan.example:8080")
    assert eg.is_allowed("llama.lan.example")


def test_exempt_context_skips_guard():
    with eg.egress_exempt():
        eg.check_host("not-listed.example")
    with pytest.raises(eg.EgressBlocked):
        eg.check_host("not-listed.example")


def test_install_idempotent_and_uninstall_restores():
    assert eg.install() is False
    eg.uninstall()
    assert socket.getaddrinfo is eg._saved["getaddrinfo"]
    assert eg.install() is True
