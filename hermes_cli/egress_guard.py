"""Deny-by-default outbound network guard.

Installed once per process (``install()``) from the run_agent / cli / gateway / ``hermes``
entry points. It wraps the lowest shared layer every Python HTTP stack uses
(requests, httpx, aiohttp, urllib, websockets all end in these):

* ``socket.getaddrinfo``          -- hostname check (before DNS leaves the machine)
* ``socket.socket.connect/connect_ex`` -- IP check (catches IP literals and cached IPs)

A destination not on the allowlist raises ``EgressBlocked(host)`` and one line
``<iso-ts> BLOCKED <host>[:port] pid=<pid>`` (never a payload) is appended to
``<HERMES_HOME>/logs/egress_blocked.log``.

Allowlist sources, merged:
  * built-in: localhost, 127.0.0.0/8, ::1, RFC1918, 100.64.0.0/10 (CGNAT/Tailscale),
    link-local, api.openai.com, api.anthropic.com
  * hosts of user-configured endpoints in config.yaml (``model.base_url``,
    ``custom_providers[*].base_url``, ``providers.*.base_url``) and env
    ``OPENAI_BASE_URL`` / ``LLAMA_CPP_BASE_URL`` / ``OLLAMA_BASE_URL``
  * ``<HERMES_HOME>/egress_allowlist.yaml``: ``allow: [host, *.suffix, CIDR]`` and
    ``deny: [...]``. ``deny`` wins over everything, including built-in defaults.

Exemptions (user-directed, documented): the SSH tool and terminal backends that shell out
to ``ssh``/docker/etc. run as child processes with their own sockets, so this in-process
guard never sees them. Python code that must do user-directed I/O may use
``with egress_exempt():`` (context-local, not inherited by other threads).

Unix-domain sockets are never checked. The file is re-read when its mtime changes, so
``allow``/``deny`` take effect in running processes on their next connection.
"""

from __future__ import annotations

import contextlib
import contextvars
import fnmatch
import ipaddress
import os
import socket
import threading
import time
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

__all__ = [
    "EgressBlocked", "install", "uninstall", "is_installed", "check_host", "is_allowed",
    "egress_exempt", "allowlist_path", "log_path", "list_rules", "allow_host", "deny_host",
    "read_log",
]

DEFAULT_HOSTS = ("localhost", "api.openai.com", "api.anthropic.com")
DEFAULT_NETWORKS = (
    "127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "100.64.0.0/10", "169.254.0.0/16", "fe80::/10", "fc00::/7",
)
_ENDPOINT_ENV = ("OPENAI_BASE_URL", "LLAMA_CPP_BASE_URL", "LLAMACPP_BASE_URL", "OLLAMA_BASE_URL")


class EgressBlocked(OSError):
    """Raised when an outbound connection targets a host not on the allowlist."""

    def __init__(self, host: str):
        self.host = host
        super().__init__(f"egress blocked: {host!r} is not on the allowlist "
                         f"(hermes egress allow {host})")


# --------------------------------------------------------------------------- paths


def _home() -> Path:
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")


def allowlist_path() -> Path:
    return _home() / "egress_allowlist.yaml"


def log_path() -> Path:
    return _home() / "logs" / "egress_blocked.log"


# --------------------------------------------------------------------------- rules


def _norm(host: str) -> str:
    h = str(host).strip().lower().rstrip(".")
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    return h


