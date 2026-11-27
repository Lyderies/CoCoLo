"""Detect which primary agent is driving the lifecycle.

Trust model: these environment markers are a consistency check against
accidental misuse, such as running the Codex lifecycle from a Claude session.
They are not proof of identity; any local process can set them. The authority
gates are elsewhere: provider admission, the committed bridge flag and the
read-only sandbox. A wrong host can only pick the other primary's routes, all
of which still pass those gates.
"""

from __future__ import annotations

from .installed_catalogue import CatalogueSet

from collections.abc import Mapping

from .contracts import ContractError

CODEX_HOST_CLIENT = "codex-host-v1"
CLAUDE_HOST_CLIENT = "claude-host-v1"
HOST_CLIENTS = CatalogueSet('hosts')
# The owner's own terminal commands (setup, status, attestation), which run with
# no client's markers. Like the host classes it is a label, not an identity: a
# project's service accepts it only for the owner learning operations, the
# account owner only for reads that spend nothing, and it never owns a run or
# an orchestration.
OWNER_CLIENT = "owner-cli-v1"
# Set by Codex shells (verified live); CODEX_SANDBOX alone also appears in
# sandboxed tool runs, so the thread markers decide.
CODEX_THREAD_MARKERS = ("CODEX_THREAD_ID", "CODEX_SESSION_ID")
# Set by Claude Code for its tools and children (verified live).
CLAUDE_MARKER = "CLAUDECODE"
CLAUDE_SESSION_MARKER = "CLAUDE_CODE_SESSION_ID"


class HostClientUnknown(ContractError):
    """Neither or both hosts are indicated, or an explicit host disagrees."""

    reason_code = "host_client_unknown"


def detect_host_client(environ: Mapping[str, str]) -> str:
    from .installed_catalogue import installed_context
    registry, _ = installed_context()
    candidates, indicated = [], 0
    for provider, entry in registry.providers.items():
        if not entry['enabled']:
            continue
        markers = getattr(registry.resolve_provider(provider), 'host_markers', None)
        if markers is None:
            continue
        present, valid = markers(environ)
        indicated += bool(present)
        if valid and len(entry['host_clients']) == 1:
            candidates.append(entry['host_clients'][0])
    if indicated == 1 and len(candidates) == 1:
        return candidates[0]
    raise HostClientUnknown("host_client_unknown")


def resolve_host_client(environ: Mapping[str, str], explicit: str | None = None) -> str:
    """Return the detected host; an explicit value must agree with it."""

    detected = detect_host_client(environ)
    if explicit is not None and explicit != detected:
        raise HostClientUnknown("host_client_unknown")
    return detected


class HostClientMismatch(ContractError):
    """The detected host is not the host that owns this orchestration or run."""

    reason_code = "host_client_mismatch"
