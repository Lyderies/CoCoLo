"""Codex's existing subscription-only, read-only execution boundary."""
from ..child_launch import CodexPersonalInstructionsRefused, check_codex_personal_instructions, child_launch, refuse_native

from types import MappingProxyType
from .read_only import ReadOnlyAdapter
from .gate_transport import GateAdapter

from pathlib import Path
from typing import Any
import hashlib
import tomllib


class CodexAdapter(GateAdapter, ReadOnlyAdapter):
    def open_runner_session(self, policy):
        from .codex_runner import CodexTransport
        return CodexTransport(policy)

    runner_weighted_usage = True

    provider_id = 'codex'
    expected_role_map = MappingProxyType({'inventory': 'codex_agents_researcher', 'research': 'codex_agents_researcher', 'planning': 'codex_agents_planner', 'coding': 'codex_agents_implementation_worker', 'security': 'codex_agents_security_reviewer', 'verification': 'codex_agents_verification_worker'})
    version = '1.0.0'
    api_version = 1
    efforts = ('low', 'medium', 'high', 'xhigh', 'max', 'ultra')
    modes = ('read-only',)
    usage_fields = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens')
    agent_format = 'codex-toml'
    agent_aliases = (None,)

    def container_login_command(self):
        """S20: interactive owner sign-in, using only the mounted CoCoLo login."""
        return tuple(child_launch('codex', ['/usr/local/bin/codex', 'login', '--device-auth'], purpose='login').argv)

    def prepare_container_bridge(self, execution, arguments, stdin_data, workspace):
        from ..owned_execution import ExecutionTicket
        if type(execution) is ExecutionTicket and execution.container_enabled():
            try:
                registry = execution._registry
                entry = registry._entry(execution)
                launcher = registry.container_launch
                intent = launcher.journal.container_entry(entry.key.bridge_run_id)
                with launcher._stops_lock:
                    reserved = launcher._admissions.get(intent['run_handle']) if intent else None
                    if reserved is not None:
                        from ..login_store import validate_login
                        selected = validate_login(reserved.selected, require_writer=True)
                        if selected.provider != 'codex':
                            raise ValueError('wrong login provider')
                        home = selected.path
                    else:
                        name = dict(launcher.config.login_names).get('codex')
                        from ..login_store import _NAME, _plain_path
                        if not isinstance(name, str) or not _NAME.fullmatch(name):
                            raise ValueError('unnamed login')
                        home = _plain_path(launcher.current_runtime().state_root / 'logins' / 'codex' / name)
            except (AttributeError, KeyError, OSError, TypeError, ValueError):
                raise CodexPersonalInstructionsRefused('<unnamed container login home>', home=True) from None
            check_codex_personal_instructions({'CODEX_HOME': str(home)})
            execution.prepare_container(self, {'bridge_argv': tuple(arguments), 'bridge_stdin': stdin_data,
                'workspace': str(workspace)}, workspace)
            return True
        return super().prepare_container_bridge(execution, arguments, stdin_data, workspace)

    def container_command(self, request, *, container_home=None):
        """S20: LoginStore supplies the selected host home outside the bridge payload."""
        if not isinstance(request, dict):
            raise ValueError('a nonempty contained prompt is required')
        if '_codex_home' in request:
            raise ValueError('invalid contained bridge request; owner fields are not accepted')
        if container_home is None:
            raise CodexPersonalInstructionsRefused('<unnamed container login home>', home=True)
        check_codex_personal_instructions({'CODEX_HOME': str(container_home)})
        if isinstance(request, dict) and 'bridge_argv' in request:
            self.container_stdin(request)
            return self.container_bridge_command(request, '/usr/local/bin/codex')
        self.container_stdin(request)
        return tuple(child_launch('codex', ['/usr/local/bin/codex', 'exec', '--sandbox', 'read-only', '--json', '-'], path='container', container_home=container_home).argv)

    def container_stdin(self, request):
        if isinstance(request, dict) and 'bridge_argv' in request:
            return self.container_bridge_stdin(request)
        from ..bridge import prompt_stdin
        prompt = request.get('prompt') if isinstance(request, dict) else None
        if not isinstance(prompt, str) or not prompt or '\0' in prompt:
            raise ValueError('a nonempty contained prompt is required')
        return prompt_stdin(prompt)

    def open_gate_session(self, gate, **arguments):
        """S18 owned stdio path; admission of write children stays disabled."""
        from .codex_gate import open_session
        return open_session(gate, **arguments)

    def client_check_terminal_frame(self, frame):
        return frame.get('type') == 'turn.completed'

    def client_check_run(self, runtime, **arguments):
        return self.bridge_run_codex(runtime, **arguments)

    def run_read_only(self, **arguments):
        from .. import bridge
        return bridge.run_codex(**arguments)

    def observe(self, **arguments):
        from ..providers import observe_codex
        return observe_codex(**arguments)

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


    def bridge__command_limit(self, runtime, route, assignment):
        """The nominal tool-call limit of a Codex run: the lower of the route's and the assignment's.

        A dispatched route always carries its bounds (validate_assignment checks them); a caller that
        names only a model and effort is held to the assignment's own bound, never refused here. When
        neither names a limit there is none: None, which the run reports as such (VF-INV-e).
        """

        limits = [bounds["max_tool_calls"] for bounds in (route.get("bounds"), assignment.get("bounds"))
                  if isinstance(bounds, dict) and type(bounds.get("max_tool_calls")) is int]
        return min(limits) if limits else None

    def bridge__count_command(self, runtime, state, kind, identifier):
        """Count one command item once, whether the stream names it, starts it or only completes it."""

        if type(identifier) is str and identifier:
            if identifier not in state["command_ids"]:
                state["command_ids"].add(identifier)
                state["commands"] += 1
        elif kind == "item.started":
            state["commands"] += 1
            state["open_unnamed"] += 1
        elif state["open_unnamed"] > 0:
            state["open_unnamed"] -= 1
        else:
            state["commands"] += 1

    def bridge__event_label(self, runtime, value):
        CODEX_DENIED_ITEM_LABELS = runtime.CODEX_DENIED_ITEM_LABELS
        """A fixed protocol label, never arbitrary child-authored event text."""

        if type(value) is not str or len(value) > 64:
            return "unknown"
        return value if value in CODEX_DENIED_ITEM_LABELS else "unknown"

    def bridge_launch(self, runtime, *, route, assignment, role_prompt, export, control, schema, executable, worker_result_path=None, child_environment=None):
        """Build the exact bridge launch, also used by the standalone owner-927 probe."""
        CODEX_APPROVAL_SETTING = runtime.CODEX_APPROVAL_SETTING
        CODEX_DEVELOPER_INSTRUCTIONS_KEY = runtime.CODEX_DEVELOPER_INSTRUCTIONS_KEY
        model = route["model"]
        original_schema, strict_schema = runtime.codex_schemas(schema, assignment=assignment)
        schema_path = runtime._private_file(
            control / "result.schema.json",
            strict_schema,
        )
        last_message = control / "last-message.json"
        arguments = [
            executable, "exec",
            "-m", model,
            "-c", f"model_reasoning_effort={route['effort']}",
            "-s", "read-only",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "-c", CODEX_APPROVAL_SETTING,
            # The verified instructions of the routed role, as a native child would get.
            "-c", f"{CODEX_DEVELOPER_INSTRUCTIONS_KEY}={runtime._toml_string(role_prompt)}",
            "--skip-git-repo-check",
            "-C", str(export),
            "--json",
            "--output-schema", str(schema_path),
            "-o", str(last_message),
            "-",
        ]
        stdin_data = runtime.prompt_stdin(runtime.child_prompt(assignment, worker_result_path=worker_result_path))
        return child_launch('codex', arguments, child_environment, path='bridge').argv, stdin_data, original_schema

    def bridge_run_codex(self, runtime, *, ledger, project_id, route, assignment, export, control, schema, environ, deadline_seconds, executable, worker_result_path, role_prompt, _execution, raw_answer):
        refuse_native('codex', 'bridge')  # GL-SCOPE-1 backstop; bridge.dispatch refuses before its intent
        try:
            CODEX_ALLOWED_EVENTS = runtime.CODEX_ALLOWED_EVENTS
            CODEX_ALLOWED_ITEMS = runtime.CODEX_ALLOWED_ITEMS
            CODEX_ITEM_EVENTS = runtime.CODEX_ITEM_EVENTS
            CODEX_REROUTE_EVENTS = runtime.CODEX_REROUTE_EVENTS
            MAX_RESULT_BYTES = runtime.MAX_RESULT_BYTES
            _SCRUB_MARGIN_BYTES = runtime._SCRUB_MARGIN_BYTES
            model = route["model"]
            environment = runtime.client_environment(environ, control.parent / 'tmp')
            check_codex_personal_instructions(environment)
            arguments, stdin_data, original_schema = self.bridge_launch(runtime, route=route, assignment=assignment,
                role_prompt=role_prompt, export=export, control=control, schema=schema, executable=executable,
                worker_result_path=worker_result_path, child_environment=environment)
            last_message = control / "last-message.json"
            contained = self.prepare_container_bridge(_execution, arguments, stdin_data, control.parent)
            # VF-INV-e: the host counts the child's model turns and commands, and stops it above the
            # nominal tool-call limit (the client has no limit of its own).
            command_limit = runtime._command_limit(route, assignment)
            state: dict[str, runtime.Any] = {
                "usage": None, "rerouted": False, "observed_model": None, "failed": False,
                "container_result": None, "turns": 0, "commands": 0, "peak_input": None, "command_ids": set(), "open_unnamed": 0,
            }
            activity = (runtime.CodexActivity() if type(_execution) is runtime.ExecutionTicket
                        and _execution.activity_enabled() else None)

            def on_frame(frame: dict[str, runtime.Any]) -> None:
                kind = frame.get("type")
                if not isinstance(kind, str):
                    raise runtime._Abort("codex_tool_not_allowed:unknown")
                if kind in CODEX_REROUTE_EVENTS:
                    state["rerouted"] = True
                elif kind not in CODEX_ALLOWED_EVENTS:
                    raise runtime._Abort(f"codex_tool_not_allowed:{runtime._event_label(kind)}")
                elif kind in CODEX_ITEM_EVENTS:
                    item = frame.get("item")
                    item_type = item.get("type") if isinstance(item, dict) else None
                    if not isinstance(item_type, str) or item_type not in CODEX_ALLOWED_ITEMS:
                        raise runtime._Abort(f"codex_tool_not_allowed:{runtime._event_label(item_type)}")
                    if contained and kind == 'item.completed' and item_type == 'agent_message':
                        state['container_result'] = item.get('text')
                    if item_type == "command_execution" and kind != "item.updated":
                        runtime._count_command(state, kind, item.get("id"))
                        if command_limit is not None and state["commands"] > command_limit:
                            raise runtime._Abort("tool_call_limit_exceeded")
                for key in ("model", "to_model"):
                    value = frame.get(key)
                    if isinstance(value, str):
                        state["observed_model"] = value
                        if value != model:
                            state["rerouted"] = True
                if kind == "turn.completed":
                    state["turns"] += 1
                if kind == "turn.completed" and isinstance(frame.get("usage"), dict):
                    usage = frame["usage"]
                    peak = usage.get("input_tokens")
                    if type(peak) is int and peak >= 0:
                        state["peak_input"] = max(state["peak_input"] or 0, peak)
                    state["usage"] = {
                        name: usage.get(name)
                        for name in (
                            "input_tokens", "cached_input_tokens", "output_tokens",
                            "reasoning_output_tokens",
                        )
                    }
                if usage_cutoff_event(frame):
                    raise runtime._Abort('usage_exhausted')
                if kind in {"turn.failed", "error"}:
                    state["failed"] = True
                if activity is not None and not state["rerouted"] and not state["failed"]:
                    try:
                        category = activity.observe(frame)
                    except runtime.CodexActivityError as error:
                        _execution.fail_activity()
                        raise runtime._Abort(error.reason_code) from None
                    if category is not None:
                        try:
                            _execution.publish_activity(category)
                        except runtime.ExecutionCustodyError:
                            raise runtime._Abort("monitor_unavailable") from None

            shapes = runtime.event_shapes.recorder("codex", requested=route["model"], effort=route["effort"])
            started = runtime.time.monotonic()
            launch = child_launch('codex', arguments, environment, path='bridge')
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
            report = {
                "provider": "codex",
                "requested_model": model,
                "observed_model": state["observed_model"] or model,
                "effort": route["effort"],
                "wall_seconds": round(runtime.time.monotonic() - started, 3),
                "read_containment": "advisory",
                "rerouted": state["rerouted"],
                "usage": state["usage"],
                "codex_turns": state["turns"],
                "codex_commands": state["commands"],
                "peak_turn_input_tokens": state["peak_input"],
                "command_limit": command_limit,
            }
            if "launch_refusal" in outcome:
                report["launch_refusal"] = outcome["launch_refusal"]
            if outcome["abort"] is not None:
                return None, {**report, "outcome": outcome["abort"]}
            if outcome["returncode"] != 0 or state["failed"]:
                return None, {**report, "outcome": "child_reported_error"}
            if contained:
                text = state['container_result']
                if not isinstance(text, str):
                    return None, {**report, "outcome": "missing_result"}
                raw = text.encode('utf-8')
            else:
                try:
                    raw = _last_message(last_message, MAX_RESULT_BYTES + 1 + _SCRUB_MARGIN_BYTES)
                except OSError:
                    return None, {**report, "outcome": "missing_result"}
            if raw_answer is not None:
                runtime._offer_raw_answer(raw_answer, raw)
            if len(raw) > MAX_RESULT_BYTES:
                return None, {**report, "outcome": "unparseable_result"}
            result = runtime._result_object(raw.decode("utf-8", "replace"))
            if result is None:
                return None, {**report, "outcome": "unparseable_result"}
            # The strict schema makes Codex fill optional keys with null; remove those
            # so the result goes through the ordinary validation unchanged.
            try:
                normalized = runtime.remove_optional_nulls(result, original_schema)
            except RecursionError:
                # Some supported JSON parsers accept deeper values than this schema
                # projection can traverse. Preserve the ordinary failed-result fence.
                return None, {**report, "outcome": "unparseable_result"}
            return normalized, {**report, "outcome": "result"}
        except CodexPersonalInstructionsRefused as error:
            return None, {'provider': 'codex', 'requested_model': route['model'], 'observed_model': None,
                          'effort': route['effort'], 'wall_seconds': 0, 'read_containment': 'advisory',
                          'rerouted': False, 'usage': None, 'outcome': error.reason_code,
                          'launch_refusal': error.message}

    def bridge_codex_managed_configuration_present(self, runtime):
        CODEX_MANAGED_PATHS = runtime.CODEX_MANAGED_PATHS
        CODEX_SYSTEM_DIRECTORY = runtime.CODEX_SYSTEM_DIRECTORY
        """Whether Codex system or managed configuration, or MDM preferences, exist."""

        import pwd

        account = pwd.getpwuid(runtime.os.getuid())
        platform = "darwin" if runtime.sys.platform == "darwin" else "linux"
        if any(
            runtime.os.path.lexists(path.format(home=account.pw_dir, user=account.pw_name))
            for path in CODEX_MANAGED_PATHS[platform]
        ):
            return True
        try:
            names = runtime.os.listdir(CODEX_SYSTEM_DIRECTORY)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return any(name.endswith(".toml") for name in names)

    def bridge__codex_role_prompt(self, runtime, bundle_root, route):
        """The routed Codex role's developer instructions, verified against the run.

        They come from the role's agent file in the project (the packaged role or
        the mapped project agent), and both the file and the instructions must
        hash to what the route's execution configuration recorded, so the child
        runs the configuration the ledger binds.
        """

        import tomllib

        from ..learning_engine import _read_managed_bytes

        agent_type = route.get("agent_type", route.get("role"))
        if not isinstance(agent_type, str):
            raise runtime.BridgeRefused("route agent is invalid")
        relative = route.get("agent_path") or f".codex/agents/{agent_type}.toml"
        configuration = route.get("execution_configuration", {})
        if (
            not isinstance(relative, str)
            or runtime.PurePosixPath(relative).parent != runtime.PurePosixPath(".codex/agents")
            or runtime.PurePosixPath(relative).suffix != ".toml"
        ):
            raise runtime.BridgeRefused("route agent is invalid")
        try:
            agent_bytes = _read_managed_bytes(bundle_root, relative, max_bytes=1_048_576)
            agent = tomllib.loads(agent_bytes.decode("utf-8"))
        except (runtime.ContractError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            raise runtime.BridgeRefused("installed Codex agent is unavailable") from exc
        if runtime.hashlib.sha256(agent_bytes).hexdigest() != configuration.get("agent_digest"):
            raise runtime.BridgeRefused("installed Codex agent differs from the routed configuration")
        prompt = agent.get("developer_instructions")
        if (
            agent.get("name") != agent_type
            or not isinstance(prompt, str)
            or not prompt
            or runtime.hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            != configuration.get("prompt_digest")
        ):
            raise runtime.BridgeRefused("installed Codex agent differs from the routed configuration")
        return prompt

    def providers_codex_exec_options(self, runtime, executable, *, environ, tmpdir, popen, timeout):
        refuse_native('codex', 'observation')  # GL-SCOPE-1: refused, never read as "no options"
        HELP_OPTION_PATTERN = runtime.HELP_OPTION_PATTERN
        """The long options the resolved client's `codex exec --help` lists; empty on failure.

        Help makes no model call and loads no configuration.
        """

        try:
            launch = child_launch('codex', [executable, "exec", "--help"],
                                  runtime.client_environment(environ, tmpdir), purpose='diagnostic')
            output = runtime._bounded_output(
                launch.argv,
                environment=launch.environment,
                timeout=timeout,
                popen=popen,
            )
        except runtime.ContractError:
            return frozenset()
        return frozenset(
            match.decode("ascii") for match in HELP_OPTION_PATTERN.findall(output)
        )

    def providers_parse_codex_rate_limits(self, runtime, result, *, digest_key, observed_at_ms, client, client_version, run_id, phase):
        CODEX_PLAN_TYPES = runtime.CODEX_PLAN_TYPES
        """Turn an `account/rateLimits/read` result into identity, headroom and billing."""

        snapshot = result.get("rateLimits")
        if not isinstance(snapshot, dict):
            raise runtime.ContractError("Codex rate limits are unavailable")

        def field(name: str) -> runtime.Any:
            return snapshot.get(name, result.get(name))

        fingerprint = runtime._fingerprint(digest_key, "codex", field("accountId"))
        windows = []
        # Windows are identified by duration; primary and secondary are only labels.
        for key in ("primary", "secondary"):
            window = snapshot.get(key)
            if window is None:
                continue
            if not isinstance(window, dict):
                raise runtime.ContractError("Codex rate-limit window is invalid")
            used = window.get("usedPercent")
            minutes = window.get("windowDurationMins")
            if isinstance(used, bool) or not isinstance(used, (int, float)):
                raise runtime.ContractError("Codex rate-limit window lacks used percent")
            windows.append(
                {
                    "window_minutes": (
                        minutes
                        if isinstance(minutes, int) and not isinstance(minutes, bool)
                        and minutes > 0 else None
                    ),
                    "scope": None,
                    "used_percent": min(max(float(used), 0.0), 100.0),
                    "resets_at": runtime._timestamp_ms(window.get("resetsAt")),
                }
            )
        windows.sort(key=lambda item: (item["window_minutes"] is None, item["window_minutes"] or 0))
        credits = snapshot.get("credits")
        has_credits = unlimited = None
        if isinstance(credits, dict):
            has_credits = credits.get("hasCredits")
            unlimited = credits.get("unlimited")
        has_credits = has_credits if isinstance(has_credits, bool) else None
        unlimited = unlimited if isinstance(unlimited, bool) else None
        spend_control = snapshot.get("spendControlReached", result.get("spendControlReached"))
        spend_control = spend_control if isinstance(spend_control, bool) else None
        ordinary = field("ordinaryUsageAllowed")
        if has_credits is True or unlimited is True:
            paid_usable: bool | None = True
        elif has_credits is False and unlimited is False:
            paid_usable = False
        else:
            paid_usable = None
        common = {"provider": "codex", "account_fingerprint": fingerprint}
        return [
            runtime.validate_provider_identity(runtime._record("provider_identity", {
                **common,
                "logged_in": True,
                "auth_method": None,
                "subscription_type": None,
                "plan_type": runtime._allowed(field("planType"), CODEX_PLAN_TYPES),
                "client_path": client[0],
                "client_sha256": client[1],
                "client_version": runtime._version_or_none(client_version),
                "observed_at_ms": observed_at_ms,
            })),
            runtime.validate_provider_headroom(runtime._record("provider_headroom", {
                **common, "windows": windows, "status": None, "run_id": run_id,
                "phase": phase, "observed_at_ms": observed_at_ms,
            })),
            runtime.validate_provider_billing(runtime._record("provider_billing", {
                **common,
                "paid_usage_usable": paid_usable,
                "has_credits": has_credits,
                "unlimited": unlimited,
                "spend_control_reached": spend_control,
                "ordinary_usage_allowed": ordinary if isinstance(ordinary, bool) else None,
                "is_using_overage": None,
                "overage_status": None,
                "overage_disabled_reason": None,
                "run_id": run_id,
                "phase": phase,
                "observed_at_ms": observed_at_ms,
            })),
        ]

    def providers_observe_codex(self, runtime, project_root, *, digest_key, observed_at_ms, tmpdir, environ, popen, run_id, phase, untrusted):
        caller = runtime.os.environ if environ is None else environ
        session = runtime.AppServerSession(
            project_root, environ=caller, tmpdir=tmpdir, popen=popen, untrusted=untrusted
        )
        try:
            session.request(
                "initialize",
                {"clientInfo": {
                    "name": "codex_agents_admission",
                    "title": "codex-agents provider observation",
                    "version": "0.2.0",
                }},
            )
            session.notify("initialized")
            result = session.request("account/rateLimits/read", {})
        finally:
            session.close()
        # The version comes from the same resolved client the session ran.
        version = runtime.read_client_version(
            "codex", session.client_path, environ=caller, tmpdir=tmpdir, popen=popen
        )
        return runtime.parse_codex_rate_limits(
            result,
            digest_key=digest_key,
            observed_at_ms=observed_at_ms,
            client=(session.client_path, session.client_sha256),
            client_version=version,
            run_id=run_id,
            phase=phase,
        )

    pre_effect_transport = MappingProxyType({'kind': 'app-server', 'enabled': False, 'approvalPolicy': 'untrusted'})
    aggregate_status = False
    ordinary_usage_evidence = True
    billing_bootstrap = False
    model_usage_details = False
    input_includes_cache_reads = True
    read_containment = 'advisory'

    def host_markers(self, environ):
        present = any(environ.get(name) for name in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID'))
        return present, present

    def parse_client_version(self, raw):
        import re
        from ..learning_contracts import parse_semver
        if not isinstance(raw, (str, bytes)) or len(raw) > 256:
            return None
        if isinstance(raw, bytes):
            try:
                raw = raw.decode('utf-8', errors='strict')
            except UnicodeDecodeError:
                return None
        match = re.fullmatch(r'codex-cli ([0-9.]+)', raw.strip()) if isinstance(raw, str) else None
        return match[1] if match and parse_semver(match[1]) is not None else None

    def identity_refusal(self, identity):
        from ..learning_contracts import CODEX_SUBSCRIPTION_PLAN_TYPES
        return None if identity['plan_type'] in CODEX_SUBSCRIPTION_PLAN_TYPES else 'codex_plan_not_subscription'

    def credits_waived(self, record, attestation):
        return (attestation is not None and attestation.get('codex_credits_spending_disabled') is True
                and record.get('has_credits') is True and record.get('unlimited') is False
                and record.get('spend_control_reached') is not True)

    def spend_allowed(self, billing):
        value = billing.get('spend_control_reached')
        return None if value is None else not value

    def spend_reached(self, billing):
        return billing.get('spend_control_reached') is True

    def role_prompt(self, runtime, bundle_root, route):
        return runtime._codex_role_prompt(bundle_root, route)

    def managed_configuration_refusal(self, runtime):
        return 'codex_managed_config_present' if runtime.codex_managed_configuration_present() else None

    def workspace_needs_context_guard(self):
        return False

    def validate_launch_client(self, runtime, identity, executable, environ, workspace):
        check_codex_personal_instructions(runtime.client_environment(environ, workspace / 'tmp'))
        options = runtime.codex_exec_options(executable, environ=environ, tmpdir=workspace / 'tmp')
        if not set(runtime.CODEX_REQUIRED_EXEC_OPTIONS) <= options:
            raise runtime.BridgeRefused('codex_exec_options_unavailable')

    def run_admitted(self, runtime, **arguments):
        handle = arguments.pop('run_handle')
        arguments.pop('max_turns')
        result, report = self.run_read_only(**arguments)
        try:
            arguments['ledger'].observe_provider(arguments['project_id'], self.provider_id,
                project_root=arguments['export'], environ=arguments['environ'], run_handle=handle, phase='after')
            report['observation_after'] = 'recorded'
        except runtime.ContractError as exc:
            report['observation_after'] = 'unavailable'
            runtime._record_unavailable(arguments['ledger'], arguments['project_id'], handle,
                self.provider_id, 'after', runtime.observation_failure_reason(exc), report)
        return result, report

    def usage_details(self, runtime, report):
        return {'models': [], 'helper_models': []}


    def hook_config_hook_command(self, runtime, interpreter, project_root):
        CLIENT_VERSION = runtime.CLIENT_VERSION
        HOOK_SCRIPT_RELATIVE = runtime.HOOK_SCRIPT_RELATIVE
        PYTHON_ISOLATION_FLAGS = runtime.PYTHON_ISOLATION_FLAGS
        """The one command every hook runs, as POSIX shell text."""

        return " ".join(
            [
                "/usr/bin/env",
                "xcrun_nocache=1",
                runtime._quoted(str(interpreter), "interpreter path"),
                *PYTHON_ISOLATION_FLAGS,
                runtime._quoted(str(project_root / HOOK_SCRIPT_RELATIVE), "project folder"),
                "--checkout",
                runtime._quoted(str(project_root), "project folder"),
                "--client-version",
                CLIENT_VERSION,
            ]
        )

    def hook_config_render_hooks(self, runtime, interpreter, project_root):
        ASYNC_HOOK_EVENTS = runtime.ASYNC_HOOK_EVENTS
        DESCRIPTION = runtime.DESCRIPTION
        HOOK_EVENTS = runtime.HOOK_EVENTS
        HOOK_TIMEOUT = runtime.HOOK_TIMEOUT
        """The exact bytes of `.codex/hooks.json` for this interpreter and checkout."""

        command = runtime.hook_command(interpreter, project_root)
        lines = [
            "{",
            f"  \"description\": {runtime.json.dumps(DESCRIPTION)},",
            "  \"hooks\": {",
        ]
        for index, event in enumerate(HOOK_EVENTS):
            handler: dict[str, object] = {"type": "command", "command": command}
            if event in ASYNC_HOOK_EVENTS:
                handler["async"] = True
            handler["timeout"] = HOOK_TIMEOUT
            separator = "," if index < len(HOOK_EVENTS) - 1 else ""
            lines.append(f"    {runtime.json.dumps(event)}: {runtime.json.dumps([{'hooks': [handler]}])}{separator}")
        lines += ["  }", "}"]
        return ("\n".join(lines) + "\n").encode("ascii")
    def observe_snapshot(self, *, project_root, run_id, phase, **arguments):
        # The root stays positional, as before adapters: callers/instrumentation of the public entry rely on it (PP-8.13).
        from ..providers import observe_codex
        return observe_codex(project_root, run_id=run_id, phase=phase, **arguments)

    worker_usage_fields = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens')

    def preflight_tools(self, runtime):
        return None

    def preflight_items(self, runtime):
        return sorted(runtime.CODEX_ALLOWED_ITEMS)

    def run_worker(self, runtime, common, *, run_handle, recorder, client_sha256, schema):
        return runtime._RUN_CODEX(ledger=object(), schema=schema, **common)


    def learning_adapters_normalize_hook(self, runtime, payload, *, digest_key, client_version, observed_at_ms):
        """Map one hook payload without retaining prompts, paths, arguments, or output."""
        if not isinstance(payload, dict):
            raise runtime.ContractError('hook payload must be an object')
        event_name = runtime._string(payload, 'hook_event_name')
        mapping = runtime.HOOK_EVENTS.get(event_name)
        if mapping is None:
            raise runtime.ContractError('hook event is unsupported')
        session = runtime._string(payload, 'session_id')
        assert session is not None and event_name is not None
        turn = runtime._string(payload, 'turn_id', required=False)
        agent = runtime._string(payload, 'agent_id', required=False)
        tool_use = runtime._string(payload, 'tool_use_id', required=False)
        model = runtime._string(payload, 'model', required=False)
        tool_name = runtime._string(payload, 'tool_name', required=False)
        timestamp = observed_at_ms if observed_at_ms is not None else runtime.time.time_ns() // 1000000
        run_material = f"{client_version}\x00{session}\x00{agent or 'root'}"
        run_id = runtime.external_id(digest_key, 'run', run_material)
        parent_run = runtime.external_id(digest_key, 'run', f'{client_version}\x00{session}\x00root') if agent else None
        turn_id = runtime.external_id(digest_key, 'turn', turn) if turn else None
        assignment_id = runtime.external_id(digest_key, 'asg', agent) if agent else None
        identity_parts = [event_name, session, turn or '', agent or '', tool_use or '']
        for field in ('source', 'reason', 'trigger', 'stop_hook_active'):
            value = payload.get(field)
            if isinstance(value, (str, bool, int)):
                identity_parts.append(str(value))
        identity_parts.append(str(timestamp))
        event_code, status = mapping
        stop_reason = {'SessionEnd': 'completed', 'Interrupt': 'interrupted'}.get(event_name)
        tool_digest = runtime.keyed_digest(digest_key, tool_name) if tool_name else None
        return runtime._event(key=digest_key, identity='\x00'.join(identity_parts), run_id=run_id, turn_id=turn_id, assignment_id=assignment_id, parent_run_id=parent_run, observed_at_ms=timestamp, event_code=event_code, model=model, role=None, status=status, stop_reason=stop_reason, tool_digest=tool_digest, item_digest=None, coverage='lifecycle_partial')

    def learning_adapters__app_ids(self, runtime, params, key, client_version):
        thread = runtime._string(params, 'threadId')
        assert thread is not None
        turn_raw = runtime._string(params, 'turnId', required=False)
        run_id = runtime.external_id(key, 'run', f'{client_version}\x00{thread}\x00root')
        turn_id = runtime.external_id(key, 'turn', turn_raw) if turn_raw else None
        return (run_id, turn_id, thread)

    def learning_adapters_normalize_app_server(self, runtime, message, *, digest_key, client_version, coverage, observed_at_ms):
        """Map stable final App Server notifications and ignore text/delta surfaces."""
        if not isinstance(message, dict):
            raise runtime.ContractError('App Server message must be an object')
        method = message.get('method')
        if method not in runtime.APP_METHODS:
            return None
        params = message.get('params')
        if not isinstance(params, dict):
            raise runtime.ContractError('App Server notification params must be an object')
        timestamp = observed_at_ms if observed_at_ms is not None else runtime.time.time_ns() // 1000000
        if method == 'turn/started':
            turn = params.get('turn')
            if not isinstance(turn, dict):
                raise runtime.ContractError('turn notification is invalid')
            merged = {**params, 'turnId': runtime._string(turn, 'id')}
            run_id, turn_id, thread = runtime._app_ids(merged, digest_key, client_version)
            return runtime._event(key=digest_key, identity=f"{method}\x00{thread}\x00{turn['id']}", run_id=run_id, turn_id=turn_id, assignment_id=None, parent_run_id=None, observed_at_ms=timestamp, event_code='turn_started', model=None, role=None, status='started', stop_reason=None, tool_digest=None, item_digest=None, coverage=coverage)
        if method == 'turn/completed':
            turn = params.get('turn')
            if not isinstance(turn, dict):
                raise runtime.ContractError('turn notification is invalid')
            turn_raw = runtime._string(turn, 'id')
            status_raw = turn.get('status')
            mapped = {'completed': ('turn_completed', 'completed', 'completed'), 'failed': ('turn_failed', 'failed', 'failed'), 'interrupted': ('turn_interrupted', 'interrupted', 'interrupted')}.get(status_raw)
            if mapped is None:
                raise runtime.ContractError('turn completion status is unsupported')
            merged = {**params, 'turnId': turn_raw}
            run_id, turn_id, thread = runtime._app_ids(merged, digest_key, client_version)
            return runtime._event(key=digest_key, identity=f'{method}\x00{thread}\x00{turn_raw}\x00{status_raw}', run_id=run_id, turn_id=turn_id, assignment_id=None, parent_run_id=None, observed_at_ms=timestamp, event_code=mapped[0], model=None, role=None, status=mapped[1], stop_reason=mapped[2], tool_digest=None, item_digest=None, coverage=coverage)
        run_id, turn_id, thread = runtime._app_ids(params, digest_key, client_version)
        if method == 'thread/tokenUsage/updated':
            token_usage = params.get('tokenUsage')
            total = token_usage.get('total') if isinstance(token_usage, dict) else None
            if not isinstance(total, dict):
                raise runtime.ContractError('token usage notification is invalid')
            field_map = {'input_tokens': 'inputTokens', 'cached_tokens': 'cachedInputTokens', 'output_tokens': 'outputTokens', 'reasoning_tokens': 'reasoningOutputTokens'}
            usage = runtime.empty_usage()
            for target, source in field_map.items():
                value = total.get(source)
                if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
                    raise runtime.ContractError('token usage value is invalid')
                usage[target] = value
            usage['model_calls'] = None
            identity = f"{method}\x00{thread}\x00{params.get('turnId')}\x00{total.get('totalTokens')}"
            return runtime._event(key=digest_key, identity=identity, run_id=run_id, turn_id=turn_id, assignment_id=None, parent_run_id=None, observed_at_ms=timestamp, event_code='usage_snapshot', model=None, role=None, status='observed', stop_reason=None, tool_digest=None, item_digest=None, coverage=coverage, usage=usage)
        if method == 'model/rerouted':
            from_model = runtime._string(params, 'fromModel')
            to_model = runtime._string(params, 'toModel')
            reason = runtime._string(params, 'reason')
            assert from_model and to_model and reason
            return runtime._event(key=digest_key, identity=f"{method}\x00{thread}\x00{params.get('turnId')}\x00{from_model}\x00{to_model}\x00{reason}", run_id=run_id, turn_id=turn_id, assignment_id=None, parent_run_id=None, observed_at_ms=timestamp, event_code='model_rerouted', model=to_model, role=None, status='observed', stop_reason=None, tool_digest=None, item_digest=runtime.keyed_digest(digest_key, f'{from_model}\x00{to_model}\x00{reason}'), coverage=coverage)
        item = params.get('item')
        if not isinstance(item, dict):
            raise runtime.ContractError('item completion notification is invalid')
        item_id = runtime._string(item, 'id')
        item_type = runtime._string(item, 'type')
        assert item_id and item_type
        item_status = item.get('status')
        status = item_status if item_status in {'completed', 'failed'} else 'observed'
        latency = item.get('durationMs')
        usage = runtime.empty_usage()
        if isinstance(latency, int) and (not isinstance(latency, bool)) and (latency >= 0):
            usage['latency_ms'] = latency
        usage['tool_calls'] = 1 if item_type in {'commandExecution', 'mcpToolCall', 'dynamicToolCall'} else 0
        return runtime._event(key=digest_key, identity=f"{method}\x00{thread}\x00{params.get('turnId')}\x00{item_id}\x00{item_type}\x00{status}", run_id=run_id, turn_id=turn_id, assignment_id=None, parent_run_id=None, observed_at_ms=timestamp, event_code='item_completed', model=None, role=None, status=status, stop_reason=None, tool_digest=runtime.keyed_digest(digest_key, item_type), item_digest=runtime.keyed_digest(digest_key, item_id), coverage=coverage, usage=usage)
    def preparation_refusal(self, runtime, environ, export, executable, workspace):
        try:
            check_codex_personal_instructions(runtime.client_environment(environ, workspace / 'tmp'))
        except CodexPersonalInstructionsRefused as error:
            return error.reason_code
        options = runtime.codex_exec_options(executable, environ=environ, tmpdir=workspace / 'tmp')
        return None if set(runtime.CODEX_REQUIRED_EXEC_OPTIONS) <= options else 'preparation_client_unsupported'


def _agent_candidate(
    path: Path,
    source_id: str,
    source_root: Path,
) -> dict[str, Any]:
    from ..catalog import NAME_RE, AGENT_ALLOWED_KEYS
    errors: list[str] = []
    warnings: list[str] = []
    try:
        from ..immutable_import import snapshot
        raw = snapshot(path, 1 << 20)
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



def usage_cutoff_event(frame):
    """Only a structured usage error can initiate S38 recovery; client prose is not authority."""
    if type(frame) is not dict or frame.get('type') not in {'turn.failed', 'error'}:
        return False
    error = frame.get('error')
    # Decision 691 L4: a short rate limit is not a usage window running out; it fails the run like any error.
    return type(error) is dict and error.get('code') == 'usage_limit_reached'


def _last_message(path, limit):
    from ..immutable_import import snapshot
    return snapshot(path, limit)
