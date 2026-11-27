"""Claude's existing subscription-only, read-only execution boundary."""

from pathlib import Path
from typing import Any
import hashlib
import re

CLAUDE_AGENT_ALLOWED_KEYS = {"name", "description", "tools", "model", "maxTurns"}
CLAUDE_READ_ONLY_TOOLS = {"Read", "Glob", "Grep"}


class ClaudeAdapter:
    provider_id = 'claude'
    version = '1.0.0'
    api_version = 1
    efforts = ('low', 'medium', 'high', 'xhigh', 'max')
    modes = ('read-only',)
    usage_fields = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens',
                    'cache_creation_input_tokens')
    agent_format = 'claude-md'
    agent_aliases = (None, 'sonnet', 'opus', 'haiku')

    def run_read_only(self, **arguments):
        from .. import bridge
        return bridge.run_claude(**arguments)

    def observe(self, **arguments):
        from ..providers import observe_claude
        return observe_claude(**arguments)

    def prepare(self, request):
        if request.get('mode') != 'read-only':
            raise ValueError('Claude adapter supports read-only mode')
        # Launch requires the existing ledger/admission/custody context. It is
        # never reconstructed from untrusted model or client strings.
        context = request.get('dispatch_context')
        if not isinstance(context, dict):
            raise ValueError('Claude launch requires admitted dispatch_context')
        return context

    def launch(self, prepared):
        from ..bridge import dispatch
        return dispatch(**prepared)

    legacy_root_policy = False
    same_provider_qa = False
    explicit_model_turn_limits = True
    needs_billing_probe = True

    def policy_models(self, policy):
        return policy.get('providers', {}).get(self.provider_id, {}).get('models', {})

    def policy_roles(self, policy):
        return policy.get('providers', {}).get(self.provider_id, {}).get('roles', {})

    def verifier_policy(self, policy):
        return policy['providers'][self.provider_id]['verifier']

    def bridge_allowed(self, primary, configuration):
        return primary != 'codex' or configuration['codex_primary_may_bridge_to_claude']

    discovery_phase = 1
    separate_agent_namespace = True

    def discover_candidates(self, source_root, source_id):
        # The parser reports containment problems as inert warnings.
        answer = []
        for path in sorted((source_root / '.claude' / 'agents').glob('*.md')):
            # Preserve the existing non-blocking discovery policy.
            answer.append(_claude_agent_candidate(path, source_id, source_root))
        return answer

    def agent_route(self, policy, family, *, task=None):
        role = self.policy_roles(policy).get(family)
        if role is None:
            return None
        agent_type = policy.get('project_claude_agent_roles', {}).get(family, role)
        sandbox = policy.get('project_claude_agent_role_sandboxes', {}).get(family, 'read-only')
        if sandbox != 'read-only':
            return None
        return {'role': role, 'agent_type': agent_type, 'agent_path': f'.claude/agents/{agent_type}.md',
                'sandbox_mode': 'read-only'}

    def verifier_route(self, policy, family, *, use_legacy_fallback, risk):
        from ..routing import verifier_setting
        agent = self.agent_route(policy, 'verification')
        if self.provider_id not in policy.get('providers', {}) or agent is None:
            return None
        setting, banded = verifier_setting(policy, self.provider_id, risk)
        verifier = {'role': agent['role'], 'model': setting['model'], 'effort': setting['effort'],
                    'sandbox_mode': 'read-only', 'agent_type': agent['agent_type'], 'agent_path': agent['agent_path']}
        if banded:
            verifier['risk_band'] = risk
        return verifier


def _claude_agent_candidate(
    path: Path,
    source_id: str,
    source_root: Path,
) -> dict[str, Any]:
    """Describe a Claude agent definition without granting it any authority.

    Claude definitions are inert: every problem, including a symlink or a file
    outside the project, is reported as a warning so that unrelated Claude files
    never block Codex readiness. A project mapping that names one rejects any
    warning before it can be routed.
    """
    from ..catalog import CatalogError

    candidate: dict[str, Any] = {
        "source": source_id,
        "kind": "agent",
        "name": path.stem,
        "format": "claude-md",
        "path": str(path.relative_to(source_root)),
        "requested_tools": [],
        "requested_mcps": [],
        "requested_skills": [],
        "content_sha256": None,
        "sandbox_mode": None,
        "configured_model": None,
        "configured_effort": None,
        "errors": [],
        "warnings": [],
    }
    try:
        if path.is_symlink():
            candidate["warnings"].append("Claude agent is a symlink")
            return candidate
        path.resolve().relative_to(source_root)
        raw = path.read_bytes()
    except (OSError, ValueError) as exc:
        candidate["warnings"].append(f"Claude agent is unavailable: {exc}")
        return candidate
    candidate["content_sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        metadata, _ = parse_claude_agent(raw)
    except CatalogError as exc:
        candidate["warnings"].append(str(exc))
        return candidate
    if metadata["name"] != path.stem:
        candidate["warnings"].append("file stem differs from agent name")
    tools = metadata["tools"]
    candidate.update(
        name=metadata["name"],
        requested_tools=sorted(tools),
        sandbox_mode="read-only" if set(tools) <= CLAUDE_READ_ONLY_TOOLS else None,
        configured_model=metadata.get("model"),
    )
    return candidate



def parse_claude_agent(raw: bytes) -> tuple[dict[str, Any], str]:
    """Parse one Claude agent in the exact form the Claude package installs.

    Discovery and execution share this parser, so an agent that a mapping
    accepts is one that execution can bind. Values are plain text: quoted
    strings and YAML arrays or objects are rejected rather than reinterpreted.
    """
    from ..catalog import CatalogError, NAME_RE

    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise CatalogError("Claude agent is not UTF-8") from exc
    end = text.find("\n---\n", 4)
    if not text.startswith("---\n") or end < 0:
        raise CatalogError("Claude agent front matter is missing")
    metadata: dict[str, Any] = {}
    for line in text[4:end].splitlines():
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if not separator or line.startswith((" ", "\t")):
            raise CatalogError("Claude agent front matter is not flat key: value text")
        if key not in CLAUDE_AGENT_ALLOWED_KEYS:
            raise CatalogError(f"unreviewed Claude agent keys: {key}")
        if key in metadata:
            raise CatalogError(f"Claude agent key is repeated: {key}")
        if not value or value[0] in "\"'[{":
            raise CatalogError(f"Claude agent {key} must be unquoted plain text")
        metadata[key] = value
    missing = sorted({"name", "description", "tools"} - metadata.keys())
    if missing:
        raise CatalogError(f"Claude agent is missing: {', '.join(missing)}")
    if not NAME_RE.match(metadata["name"]):
        raise CatalogError(
            "name must use lowercase letters, numbers, underscore, or hyphen"
        )
    tools = [item.strip() for item in metadata["tools"].split(",")]
    if not all(tools) or len(tools) != len(set(tools)):
        raise CatalogError("Claude agent tools must be a comma-separated list")
    metadata["tools"] = tools
    turns = metadata.get("maxTurns")
    if turns is not None and re.fullmatch(r"[1-9][0-9]{0,3}", turns) is None:
        raise CatalogError("Claude agent maxTurns must be a positive integer")
    prompt = text[end + 5:].strip()
    if not prompt:
        raise CatalogError("Claude agent prompt is empty")
    return metadata, prompt

