"""S17c RED contract; intended production API and JSON formats: docs/requirements/s17c.md.

Only adapter objects and temporary configuration are supplied by this fixture. Shared
consumers are never mocked. Missing registry/catalogue code is an assertion failure,
not a discovery/import error or a skip. No provider client, socket or process is used.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import importlib
import json
import re
from pathlib import Path
import tempfile
import time
import unittest

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements


ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ORCHESTRATION_ROOT / "codex_agents"
NOW = 1_800_000_000_000
MODEL_IDS = {"claude": "claude-fixture-1", "codex": "gpt-fixture-1", "stubprov": "stub-model-1"}


class StubAdapter:
    """An installed adapter fixture, deliberately unable to launch a real client."""

    version = "1.0.0"
    api_version = 1
    efforts = ("high",)
    modes = ("read-only",)

    def __init__(self, provider_id):
        self.provider_id = provider_id
        self.calls = []

    def normalize_observation(self, raw):
        self.calls.append(("observation", deepcopy(raw)))
        return deepcopy(raw["stub_observation"])

    def normalize_usage(self, raw):
        self.calls.append(("usage", deepcopy(raw)))
        return deepcopy(raw["stub_usage"])

    def health(self, *, deadline_ms):
        self.calls.append(("health", deadline_ms))
        return {"provider": self.provider_id, "status": "ok", "message": "Stub adapter ready."}

    def prepare(self, request):
        self.calls.append(("prepare", deepcopy(request)))
        return {"executable": "/fixture/never-executed", "environment": {}, "request": request}

    def launch(self, prepared):
        self.calls.append(("launch", deepcopy(prepared)))
        return {"run_id": "stub-run-1"}

    def stop(self, run_id, *, deadline_ms):
        self.calls.append(("stop", run_id, deadline_ms))
        return {"terminal_state": "cancelled"}

    def capture(self, raw):
        self.calls.append(("capture", deepcopy(raw)))
        return deepcopy(raw["stub_result"])


class WriteAdapter(StubAdapter):
    """Write-capable transport; fake effects are observable, never OS effects."""

    modes = ("read-only", "contained-write")
    write_transport_enabled = True

    def gate_ready(self, *, run_id=None, attempt_id=None):
        # Fixture-owned authority only: never launches a provider or OS effect.
        return ((run_id is None or run_id == 'run-1')
                and (attempt_id is None or attempt_id == 'attempt-1'))

    def __init__(self, provider_id):
        super().__init__(provider_id)
        self.gate_answer = {"decision": "allow"}
        self.gate_error = None
        self.effects = []
        self.issued = []

    def issue(self, decision):
        """The fixture owner/host issues a decision: only issued decisions are authentic (as the real gate's authority)."""
        self.issued.append(json.dumps(decision, sort_keys=True))
        return decision

    def verify_gate_authority(self, route, effect, decision, *, now_ms):
        """Fixture owner/host authority: a decision is authentic only if this adapter's owner issued exactly it."""
        return isinstance(decision, dict) and json.dumps(decision, sort_keys=True) in self.issued

    def gate(self, effect, decision, *, now_ms):
        self.calls.append(("gate", deepcopy(effect), deepcopy(decision), now_ms))
        if self.gate_error is not None:
            raise self.gate_error
        if self.gate_answer == {"decision": "allow"}:
            self.effects.append(deepcopy(effect))
        return deepcopy(self.gate_answer)


class NoGateWriteAdapter(StubAdapter):
    modes = ("read-only", "contained-write")


def write_configuration():
    registry, catalogue, adapters = configuration()
    adapters["installed.stubprov"] = WriteAdapter("stubprov")
    catalogue["models"][-1]["modes"] = ["read-only", "contained-write"]
    return registry, catalogue, adapters


def configuration(providers=("claude", "codex", "stubprov")):
    adapters = {f"installed.{p}": StubAdapter(p) for p in providers}
    registry = {
        "schema_version": 1,
        "revision": "registry-1",
        "providers": [
            {"id": p, "adapter": f"installed.{p}", "adapter_version": "1.0.0",
             "enabled": True, "host_clients": [f"{p}-cli"]}
            for p in providers
        ],
    }
    catalogue = {
        "schema_version": 1,
        "revision": "catalogue-1",
        "models": [
            {"id": MODEL_IDS[p], "provider": p, "client_aliases": {f"{p}-cli": MODEL_IDS[p]},
             "efforts": ["high"], "modes": ["read-only"], "helper_models": [], "probe_models": []}
            for p in providers
        ],
        "routes": {"default": MODEL_IDS[providers[-1]]},
        "roles": {"builder": MODEL_IDS[providers[-1]]},
        "fallbacks": {},
        "provider_policy": {
            p: {"label": p, "egress": [], "reviewed_client_range": ">=1.0.0,<2.0.0"}
            for p in providers
        },
    }
    return registry, catalogue, adapters


def request(provider="stubprov", **changes):
    binding = {'run_id': 'run-1', 'attempt_id': 'attempt-1'} if changes.get('mode') == 'contained-write' else {}
    return {"provider": provider, "model": MODEL_IDS.get(provider, "unknown-model"),
            "effort": "high", "mode": "read-only", **binding, **changes}


def observation(**changes):
    return {"stub_observation": {
        "identity": "account-stub", "billing_eligible": True, "spend_allowed": True,
        "headroom_percent": 80, "capacity_available": 1, "available": True,
        "limit": None, "reset_at_ms": None, **changes,
    }}


def raw_result():
    return {"stub_result": {
        "observed_model": "stub-model-observed", "usage": {
            "input_tokens": 7, "output_tokens": None, "limit": None, "reset_at_ms": None},
        "activity": ["completed"], "raw_result": {"text": "stub raw"},
        "final_result": "stub final", "terminal_state": "completed",
    }}


def shared_ast_path(path):
    # Only this documented package boundary is adapter implementation code.
    return not path.is_relative_to(PACKAGE / "adapters")


def model_prefix_checks(source):
    """Return executable model/role inference, with simple local constant flow.

    Imported PREFIXES and comprehension aliases remain candidates even without a
    local definition. Subjects are model/role expressions, not arbitrary strings.
    This is a migration guard, not a whole-program Python data-flow analyzer.
    """
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    definitions = {}
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    definitions.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.comprehension) and isinstance(node.target, ast.Name):
            definitions.setdefault(node.target.id, []).append(node.iter)

    def prefix(value):
        return isinstance(value, str) and value.lstrip('^').removeprefix(r'\A').startswith(
            ("gpt", "claude", "codex_agents_"))

    def provider_literal(node, seen=frozenset()):
        if isinstance(node, ast.Constant):
            return prefix(node.value)
        if isinstance(node, ast.Name):
            if node.id in seen:
                return False
            values = definitions.get(node.id, [])
            if values:
                return any(provider_literal(value, seen | {node.id}) for value in values)
            return "PREFIX" in node.id.upper() or "PATTERN" in node.id.upper()
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return any(provider_literal(child, seen) for child in node.elts)
        if isinstance(node, ast.IfExp):
            return provider_literal(node.body, seen) or provider_literal(node.orelse, seen)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "compile":
            return any(provider_literal(arg, seen) for arg in node.args)
        return False

    def subject(node, *, include_roles=True):
        # In particular, route['agent_type'] is not a model or catalogue role.
        if isinstance(node, ast.Name):
            words = r"model|models|role|roles" if include_roles else r"model|models"
            return node.id == "m" or bool(re.search(r"(^|_)(" + words + r")($|_)", node.id.lower()))
        if isinstance(node, ast.Attribute):
            return (subject(ast.Name(id=node.attr), include_roles=include_roles)
                    or subject(node.value, include_roles=include_roles))
        if isinstance(node, ast.Subscript):
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                return subject(ast.Name(id=node.slice.value), include_roles=include_roles)
            return subject(node.value, include_roles=include_roles)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
                return (isinstance(node.args[0], ast.Constant)
                        and subject(ast.Name(id=str(node.args[0].value)), include_roles=include_roles))
            return isinstance(node.func, ast.Attribute) and subject(node.func.value, include_roles=include_roles)
        return False

    model_names = set()
    for node in nodes:
        if isinstance(node, ast.Assign) and any(subject(target) for target in node.targets):
            values = (node.value.body, node.value.orelse) if isinstance(node.value, ast.IfExp) else (node.value,)
            model_names.update(value.id for value in values if isinstance(value, ast.Name))

    def model_subject(node):
        return subject(node, include_roles=False)

    findings = {}
    lines = source.splitlines()
    for node in nodes:
        matched = False
        if isinstance(node, ast.Compare):
            parts = [node.left, *node.comparators]
            # Covers slices, split('-')[0], equality, and 'claude' in model.
            matched = any(model_subject(part) for part in parts) and any(
                provider_literal(part) for part in parts if not subject(part))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "startswith":
                is_model = (subject(node.func.value) or isinstance(node.func.value, ast.Name)
                            and node.func.value.id in model_names)
                matched = is_model and any(provider_literal(arg) for arg in node.args)
            elif node.func.attr in {"match", "fullmatch", "search"}:
                matched = any(subject(arg) for arg in node.args) and (
                    provider_literal(node.func.value) or any(provider_literal(arg) for arg in node.args if not subject(arg)))
        if matched:
            findings[node.lineno] = lines[node.lineno - 1].strip()
    return sorted(findings.items())


