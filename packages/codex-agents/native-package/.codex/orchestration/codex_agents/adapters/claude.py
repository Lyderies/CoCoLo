"""Claude's existing subscription-only, read-only execution boundary."""
from ..child_launch import CLAUDE_AUTO_MEMORY_OFF, CLAUDE_NO_SETTING_SOURCES, child_launch, claude_init_reports_memory, refuse_native

from types import MappingProxyType
from .read_only import ReadOnlyAdapter
from .gate_transport import GateAdapter

from pathlib import Path
from typing import Any
import hashlib
import re

CLAUDE_AGENT_ALLOWED_KEYS = {"name", "description", "tools", "model", "maxTurns"}
CLAUDE_READ_ONLY_TOOLS = {"Read", "Glob", "Grep"}


# The prompt-only contained route has no routing argv. Select its model explicitly
# so a child cannot appoint its own expected model in its init frame.
CLAUDE_CONTAINED_MODEL = 'claude-opus-5-5'


class _ContainedInitFence:
    """Host-side admission, before scrubbing, callbacks or result persistence."""
    def __init__(self, model, allowed, *, schema_held):
        self.model, self.allowed, self.schema_held = model, allowed, schema_held
        self.initialized = False
        self.pre_init_ui = 0

    def feed(self, frame):
        from .. import bridge
        CLAUDE_PRE_INIT_UI_FRAMES_MAX = bridge.CLAUDE_PRE_INIT_UI_FRAMES_MAX
        if self.initialized:
            return True
        if bridge._claude_pre_init_frame_ignored(frame):
            self.pre_init_ui += 1
            if self.pre_init_ui > CLAUDE_PRE_INIT_UI_FRAMES_MAX:
                raise bridge._Abort('missing_init_frame')
            return False
        if frame.get('type') != 'system' or frame.get('subtype') != 'init':
            raise bridge._Abort('missing_init_frame')
        violation = bridge._check_claude_init(frame, self.model, self.allowed, schema_held=self.schema_held)
        if violation is not None:
            raise bridge._Abort('init_' + violation)
        self.initialized = True
        return True

    def finish(self):
        from .. import bridge
        if not self.initialized:
            raise bridge._Abort('missing_init_frame')


class GatedLaunch:
    """One checked Claude gated launch. No production caller spawns write children yet (S20)."""
    __slots__ = ('_adapter', '_prompt', 'settings', 'argv', 'cwd', 'env', '_digest', '_stdin_data')

    def __init__(self, adapter, prompt, settings, argv, cwd, environ, digest):
        from ..bridge import prompt_stdin
        self._adapter, self._prompt, self.settings, self.argv = adapter, prompt, str(settings), tuple(argv)
        self._stdin_data = prompt_stdin(prompt, stream_json=True)
        self.cwd = str(Path(cwd).resolve(strict=True))
        self.env = MappingProxyType(dict(environ))
        self._digest = digest

    def spawn(self, popen=None, **streams):
        """Re-run every check against the same values, then start with exactly the checked cwd and environment."""
        refuse_native('claude', 'gate')  # GL-SCOPE-1
        if streams.keys() - {'stdin', 'stdout', 'stderr'}:
            raise ValueError('unreviewed gated launch option')
        from ..hook_config import read_gate_settings
        current = hashlib.sha256(read_gate_settings(self.settings)).hexdigest()
        if current != self._digest or str(Path(self.cwd).resolve(strict=True)) != self.cwd:
            raise ValueError('gated Claude launch changed since it was checked')
        if self._adapter.gated_command(self._prompt, settings=self.settings, cwd=self.cwd, environ=dict(self.env)) != self.argv:
            raise ValueError('gated Claude launch changed since it was checked')
        if popen is None:
            import subprocess
            popen = subprocess.Popen
        if 'stdin' in streams:
            raise ValueError('gated Claude stdin is owned by the checked launch')
        from ..bridge import prompt_stdin
        if prompt_stdin(self._prompt, stream_json=True) != self._stdin_data:
            raise ValueError('gated Claude launch changed since it was checked')
        import tempfile
        # A bounded file gives the child EOF without a blocking pipe writer; the child
        # inherits its own descriptor before this parent's descriptor is closed.
        with tempfile.TemporaryFile() as stdin:
            stdin.write(self._stdin_data)
            stdin.seek(0)
            launch = child_launch('claude', self.argv, self.env, path='gate')
            return popen(launch.argv, cwd=self.cwd, env=launch.environment, close_fds=True,
                         start_new_session=True, stdin=stdin, **streams)


