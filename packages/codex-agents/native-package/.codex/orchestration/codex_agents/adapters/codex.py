"""Codex's existing subscription-only, read-only execution boundary."""

from pathlib import Path
from typing import Any
import hashlib
import tomllib


class CodexAdapter:
    provider_id = 'codex'
    version = '1.0.0'
    api_version = 1
    efforts = ('low', 'medium', 'high', 'xhigh', 'max', 'ultra')
    modes = ('read-only',)
    usage_fields = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens')
    agent_format = 'codex-toml'
    agent_aliases = (None,)

    def run_read_only(self, **arguments):
        from .. import bridge
        return bridge.run_codex(**arguments)

    def observe(self, **arguments):
        from ..providers import observe_codex
        return observe_codex(**arguments)

    def prepare(self, request):
        if request.get('mode') != 'read-only':
            raise ValueError('Codex adapter supports read-only mode')
        context = request.get('dispatch_context')
        if not isinstance(context, dict):
            raise ValueError('Codex launch requires admitted dispatch_context')
        return context

    def launch(self, prepared):
        from ..bridge import dispatch
        return dispatch(**prepared)

    legacy_root_policy = True
    same_provider_qa = True
    explicit_model_turn_limits = False
    needs_billing_probe = False

    def policy_models(self, policy):
        return policy['models']

    def policy_roles(self, policy):
        return policy['roles']

    def verifier_policy(self, policy):
        return policy['verification']

    def bridge_allowed(self, primary, configuration):
        return True

    discovery_phase = 0
    separate_agent_namespace = False

    def discover_candidates(self, source_root, source_id):
        from ..catalog import _require_contained_file
        answer = []
        for path in sorted((source_root / '.codex' / 'agents').glob('*.toml')):
            _require_contained_file(path, source_root)
            answer.append(_agent_candidate(path, source_id, source_root))
        return answer

    def agent_route(self, policy, family, *, task):
        from ..routing import _codex_project_agent
        return _codex_project_agent(policy, task, family, self.policy_roles(policy)[family])

    def verifier_route(self, policy, family, *, use_legacy_fallback, risk):
        from ..routing import _codex_verifier
        return _codex_verifier(policy, family, use_legacy_fallback=use_legacy_fallback, risk=risk)


def _agent_candidate(
    path: Path,
    source_id: str,
    source_root: Path,
) -> dict[str, Any]:
    from ..catalog import NAME_RE, AGENT_ALLOWED_KEYS
    errors: list[str] = []
    warnings: list[str] = []
    try:
        raw = path.read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        return {
            "source": source_id,
            "kind": "agent",
            "name": path.stem,
            "format": "codex-toml",
            "path": str(path.relative_to(source_root)),
            "requested_tools": [],
            "requested_mcps": [],
            "requested_skills": [],
            "content_sha256": None,
            "errors": [f"invalid TOML: {exc}"],
            "warnings": [],
        }
    required = {"name", "description", "developer_instructions"}
    missing = sorted(required - data.keys())
    if missing:
        errors.append(f"missing required keys: {', '.join(missing)}")
    name = data.get("name", path.stem)
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append("name must use lowercase letters, numbers, underscore, or hyphen")
        name = path.stem
    if name != path.stem:
        warnings.append("file stem differs from agent name")
    unknown = sorted(data.keys() - AGENT_ALLOWED_KEYS)
    if unknown:
        warnings.append(f"unreviewed Codex config keys: {', '.join(unknown)}")
    sandbox = data.get("sandbox_mode")
    if sandbox is not None and sandbox not in {"read-only", "workspace-write"}:
        errors.append(f"unsupported sandbox_mode: {sandbox}")
    mcp_config = data.get("mcp_servers", [])
    if isinstance(mcp_config, list) and all(isinstance(item, str) for item in mcp_config):
        mcps = mcp_config
    elif isinstance(mcp_config, dict):
        errors.append("inline MCP definitions are rejected")
        mcps = list(mcp_config) if all(isinstance(name, str) for name in mcp_config) else []
    else:
        errors.append("mcp_servers must be a string array")
        mcps = []
    if mcps:
        errors.append(
            "MCP requests are inert in version 1 until pinned identity enforcement exists: "
            + ", ".join(sorted(set(mcps)))
        )
    skill_config = data.get("skills", [])
    skills: list[str] = []
    if isinstance(skill_config, list) and all(
        isinstance(item, str) for item in skill_config
    ):
        skills = skill_config
        missing_skills = sorted(
            skill
            for skill in skills
            if not (source_root / ".agents" / "skills" / skill / "SKILL.md").is_file()
        )
        if missing_skills:
            errors.append(f"referenced skills not found: {', '.join(missing_skills)}")
    elif isinstance(skill_config, dict) and set(skill_config) == {"config"}:
        entries = skill_config["config"]
        if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
            errors.append("skills.config must be an array of tables")
        else:
            for entry in entries:
                skill_path = entry.get("path")
                enabled = entry.get("enabled", True)
                if not isinstance(skill_path, str) or not isinstance(enabled, bool):
                    errors.append("each skills.config entry needs a path and boolean enabled")
                    continue
                skills.append(skill_path)
                if not enabled:
                    continue
                resolved = Path(skill_path)
                if not resolved.is_absolute():
                    resolved = source_root / resolved
                resolved = resolved.resolve()
                try:
                    resolved.relative_to(source_root)
                except ValueError:
                    errors.append(f"enabled skill path escapes source root: {skill_path}")
                    continue
                if not resolved.is_file():
                    errors.append(f"referenced skill not found: {skill_path}")
    else:
        errors.append("skills must be a string array or a config table")
    return {
        "source": source_id,
        "kind": "agent",
        "name": name,
        "format": "codex-toml",
        "path": str(path.relative_to(source_root)),
        "requested_tools": [],
        "requested_mcps": sorted(mcps),
        "requested_skills": sorted(skills),
        "content_sha256": hashlib.sha256(raw).hexdigest(),
        "sandbox_mode": sandbox,
        "configured_model": data.get("model"),
        "configured_effort": data.get("model_reasoning_effort"),
        "errors": errors,
        "warnings": warnings,
    }

