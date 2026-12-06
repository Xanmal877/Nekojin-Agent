"""Upload a Hermes session transcript to Hugging Face as an agent trace, re-emitted in the **Claude Code
JSONL** shape the HF Agent Trace Viewer auto-detects (https://huggingface.co/docs/hub/agent-traces).
Deterministic, zero LLM turns. Private by default: traces can carry prompts, tool output, local paths and
secrets, so the dataset is created private and every text body passes the secret redactor (``force=True``)
unless ``redact=False``. Local export only: :func:`build_trace_jsonl` renders the JSONL.""" 

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone, UTC
from typing import Any, Dict, List, Optional, Tuple

from hermes_platform.resolver.git import inspect_git

logger = logging.getLogger(__name__)

DEFAULT_DATASET_NAME = "hermes-traces"
_HERMES_VERSION = "hermes-agent"
_REDACTION_BLOCKED_MESSAGE = (
    "Trace upload blocked: secret redaction failed, so the transcript may "
    "still contain credentials or other sensitive data. Fix the redactor or "
    "rerun with --no-redact only after manually reviewing the transcript."
)


class TraceRedactionError(RuntimeError):
    """Raised when a trace cannot be safely redacted before export."""


# --- Conversion: Hermes OpenAI-format messages -> Claude Code JSONL ---

def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _redact(text: Any, enabled: bool) -> Any:
    """Redact a string body when enabled (``force=True``: an upload scrubs even if log redaction is off)."""
    if not enabled or not isinstance(text, str) or not text:
        return text
    try:
        from agent.redact import redact_sensitive_text
        return redact_sensitive_text(text, force=True)
    except Exception as exc:
        logger.warning("Trace upload redaction failed; refusing upload", exc_info=True)
        raise TraceRedactionError(_REDACTION_BLOCKED_MESSAGE) from exc


def _text_block(text: Any, redact: bool) -> dict[str, Any]:
    return {"type": "text", "text": _redact(text, redact)}


def _part_to_block(part: Any, redact: bool) -> dict[str, Any]:
    if not isinstance(part, dict):
        return _text_block(str(part), redact)
    if part.get("type") == "text":
        return _text_block(part.get("text", ""), redact)
    if part.get("type") in ("image_url", "image"):
        return {"type": "text", "text": "[image omitted]"}  # the viewer renders text turns; no base64
    return _text_block(json.dumps(part), redact)


def _content_to_blocks(content: Any, redact: bool) -> list[dict[str, Any]]:
    """Normalize a message ``content`` field into Anthropic content blocks."""
    if isinstance(content, list):
        return [_part_to_block(part, redact) for part in content]
    return [] if content is None else [_text_block(content if isinstance(content, str) else json.dumps(content), redact)]


def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if not isinstance(raw_args, str):
        return raw_args if isinstance(raw_args, dict) else {}
    try:
        return json.loads(raw_args) if raw_args.strip() else {}
    except (json.JSONDecodeError, ValueError):
        return {"_raw": raw_args}


def _tool_calls_to_blocks(tool_calls: Any, redact: bool) -> list[dict[str, Any]]:
    """Convert OpenAI tool_calls into Anthropic ``tool_use`` content blocks."""
    blocks: list[dict[str, Any]] = []
    for tc in tool_calls if isinstance(tool_calls, list) else ():
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") or {}
        parsed = _parse_tool_args(fn.get("arguments"))
        if redact:
            try:
                from agent.redact_structured import redact_structured
                parsed = redact_structured(parsed)
            except Exception as exc:
                logger.warning("Trace upload structured redaction failed; refusing upload", exc_info=True)
                raise TraceRedactionError(_REDACTION_BLOCKED_MESSAGE) from exc
        blocks.append({"type": "tool_use", "id": tc.get("id") or f"toolu_{uuid.uuid4().hex[:16]}",
                       "name": fn.get("name") or tc.get("name") or "tool", "input": parsed})
    return blocks


def _git_branch(cwd: str) -> str:
    if not cwd or not inspect_git(cwd=cwd).usable:
        return ""
    try:
        import subprocess
        r = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3, cwd=cwd,
                           stdin=subprocess.DEVNULL, check=False)
    except Exception:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _assistant_message(msg: dict[str, Any], model: str, redact: bool) -> dict[str, Any]:
    blocks = _content_to_blocks(msg.get("content"), redact) + _tool_calls_to_blocks(msg.get("tool_calls"), redact)
    return {"role": "assistant", "model": model or "unknown", "content": blocks or [{"type": "text", "text": ""}]}


def _tool_result_message(msg: dict[str, Any], model: str, redact: bool) -> dict[str, Any]:
    content = msg.get("content")
    return {"role": "user", "content": [{
        "type": "tool_result", "tool_use_id": msg.get("tool_call_id") or msg.get("tool_name") or "tool",
        "content": _redact(content if isinstance(content, str) else json.dumps(content), redact),
    }]}


def _user_message(msg: dict[str, Any], model: str, redact: bool) -> dict[str, Any]:
    content = msg.get("content")
    return {"role": "user", "content": _redact(content, redact) if isinstance(content, str) else _content_to_blocks(content, redact)}


# role -> (Claude Code line type, message builder). Unknown roles render as user.
_ROLE_RENDERERS: dict[Any, tuple[str, Any]] = {"assistant": ("assistant", _assistant_message), "tool": ("user", _tool_result_message)}


def build_trace_jsonl(messages: list[dict[str, Any]], *, session_id: str, model: str = "", cwd: str = "", redact: bool = True) -> str:
    """One JSONL line per non-system message: ``user``/``tool`` -> type user (tool results ride on user turns as
    ``tool_result`` keyed by ``tool_call_id``), ``assistant`` -> text + ``tool_use`` blocks; turns link via ``parentUuid``."""
    lines: list[str] = []
    parent: Optional[str] = None
    base_ts = _now_iso()
    git_branch = _git_branch(cwd)
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            continue
        turn_uuid = str(uuid.uuid4())
        line_type, render = _ROLE_RENDERERS.get(role, ("user", _user_message))
        entry = {  # key order is the wire order
            "parentUuid": parent, "isSidechain": False, "userType": "external", "cwd": cwd or os.getcwd(),
            "sessionId": session_id, "version": _HERMES_VERSION, "gitBranch": git_branch, "uuid": turn_uuid,
            "timestamp": base_ts, "type": line_type, "message": render(msg, model, redact),
        }
        lines.append(json.dumps(entry, ensure_ascii=False))
        parent = turn_uuid
    return "\n".join(lines) + ("\n" if lines else "")


def load_session_messages(session_id: str, db_path=None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """``(messages, meta)`` from the session store; ``meta`` carries the session's ``model`` and is ``{}`` when the
    session row is missing (a live, untitled session may still have messages)."""
    from pathlib import Path

    from persistence_assembly import open_persistence, profile_scope

    persistence = open_persistence(profile_scope(home=Path(db_path).parent) if db_path else profile_scope())
    try:
        resolved = persistence.sessions.resolve_id(session_id) or session_id
        record = persistence.sessions.get(resolved)
        messages = [m.as_openai_message() for m in persistence.messages.read_conversation(resolved)]
        return messages, {"model": record.model} if record is not None else {}
    finally:
        persistence.close()