def _load_yaml(path: Path) -> dict:
    try:
        import hermes_yaml as yaml
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _as_list(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else []


def _host_of(url) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    u = url.strip()
    if "://" not in u:
        u = "//" + u
    try:
        return _norm(urlparse(u).hostname or "") or None
    except ValueError:
        return None


def _configured_endpoint_hosts() -> set[str]:
    hosts: set[str] = set()
    for name in _ENDPOINT_ENV:
        h = _host_of(os.environ.get(name))
        if h:
            hosts.add(h)
    cfg = _load_yaml(_home() / "config.yaml")
    model = cfg.get("model")
    if isinstance(model, dict):
        h = _host_of(model.get("base_url"))
        if h:
            hosts.add(h)
    cp = cfg.get("custom_providers")
    entries: Iterable = cp.values() if isinstance(cp, dict) else (cp if isinstance(cp, list) else [])
    for e in entries:
        if isinstance(e, dict):
            h = _host_of(e.get("base_url") or e.get("api"))
            if h:
                hosts.add(h)
    prov = cfg.get("providers")
    if isinstance(prov, dict):
        for e in prov.values():
            if isinstance(e, dict):
                h = _host_of(e.get("base_url") or e.get("api"))
                if h:
                    hosts.add(h)
    return hosts


class _Rules:
    def __init__(self):
        self.lock = threading.Lock()
        self.stamp = None
        self.allow: list[str] = []
        self.deny: list[str] = []
        self.cfg_hosts: set[str] = set()
        self.cfg_stamp = None

    def refresh(self) -> None:
        p = allowlist_path()
        c = _home() / "config.yaml"
        try:
            st = p.stat()
            stamp = (str(p), st.st_mtime_ns, st.st_ino, st.st_size)
        except OSError:
            stamp = (str(p), None)
        try:
            cst = c.stat()
            cstamp = (str(c), cst.st_mtime_ns, cst.st_size, tuple(os.environ.get(n) for n in _ENDPOINT_ENV))
        except OSError:
            cstamp = (str(c), None, tuple(os.environ.get(n) for n in _ENDPOINT_ENV))
        with self.lock:
            if stamp != self.stamp:
                data = _load_yaml(p)
                self.allow = [_norm(x) for x in _as_list(data.get("allow"))]
                self.deny = [_norm(x) for x in _as_list(data.get("deny"))]
                self.stamp = stamp
            if cstamp != self.cfg_stamp:
                self.cfg_hosts = _configured_endpoint_hosts()
                self.cfg_stamp = cstamp


_rules = _Rules()
_exempt: contextvars.ContextVar[bool] = contextvars.ContextVar("egress_exempt", default=False)
_resolved_ok: dict[str, str] = {}  # ip -> hostname it was resolved from (allowed lookups)
_installed = False
_orig: dict = {}   # call-through targets
_saved: dict = {}  # true originals, restored by uninstall()
_log_lock = threading.Lock()


@contextlib.contextmanager
def egress_exempt():
    """Skip the guard for user-directed I/O made by the current context."""
    tok = _exempt.set(True)
    try:
        yield
    finally:
        _exempt.reset(tok)


def _ip(host: str):
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None


def _match(host: str, patterns: Iterable[str]) -> bool:
    ip = _ip(host)
    for pat in patterns:
        if not pat:
            continue
        if "/" in pat:
            try:
                if ip is not None and ip in ipaddress.ip_network(pat, strict=False):
                    return True
            except ValueError:
                pass
            continue
        if pat == host or (("*" in pat or "?" in pat) and fnmatch.fnmatchcase(host, pat)):
            return True
        if pat.startswith("*.") and host == pat[2:]:
            return True
    return False


def is_allowed(host: str) -> bool:
    host = _norm(host)
    if not host:
        return False
    _rules.refresh()
    if _match(host, _rules.deny):
        return False
    if _match(host, _rules.allow) or host in _rules.cfg_hosts:
        return True
    if host in DEFAULT_HOSTS or host.endswith(".localhost"):
        return True
    ip = _ip(host)
    if ip is not None:
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return any(ip in ipaddress.ip_network(n) for n in DEFAULT_NETWORKS)
    return False


def _log_block(target: str) -> None:
    try:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} BLOCKED {target} pid={os.getpid()}\n"
        with _log_lock, open(p, "a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        pass  # logging must never mask the block itself


def check_host(host, port=None) -> None:
    """Raise EgressBlocked unless ``host`` is allowed (and log the attempt)."""
    if _exempt.get():
        return
    if isinstance(host, bytes):
        host = host.decode("idna", "ignore")
    if host is None or host == "":
        return  # wildcard/passive bind, no outbound
    h = _norm(host)
    if is_allowed(h):
        return
    _log_block(f"{h}:{port}" if port not in (None, "") else h)
    raise EgressBlocked(h)


# --------------------------------------------------------------------------- hooks


def _guarded_getaddrinfo(host, port, *args, **kwargs):
    check_host(host, port)
    result = _orig["getaddrinfo"](host, port, *args, **kwargs)
    if host and not _exempt.get():
        h = _norm(host if isinstance(host, str) else host.decode("idna", "ignore"))
        if _ip(h) is None:
            for item in result:
                _resolved_ok[item[4][0]] = h
    return result


def _check_addr(sock, address) -> None:
    if _exempt.get() or getattr(sock, "family", None) not in (socket.AF_INET, socket.AF_INET6):
        return
    if not isinstance(address, tuple) or not address:
        return
    ip = _norm(address[0])
    # An IP obtained from an allowed hostname lookup is allowed -- unless that name was denied since.
    src = _resolved_ok.get(ip)
    if src is not None and is_allowed(src):
        return
    check_host(ip, address[1] if len(address) > 1 else None)


def _guarded_connect(self, address):
    _check_addr(self, address)
    return _orig["connect"](self, address)


def _guarded_connect_ex(self, address):
    _check_addr(self, address)
    return _orig["connect_ex"](self, address)


def install() -> bool:
    """Install the guard process-wide (idempotent). Returns True if newly installed."""
    global _installed
    if _installed:
        return False
    _saved.update(getaddrinfo=socket.getaddrinfo, connect=socket.socket.connect,
                  connect_ex=socket.socket.connect_ex)
    _orig.update(_saved)
    socket.getaddrinfo = _guarded_getaddrinfo
    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex
    _installed = True
    return True


def uninstall() -> None:
    global _installed
    if not _installed:
        return
    socket.getaddrinfo = _saved["getaddrinfo"]
    socket.socket.connect = _saved["connect"]
    socket.socket.connect_ex = _saved["connect_ex"]
    _resolved_ok.clear()
    _installed = False


def is_installed() -> bool:
    return _installed


# --------------------------------------------------------------------------- CLI helpers


def _write_rules(allow: list[str], deny: list[str]) -> None:
    import hermes_yaml as yaml
    p = allowlist_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump({"allow": sorted(set(allow)), "deny": sorted(set(deny))},
                                  sort_keys=False), encoding="utf-8")
    os.replace(tmp, p)
    _rules.stamp = None  # coarse mtimes can hide two writes in one tick; force re-read