class ClaudeAdapter(GateAdapter, ReadOnlyAdapter):
    def open_runner_session(self, policy):
        from .claude_runner import ClaudeTransport
        return ClaudeTransport(policy)

    provider_id = 'claude'
    expected_role_map = MappingProxyType({'inventory': 'claude_agents_researcher', 'research': 'claude_agents_researcher', 'planning': 'claude_agents_planner', 'coding': 'claude_agents_implementation_worker', 'security': 'claude_agents_security_reviewer', 'verification': 'claude_agents_verification_worker'})
    version = '1.0.0'
    api_version = 1
    efforts = ('low', 'medium', 'high', 'xhigh', 'max')
    modes = ('read-only',)
    usage_fields = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens',
                    'cache_creation_input_tokens')
    agent_format = 'claude-md'
    agent_aliases = (None, 'sonnet', 'opus', 'haiku')

    def container_login_command(self):
        """S20: interactive owner sign-in, using only the mounted CoCoLo login."""
        return tuple(child_launch('claude', ['/usr/local/bin/claude', 'auth', 'login'], purpose='login').argv)

    def container_command(self, request):
        """S20: fixed in-image command, never the host client's credential environment."""
        if isinstance(request, dict) and 'bridge_argv' in request:
            self.container_stdin(request)
            return self.container_bridge_command(request, '/usr/local/bin/claude')
        self.container_stdin(request)
        # S47D-K1 / S26 GO-LIVE-BLOCKERS: an owned run_child reader installs
        # container_init_fence before accepting output (init_memory_present included).
        # The runner's prompt-only dispatch uses ContainerLauncher.monitor_dispatch.
        # Containers remain OFF pending the native and owner-live acceptance gates.
        return tuple(child_launch('claude', ['/usr/local/bin/claude', '--print', '--verbose',
                '--permission-mode', 'dontAsk', '--output-format', 'stream-json',
                '--input-format', 'stream-json', '--model', CLAUDE_CONTAINED_MODEL,
                '--tools', 'Read,Glob,Grep'], path='container').argv)

    def container_init_fence(self, request):
        """Use only the host-owned plan, never an output frame, as admission policy."""
        from .. import bridge
        if 'bridge_argv' in request:
            arguments = request['bridge_argv']
            model = arguments[arguments.index('--model') + 1]
            return _ContainedInitFence(model, bridge.CLAUDE_RUN_TOOLS, schema_held=True)
        return _ContainedInitFence(CLAUDE_CONTAINED_MODEL, bridge.CLAUDE_TOOLS, schema_held=False)

    def container_stdin(self, request):
        if isinstance(request, dict) and 'bridge_argv' in request:
            return self.container_bridge_stdin(request)
        from ..bridge import prompt_stdin
        prompt = request.get('prompt') if isinstance(request, dict) else None
        if not isinstance(prompt, str) or not prompt or '\0' in prompt:
            raise ValueError('a nonempty contained prompt is required')
        return prompt_stdin(prompt, stream_json=True)

    # None until owner records exact help/docs and GA-16 evidence for >=2.1.0,<2.1.336.
    gate_setting_sources = None

    def _gate_settings_sources(self, *, cwd, environ, settings):
        from .. import bridge
        value = self.gate_setting_sources
        if not isinstance(value, str) or not value.strip():
            raise ValueError('owner-verified explicit Claude no-settings source is missing')
        if (not isinstance(cwd, str) or not Path(cwd).is_absolute()
                or not isinstance(environ, dict) or not isinstance(environ.get('HOME'), str)
                or not Path(environ['HOME']).is_absolute()):
            raise ValueError('isolated Claude cwd and HOME required')
        # Reject sources even with a reviewed switch: allow lists merge, and hooks
        # must have no alternate user/project permission authority on fallback.
        import os
        candidates = [Path(environ['HOME']) / '.claude', Path(environ['HOME']) / '.claude.json']
        if 'CLAUDE_CONFIG_DIR' in environ:
            config = Path(environ['CLAUDE_CONFIG_DIR'])
            if not config.is_absolute():
                raise ValueError('absolute Claude config directory required')
            candidates.append(config)
        workspace = Path(cwd).resolve(strict=True)
        candidates.extend(parent / '.claude' for parent in (workspace, *workspace.parents))
        if any(os.path.lexists(path) for path in candidates) or bridge.managed_configuration_present():
            raise ValueError('reachable Claude user/project/managed settings')
        from ..hook_config import check_gate_settings, read_gate_settings
        check_gate_settings(read_gate_settings(settings))
        return value

    def gated_launch(self, prompt, *, settings, cwd=None, environ=None):
        """S18-R3-N4: the checked cwd/environment/settings, frozen; `spawn` re-checks and uses exactly these."""
        from ..hook_config import read_gate_settings
        digest = hashlib.sha256(read_gate_settings(settings)).hexdigest()
        argv = self.gated_command(prompt, settings=settings, cwd=cwd, environ=environ)
        launch = GatedLaunch(self, prompt, settings, argv, cwd, environ, digest)
        if hashlib.sha256(read_gate_settings(settings)).hexdigest() != digest:
            raise ValueError('gated Claude launch changed since it was checked')
        return launch

    def gated_command(self, prompt, *, settings, cwd=None, environ=None):
        """S18 construction only; production write capability remains disabled."""
        from ..hook_config import path_problem
        if not isinstance(prompt, str) or not prompt or '\0' in prompt or path_problem(settings):
            raise ValueError('invalid gated Claude launch')
        from ..bridge import prompt_stdin
        prompt_stdin(prompt, stream_json=True)
        sources = self._gate_settings_sources(cwd=cwd, environ=environ, settings=settings)
        return tuple(child_launch('claude', ['/usr/local/bin/claude', '--print', '--output-format', 'stream-json',
                '--input-format', 'stream-json',
                '--tools', 'Read,Glob,Grep,Write,Edit,MultiEdit,NotebookEdit',
                '--permission-mode', 'dontAsk', '--setting-sources', sources, '--no-session-persistence',
                '--settings', settings, '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}'], environ, path='gate').argv)

    def client_check_terminal_frame(self, frame):
        return frame.get('type') == 'result' and frame.get('subtype') == 'success'

    def client_check_run(self, runtime, **arguments):
        # Diagnostics never manufacture or persist billing admission evidence.
        class DiagnosticLedger:
            def __init__(self):
                self.observations = []

            def record_claude_rate_limit_event(self, *args, rate_limit_info, **kwargs):
                records = self_adapter.rate_limit_records(rate_limit_info,
                    account_fingerprint=hashlib.sha256(b'diagnostic-only').hexdigest(), observed_at_ms=int(runtime.time.time()*1000),
                    run_id='client-check', phase='during', probe_id=None)
                self.observations.extend(records)
                return records
            def record_observation_unavailable(self, *args, **kwargs):
                pass
        self_adapter = self
        arguments['ledger'] = DiagnosticLedger()
        return self.bridge_run_claude(runtime, run_handle="client-check", max_turns=3, **arguments)

    def run_read_only(self, **arguments):
        from .. import bridge
        return bridge.run_claude(**arguments)

    def observe(self, **arguments):
        from ..providers import observe_claude
        return observe_claude(**arguments)

    def prepare(self, request):
        if request.get('mode') != 'read-only':
            raise ValueError(f'{self.provider_id}: read-only mode required')
        context = request.get('dispatch_context')
        if not isinstance(context, dict):
            raise ValueError(f'{self.provider_id}: admitted dispatch_context required')
        route = context.get('route')
        if (not isinstance(route, dict) or route.get('provider') != self.provider_id
                or route.get('sandbox_mode') != request['mode']
                or any(route.get(field) != request.get(field) for field in ('model', 'effort'))):
            raise ValueError(f'{self.provider_id}: dispatch_context differs from requested route')
        return dict(context)

    def launch(self, prepared):
        from .. import bridge
        return self.run_admitted(bridge, **prepared)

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


    def bridge_claude_settings(self, runtime, model):
        CLAUDE_DISABLED_PLUGINS = runtime.CLAUDE_DISABLED_PLUGINS
        return {
            "disableAllHooks": True,
            "availableModels": [model],
            "switchModelsOnFlag": False,
            "permissions": {"defaultMode": "dontAsk"},
            "enabledPlugins": {name: False for name in CLAUDE_DISABLED_PLUGINS},
            # S47D-R3: the client neither reads nor writes its auto-memory folder.
            **CLAUDE_AUTO_MEMORY_OFF,
        }

    def bridge__claude_model_usage(self, runtime, model_usage):
        """Per-model token counts from Claude's `modelUsage`; unknown names are unnamed."""

        if not isinstance(model_usage, dict):
            return []
        merged: dict[str, dict[str, runtime.Any]] = {}
        for name, entry in model_usage.items():
            if not isinstance(entry, dict):
                continue
            model = name if runtime.model_belongs_to(name, "claude") else None
            counts = {
                "input_tokens": runtime._token_count(entry.get("inputTokens")),
                "cached_input_tokens": runtime._token_count(entry.get("cacheReadInputTokens")),
                "cache_creation_input_tokens": runtime._token_count(entry.get("cacheCreationInputTokens")),
                "output_tokens": runtime._token_count(entry.get("outputTokens")),
                "reasoning_output_tokens": None,
            }
            key = model or ""
            if key in merged:
                # Unnamed models are summed; a missing count makes the sum unknown.
                for field, value in counts.items():
                    previous = merged[key][field]
                    merged[key][field] = (
                        None if previous is None or value is None else previous + value
                    )
            else:
                merged[key] = {"model": model, **counts}
        return [merged[key] for key in sorted(merged)]

    def bridge__plugin_violation(self, runtime, plugin):
        CLAUDE_ALLOWED_BUILTIN_PLUGINS = runtime.CLAUDE_ALLOWED_BUILTIN_PLUGINS
        CLAUDE_DISABLED_PLUGINS = runtime.CLAUDE_DISABLED_PLUGINS
        _CLAUDE_PLUGIN_KEYS = runtime._CLAUDE_PLUGIN_KEYS
        """CI-1: why one init-frame plugin entry is refused, or None when it is the one accepted built-in."""

        if not isinstance(plugin, dict) or plugin.keys() != _CLAUDE_PLUGIN_KEYS:
            return "plugin_not_allowed"
        name, path, source = plugin["name"], plugin["path"], plugin["source"]
        if not (isinstance(name, str) and path == "builtin" and source == f"{name}@builtin"):
            return "plugin_not_allowed"
        if name in CLAUDE_ALLOWED_BUILTIN_PLUGINS:
            return None
        return "plugin_not_disabled" if f"{name}@builtin" in CLAUDE_DISABLED_PLUGINS else "plugin_not_allowed"

    def bridge__pre_init_frame_ignored(self, runtime, frame):
        """S47D-3: True only for the exact `system`/`ui_invalidate` frame Claude Code 2.1.333+ may write before init."""

        return (type(frame) is dict and frame.get("type") == "system" and frame.get("subtype") == "ui_invalidate"
                and frame.get("event") == "ui.render" and frame.keys() <= runtime.CLAUDE_PRE_INIT_UI_KEYS
                and all(type(value) is str for value in frame.values()))

    def bridge__init_client_version(self, runtime, frame):
        """CI-4: the client version an init frame reports, only when it is a plain dotted number."""

        version = frame.get("claude_code_version")
        return version if isinstance(version, str) and runtime.re.fullmatch(r"\d+\.\d+\.\d+", version) else None

    def bridge__check_claude_init(self, runtime, frame, model, allowed, *, schema_held):
        CLAUDE_PERMISSION_MODE = runtime.CLAUDE_PERMISSION_MODE
        CLAUDE_SCHEMA_MIN_VERSION = runtime.CLAUDE_SCHEMA_MIN_VERSION
        """Return the first init-frame violation, or None when the frame is clean."""

        if frame.get("apiKeySource") != "none":
            return "api_key_source"
        if frame.get("model") != model:
            return "model_mismatch"
        plugins = frame.get("plugins")
        if not isinstance(plugins, list):
            return "plugin_not_allowed"
        violations = {runtime._plugin_violation(plugin) for plugin in plugins} - {None}
        if violations:
            # A plugin nothing allows outranks one COCOLO's settings should have disabled.
            return "plugin_not_allowed" if "plugin_not_allowed" in violations else "plugin_not_disabled"
        if frame.get("mcp_servers") != []:
            return "mcp_server_loaded"
        tools = frame.get("tools")
        if not isinstance(tools, list) or any(
            not isinstance(tool, str) or tool not in allowed for tool in tools
        ):
            return "tool_not_allowed"
        # CI-2: the client must report the mode COCOLO set. S47C-6: a frame that does not report it fails
        # closed like one that reports another mode (a missing plugin list already stops above).
        if frame.get("permissionMode") != CLAUDE_PERMISSION_MODE:
            return "permission_mode_mismatch"
        if "additional_directories" in frame and frame["additional_directories"] != []:
            return "additional_directories_present"
        # O10 VF-6: a client that reports a version too old to hold its result to the schema stops here.
        # No version, or one that cannot be read, is refused like an old one (review 040-vf-dr-code).
        if schema_held and runtime._client_version(frame.get("claude_code_version")) < CLAUDE_SCHEMA_MIN_VERSION:
            return "client_unsupported"
        # S47D-R4: auto-memory is off in every child's settings, so a reported memory source means something turned
        # it back on (a later build, managed policy, a memory store): stopped like any other unexpected source.
        if claude_init_reports_memory(frame):
            return "memory_present"
        return None

    def bridge__client_observation_code(self, runtime, value, allowed, fallback):
        return value if isinstance(value, str) and value in allowed else fallback

    def bridge__client_diagnostics(self, runtime, outcome, state):
        CLIENT_EXIT_CODE_MAX = runtime.CLIENT_EXIT_CODE_MAX
        CLIENT_EXIT_CODE_MIN = runtime.CLIENT_EXIT_CODE_MIN
        code = outcome.get("returncode")
        return {
            "exit_code": code if type(code) is int and CLIENT_EXIT_CODE_MIN <= code <= CLIENT_EXIT_CODE_MAX else None,
            "result_frame_seen": state["result_frame_seen"],
            "result_subtype": state["result_subtype"],
            "error_code": state["client_error_code"],
        }

    def bridge_launch(self, runtime, *, route, assignment, role_prompt, export, control, schema, executable, max_turns, worker_result_path=None):
        """Build the exact bridge launch, also used by the standalone owner-927 probe."""
        CLAUDE_TOOLS = runtime.CLAUDE_TOOLS
        model = route["model"]
        # O10 VF-1: the same strict schema a Codex child gets, so the client holds the result to it.
        original_schema, strict_schema = runtime.codex_schemas(schema, assignment=assignment)
        settings = runtime._private_file(
            control / "settings.json", runtime.json.dumps(runtime.claude_settings(model)).encode()
        )
        system_prompt = runtime._private_file(control / "role-prompt.md", role_prompt.encode())
        arguments = [
            executable, "-p",
            "--model", model,
            "--effort", route["effort"],
            "--tools", ",".join(CLAUDE_TOOLS),
            "--permission-mode", "dontAsk",
            "--setting-sources", CLAUDE_NO_SETTING_SOURCES,
            "--settings", str(settings),
            "--strict-mcp-config",
            "--no-session-persistence",
            "--output-format", "stream-json",
            "--input-format", "stream-json",
            "--verbose",
            # Partial messages give a long message liveness; fences below apply to them too.
            "--include-partial-messages",
            "--max-turns", str(max_turns),
            "--json-schema", strict_schema.decode(),
            "--append-system-prompt-file", str(system_prompt),
        ]
        # Match claude_runner.ClaudeTransport._write: one user message, then EOF.
        stdin_data = runtime.prompt_stdin(runtime.child_prompt(assignment, worker_result_path=worker_result_path),
                                         stream_json=True)
        return child_launch('claude', arguments, path='bridge').argv, stdin_data, original_schema

    def bridge_run_claude(self, runtime, *, ledger, project_id, run_handle, route, assignment, role_prompt, export, control, environ, deadline_seconds, max_turns, executable, schema, worker_result_path, _execution, raw_answer):
        refuse_native('claude', 'bridge')  # GL-SCOPE-1 backstop; bridge.dispatch refuses before its intent
        CLAUDE_HELPER_MODELS = runtime.CLAUDE_HELPER_MODELS
        CLAUDE_RUN_TOOLS = runtime.CLAUDE_RUN_TOOLS
        CLIENT_ERROR_CODES = runtime.CLIENT_ERROR_CODES
        CLIENT_RESULT_SUBTYPES = runtime.CLIENT_RESULT_SUBTYPES
        CLIENT_TOOL_NAMES = runtime.CLIENT_TOOL_NAMES
        model = route["model"]
        arguments, stdin_data, original_schema = self.bridge_launch(runtime, route=route, assignment=assignment,
            role_prompt=role_prompt, export=export, control=control, schema=schema, executable=executable,
            max_turns=max_turns, worker_result_path=worker_result_path)
        self.prepare_container_bridge(_execution, arguments, stdin_data, control.parent)
        state: dict[str, runtime.Any] = {
            "init": None, "result": None, "rate_limit_events": 0, "rate_limit_kept": 0,
            "result_frame_seen": False, "result_subtype": None, "client_error_code": None,
            "rate_limit_failed": False, "frames": 0,
            "models": set(),
            "helper_models": set(), "denial_count": 0, "denied_tools": set(), "pre_init_ui": 0,
        }
        activity = (runtime.ClaudeActivity(model, CLAUDE_RUN_TOOLS) if type(_execution) is runtime.ExecutionTicket
                    and _execution.activity_enabled() else None)

        def publish(category: str | None) -> None:
            if category is not None:
                try:
                    _execution.publish_activity(category)
                except runtime.ExecutionCustodyError:
                    raise runtime._Abort("monitor_unavailable") from None

        def on_frame(frame: dict[str, runtime.Any]) -> None:
            state["frames"] += 1
            kind = frame.get("type")
            # These are observed protocol facts, not failure causes or admission
            # evidence. Observe them even if the first frame fails the init check.
            if kind == "assistant" and frame.get("error") is not None:
                state["client_error_code"] = runtime._client_observation_code(
                    frame["error"], CLIENT_ERROR_CODES, "unrecognized_error"
                )
            if kind == "result":
                state["result_frame_seen"] = True
                state["result_subtype"] = runtime._client_observation_code(
                    frame.get("subtype"), CLIENT_RESULT_SUBTYPES, "unrecognized_result"
                )
            if state["init"] is None:
                if runtime._claude_pre_init_frame_ignored(frame):
                    # S47D-3: ignored and kept nowhere; only a few, and init must still come first of everything else.
                    state["pre_init_ui"] += 1
                    if state["pre_init_ui"] > runtime.CLAUDE_PRE_INIT_UI_FRAMES_MAX:
                        raise runtime._Abort("missing_init_frame")
                    return
                if kind != "system" or frame.get("subtype") != "init":
                    raise runtime._Abort("missing_init_frame")
                violation = runtime._check_claude_init(frame, model, CLAUDE_RUN_TOOLS, schema_held=True)
                if violation is not None:
                    raise runtime._Abort(f"init_{violation}")
                state["init"] = frame
                if activity is not None:
                    publish(activity.startup())
                return
            if kind == "rate_limit_event":
                # Every event goes to the ledger, which keeps each one that is more
                # restrictive than the run's earlier events.
                state["rate_limit_events"] += 1
                try:
                    kept = ledger.record_claude_rate_limit_event(
                        project_id,
                        run_handle=run_handle,
                        rate_limit_info=frame.get("rate_limit_info"),
                    )
                except (runtime.ContractError, runtime.LedgerError) as exc:
                    # The reading is lost, so say so in the ledger before stopping.
                    state["rate_limit_failed"] = True
                    with runtime.contextlib.suppress(runtime.ContractError, runtime.LedgerError):
                        ledger.record_observation_unavailable(
                            project_id, run_handle=run_handle, provider="claude",
                            phase="during", reason_code="observation_failed",
                        )
                    raise runtime._Abort("rate_limit_event_invalid") from exc
                state["rate_limit_kept"] += len(kept)
                # Paid usage or a rejection seen mid-run stops the child at once.
                if any(
                    record["record_type"] == "provider_billing"
                    and (record["paid_usage_usable"] is True or record["is_using_overage"] is True)
                    for record in kept
                ):
                    raise runtime._Abort("paid_usage_observed")
                if any(
                    record["record_type"] == "provider_headroom" and record["status"] == "rejected"
                    for record in kept
                ):
                    raise runtime._Abort("provider_rejected")
            elif kind == "result":
                state["result"] = frame
                denials = frame.get("permission_denials")
                if isinstance(denials, list):
                    state["denial_count"] += len(denials)
                    state["denied_tools"].update(
                        item["tool_name"] if isinstance(item, dict) and isinstance(item.get("tool_name"), str)
                        and item["tool_name"] in CLIENT_TOOL_NAMES else "other"
                        for item in denials)
                usage = frame.get("modelUsage")
                if isinstance(usage, dict):
                    for name in usage:
                        name = str(name)
                        if name == model:
                            continue
                        if name in CLAUDE_HELPER_MODELS:
                            state["helper_models"].add(name)
                        else:
                            state["models"].add(name)
            if kind == "stream_event":
                event = frame.get("event")
                event = event if isinstance(event, dict) else {}
                started = event.get("message") if event.get("type") == "message_start" else None
                if isinstance(started, dict) and started.get("model") is not None:
                    state["models"].add(str(started["model"]))
                block = event.get("content_block") if event.get("type") == "content_block_start" else None
                # A prohibited tool stops the child as soon as its call starts streaming.
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") not in CLAUDE_RUN_TOOLS:
                    raise runtime._Abort("claude_tool_not_allowed")
            if kind == "assistant":
                message = frame.get("message")
                served = message.get("model") if isinstance(message, dict) else None
                if served is not None:
                    state["models"].add(str(served))
                content = message.get("content") if isinstance(message, dict) else None
                # The init check proved the advertised tools; a later call outside
                # them stops the child at once, like a prohibited Codex item.
                if isinstance(content, list) and any(
                    isinstance(block, dict) and block.get("type") == "tool_use"
                    and block.get("name") not in CLAUDE_RUN_TOOLS
                    for block in content
                ):
                    raise runtime._Abort("claude_tool_not_allowed")
            # Work from another model is not this run's activity (the run is
            # marked rerouted); classify only after every fence above has passed.
            if activity is not None and not (state["models"] - {model}):
                try:
                    category = activity.observe(frame)
                except runtime.ClaudeActivityError as error:
                    _execution.fail_activity()
                    raise runtime._Abort(error.reason_code) from None
                publish(category)

        # Off unless the owner asked for frame shapes; then every frame is noted before any fence.
        shapes = runtime.event_shapes.recorder("claude", requested=model, effort=route["effort"], tools=CLAUDE_RUN_TOOLS)
        started = runtime.time.monotonic()
        launch = child_launch('claude', arguments, runtime.client_environment(environ, control.parent / "tmp"), path='bridge')
        try:
            outcome = runtime.run_child(
                launch.argv,
                stdin_data=stdin_data,
                environment=launch.environment,
                cwd=export,
                deadline_seconds=deadline_seconds,
                on_frame=runtime.event_shapes.recorded(shapes, on_frame),
                **({"_execution": _execution} if _execution is not None else {}),
            )
        except BaseException:
            runtime.event_shapes.finished(shapes)
            raise
        runtime.event_shapes.finished(shapes, outcome)
        report: dict[str, runtime.Any] = {
            "provider": "claude",
            "requested_model": model,
            "observed_model": (state["init"] or {}).get("model"),
            "effort": route["effort"],
            "wall_seconds": round(runtime.time.monotonic() - started, 3),
            "read_containment": "enforced",
            # A fallback after a clean init serves another model; any working model
            # other than the requested one leaves the result unreviewed.
            "rerouted": bool(state["models"] - {model}),
            "helper_models": sorted(state["helper_models"]),
            "rate_limit_event_recorded": state["rate_limit_kept"] > 0,
            "rate_limit_events": state["rate_limit_events"],
            "rate_limit_records_kept": state["rate_limit_kept"],
            "rate_limit_record_failed": state["rate_limit_failed"],
            "usage": None,
            "permission_denials": None,
            "client_diagnostics": runtime._client_diagnostics(outcome, state),
        }
        result_frame = state["result"]
        if isinstance(result_frame, dict):
            usage = result_frame.get("usage") if isinstance(result_frame.get("usage"), dict) else {}
            report["usage"] = {
                "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                # An API-list-price estimate reported by the client; never a charge.
                "api_equivalent_cost_usd_estimate": result_frame.get("total_cost_usd"),
            }
            report["model_usage"] = runtime._claude_model_usage(result_frame.get("modelUsage"))
        # L6.1: denials are kept as they are seen (every result frame), so a later clean frame never erases one.
        # The client's frame does not tell a refused read/write/network call from a harmless prompt, so any
        # denial fails closed. Names are the client's known tools or "other", never an arbitrary string.
        if isinstance(result_frame, dict):
            report["permission_denials"] = {"count": state["denial_count"], "tools": sorted(state["denied_tools"])}
        if state["denial_count"] > 0:
            # A denial wins over a concurrent stop: the stored reason never hides it.
            return None, {**report, "outcome": "claude_tool_not_allowed"}
        if "launch_refusal" in outcome:
            report["launch_refusal"] = outcome["launch_refusal"]
        if outcome["abort"] is not None:
            return None, {**report, "outcome": outcome["abort"]}
        if raw_answer is not None and isinstance(result_frame, dict):
            structured_answer = result_frame.get("structured_output")
            if type(structured_answer) is dict:
                try:
                    runtime._offer_raw_answer(raw_answer, runtime.json.dumps(structured_answer, ensure_ascii=False).encode())
                except (ValueError, RecursionError):
                    pass
            elif isinstance(result_frame.get("result"), str):
                runtime._offer_raw_answer(raw_answer, result_frame["result"].encode("utf-8", "replace"))
        missing = {**report, "outcome": "invalid_result", "result_validation_reason_code": "structured_output_missing"}
        if isinstance(result_frame, dict) and result_frame.get("subtype") == "error_max_structured_output_retries":
            # O10 VF-2: the client could not get a schema-valid result; recognised before the exit code,
            # which may be an error for it (review 040-vf-dr-code).
            return None, missing
        if outcome["returncode"] != 0 or not isinstance(result_frame, dict):
            return None, {**report, "outcome": "missing_result"}
        if result_frame.get("is_error") is not False or result_frame.get("subtype") != "success":
            return None, {**report, "outcome": "child_reported_error"}
        # O10 VF-5: the result is the client's validated object, never the text or a tool call's input,
        # with the strict schema's optional nulls removed as for Codex; the full validator follows.
        structured = result_frame.get("structured_output")
        if type(structured) is not dict:
            return None, missing
        try:
            result = runtime.remove_optional_nulls(structured, original_schema)
        except RecursionError:
            return None, {**report, "outcome": "unparseable_result"}
        return result, {**report, "outcome": "result"}

    def bridge_managed_settings_paths(self, runtime):
        MANAGED_SETTINGS_PATHS = runtime.MANAGED_SETTINGS_PATHS
        platform = "darwin" if runtime.sys.platform == "darwin" else "linux"
        return MANAGED_SETTINGS_PATHS[platform]

    def bridge_managed_preference_paths(self, runtime):
        MANAGED_PREFERENCE_PATHS = runtime.MANAGED_PREFERENCE_PATHS
        import pwd

        platform = "darwin" if runtime.sys.platform == "darwin" else "linux"
        user = pwd.getpwuid(runtime.os.getuid()).pw_name
        return tuple(
            path.format(user=user) for path in MANAGED_PREFERENCE_PATHS[platform]
        )

    def bridge_managed_instruction_paths(self, runtime):
        platform = "darwin" if runtime.sys.platform == "darwin" else "linux"
        return runtime.MANAGED_INSTRUCTION_PATHS[platform]

    def bridge_managed_instructions_present(self, runtime):
        """Whether a managed CLAUDE.md or managed rules folder exists (S47D-F1)."""

        return any(runtime.os.path.lexists(path) for path in runtime.managed_instruction_paths())

    def _managed_settings_present(self, runtime):
        return any(
            runtime.os.path.lexists(path)
            for path in (*runtime.managed_settings_paths(), *runtime.managed_preference_paths())
        )

    def bridge_managed_configuration_present(self, runtime):
        """Whether enterprise managed settings, MDM preferences or managed instructions exist for Claude Code."""

        return self._managed_settings_present(runtime) or runtime.managed_instructions_present()

    def bridge_check_context_boundary(self, runtime, workspace):
        """Refuse when Claude would load context from a directory above the export.

        The rule: no directory from the workspace up to `/` may hold CLAUDE.md,
        CLAUDE.local.md or a .claude directory. There is no exception for the
        user's own ~/.claude; workspaces live outside home, so one under home (an
        unusual scratch base) is refused rather than trusted.
        """

        current = workspace.resolve()
        while True:
            for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude"):
                if runtime.os.path.lexists(current / name):
                    raise runtime.BridgeRefused("context_boundary_violation")
            if current.parent == current:
                return
            current = current.parent

    def bridge__run_claude_billing_probe(self, runtime, arguments, *, environment, cwd, deadline_seconds, execution, observed):
        refuse_native('claude', 'billing')  # GL-SCOPE-2: recheck immediately before execution
        MAX_PROBE_EVENTS = runtime.MAX_PROBE_EVENTS
        from ..installed_catalogue import selected_model
        PROBE_MODEL = selected_model('billing_probe')
        """Fixed probe protocol; retain partial restrictions without claiming success.

        `observed`, when given, receives the client version the init frame reported (CI-4), even when the
        init check then stops the probe."""
        state: dict[str, runtime.Any] = {"init": False, "infos": [], "result": False, "pre_init_ui": 0}

        def on_frame(frame: dict[str, runtime.Any]) -> None:
            if not state["init"]:
                if runtime._claude_pre_init_frame_ignored(frame):
                    # S47D-3: as in the bridge run: ignored, bounded, and init still comes first of everything else.
                    state["pre_init_ui"] += 1
                    if state["pre_init_ui"] > runtime.CLAUDE_PRE_INIT_UI_FRAMES_MAX:
                        raise runtime._Abort("missing_init_frame")
                    return
                if frame.get("type") != "system" or frame.get("subtype") != "init":
                    raise runtime._Abort("missing_init_frame")
                if observed is not None:
                    observed["client_version"] = runtime._init_client_version(frame)
                violation = runtime._check_claude_init(frame, PROBE_MODEL)
                if violation is not None or frame.get("tools") != []:
                    raise runtime._Abort(f"init_{violation or 'tool_not_allowed'}")
                state["init"] = True
            elif frame.get("type") == "system" and frame.get("subtype") == "init":
                raise runtime._Abort("probe_init_duplicate")
            elif frame.get("type") in {"tool_use", "tool_result", "server_tool_use", "tool_progress"}:
                raise runtime._Abort("probe_tool_not_allowed")
            elif frame.get("type") == "rate_limit_event":
                state["infos"].append(frame.get("rate_limit_info"))
                if len(state["infos"]) >= MAX_PROBE_EVENTS:
                    raise runtime._Abort("too_many_rate_limit_events")
                if state["result"]:
                    raise runtime._Abort("probe_event_after_result")
                # Classify only; the worker later normalizes with the original
                # account/time and retains the event even when stopping here.
                try:
                    headroom, billing = runtime.claude_rate_limit_records(frame.get("rate_limit_info"),
                        account_fingerprint="0"*64, observed_at_ms=0)
                except runtime.ContractError:
                    pass  # Preserve malformed metadata for incomplete normalization.
                else:
                    if billing["paid_usage_usable"] is True or billing["is_using_overage"] is True:
                        raise runtime._Abort("paid_usage_observed")
                    if headroom["status"] == "rejected":
                        raise runtime._Abort("provider_rejected")
            elif frame.get("type") == "result":
                if state["result"]:
                    raise runtime._Abort("probe_result_duplicate")
                state["result"] = True
                if frame.get("is_error") is not False or frame.get("subtype") != "success":
                    raise runtime._Abort("probe_result_invalid")
            elif frame.get("type") in {"assistant", "user"}:
                message = frame.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, list) and any(isinstance(item, dict) and item.get("type") in {
                        "tool_use", "tool_result", "server_tool_use"} for item in content):
                    raise runtime._Abort("probe_tool_not_allowed")

        try:
            launch = child_launch('claude', arguments, environment, path='billing')
            outcome = runtime.run_child(launch.argv, environment=launch.environment, cwd=cwd,
                deadline_seconds=deadline_seconds, on_frame=on_frame, _execution=execution)
        except BaseException:
            # run_child still owns actual cleanup. Retaining an observed restriction
            # grants neither a successful probe nor confirmed execution release.
            return state["infos"], "probe_process_failed"
        reason = outcome["abort"]
        if reason is None:
            if outcome["returncode"] != 0:
                reason = "probe_process_failed"
            elif not state["result"]:
                reason = "probe_result_missing"
        return state["infos"], reason

    def bridge_claude_billing_probe(self, runtime, environ, *, project_root, untrusted):
        refuse_native('claude', 'billing')  # GL-SCOPE-2: before setup or client access
        PROBE_DEADLINE_SECONDS = runtime.PROBE_DEADLINE_SECONDS
        PROBE_EFFORT = runtime.PROBE_EFFORT
        from ..installed_catalogue import selected_model
        PROBE_MODEL = selected_model('billing_probe')
        PROBE_PROMPT = runtime.PROBE_PROMPT
        """Run one minimal locked Claude turn; return every rate_limit_info it reported
        and why it failed, if it did.

        The events seen are returned even when the probe aborts or times out, so
        the ledger never loses a restriction the probe already received.

        It uses a little subscription allowance but is never metered: it refuses an
        API-key or alternate-backend environment, runs Haiku at low effort with no
        tools in an empty private directory, and keeps only the rate-limit events.
        """

        from ..claude_host import check_backend

        if runtime.api_keys_present(environ):
            raise runtime.BridgeRefused("a provider API key is set")
        workspace = runtime.private_workspace("probe-", claude=True, project_root=project_root)
        try:
            refusal = self.managed_configuration_refusal(runtime)
            if refusal is not None:
                raise runtime.BridgeRefused(refusal)
            empty = workspace / "export"
            control = workspace / "control"
            check_backend(environ, empty)
            executable, _ = runtime.resolve_client("claude", untrusted=untrusted)
            settings = runtime._private_file(
                control / "settings.json", runtime.json.dumps(runtime.claude_settings(PROBE_MODEL)).encode()
            )
            arguments = [
                executable, "-p",
                "--model", PROBE_MODEL,
                "--effort", PROBE_EFFORT,
                "--tools", "",
                "--permission-mode", "dontAsk",
                "--setting-sources", CLAUDE_NO_SETTING_SOURCES,
                "--settings", str(settings),
                "--strict-mcp-config",
                "--no-session-persistence",
                "--output-format", "stream-json",
                "--verbose",
                "--max-turns", "1",
                "--",
                PROBE_PROMPT,
            ]
            launch = child_launch('claude', arguments, runtime.client_environment(environ, workspace / "tmp"), path='billing')
            return runtime._run_claude_billing_probe(
                launch.argv,
                environment=launch.environment,
                cwd=empty,
                deadline_seconds=PROBE_DEADLINE_SECONDS,
            )
        finally:
            runtime.remove_private_directory(workspace)

    def bridge__claude_role_prompt(self, runtime, bundle_root, route):
        from ..learning_engine import _claude_agent_artifacts

        agent_type = route.get("agent_type", route.get("role"))
        if not isinstance(agent_type, str):
            raise runtime.BridgeRefused("route agent is invalid")
        agent_bytes, prompt, _ = _claude_agent_artifacts(bundle_root, route, agent_type)
        expected = route.get("execution_configuration", {}).get("agent_digest")
        if runtime.hashlib.sha256(agent_bytes).hexdigest() != expected:
            raise runtime.BridgeRefused("installed Claude agent differs from the routed configuration")
        try:
            runtime.parse_claude_agent(agent_bytes)
        except runtime.CatalogError as exc:
            raise runtime.BridgeRefused("installed Claude agent is invalid") from exc
        return prompt

    def providers_parse_claude_auth_status(self, runtime, raw, *, digest_key, observed_at_ms, client, client_version):
        CLAUDE_AUTH_METHODS = runtime.CLAUDE_AUTH_METHODS
        CLAUDE_SUBSCRIPTION_TYPES = runtime.CLAUDE_SUBSCRIPTION_TYPES
        """Turn `claude auth status --json` output into a fingerprinted identity."""

        try:
            data = runtime.json.loads(raw)
        except (TypeError, ValueError, RecursionError) as exc:
            raise runtime.ContractError("Claude auth status is not JSON") from exc
        if not isinstance(data, dict):
            raise runtime.ContractError("Claude auth status is not an object")
        logged_in = data.get("loggedIn")
        if not isinstance(logged_in, bool):
            raise runtime.ContractError("Claude auth status lacks a login state")
        record = runtime._record(
            "provider_identity",
            {
                "provider": "claude",
                "account_fingerprint": runtime._fingerprint(
                    digest_key, "claude", data.get("orgId"), data.get("email")
                ),
                "logged_in": logged_in,
                "auth_method": runtime._allowed(data.get("authMethod"), CLAUDE_AUTH_METHODS),
                "subscription_type": runtime._allowed(
                    data.get("subscriptionType"), CLAUDE_SUBSCRIPTION_TYPES
                ),
                "plan_type": None,
                "client_path": client[0],
                "client_sha256": client[1],
                "client_version": runtime._version_or_none(client_version),
                "observed_at_ms": observed_at_ms,
            },
        )
        return runtime.validate_provider_identity(record)

    def providers_observe_claude(self, runtime, *, digest_key, observed_at_ms, tmpdir, environ, popen, timeout, untrusted):
        refuse_native('claude', 'observation')  # GL-SCOPE-1
        caller = runtime.os.environ if environ is None else environ
        runtime._require_no_api_keys(caller)
        executable, client_sha256 = runtime.resolve_client("claude", untrusted=untrusted)
        launch = child_launch('claude', [executable, "auth", "status", "--json"],
                              runtime.client_environment(caller, tmpdir), purpose='diagnostic')
        output = runtime._bounded_output(
            launch.argv,
            environment=launch.environment,
            timeout=timeout,
            popen=popen,
        )
        version = runtime.read_client_version(
            "claude", executable, environ=caller, tmpdir=tmpdir, popen=popen, timeout=timeout
        )
        return [
            runtime.parse_claude_auth_status(
                output,
                digest_key=digest_key,
                observed_at_ms=observed_at_ms,
                client=(executable, client_sha256),
                client_version=version,
            )
        ]

    def providers_claude_rate_limit_records(self, runtime, rate_limit_info, *, account_fingerprint, observed_at_ms, run_id, phase, probe_id):
        CLAUDE_OVERAGE_DISABLED_REASONS = runtime.CLAUDE_OVERAGE_DISABLED_REASONS
        CLAUDE_WINDOW_MINUTES = runtime.CLAUDE_WINDOW_MINUTES
        """Turn one stream `rate_limit_info` object into headroom and billing records."""

        if not isinstance(rate_limit_info, dict):
            raise runtime.ContractError("Claude rate-limit event is invalid")
        status = rate_limit_info.get("status")
        if status not in {"allowed", "allowed_warning", "rejected"}:
            raise runtime.ContractError("Claude rate-limit status is invalid")
        windows: list[dict[str, runtime.Any]] = []
        unified = rate_limit_info.get("unifiedWindows")
        entries = (
            [(scope, value) for scope, value in sorted(unified.items())]
            if isinstance(unified, dict)
            else [(rate_limit_info.get("rateLimitType"), rate_limit_info)]
        )
        for scope, entry in entries:
            if not isinstance(entry, dict):
                raise runtime.ContractError("Claude rate-limit window is invalid")
            utilization = entry.get("utilization")
            if utilization is not None and (
                isinstance(utilization, bool)
                or not isinstance(utilization, (int, float))
                or not 0 <= utilization <= 1
            ):
                raise runtime.ContractError("Claude utilization must be a fraction")
            if entry.get("status") == "rejected":
                status = "rejected"
            label = runtime._scope(scope)
            windows.append({
                "window_minutes": CLAUDE_WINDOW_MINUTES.get(label or ""),
                "scope": label,
                "used_percent": None if utilization is None else float(utilization) * 100,
                "resets_at": runtime._timestamp_ms(entry.get("resetsAt")),
            })
        using = rate_limit_info.get("isUsingOverage")
        using = using if isinstance(using, bool) else None
        overage = rate_limit_info.get("overageStatus")
        overage = overage if overage in {"allowed", "allowed_warning", "rejected"} else None
        reason = runtime._allowed(
            rate_limit_info.get("overageDisabledReason"), CLAUDE_OVERAGE_DISABLED_REASONS
        )
        # Overage counts as unusable only on exact evidence: not in use, rejected,
        # and an allow-listed reason. Anything else is usable or unknown, and both
        # deny admission.
        if using is True or overage in {"allowed", "allowed_warning"}:
            paid_usable: bool | None = True
        elif using is False and overage == "rejected" and reason is not None:
            paid_usable = False
        else:
            paid_usable = None
        common = {"provider": "claude", "account_fingerprint": account_fingerprint,
                  **({"probe_id": probe_id} if probe_id is not None else {})}
        if run_id is not None and phase is None:
            phase = "during"
        return [
            runtime.validate_provider_headroom(runtime._record("provider_headroom", {
                **common, "windows": windows, "status": status, "run_id": run_id,
                "phase": phase, "observed_at_ms": observed_at_ms,
            })),
            runtime.validate_provider_billing(runtime._record("provider_billing", {
                **common,
                "paid_usage_usable": paid_usable,
                "has_credits": None,
                "spend_control_reached": None,
                "unlimited": None,
                "ordinary_usage_allowed": None,
                "is_using_overage": using,
                "overage_status": overage,
                "overage_disabled_reason": reason,
                "run_id": run_id,
                "phase": phase,
                "observed_at_ms": observed_at_ms,
            })),
        ]

    pre_effect_transport = MappingProxyType({'kind': 'blocking-pre-tool-use', 'enabled': False})
    aggregate_status = True
    ordinary_usage_evidence = False
    billing_bootstrap = True
    model_usage_details = True
    input_includes_cache_reads = False
    read_containment = 'enforced'

    def host_markers(self, environ):
        return (bool(environ.get('CLAUDECODE')),
                environ.get('CLAUDECODE') == '1' and bool(environ.get('CLAUDE_CODE_SESSION_ID')))

    def parse_client_version(self, raw):
        from ..learning_contracts import parse_semver
        if not isinstance(raw, (str, bytes)) or len(raw) > 256:
            return None
        if isinstance(raw, bytes):
            try:
                raw = raw.decode('utf-8', errors='strict')
            except UnicodeDecodeError:
                return None
        match = re.fullmatch(r'([0-9.]+)(?: \(Claude Code\))?', raw.strip()) if isinstance(raw, str) else None
        return match[1] if match and parse_semver(match[1]) is not None else None

    def identity_refusal(self, identity):
        from ..learning_contracts import CLAUDE_SUBSCRIPTION_TYPES
        if not (identity['logged_in'] and identity['auth_method'] == 'claude.ai'
                and identity['subscription_type'] in CLAUDE_SUBSCRIPTION_TYPES):
            return 'claude_subscription_missing'
        return None

    def credits_waived(self, record, attestation):
        return False

    def spend_allowed(self, billing):
        return True

    def spend_reached(self, billing):
        return False

    def role_prompt(self, runtime, bundle_root, route):
        return runtime._claude_role_prompt(bundle_root, route)

    def managed_configuration_refusal(self, runtime):
        if not runtime.managed_configuration_present():
            return None
        # Managed settings keep their own name; only managed instructions alone are named as such (S47D-F1).
        if runtime.managed_instructions_present() and not self._managed_settings_present(runtime):
            return 'managed_instructions_present'
        return 'managed_settings_present'

    def workspace_needs_context_guard(self):
        return True

    def validate_launch_client(self, runtime, identity, executable, environ, workspace):
        CLAUDE_SCHEMA_MIN_VERSION = runtime.CLAUDE_SCHEMA_MIN_VERSION
        if runtime._client_version(identity['client_version']) < CLAUDE_SCHEMA_MIN_VERSION:
            raise runtime.BridgeRefused('provider client cannot hold its result to the schema')

    def run_admitted(self, runtime, **arguments):
        result, report = self.run_read_only(**arguments)
        if report['rate_limit_record_failed']:
            report.setdefault('observations_unavailable', []).append(
                {'phase': 'during', 'reason_code': 'observation_failed'})
        elif report['rate_limit_events'] == 0:
            runtime._record_unavailable(arguments['ledger'], arguments['project_id'], arguments['run_handle'],
                self.provider_id, 'during', 'no_rate_limit_event', report)
        return result, report

    def usage_details(self, runtime, report):
        return {'models': report.get('model_usage', []),
                'helper_models': sorted(name for name in report.get('helper_models', [])
                                        if name in runtime.SUPPORTED_MODELS)}

    def observe_snapshot(self, *, project_root, run_id, phase, **arguments):
        return self.observe(**arguments)

    worker_usage_fields = ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')

    def billing_probe_arguments(self, runtime, workspace, executable):
        from ..installed_catalogue import selected_model
        from ..learning_contracts import canonical_json
        model = selected_model('billing_probe')
        settings = runtime._private_file(workspace / 'control/settings.json',
                                        canonical_json(runtime.claude_settings(model)))
        return tuple(child_launch('claude', [executable, '-p', '--model', model, '--effort', runtime.PROBE_EFFORT,
            '--tools', '', '--permission-mode', 'dontAsk', '--setting-sources', CLAUDE_NO_SETTING_SOURCES, '--settings', str(settings),
            '--strict-mcp-config', '--no-session-persistence', '--output-format', 'stream-json', '--verbose',
            '--max-turns', '1', '--', runtime.PROBE_PROMPT], path='billing').argv)

    def rate_limit_records(self, *args, **kwargs):
        from .. import providers
        return providers.claude_rate_limit_records(*args, **kwargs)

    def preflight_tools(self, runtime):
        return list(runtime.CLAUDE_TOOLS)

    def preflight_items(self, runtime):
        return None

    def run_worker(self, runtime, common, *, run_handle, recorder, client_sha256, schema):
        if recorder is None or type(run_handle) is not str or client_sha256 is None:
            raise runtime.CodexWorkerError()
        _, max_turns = runtime.bridge.effective_dispatch_limits(common['route'], common['assignment'])
        return runtime._RUN_CLAUDE(ledger=recorder, run_handle=run_handle, max_turns=max_turns,
                                  schema=schema, **common)

    def status_rank(self, status):
        return {None: 0, 'allowed': 0, 'allowed_warning': 1, 'rejected': 2}[status]

    def restriction_windows(self, record):
        if record['windows']:
            return record['windows']
        if self.status_rank(record['status']) > 0:
            return [{'scope': None, 'window_minutes': None, 'used_percent': None, 'resets_at': None}]
        return []

    def preparation_refusal(self, runtime, environ, export, executable, workspace):
        from .claude_host import check_backend
        try:
            check_backend(environ, export)
        except Exception:
            return 'preparation_backend_refused'
        return None

    def check_backend(self, environ, root):
        from .claude_host import check_backend
        return check_backend(environ, root)

    def run_billing_probe(self, runtime, *args, **kwargs):
        return runtime._run_claude_billing_probe(*args, **kwargs)

    def retain_probe_headroom(self, record, state):
        return record['status'] != 'allowed' or state not in {'ample', None}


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