class ProviderAdapterTests(unittest.TestCase):
    # Seconds one test may take. The whole-tree AST scan sets its own larger limit: its work grows with the tree
    # and shared CI runners take 3-4x the local 0.8 s (ubuntu 3.2 s, macos 2.8 s in run 47034712517).
    time_limit = 2.0

    def setUp(self):
        # Assert per-test elapsed time without sleeps or a background timeout thread.
        self.started = time.monotonic()
        temporary = tempfile.TemporaryDirectory(prefix="s17c-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def tearDown(self):
        self.assertLess(time.monotonic() - self.started, self.time_limit,
                        f"S17c test exceeded {self.time_limit:g} seconds")

    def api(self, *consumers):
        missing = [f"codex_agents.{name}" for name in ("provider_registry", "model_catalogue")
                   if not (PACKAGE / f"{name}.py").is_file()]
        self.assertEqual(missing, [], "Missing S17c registry/catalogue: " + ", ".join(missing))
        modules = {}
        for name, symbol in (("provider_registry", "load_registry"),
                             ("model_catalogue", "load_catalogue"), *consumers):
            module = importlib.import_module(f"codex_agents.{name}")
            self.assertTrue(callable(getattr(module, symbol, None)),
                            f"Missing intended S17c interface: codex_agents.{name}.{symbol}")
            modules[name] = module
        error = getattr(modules["provider_registry"], "ConfigurationError", None)
        self.assertTrue(isinstance(error, type) and issubclass(error, ValueError),
                        "Missing S17c ConfigurationError(ValueError)")
        return modules

    def load(self, api, registry_data, catalogue_data, adapters):
        registry_path = self.directory / "adapter-registry.json"
        catalogue_path = self.directory / "model-catalogue.json"
        registry_path.write_text(registry_data if isinstance(registry_data, str) else json.dumps(registry_data))
        catalogue_path.write_text(catalogue_data if isinstance(catalogue_data, str) else json.dumps(catalogue_data))
        registry = api["provider_registry"].load_registry(registry_path, trusted_adapters=adapters)
        catalogue = api["model_catalogue"].load_catalogue(catalogue_path, registry=registry)
        return {"registry": registry, "catalogue": catalogue}

    def routed(self, api, config=None, provider="stubprov"):
        context = self.load(api, *(config or configuration()))
        route = api["routing"].route_registered(request(provider), **context)
        self.assertEqual({key: route[key] for key in request(provider)}, request(provider))
        self.assertEqual(route["adapter_version"], "1.0.0")
        self.assertEqual(route["registry_revision"], "registry-1")
        self.assertEqual(route["catalogue_revision"], "catalogue-1")
        return context, route

    def refused(self, answer, provider, reason):
        self.assertEqual(answer["decision"], "deny")
        self.assertEqual(answer["reason_code"], reason)
        self.assertIn(provider, answer["message"])
        self.assertNotIn("model", answer, "Refusal must not select a fallback model")
        self.assertNotIn("route", answer, "Refusal must not select a fallback route")

    @requirements("PP-1.1", "PP-1.2", "PP-6.1", "PP-8.1")
    def test_third_adapter_registry_setup_and_routing(self):
        api = self.api(("routing", "route_registered"), ("catalog", "registered_setup_options"))
        config = configuration()
        context, route = self.routed(api, config)
        adapter = config[2]["installed.stubprov"]
        self.assertIs(context["registry"].resolve_provider("stubprov"), adapter)
        self.assertIs(context["registry"].resolve_host_client("stubprov-cli"), adapter)
        self.assertEqual(route["host_client"], "stubprov-cli")
        self.assertEqual(route["client_model"], "stub-model-1")
        options = api["catalog"].registered_setup_options(**context)
        self.assertIn("stubprov", options["providers"])
        self.assertIn("stub-model-1", options["models"])

    @requirements("PP-1.2", "PP-6.1", "PP-8.1")
    def test_another_opaque_model_needs_catalogue_change_only(self):
        api = self.api(("routing", "route_registered"))
        registry, catalogue, adapters = configuration()
        model = deepcopy(catalogue["models"][-1])
        model.update(id="opaque-second-model", client_aliases={"stubprov-cli": "client-second"})
        catalogue["models"].append(model)
        context = self.load(api, registry, catalogue, adapters)
        route = api["routing"].route_registered(request(model="opaque-second-model"), **context)
        self.assertEqual((route["provider"], route["model"], route["client_model"]),
                         ("stubprov", "opaque-second-model", "client-second"))

    @requirements("PP-4.1", "PP-4.2", "PP-8.1")
    def test_third_adapter_admission_retains_shared_guards(self):
        api = self.api(("routing", "route_registered"), ("admission_metadata", "admit_registered"))
        config = configuration()
        context, route = self.routed(api, config)
        admit = api["admission_metadata"].admit_registered
        self.assertEqual(admit(route, observation(), **context)["decision"], "pass")
        for field, value in (("spend_allowed", False), ("headroom_percent", 0),
                             ("capacity_available", 0), ("identity", None),
                             ("billing_eligible", False), ("available", False)):
            with self.subTest(guard=field):
                self.assertEqual(admit(route, observation(**{field: value}), **context)["decision"], "deny")
        self.assertTrue(any(call[0] == "observation" for call in config[2]["installed.stubprov"].calls))

    @requirements("PP-4.1", "PP-8.1")
    def test_third_adapter_usage_report_preserves_unknowns(self):
        api = self.api(("project_usage_report", "registered_usage_report"))
        config = configuration()
        context = self.load(api, *config)
        records = [{"provider": "stubprov", "model": "stub-model-1", "raw": {
            "stub_usage": {"input_tokens": 7, "output_tokens": 3, "limit": None, "reset_at_ms": None}}}]
        report = api["project_usage_report"].registered_usage_report(records, **context)
        self.assertEqual(report["providers"]["stubprov"],
                         {"input_tokens": 7, "output_tokens": 3, "limit": None, "reset_at_ms": None})
        self.assertTrue(any(call[0] == "usage" for call in config[2]["installed.stubprov"].calls))

    @requirements("PP-2.2", "PP-5.2", "PP-8.1")
    def test_third_adapter_health_uses_bounded_diagnostics(self):
        api = self.api(("health_monitor", "registered_provider_health"))
        config = configuration()
        context = self.load(api, *config)
        report = api["health_monitor"].registered_provider_health("stubprov", deadline_ms=NOW + 100, **context)
        self.assertEqual(report, {"provider": "stubprov", "status": "ok", "message": "Stub adapter ready."})
        self.assertIn(("health", NOW + 100), config[2]["installed.stubprov"].calls)

    @requirements("PP-1.2", "PP-5.1", "PP-7.3", "PP-8.2", "PP-8.3")
    def test_drop_refuses_selection_preserves_history_and_pinned_run(self):
        api = self.api(("routing", "route_registered"), ("result_contracts", "capture_registered_result"),
                       ("result_contracts", "read_registered_record"))
        config = configuration()
        old_context, route = self.routed(api, config)
        results = api["result_contracts"]
        record = results.capture_registered_result(route, raw_result(), **old_context)
        self.assertEqual(record, {
            "schema_version": 1, "provider": "stubprov", "requested_model": "stub-model-1",
            "adapter_version": "1.0.0", "registry_revision": "registry-1",
            "catalogue_revision": "catalogue-1", **raw_result()["stub_result"],
        })
        stored = json.loads(json.dumps(record))
        remaining = configuration(("claude", "codex"))
        remaining[0]["revision"], remaining[1]["revision"] = "registry-2", "catalogue-2"
        new_context = self.load(api, *remaining)
        answer = api["routing"].route_registered(request(), **new_context)
        self.refused(answer, "stubprov", "provider_unknown")
        self.assertEqual(results.read_registered_record(stored, **new_context), stored)
        # The already-running operation keeps the original immutable snapshot and adapter.
        self.assertEqual(results.capture_registered_result(route, raw_result(), **old_context), stored)
        self.assertIs(old_context["registry"].resolve_provider("stubprov"), config[2]["installed.stubprov"])
        with self.assertRaises(ValueError) as caught:
            results.read_registered_record({**stored, "unexpected": True}, **new_context)
        self.assertEqual(caught.exception.reason_code, "record_invalid")

    @requirements("PP-4.3", "PP-6.1")
    def test_claude_only_install_routes(self):
        api = self.api(("routing", "route_registered"))
        self.routed(api, configuration(("claude",)), provider="claude")

    @requirements("PP-4.3", "PP-6.1")
    def test_codex_only_install_routes(self):
        api = self.api(("routing", "route_registered"))
        self.routed(api, configuration(("codex",)), provider="codex")

    @requirements("PP-7.2", "PP-8.2")
    def test_unknown_disabled_and_unknown_model_refuse_without_fallback(self):
        api = self.api(("routing", "route_registered"))
        registry, catalogue, adapters = configuration()
        registry["providers"][-1]["enabled"] = False
        context = self.load(api, registry, catalogue, adapters)
        self.refused(api["routing"].route_registered(request(), **context), "stubprov", "provider_disabled")
        self.refused(api["routing"].route_registered(request("missing-provider"), **context),
                     "missing-provider", "provider_unknown")
        self.refused(api["routing"].route_registered(request("claude", model="unknown-model"), **context),
                     "claude", "model_unknown")
        self.assertTrue(all(not adapter.calls for adapter in adapters.values()))

    def configuration_error(self, api, code, token, registry, catalogue, adapters, *, registry_only=False):
        with self.assertRaises(api["provider_registry"].ConfigurationError) as caught:
            if registry_only:
                path = self.directory / "registry-only.json"
                path.write_text(json.dumps(registry))
                api["provider_registry"].load_registry(path, trusted_adapters=adapters)
            else:
                self.load(api, registry, catalogue, adapters)
        self.assertEqual(caught.exception.reason_code, code)
        self.assertIn(token, str(caught.exception))
        self.assertTrue(all(not adapter.calls for adapter in adapters.values()))

    @requirements("PP-1.3", "PP-7.1")
    def test_registry_rejects_invalid_format_before_effects(self):
        api = self.api()
        registry, catalogue, adapters = configuration()
        cases = [("schema_unsupported", "999", {**registry, "schema_version": 999}),
                 ("field_unknown", "unexpected_registry", {**registry, "unexpected_registry": True}),
                 ("duplicate_key", "schema_version", json.dumps(registry).replace(
                     '"schema_version": 1', '"schema_version": 1, "schema_version": 1', 1))]
        for field, value, code, token in (
            ("id", "claude", "duplicate_id", "claude"),
            ("adapter", "untrusted.module", "adapter_untrusted", "untrusted.module"),
            ("adapter_version", "999.0.0", "version_unsupported", "999.0.0"),
            ("host_clients", ["claude-cli"], "duplicate_id", "claude-cli"),
            ("host_clients", ["stubprov-cli", "stubprov-cli"], "duplicate_id", "stubprov-cli"),
            ("unexpected_provider", True, "field_unknown", "unexpected_provider"),
        ):
            bad = deepcopy(registry)
            bad["providers"][-1][field] = value
            cases.append((code, token, bad))
        for code, token, bad in cases:
            with self.subTest(code=code, token=token):
                self.configuration_error(api, code, token, bad, catalogue, adapters)
        adapters["installed.stubprov"].api_version = 999
        self.configuration_error(api, "version_unsupported", "api_version", registry, catalogue, adapters)

    @requirements("PP-6.1", "PP-7.1")
    def test_catalogue_rejects_duplicate_unknown_and_incompatible_input(self):
        api = self.api()
        registry, catalogue, adapters = configuration()
        cases = [("schema_unsupported", "999", {**catalogue, "schema_version": 999}),
                 ("field_unknown", "unexpected_catalogue", {**catalogue, "unexpected_catalogue": True})]
        for token, old, new in (
            ("schema_version", '"schema_version": 1', '"schema_version": 1, "schema_version": 1'),
            ("provider", '"provider": "stubprov"', '"provider": "stubprov", "provider": "stubprov"'),
        ):
            cases.append(("duplicate_key", token, json.dumps(catalogue).replace(old, new, 1)))
        for field, value, code, token in (
            ("id", "claude-fixture-1", "duplicate_id", "claude-fixture-1"),
            ("provider", "missing-provider", "provider_unknown", "missing-provider"),
            ("client_aliases", {"claude-cli": "wrong-owner"}, "provider_mismatch", "claude-cli"),
            ("helper_models", ["claude-fixture-1"], "provider_mismatch", "claude-fixture-1"),
            ("probe_models", ["missing-model"], "model_unknown", "missing-model"),
            ("efforts", ["impossible"], "capability_unsupported", "impossible"),
            ("modes", ["contained-write"], "capability_unsupported", "contained-write"),
            ("unexpected_model", True, "field_unknown", "unexpected_model"),
        ):
            bad = deepcopy(catalogue)
            bad["models"][-1][field] = value
            cases.append((code, token, bad))
        for field, member in (("efforts", "high"), ("modes", "read-only"),
                              ("helper_models", "stub-model-1"), ("probe_models", "stub-model-1")):
            bad = deepcopy(catalogue)
            bad["models"][-1][field] = [member, member]
            cases.append(("duplicate_id", member, bad))
        for field, value in (("routes", {"default": "missing-model"}),
                             ("roles", {"reviewer": "missing-model"}),
                             ("fallbacks", {"stub-model-1": ["missing-model"]}),
                             ("fallbacks", {"missing-model": ["stub-model-1"]})):
            bad = deepcopy(catalogue)
            bad[field] = value
            cases.append(("model_unknown", "missing-model", bad))
        bad = deepcopy(catalogue)
        bad["fallbacks"] = {"stub-model-1": ["gpt-fixture-1", "gpt-fixture-1"]}
        cases.append(("duplicate_id", "gpt-fixture-1", bad))
        bad = deepcopy(catalogue)
        bad["provider_policy"]["missing-provider"] = deepcopy(bad["provider_policy"]["stubprov"])
        cases.append(("provider_unknown", "missing-provider", bad))
        bad = deepcopy(catalogue)
        bad["provider_policy"]["stubprov"]["unexpected_policy"] = True
        cases.append(("field_unknown", "unexpected_policy", bad))
        bad = deepcopy(catalogue)
        bad["provider_policy"]["stubprov"]["egress"] = ["fixture.invalid", "fixture.invalid"]
        cases.append(("duplicate_id", "fixture.invalid", bad))
        for code, token, bad in cases:
            with self.subTest(code=code, token=token):
                self.configuration_error(api, code, token, registry, bad, adapters)

    @requirements("PP-2.1", "PP-4.3", "PP-7.1")
    def test_unsupported_write_refuses_before_prepare_or_launch(self):
        api = self.api(("providers", "launch_registered"))
        config = configuration()
        context = self.load(api, *config)
        answer = api["providers"].launch_registered(request(mode="contained-write"), **context)
        self.refused(answer, "stubprov", "capability_unsupported")
        self.assertEqual(config[2]["installed.stubprov"].calls, [])

    @requirements("PP-3.1", "PP-8.1")
    def test_gate_requires_bound_fresh_allow_and_denies_transport_failure(self):
        api = self.api(("routing", "route_registered"), ("hook_config", "registered_gate"))
        config = write_configuration()
        context = self.load(api, *config)
        route = api["routing"].route_registered(request(mode="contained-write"), **context)
        self.assertEqual(route["mode"], "contained-write")
        adapter = config[2]["installed.stubprov"]
        effect = {"run_id": "run-1", "effect_id": "effect-1", "request_digest": "a" * 64}
        allow = adapter.issue({**effect, "outcome": "allow", "expires_at_ms": NOW + 100})
        gate = api["hook_config"].registered_gate
        invalid = [None, {}, {**allow, "outcome": "deny"}, {**allow, "outcome": "escalate"},
                   {**allow, "expires_at_ms": NOW}, {**allow, "expires_at_ms": "later"},
                   {**allow, "run_id": "other-run"}, {**allow, "effect_id": "other-effect"},
                   {**allow, "request_digest": "b" * 64}]
        # The fixture authority accepts what its owner issued: issue every dict variant so only the product's own
        # field checks (registered_gate) can refuse them, as before the authority existed.
        invalid = [adapter.issue(decision) if isinstance(decision, dict) and decision else decision for decision in invalid]
        for index, decision in enumerate(invalid):
            with self.subTest(decision=index):
                answer = gate(route, effect, decision, now_ms=NOW, **context)
                self.refused(answer, "stubprov", "gate_decision_invalid")
                self.assertEqual(adapter.effects, [])
        malformed_effect = {k: v for k, v in effect.items() if k != "run_id"}
        self.refused(gate(route, malformed_effect, allow, now_ms=NOW, **context),
                     "stubprov", "gate_effect_invalid")
        self.assertEqual(adapter.calls, [], "Invalid input must not reach the gate transport")
        self.assertEqual(adapter.effects, [])
        self.assertEqual(gate(route, effect, allow, now_ms=NOW, **context)["decision"], "allow")
        self.assertEqual(adapter.calls[-1], ("gate", effect, allow, NOW))
        self.assertEqual(adapter.effects, [effect])
        adapter.effects.clear()
        for reply, error, code in (
            ({"decision": "deny"}, None, "gate_refused"),
            ({"unexpected": "allow"}, None, "gate_transport_invalid"),
            (None, None, "gate_transport_invalid"),
            ({"decision": "allow", "extra": True}, None, "gate_transport_invalid"),
            (None, TimeoutError("fixture silent gate"), "gate_timeout"),
            (None, RuntimeError("fixture crashed gate"), "gate_failed"),
        ):
            with self.subTest(code=code, reply=reply):
                adapter.gate_answer, adapter.gate_error = reply, error
                self.refused(gate(route, effect, allow, now_ms=NOW, **context), "stubprov", code)
                self.assertEqual(adapter.effects, [], "Refused/failed transport must block the effect")

    @requirements("PP-2.1", "PP-3.1", "PP-7.1")
    def test_write_adapter_without_gate_is_rejected_even_for_read_only_catalogue(self):
        api = self.api()
        for advertise_write in (False, True):
            with self.subTest(advertise_write=advertise_write):
                registry, catalogue, adapters = configuration()
                adapters["installed.stubprov"] = NoGateWriteAdapter("stubprov")
                if advertise_write:
                    catalogue["models"][-1]["modes"].append("contained-write")
                # Failing registry load prevents setup/routing from ever offering it.
                self.configuration_error(api, "capability_unsupported", "stubprov", registry, catalogue, adapters,
                                         registry_only=True)

    @requirements("PP-2.1", "PP-3.1", "PP-8.1")
    def test_supported_launch_preserves_read_and_write_modes(self):
        api = self.api(("providers", "launch_registered"))
        for config, mode in ((configuration(), "read-only"), (write_configuration(), "contained-write")):
            with self.subTest(mode=mode):
                context = self.load(api, *config)
                adapter = config[2]["installed.stubprov"]
                wanted = request(mode=mode)
                answer = api["providers"].launch_registered(wanted, **context)
                self.assertEqual(answer["run_id"], "stub-run-1")
                self.assertEqual([c[0] for c in adapter.calls], ["prepare", "launch"])
                self.assertEqual(adapter.calls[0][1]["mode"], mode)
                self.assertEqual(adapter.calls[1][1]["request"]["mode"], mode,
                                 "A write request must never be downgraded to read")

    @requirements("PP-2.1", "PP-7.1")
    def test_unsupported_effort_version_and_missing_mode_refuse_before_prepare(self):
        api = self.api(("providers", "launch_registered"))
        config = write_configuration()
        context = self.load(api, *config)
        for changes, code in (({"effort": "impossible"}, "capability_unsupported"),
                              ({"adapter_version": "999.0.0"}, "version_unsupported"),
                              ({"client_version": "999.0.0"}, "version_unsupported"),
                              ({"mode": None}, "capability_unsupported")):
            with self.subTest(changes=changes):
                wanted = request(mode="contained-write", **changes) if "mode" not in changes else request(**changes)
                self.refused(api["providers"].launch_registered(wanted, **context), "stubprov", code)
                self.assertEqual(config[2]["installed.stubprov"].calls, [])
        missing_mode = request()
        del missing_mode["mode"]
        self.refused(api["providers"].launch_registered(missing_mode, **context),
                     "stubprov", "capability_unsupported")
        self.assertEqual(config[2]["installed.stubprov"].calls, [])

    def changed_installation(self, api):
        config = configuration()
        old_context, route = self.routed(api, config)
        old_adapter = config[2]["installed.stubprov"]
        current = configuration()
        new_adapter = current[2]["installed.stubprov"]
        new_adapter.version = "1.1.0"
        current[0]["providers"][-1]["adapter_version"] = "1.1.0"
        current[0]["revision"], current[1]["revision"] = "registry-2", "catalogue-2"
        # The old installed package/snapshot is retained until its runs settle.
        current[2]["installed.stubprov.retained-v1"] = old_adapter
        return old_context, route, old_adapter, new_adapter, self.load(api, *current)

    @requirements("PP-2.2", "PP-8.3")
    def test_stop_uses_only_pinned_adapter_after_current_version_changes(self):
        api = self.api(("routing", "route_registered"), ("providers", "stop_registered"))
        old_context, route, pinned, current, context = self.changed_installation(api)
        self.assertIs(old_context["registry"].resolve_provider("stubprov"), pinned)
        self.assertIs(context["registry"].resolve_provider("stubprov"), current)
        answer = api["providers"].stop_registered(route, "stub-run-1", deadline_ms=NOW + 100, **context)
        self.assertEqual(answer, {"terminal_state": "cancelled"})
        self.assertEqual(pinned.calls, [("stop", "stub-run-1", NOW + 100)])
        self.assertEqual(current.calls, [], "Current adapter must not stop a run pinned to v1")

    @requirements("PP-5.1", "PP-8.3")
    def test_capture_uses_route_pins_with_different_current_context(self):
        api = self.api(("routing", "route_registered"), ("result_contracts", "capture_registered_result"))
        old_context, route, pinned, current, context = self.changed_installation(api)
        record = api["result_contracts"].capture_registered_result(route, raw_result(), **context)
        self.assertEqual((record["adapter_version"], record["registry_revision"], record["catalogue_revision"]),
                         ("1.0.0", "registry-1", "catalogue-1"))
        self.assertEqual(pinned.calls, [("capture", raw_result())])
        self.assertEqual(current.calls, [], "Only the pinned version may capture")
        self.assertIs(old_context["registry"].resolve_provider("stubprov"), pinned)

    @requirements("PP-4.3", "PP-7.2")
    def test_single_provider_refuses_other_provider_capability_and_independent_reviewer(self):
        api = self.api(("routing", "route_registered"))
        for provider, other in (("claude", "codex"), ("codex", "claude")):
            with self.subTest(provider=provider):
                registry, catalogue, adapters = configuration((provider,))
                catalogue["roles"]["reviewer"] = MODEL_IDS[provider]
                context = self.load(api, registry, catalogue, adapters)
                route = api["routing"].route_registered(request(provider), **context)
                self.assertEqual(route["provider"], provider)
                for wanted, named, code in (
                    (request(other), other, "provider_unknown"),
                    (request(provider, mode="contained-write"), provider, "capability_unsupported"),
                    ({"role": "reviewer", "independent_of": provider, "effort": "high", "mode": "read-only"},
                     provider, "reviewer_unavailable"),
                ):
                    self.refused(api["routing"].route_registered(wanted, **context), named, code)
                self.assertEqual(list(adapters), [f"installed.{provider}"])
                self.assertEqual(adapters[f"installed.{provider}"].calls, [])

    @requirements("PP-5.1", "PP-7.3")
    def test_capture_rejects_malformed_adapter_result_and_reader_rejects_bad_envelope(self):
        api = self.api(("routing", "route_registered"), ("result_contracts", "capture_registered_result"),
                       ("result_contracts", "read_registered_record"))
        context, route = self.routed(api)
        results = api["result_contracts"]
        for missing in (None, *raw_result()["stub_result"]):
            bad = raw_result()
            if missing is None:
                bad["stub_result"]["unexpected_result"] = True
            else:
                del bad["stub_result"][missing]
            with self.subTest(capture_missing=missing):
                with self.assertRaises(ValueError) as caught:
                    results.capture_registered_result(route, bad, **context)
                self.assertEqual(caught.exception.reason_code, "record_invalid")
        record = results.capture_registered_result(route, raw_result(), **context)
        bad_records = [{**record, "unexpected_record": True}, {**record, "schema_version": 999},
                       {**record, "schema_version": "1"}, {**record, "usage": {"unexpected": 1}}]
        bad_records += [{k: v for k, v in record.items() if k != field} for field in record]
        for index, bad in enumerate(bad_records):
            with self.subTest(record=index):
                with self.assertRaises(ValueError) as caught:
                    results.read_registered_record(bad, **context)
                self.assertEqual(caught.exception.reason_code, "record_invalid")

    @requirements("PP-2.2", "PP-5.2")
    def test_failed_and_unavailable_health_produce_named_findings(self):
        api = self.api(("health_monitor", "registered_provider_health"))
        class DiagnosticAdapter(StubAdapter):
            def health(self, *, deadline_ms):
                self.calls.append(("health", deadline_ms))
                if self.failure is not None:
                    raise self.failure
                return {"provider": self.provider_id, "status": "unavailable", "message": "fixture offline"}
        for error, code in ((None, "adapter_unavailable"), (RuntimeError("fixture crash"), "adapter_failed"),
                            (TimeoutError("fixture deadline"), "adapter_timeout")):
            with self.subTest(code=code):
                config = configuration()
                adapter = DiagnosticAdapter("stubprov")
                adapter.failure = error
                config[2]["installed.stubprov"] = adapter
                context = self.load(api, *config)
                report = api["health_monitor"].registered_provider_health("stubprov", deadline_ms=NOW + 100, **context)
                self.assertEqual(report["provider"], "stubprov")
                self.assertEqual(report["status"], "unavailable")
                self.assertEqual(report["finding"], {"code": code, "provider": "stubprov"})
                self.assertIn("stubprov", report["message"])
                self.assertEqual(adapter.calls, [("health", NOW + 100)])
                self.assertEqual(config[2]["installed.claude"].calls, [])
                self.assertEqual(config[2]["installed.codex"].calls, [])

    @requirements("PP-6.1")
    def test_routes_roles_and_explicit_fallback_configuration_drive_selection(self):
        api = self.api(("routing", "route_registered"))
        for target in ("claude", "codex", "stubprov"):
            with self.subTest(target=target):
                registry, catalogue, adapters = configuration()
                catalogue["routes"]["work"] = MODEL_IDS[target]
                catalogue["roles"]["verifier"] = MODEL_IDS[target]
                context = self.load(api, registry, catalogue, adapters)
                for selector in ({"route_name": "work"}, {"role": "verifier"}):
                    answer = api["routing"].route_registered({**selector, "effort": "high", "mode": "read-only"}, **context)
                    self.assertEqual((answer["provider"], answer["model"]), (target, MODEL_IDS[target]))
        for fallback in (None, "claude", "codex"):
            with self.subTest(fallback=fallback):
                registry, catalogue, adapters = configuration()
                registry["providers"][-1]["enabled"] = False
                if fallback:
                    catalogue["fallbacks"]["stub-model-1"] = [MODEL_IDS[fallback]]
                context = self.load(api, registry, catalogue, adapters)
                answer = api["routing"].route_registered(
                    {"route_name": "default", "effort": "high", "mode": "read-only"}, **context)
                if fallback:
                    self.assertEqual((answer["provider"], answer["model"]), (fallback, MODEL_IDS[fallback]))
                else:
                    self.refused(answer, "stubprov", "provider_disabled")
                self.refused(api["routing"].route_registered(request(), **context), "stubprov", "provider_disabled")

    @requirements("PP-2.1", "PP-6.1")
    def test_provider_policy_controls_labels_egress_and_reviewed_client_versions(self):
        api = self.api(("routing", "route_registered"), ("catalog", "registered_setup_options"),
                       ("providers", "launch_registered"))
        for label, hostname, version_range, accepted, rejected in (
            ("Fixture Alpha", "alpha.invalid", ">=1.0.0,<2.0.0", "1.1.0", "2.1.0"),
            ("Fixture Beta", "beta.invalid", ">=2.0.0,<3.0.0", "2.1.0", "1.1.0"),
        ):
            with self.subTest(label=label):
                registry, catalogue, adapters = configuration()
                policy = {"label": label, "egress": [hostname], "reviewed_client_range": version_range}
                catalogue["provider_policy"]["stubprov"] = policy
                context = self.load(api, registry, catalogue, adapters)
                options = api["catalog"].registered_setup_options(**context)
                self.assertEqual(options["provider_labels"]["stubprov"], label)
                self.assertEqual(options["modes"]["stub-model-1"], ["read-only"])
                route = api["routing"].route_registered(request(), **context)
                self.assertEqual(route["provider_policy"], policy)
                launch = api["providers"].launch_registered
                adapter = adapters["installed.stubprov"]
                for changes, code in (({"egress_host": "blocked.invalid"}, "egress_denied"),
                                      ({"client_version": rejected}, "version_unsupported")):
                    wanted = request(client_version=accepted, egress_host=hostname)
                    wanted.update(changes)
                    self.refused(launch(wanted, **context), "stubprov", code)
                    self.assertEqual(adapter.calls, [])
                answer = launch(request(client_version=accepted, egress_host=hostname), **context)
                self.assertEqual(answer["run_id"], "stub-run-1")
                self.assertEqual(adapter.calls[0][0], "prepare")
                self.assertEqual(adapter.calls[0][1]["provider_policy"], policy)

    @requirements("PP-6.2")
    def test_ast_matcher_covers_aliases_regex_membership_split_and_roles(self):
        patterns = [
            'model.startswith("gpt-")', 'model[:4] == "gpt-"',
            'model.startswith(PREFIXES)',
            'any(m.startswith(p) for p in PREFIXES)',
            're.match(r"gpt-\\d", model)', 're.search(r"^claude", model)',
            '"claude" in model', 'model.split("-")[0] == "gpt"',
            'role.startswith("claude_agents_")', 'role.startswith("codex_agents_")',
            'model.startswith(PREFIX_ALIAS)', 'pattern.match(model)',
        ]
        prelude = 'PREFIXES = ("gpt-", "claude-")\nPREFIX_ALIAS = PREFIXES\npattern = re.compile(r"gpt-\\d")\n'
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                findings = model_prefix_checks(prelude + pattern)
                self.assertEqual(len(findings), 1, findings)
        self.assertEqual(len(model_prefix_checks('any(m.startswith(p) for p in PREFIXES)')), 1)
        for expression in ('route["agent_type"].startswith("claude")',
                           'filename.startswith("gpt-")', 'label.startswith("claude")',
                           're.match("gpt-", filename)', '"claude" in message',
                           'verifier["role"] == "codex_agents_verification_worker"'):
            with self.subTest(non_model=expression):
                self.assertEqual(model_prefix_checks(expression), [])
        exact = PACKAGE / "adapters" / "fixture.py"
        self.assertFalse(shared_ast_path(exact))
        self.assertTrue(shared_ast_path(ORCHESTRATION_ROOT / "adapters" / "fixture.py"))
        self.assertTrue(shared_ast_path(PACKAGE / "other" / "adapters" / "fixture.py"))

    @requirements("PP-6.2")
    def test_shared_ast_has_no_model_prefix_provider_inference(self):
        self.time_limit = 10.0  # whole-tree scan; 2.0 -> 10.0, see time_limit above
        paths = sorted(ORCHESTRATION_ROOT.rglob("*.py"))
        paths += sorted((ROOT / "scripts" / "setup_wizard").rglob("*.py"))
        paths += [ROOT / "scripts" / "setup-wizard.py"]
        offenders = []
        for path in paths:
            if not shared_ast_path(path):
                continue
            source = path.read_text()
            # Ignore files with no candidate operation, not files without local literals:
            # prefix constants may be imported from another module.
            if not any(token in source for token in ("startswith", "match(", "search(", '"gpt', "'gpt", '"claude', "'claude")):
                continue
            for lineno, expression in model_prefix_checks(source):
                offenders.append(f"{path.relative_to(ROOT)}:{lineno}: {expression}")
        self.assertEqual(offenders, [], "Shared model/role-prefix checks must use the catalogue:\n" + "\n".join(offenders))


if __name__ == "__main__":
    unittest.main()
