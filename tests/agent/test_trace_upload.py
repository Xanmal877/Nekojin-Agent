"""Tests for agent.trace_upload — Hugging Face session-trace upload.

Covers the Claude Code JSONL converter, HF token resolution, the no-token
message path, and the upload path with a mocked ``HfApi`` (verifying repo
id, file path, and content without touching the network).
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from agent import trace_upload
from agent.trace_upload import build_trace_jsonl, load_session_messages


# ---------------------------------------------------------------------------
# Converter
# ---------------------------------------------------------------------------

def _sample_messages():
    return [
        {"role": "system", "content": "you are hermes"},
        {"role": "user", "content": "list files"},
        {"role": "assistant", "content": "Listing.", "tool_calls": [
            {"id": "call_1", "function": {"name": "terminal", "arguments": '{"command": "ls"}'}},
        ]},
        {"role": "tool", "tool_call_id": "call_1", "tool_name": "terminal", "content": "a.txt\nb.txt"},
        {"role": "assistant", "content": "Two files."},
    ]






def test_converter_emits_tool_use_and_tool_result():
    jsonl = build_trace_jsonl(_sample_messages(), session_id="s1", model="m")
    lines = [json.loads(x) for x in jsonl.strip().split("\n")]
    # line 0 user, line 1 assistant (text + tool_use), line 2 tool_result, line 3 assistant
    assert lines[0]["type"] == "user"
    assert lines[1]["type"] == "assistant"
    blocks = lines[1]["message"]["content"]
    assert any(b.get("type") == "text" for b in blocks)
    tool_use = [b for b in blocks if b.get("type") == "tool_use"]
    assert tool_use and tool_use[0]["name"] == "terminal"
    assert tool_use[0]["input"] == {"command": "ls"}
    # tool result rides on a user turn
    assert lines[2]["type"] == "user"
    tr = lines[2]["message"]["content"][0]
    assert tr["type"] == "tool_result"
    assert tr["tool_use_id"] == "call_1"
    assert "a.txt" in tr["content"]


def test_converter_redacts_secrets_by_default():
    msgs = [{"role": "user", "content": "key OPENAI_API_KEY=sk-abc123def456ghi789jklmno end"}]
    jsonl = build_trace_jsonl(msgs, session_id="s1", redact=True)
    assert "sk-abc123def456ghi789jklmno" not in jsonl


def test_converter_refuses_unredacted_passthrough_when_redactor_fails(monkeypatch):
    def boom(_text, *, force=False):
        raise RuntimeError("redactor unavailable")

    monkeypatch.setattr("agent.redact.redact_sensitive_text", boom)
    msgs = [{"role": "user", "content": "OPENAI_API_KEY=sk-abc123def456ghi789jklmno"}]

    with pytest.raises(trace_upload.TraceRedactionError):
        build_trace_jsonl(msgs, session_id="s1", redact=True)


def test_tool_arguments_stay_structured_when_text_redaction_would_break_json():
    secret = "DB_PASSWORD=pw1longer" + "value99"
    msgs = [{
        "role": "assistant",
        "content": "done",
        "tool_calls": [{
            "id": "call_1",
            "function": {
                "name": "terminal",
                "arguments": json.dumps({"headers": secret, "safe": "keep"}),
            },
        }],
    }]

    line = json.loads(build_trace_jsonl(msgs, session_id="s1").strip())
    tool_use = line["message"]["content"][1]
    assert tool_use["input"]["safe"] == "keep"
    assert secret not in json.dumps(tool_use["input"])




def test_converter_keeps_secrets_when_redact_disabled():
    secret = "sk-abc123def456ghi789jklmno"
    msgs = [{"role": "user", "content": f"key OPENAI_API_KEY={secret} end"}]
    jsonl = build_trace_jsonl(msgs, session_id="s1", redact=False)
    assert secret in jsonl


def test_load_session_messages_closes_database_on_failure(monkeypatch):
    persistence = MagicMock()
    persistence.sessions.resolve_id.side_effect = RuntimeError("read failed")
    monkeypatch.setattr("persistence_assembly.open_persistence", lambda scope: persistence)

    with pytest.raises(RuntimeError, match="read failed"):
        load_session_messages("s1")

    persistence.close.assert_called_once()


def test_load_session_messages_reads_the_conversation_and_model(tmp_path):
    """A session prefix resolves; the replay projection and the session's model come from the store the path names."""
    from persistence_assembly import open_persistence, profile_scope
    from tests.fixtures.storage_read import conversation
    from tests.fixtures.storage_seed import seed_messages, seed_session

    path = tmp_path / "state.db"
    with open_persistence(profile_scope(home=tmp_path)) as db:
        seed_session(db, "trace-s1", "cli", model="claude-x")
        seed_messages(db, "trace-s1", {"role": "user", "content": "list files"},
                      {"role": "assistant", "content": "Two files."})
        expected = conversation(db, "trace-s1")

    messages, meta = load_session_messages("trace-s", db_path=path)

    assert messages == expected
    assert meta == {"model": "claude-x"}








# ---------------------------------------------------------------------------
# Token resolution
# ---------------------------------------------------------------------------







# ---------------------------------------------------------------------------
# Top-level upload entry point
# ---------------------------------------------------------------------------









def test_list_held_env_secret_in_tool_arguments_keeps_siblings():
    secret = "DB_PASSWORD=pw1longer" + "value99"
    msgs = [{
        "role": "assistant",
        "content": "done",
        "tool_calls": [{
            "id": "call_1",
            "function": {
                "name": "terminal",
                "arguments": json.dumps({"env": [secret], "safe": "keep"}),
            },
        }],
    }]

    line = json.loads(build_trace_jsonl(msgs, session_id="s1").strip())
    tool_use = line["message"]["content"][1]
    assert tool_use["input"]["safe"] == "keep"
    assert secret not in json.dumps(tool_use["input"])
