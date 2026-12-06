"""The classic CLI is main's HermesCLI again: `hermes` / `hermes chat` (interactive and -q) reach
``cli.main``; only stream-json and the safe-mode bypass keep the gateway transport client."""
import argparse
import sys
import types

import pytest


def _args(**kw):
    base = dict(command="chat", query=None, model=None, provider=None, toolsets=None, skills=None,
                verbose=None, quiet=False, image=None, resume=None, worktree=False, checkpoints=False,
                pass_session_id=False, max_turns=None, output_format="text", tui=False, cli=True,
                safe_mode=False, ignore_user_config=False, continue_last=None, yolo=False,
                ignore_rules=False, source=None, query_file=None, oneshot_exit=False, compact=False,
                run_budget=None, reasoning=None, accept_hooks=False)
    base.update(kw)
    return argparse.Namespace(**base)




def test_interactive_chat_runs_main_hermes_cli(routed):
    m, calls = routed
    m.cmd_chat(_args())
    assert "cli_main" in calls and "gateway" not in calls


def test_query_runs_main_hermes_cli(routed):
    m, calls = routed
    m.cmd_chat(_args(query="hello"))
    assert calls["cli_main"]["query"] == "hello" and "gateway" not in calls
