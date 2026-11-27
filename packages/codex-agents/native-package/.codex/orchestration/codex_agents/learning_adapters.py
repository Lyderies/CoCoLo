"""Privacy-preserving normalizers for documented Codex telemetry surfaces."""

from __future__ import annotations

from .installed_catalogue import provider_adapter
import sys

from .installed_catalogue import CatalogueSet

import json
import time as time
from pathlib import Path
from typing import Any

from .contracts import ContractError
from .learning_contracts import (
    COVERAGE_CLASSES,
    external_id,
    keyed_digest as keyed_digest,
    validate_event,
)


SUPPORTED_MODELS = CatalogueSet('models', 'codex')
HOOK_EVENTS = {
    "SessionStart": ("session_started", "started"),
    "SessionEnd": ("session_ended", "completed"),
    "UserPromptSubmit": ("turn_started", "started"),
    "Stop": ("turn_stop_observed", "observed"),
    "Interrupt": ("turn_interrupted", "interrupted"),
    "SubagentStart": ("subagent_started", "started"),
    "SubagentStop": ("subagent_stop_observed", "observed"),
    "PreToolUse": ("tool_started", "started"),
    "PostToolUse": ("tool_output_observed", "observed"),
}
APP_METHODS = {
    "turn/started",
    "turn/completed",
    "item/completed",
    "model/rerouted",
    "thread/tokenUsage/updated",
}
CLIENT_CAPABILITY_FIELDS = {
    "producers",
    "hook_coverage",
    "app_server_coverage",
    "root_lifecycle",
    "child_lifecycle",
    "tool_lifecycle",
    "root_usage",
    "child_usage",
    "ordering_proven",
}


# The counts a provider's own usage frames carry. A bridged child never reports model calls, tool calls,
# latency or cost, so "complete" means these, not all eight outcome fields (RT-8: with all eight no run was
# ever complete).
TOKEN_USAGE_FIELDS = ("input_tokens", "cached_tokens", "output_tokens")


def token_usage_known(usage: dict) -> bool:
    """Whether the run's input, cached-input and output token counts are all known."""
    return all(usage[field] is not None for field in TOKEN_USAGE_FIELDS)


def empty_usage() -> dict[str, None]:
    return {
        "input_tokens": None,
        "cached_tokens": None,
        "output_tokens": None,
        "reasoning_tokens": None,
        "model_calls": None,
        "tool_calls": None,
        "latency_ms": None,
        "cost_microunits": None,
    }


def _string(data: dict[str, Any], field: str, *, required: bool = True) -> str | None:
    value = data.get(field)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ContractError("telemetry field is invalid")
    return value


def _event(
    *,
    key: bytes,
    identity: str,
    run_id: str,
    turn_id: str | None,
    assignment_id: str | None,
    parent_run_id: str | None,
    observed_at_ms: int,
    event_code: str,
    model: str | None,
    role: str | None,
    status: str,
    stop_reason: str | None,
    tool_digest: str | None,
    item_digest: str | None,
    coverage: str,
    usage: dict[str, int | None] | None = None,
) -> dict[str, Any]:
    if coverage not in COVERAGE_CLASSES:
        raise ContractError("coverage class is unsupported")
    record = {
        "schema_version": 1,
        "record_type": "event",
        "record_id": external_id(key, "evt", identity),
        "run_id": run_id,
        "turn_id": turn_id,
        "assignment_id": assignment_id,
        "parent_run_id": parent_run_id,
        "observed_at_ms": observed_at_ms,
        "event_code": event_code,
        "model": model if model in SUPPORTED_MODELS else None,
        "effort": None,
        "role": role,
        "task_family": None,
        "task_slice": None,
        "topology": None,
        "configuration_digest": None,
        "status": status,
        "stop_reason": stop_reason,
        "tool_digest": tool_digest,
        "item_digest": item_digest,
        "coverage": coverage,
        "usage": usage or empty_usage(),
    }
    return validate_event(record)


def normalize_hook(payload: Any, *, digest_key: bytes, client_version: str, observed_at_ms: int | None=None) -> dict[str, Any]:
    return provider_adapter('codex').learning_adapters_normalize_hook(sys.modules[__name__], payload, digest_key=digest_key, client_version=client_version, observed_at_ms=observed_at_ms)


