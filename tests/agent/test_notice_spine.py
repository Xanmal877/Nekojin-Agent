"""Regression tests for the notice-spine (AgentNotice + emitter callbacks).

Covers:
  A. _emit_notice / _emit_notice_clear emitter behaviour (bare AIAgent via
     object.__new__ — same pattern as test_steer.py and test_file_mutation_verifier.py).
  B. Constructor / init_agent signature threading.
  C. TUI _agent_cbs notice binding — mirrors the status_callback tests already
     in tests/tui_gateway/test_tui_gateway_server.py.
"""
from __future__ import annotations

from unittest.mock import patch


from run_agent import AIAgent


# ── A. Emitter behaviour ─────────────────────────────────────────────────────


def _bare_agent() -> AIAgent:
    """Build an AIAgent without running __init__ (no heavy init required).

    Only the two callback slots used by _emit_notice / _emit_notice_clear are
    installed — mirrors the pattern in test_steer.py.
    """
    agent = object.__new__(AIAgent)
    agent.notice_callback = None
    agent.notice_clear_callback = None
    return agent









# ── B. Constructor / init_agent signature threading ─────────────────────────







# ── C. TUI _agent_cbs binding ────────────────────────────────────────────────


