"""Inert discovery and compatibility checks for trusted project definitions."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .installed_catalogue import installed_context
from .immutable_import import snapshot, parse_json


LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
AGENT_ALLOWED_KEYS = {
    "name",
    "description",
    "developer_instructions",
    "model",
    "model_reasoning_effort",
    "sandbox_mode",
    "mcp_servers",
    "skills",
}


CLAUDE_AGENT_ALLOWED_KEYS = {"name", "description", "tools", "model", "maxTurns"}
CLAUDE_READ_ONLY_TOOLS = {"Read", "Glob", "Grep"}


class CatalogError(ValueError):
    """Raised for invalid discovery policy or irreconcilable candidates."""


def _require_contained_file(path: Path, source_root: Path) -> None:
    try:
        path.resolve().relative_to(source_root)
    except ValueError as exc:
        raise CatalogError(f"discovered file escapes source root: {path}") from exc


def load_discovery_policy(path: Path) -> dict[str, Any]:
    try:
        policy = parse_json(snapshot(path, 1 << 20))
    except (OSError, ValueError, RecursionError) as exc:
        raise CatalogError(f"cannot load discovery policy {path}: {exc}") from exc
    if policy.get("duplicate_policy") != "error":
        raise CatalogError("duplicate_policy must be 'error'; use explicit resolutions")
    sources = policy.get("sources")
    if not isinstance(sources, list) or not sources:
        raise CatalogError("discovery policy needs at least one source")
    ids: set[str] = set()
    for source in sources:
        if not isinstance(source, dict) or not {"id", "kind", "root"} <= source.keys():
            raise CatalogError("each source needs id, kind, and root")
        if set(source) != {"id", "kind", "root"}:
            raise CatalogError("source entries cannot contain unknown fields")
        if (
            not isinstance(source["id"], str)
            or not NAME_RE.match(source["id"])
            or source["kind"] not in {"project", "catalog"}
            or not isinstance(source["root"], str)
            or not source["root"]
        ):
            raise CatalogError("source id, kind, or root is invalid")
        if source["id"] in ids:
            raise CatalogError(f"duplicate source id: {source['id']}")
        ids.add(source["id"])
    resolutions = policy.get("resolutions", {})
    if not isinstance(resolutions, dict):
        raise CatalogError("resolutions must be an object")
    unknown = sorted(set(resolutions.values()) - ids)
    if unknown:
        raise CatalogError(f"resolution refers to unknown sources: {', '.join(unknown)}")
    values = policy.get("allowed_legacy_tools", [])
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise CatalogError("allowed_legacy_tools must be a string array")
    if policy.get("allowed_mcp_servers") != {}:
        raise CatalogError(
            "version 1 requires allowed_mcp_servers to be empty; pinned MCP identity "
            "enforcement is not implemented"
        )
    return policy


def _frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}
    data: dict[str, Any] = {}
    lines = text[4:end].splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if ":" not in line or line.startswith((" ", "\t")):
            index += 1
            continue
        key, raw = line.split(":", 1)
        key = key.strip()
        raw = raw.strip()
        if raw:
            if raw.startswith("[") and raw.endswith("]"):
                data[key] = [part.strip().strip("'\"") for part in raw[1:-1].split(",") if part.strip()]
            else:
                data[key] = raw.strip("'\"")
            index += 1
            continue
        values: list[str] = []
        index += 1
        while index < len(lines) and lines[index].startswith((" ", "\t")):
            item = lines[index].strip()
            if item.startswith("-"):
                values.append(item[1:].strip().strip("'\""))
            index += 1
        data[key] = values
    return data


def _local_link_issues(
    path: Path, text: str, source_root: Path
) -> tuple[list[str], list[str]]:
    missing: list[str] = []
    escaped: list[str] = []
    for raw in LINK_RE.findall(text):
        target = raw.strip().split("#", 1)[0]
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        target = target.split(" ", 1)[0].strip("<>")
        resolved = (path.parent / target).resolve()
        try:
            resolved.relative_to(source_root)
        except ValueError:
            escaped.append(raw)
            continue
        if not resolved.exists():
            missing.append(raw)
    return sorted(set(missing)), sorted(set(escaped))


def _agent_candidate(path, source_id, source_root):
    from .adapters.codex import _agent_candidate as implementation
    return implementation(path, source_id, source_root)


def _markdown_candidate(
    path: Path,
    source_id: str,
    source_root: Path,
    kind: str,
    format_name: str,
    allowed_tools: set[str],
) -> dict[str, Any]:
    text = snapshot(path, 1 << 20).decode("utf-8")
    metadata = _frontmatter(text)
    errors: list[str] = []
    warnings: list[str] = []
    name = metadata.get("name") or (path.parent.name if kind == "skill" else path.name.removesuffix(".agent.md"))
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append("name must use lowercase letters, numbers, underscore, or hyphen")
        name = str(name)
    description = metadata.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append("missing description")
    tools = metadata.get("tools", [])
    if isinstance(tools, str):
        tools = [tools]
    if not isinstance(tools, list) or not all(isinstance(tool, str) for tool in tools):
        errors.append("tools must be a string array")
        tools = []
    denied = sorted(set(tools) - allowed_tools)
    if denied:
        errors.append(f"tools not allowed by discovery policy: {', '.join(denied)}")
    missing_links, escaped_links = _local_link_issues(path, text, source_root)
    if missing_links:
        errors.append(f"broken local references: {', '.join(missing_links)}")
    if escaped_links:
        errors.append(f"local references escape source root: {', '.join(escaped_links)}")
    if format_name == "legacy-agent-markdown":
        warnings.append("requires explicit translation to Codex TOML before use")
    return {
        "source": source_id,
        "kind": kind,
        "name": name,
        "format": format_name,
        "path": str(path.relative_to(source_root)),
        "requested_tools": tools,
        "requested_mcps": [],
        "requested_skills": [],
        "errors": errors,
        "warnings": warnings,
    }


def parse_claude_agent(raw):
    from .adapters.claude import parse_claude_agent as implementation
    return implementation(raw)


def _claude_agent_candidate(path, source_id, source_root):
    from .adapters.claude import _claude_agent_candidate as implementation
    return implementation(path, source_id, source_root)


def _group_key(candidate: dict[str, Any]) -> str:
    # Claude definitions are grouped apart, so they never conflict with a Codex
    # agent of the same name that a project already relies on.
    namespaced = any(adapter.agent_format == candidate['format'] and adapter.separate_agent_namespace
                     for adapter in installed_context()[0].adapters.values())
    if namespaced:
        return f"{candidate['kind']}:{candidate['format']}:{candidate['name']}"
    return f"{candidate['kind']}:{candidate['name']}"


def discover(root: Path, policy: dict[str, Any]) -> dict[str, Any]:
    root = root.resolve()
    allowed_tools = set(policy.get("allowed_legacy_tools", []))
    candidates: list[dict[str, Any]] = []
    for source in policy["sources"]:
        source_root = (root / source["root"]).resolve()
        try:
            source_root.relative_to(root)
        except ValueError as exc:
            raise CatalogError(f"source {source['id']} escapes trusted root") from exc
        if not source_root.exists():
            raise CatalogError(f"source root does not exist: {source_root}")
        adapters = installed_context()[0].adapters.values()
        for adapter in adapters:
            if adapter.discovery_phase == 0:
                candidates.extend(adapter.discover_candidates(source_root, source["id"]))
        for path in sorted((source_root / ".agents" / "skills").glob("*/SKILL.md")):
            _require_contained_file(path, source_root)
            candidates.append(
                _markdown_candidate(
                    path,
                    source["id"],
                    source_root,
                    "skill",
                    "agent-skill",
                    allowed_tools,
                )
            )
        for adapter in adapters:
            if adapter.discovery_phase != 0:
                candidates.extend(adapter.discover_candidates(source_root, source["id"]))
        for path in sorted((source_root / ".github" / "agents").glob("*.agent.md")):
            _require_contained_file(path, source_root)
            candidates.append(
                _markdown_candidate(
                    path,
                    source["id"],
                    source_root,
                    "agent",
                    "legacy-agent-markdown",
                    allowed_tools,
                )
            )

    grouped: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        grouped.setdefault(_group_key(candidate), []).append(candidate)
    selected: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    resolutions = policy.get("resolutions", {})
    for key, items in sorted(grouped.items()):
        if len(items) == 1:
            selected.append(items[0])
            continue
        chosen_source = resolutions.get(key)
        matches = [item for item in items if item["source"] == chosen_source]
        if len(matches) == 1:
            selected.append(matches[0])
        else:
            conflicts.append(
                {"key": key, "sources": sorted(item["source"] for item in items)}
            )
    errors = [
        {"key": _group_key(item), "messages": item["errors"]}
        for item in candidates
        if item["errors"]
    ]
    unknown_resolution_keys = sorted(set(resolutions) - set(grouped))
    if unknown_resolution_keys:
        errors.append(
            {
                "key": "discovery-policy",
                "messages": [
                    "resolutions refer to undiscovered definitions: "
                    + ", ".join(unknown_resolution_keys)
                ],
            }
        )
    return {
        "candidates": candidates,
        "selected": selected,
        "conflicts": conflicts,
        "errors": errors,
        "ready": not conflicts and not errors,
    }


def registered_setup_options(*, registry, catalogue):
    """Setup choices come from the same validated snapshot as routing."""
    providers = [name for name, settings in registry.providers.items() if settings['enabled']]
    models = [name for name, entry in catalogue.models.items() if entry['provider'] in providers]
    return {'providers': providers, 'models': models,
            'provider_labels': {name: catalogue.provider_policy[name]['label'] for name in providers},
            'modes': {name: list(catalogue.models[name]['modes']) for name in models}}
