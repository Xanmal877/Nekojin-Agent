"""Credential-pool recovery for an auth failure (401/403) on the dispatched credential.

An auth failure gets a capped number of same-entry refreshes per episode; a dead grant (refresh
rejected) fails fast through rotation, and so does an entitlement 403.

:func:`refresh_after_401` is the one-shot per-provider refresh of the credential in hand after a 401,
shared by the turn loop and the prompt-cache keep-alive: it decides and refreshes, and hands the
user-facing lines back instead of printing them, because the keep-alive runs on a timer thread
between turns where nothing may print into the chat.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional

from agent.error_classifier import FailoverReason

# Cap same-entry OAuth refreshes on a persistent auth failure, else a single-entry pool re-mints forever.
_MAX_AUTH_REFRESH_ATTEMPTS = 2
# A 401 this long after the episode's last one starts a new episode (one more refresh allowed):
# hour-long turns must still recover from a key revoked later in the same turn.
_EPISODE_IDLE_S = 120.0


@dataclass(frozen=True)
class AuthRefresh:
    """What :func:`refresh_after_401` did. ``refreshed``: a new credential is live, retry the request.
    ``notes``: what the turn loop tells the user, in order, as ``(kind, text)``; kinds are ``status``
    (buffered retry status), ``print`` and ``anthropic_401`` (the provider's diagnostics)."""

    refreshed: bool
    notes: tuple[tuple[str, str], ...] = ()


def key_was_judged(classified: Any) -> bool:
    """Whether a rejected request's classified error judged the credential at all: a 401 relaying a
    connect failure is classified ``timeout`` (the proxy never reached its upstream, #154682), so no
    refresh is due for it."""
    return classified.reason is not FailoverReason.timeout


def refresh_after_401(agent: Any, api_error: Exception, retry: Any, status_code: Optional[int]) -> AuthRefresh:
    """Per-provider one-shot credential refresh on a 401 (codex/xai, vertex, a profile's
    ``refresh_runtime_credentials``, anthropic) and xAI's stale-token 403. ``retry`` is the attempt's
    ``TurnRetryState``: each provider's guard fires once per attempt. Runs under the agent's
    credential-refresh lock."""
    from agent.client_lifecycle import credential_refresh_lock
    from agent.turn_recovery_codex import _is_xai_bad_credentials_403

    if status_code != 401 and not _is_xai_bad_credentials_403(agent.provider, status_code, api_error):
        return AuthRefresh(False)
    with credential_refresh_lock(agent):
        return _refresh_after_401(agent, retry, status_code)


def _refresh_after_401(agent: Any, retry: Any, status_code: Optional[int]) -> AuthRefresh:
    from agent.conversation_loop import _credential_refresh_profile

    notes: list[tuple[str, str]] = []
    if (agent.api_mode == "codex_responses" and agent.provider in {"openai-codex", "xai-oauth"}
            and not retry.codex_auth_retry_attempted):
        retry.codex_auth_retry_attempted = True
        if agent._try_refresh_codex_client_credentials(force=True):
            label = "xAI OAuth" if agent.provider == "xai-oauth" else "Codex"
            return AuthRefresh(True, (("status", f"🔐 {label} auth refreshed after {status_code}. Retrying request..."),))
    if agent.api_mode == "chat_completions" and agent.provider == "vertex" and not retry.vertex_auth_retry_attempted:
        retry.vertex_auth_retry_attempted = True
        if agent._try_refresh_vertex_client_credentials():
            return AuthRefresh(True, (("status", "🔐 Vertex AI token refreshed after 401. Retrying request..."),))
    if not retry.provider_auth_refresh_attempted and (profile := _credential_refresh_profile(agent)) is not None:
        retry.provider_auth_refresh_attempted = True
        if agent._try_refresh_provider_runtime_credentials(reason="unauthorized"):
            from agent.provider_route_hooks import ask_on_error_path
            notice = ask_on_error_path(profile, "credential_refresh_notice", "", reason="unauthorized") or (
                f"{profile.display_name or profile.name} credentials refreshed after 401. Retrying request...")
            return AuthRefresh(True, (*notes, ("status", "🔐 " + notice)))
    if (agent.api_mode == "anthropic_messages" and hasattr(agent, "_anthropic_api_key")
            and not retry.anthropic_auth_retry_attempted):
        retry.anthropic_auth_retry_attempted = True
        if agent._try_refresh_anthropic_client_credentials() or agent._refresh_anthropic_after_401():
            return AuthRefresh(True, (*notes, ("print", "🔐 Anthropic credentials refreshed after 401. Retrying request...")))
        notes.append(("anthropic_401", ""))
    return AuthRefresh(False, tuple(notes))


def _ra():
    import run_agent
    return run_agent


def _episode(agent: Any, provider: str, entry_id: Optional[str]) -> dict[str, Any]:
    """Per-turn auth-failure state for one pool entry (the turn loop resets the map)."""
    if getattr(agent, "_auth_pool_refresh_counts", None) is None:
        agent._auth_pool_refresh_counts = {}
    now = time.monotonic()
    episode = agent._auth_pool_refresh_counts.get((provider, entry_id))
    if episode is None or now - episode["last"] > _EPISODE_IDLE_S:
        episode: dict[str, Any] = {"refreshes": 0, "waits": 0}
        agent._auth_pool_refresh_counts[(provider, entry_id)] = episode
    episode["last"] = now
    return episode


def end_auth_episodes(agent: Any) -> None:
    """A served response proves the credential authenticates, so the next 401 starts a fresh episode."""
    agent._auth_pool_refresh_counts = {}


def _entry_for(pool: Any, credential_id: Optional[str], api_key_hint: Optional[str]) -> Any:
    entries = pool.entries()
    if credential_id:
        found = next((e for e in entries if e.id == credential_id), None)
        if found is not None:
            return found
    return next((e for e in entries if api_key_hint and e.runtime_api_key == api_key_hint), None)


def recover_auth_failure(agent, pool, *, status_code, has_retried_429, error_context, api_key_hint,
                         credential_id, rotate_and_swap):
    from agent.agent_runtime_helpers import _is_entitlement_403
    log = _ra().logger
    if _is_entitlement_403(agent, status_code, error_context):
        log.info(
            "Credential %s — entitlement-shaped 403 from %s; "
            "skipping pool refresh (account lacks subscription, "
            "not a transient auth failure).", status_code if status_code is not None else "auth",
            agent.provider or "provider",
        )
        return False, has_retried_429
    provider = agent.provider
    failed = pool._identify_failed_entry(credential_id, api_key_hint)
    entry_id = getattr(failed, "id", None)
    # At the cap the pool may still adopt a bearer a peer rotated, but it never POSTs again.
    target = entry_id or credential_id
    capped = bool(target) and _episode(agent, provider, target)["refreshes"] >= _MAX_AUTH_REFRESH_ATTEMPTS
    # Refresh the entry that supplied the failing key, not current(): refreshing a healthy entry
    # burns its single-use refresh token for a failure it never had.
    refresh_kwargs = {"api_key_hint": api_key_hint}
    if entry_id or credential_id:
        refresh_kwargs["credential_id"] = entry_id or credential_id
    if capped:
        refresh_kwargs["allow_post"] = False
    refreshed = pool.try_refresh_matching(**refresh_kwargs)
    if refreshed is None:
        if capped:
            log.warning(
                "Credential auth failure persists after %s refreshes for pool entry %s — "
                "rotating to another entry, or allowing fallback to activate.",
                _MAX_AUTH_REFRESH_ATTEMPTS, entry_id or credential_id)
        label = "auth persists after refresh" if capped else "auth refresh failed"
        # Bench the capped row with the provider's reason; a row already DEAD stays DEAD.
        return (True, False) if rotate_and_swap(401, label, bench=capped) else (False, has_retried_429)
    refreshed_id = getattr(refreshed, "id", None)
    if refreshed_id is not None:
        state = _episode(agent, provider, refreshed_id)
        state["refreshes"] += 1
        if not target and state["refreshes"] > _MAX_AUTH_REFRESH_ATTEMPTS:
            return False, has_retried_429
    log.info("Credential auth failure — refreshed pool entry %s", refreshed_id or "?")
    if agent._swap_credential(refreshed) is False:
        return False, has_retried_429
    return True, has_retried_429