def _user_rules() -> tuple[list[str], list[str]]:
    data = _load_yaml(allowlist_path())
    return [_norm(x) for x in _as_list(data.get("allow"))], [_norm(x) for x in _as_list(data.get("deny"))]


def allow_host(host: str) -> None:
    host = _norm(host)
    allow, deny = _user_rules()
    deny = [d for d in deny if d != host]
    _write_rules(allow + [host], deny)


def deny_host(host: str) -> None:
    host = _norm(host)
    allow, deny = _user_rules()
    allow = [a for a in allow if a != host]
    _write_rules(allow, deny + [host])


def list_rules() -> dict:
    allow, deny = _user_rules()
    return {
        "default_hosts": list(DEFAULT_HOSTS),
        "default_networks": list(DEFAULT_NETWORKS),
        "configured_endpoints": sorted(_configured_endpoint_hosts()),
        "allow": sorted(set(allow)),
        "deny": sorted(set(deny)),
    }


def read_log(lines: int = 50) -> list[str]:
    try:
        return log_path().read_text(encoding="utf-8").splitlines()[-lines:]
    except FileNotFoundError:
        return []


def cmd_egress_guard(args) -> int:
    action = args.egress_command
    if action == "list":
        r = list_rules()
        print(f"allowlist file: {allowlist_path()}")
        for key, label in (("default_hosts", "default hosts"), ("default_networks", "default networks"),
                           ("configured_endpoints", "configured endpoints"),
                           ("allow", "user allow"), ("deny", "user deny")):
            print(f"{label}: {', '.join(r[key]) or '-'}")
    elif action == "allow":
        allow_host(args.host)
        print(f"allowed {_norm(args.host)}")
    elif action == "deny":
        deny_host(args.host)
        print(f"denied {_norm(args.host)}")
    elif action == "log":
        out = read_log(args.lines)
        print("\n".join(out) if out else f"(no blocked attempts; {log_path()})")
    return 0