def _app_ids(params: dict[str, Any], key: bytes, client_version: str) -> tuple[str, str | None, str]:
    return provider_adapter('codex').learning_adapters__app_ids(sys.modules[__name__], params, key, client_version)


def normalize_app_server(message: Any, *, digest_key: bytes, client_version: str, coverage: str='partial', observed_at_ms: int | None=None) -> dict[str, Any] | None:
    return provider_adapter('codex').learning_adapters_normalize_app_server(sys.modules[__name__], message, digest_key=digest_key, client_version=client_version, coverage=coverage, observed_at_ms=observed_at_ms)


def load_client_capabilities(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError, RecursionError) as exc:
        raise ContractError("client capability matrix is invalid") from exc
    if not isinstance(data, dict) or set(data) != {"version", "clients"} or data["version"] != 1:
        raise ContractError("client capability matrix is invalid")
    clients = data["clients"]
    if not isinstance(clients, dict) or not clients:
        raise ContractError("client capability matrix is empty")
    for client, capability in clients.items():
        if not isinstance(client, str) or not client or not isinstance(capability, dict):
            raise ContractError("client capability entry is invalid")
        if set(capability) != CLIENT_CAPABILITY_FIELDS:
            raise ContractError("client capability entry has unknown or missing fields")
        if capability["hook_coverage"] not in COVERAGE_CLASSES:
            raise ContractError("client hook coverage is invalid")
        if capability["app_server_coverage"] not in COVERAGE_CLASSES:
            raise ContractError("client App Server coverage is invalid")
        producers = capability["producers"]
        if (
            not isinstance(producers, list)
            or not producers
            or producers != sorted(set(producers))
            or not set(producers).issubset({"hook", "app_server", "host"})
        ):
            raise ContractError("client producers are invalid")
        for field in CLIENT_CAPABILITY_FIELDS - {
            "producers", "hook_coverage", "app_server_coverage"
        }:
            if not isinstance(capability[field], bool):
                raise ContractError("client capability flag must be boolean")
    return clients


def reconcile_run(
    envelopes: list[dict[str, Any]], *, capability: dict[str, Any]
) -> dict[str, Any]:
    """Reconcile trusted-source envelopes without selecting a favorable conflict."""

    seen: dict[str, tuple[str, dict[str, Any]]] = {}
    terminal: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    conflict = False
    run_id: str | None = None
    for envelope in envelopes:
        if not isinstance(envelope, dict) or set(envelope) != {"source", "record"}:
            raise ContractError("event envelope is invalid")
        source = envelope["source"]
        if source not in {"hook", "app_server"}:
            raise ContractError("event source is invalid")
        record = validate_event(envelope["record"])
        expected_coverage = capability.get(
            "app_server_coverage" if source == "app_server" else "hook_coverage"
        )
        if record["coverage"] != expected_coverage:
            conflict = True
            continue
        if run_id is None:
            run_id = record["run_id"]
        elif run_id != record["run_id"]:
            raise ContractError("reconciliation contains multiple runs")
        existing = seen.get(record["record_id"])
        if existing:
            conflict = conflict or existing != (source, record)
            continue
        seen[record["record_id"]] = (source, record)
        if source == "app_server" and record["event_code"] in {
            "turn_completed",
            "turn_failed",
            "turn_interrupted",
        }:
            if terminal is not None and terminal["status"] != record["status"]:
                conflict = True
            terminal = record
        if source == "app_server" and record["event_code"] == "usage_snapshot":
            if usage is not None:
                for field in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
                    previous = usage["usage"][field]
                    current = record["usage"][field]
                    if previous is not None and current is not None and current < previous:
                        conflict = True
            usage = record
    if conflict:
        coverage = "conflicting"
    elif terminal and usage and capability.get("app_server_coverage") == "end_to_end_complete":
        coverage = "end_to_end_complete"
    elif terminal and usage and capability.get("app_server_coverage") == "root_turn_complete":
        coverage = "root_turn_complete"
    elif seen:
        coverage = "partial"
    else:
        coverage = "unknown"
    return {
        "run_id": run_id,
        "coverage": coverage,
        "terminal_status": terminal["status"] if terminal else None,
        "terminal_stop_reason": terminal["stop_reason"] if terminal else None,
        "usage": usage["usage"] if usage else None,
        "eligible_for_efficiency": coverage == "end_to_end_complete",
        "conflicting": conflict,
        "record_count": len(seen),
    }
