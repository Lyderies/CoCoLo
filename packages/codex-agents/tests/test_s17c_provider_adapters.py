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

    def gate(self, effect, decision, *, now_ms):
        self.calls.append(("gate", deepcopy(effect), deepcopy(decision), now_ms))
        return {"decision": "allow"}

    def capture(self, raw):
        self.calls.append(("capture", deepcopy(raw)))
        return deepcopy(raw["stub_result"])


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
    return {"provider": provider, "model": MODEL_IDS.get(provider, "unknown-model"),
            "effort": "high", "mode": "read-only", **changes}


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


class ProviderAdapterTests(unittest.TestCase):
    def setUp(self):
        # Assert per-test elapsed time without sleeps or a background timeout thread.
        self.started = time.monotonic()
        temporary = tempfile.TemporaryDirectory(prefix="s17c-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def tearDown(self):
        self.assertLess(time.monotonic() - self.started, 2.0, "S17c test exceeded two seconds")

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

    @requirements("PP-1", "PP-6", "PP-8")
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

    @requirements("PP-1", "PP-6", "PP-8")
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

    @requirements("PP-4", "PP-8")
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

    @requirements("PP-4", "PP-8")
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

    @requirements("PP-2", "PP-5", "PP-8")
    def test_third_adapter_health_uses_bounded_diagnostics(self):
        api = self.api(("health_monitor", "registered_provider_health"))
        config = configuration()
        context = self.load(api, *config)
        report = api["health_monitor"].registered_provider_health("stubprov", deadline_ms=NOW + 100, **context)
        self.assertEqual(report, {"provider": "stubprov", "status": "ok", "message": "Stub adapter ready."})
        self.assertIn(("health", NOW + 100), config[2]["installed.stubprov"].calls)

    @requirements("PP-1", "PP-5", "PP-7", "PP-8")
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
        with self.assertRaises(ValueError):
            results.read_registered_record({**stored, "unexpected": True}, **new_context)

    @requirements("PP-4", "PP-6")
    def test_claude_only_install_routes(self):
        api = self.api(("routing", "route_registered"))
        self.routed(api, configuration(("claude",)), provider="claude")

    @requirements("PP-4", "PP-6")
    def test_codex_only_install_routes(self):
        api = self.api(("routing", "route_registered"))
        self.routed(api, configuration(("codex",)), provider="codex")

    @requirements("PP-7", "PP-8")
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

    @requirements("PP-1", "PP-7")
    def test_registry_rejects_invalid_format_before_effects(self):
        api = self.api()
        registry, catalogue, adapters = configuration()
        cases = []
        for field, value in (("schema_version", 999), ("extra", True)):
            cases.append((field, {**registry, field: value}))
        cases.append(("schema_version", json.dumps(registry).replace('"schema_version": 1',
                      '"schema_version": 1, "schema_version": 1', 1)))
        for field, value in (("id", "claude"), ("adapter", "untrusted.module"),
                             ("adapter_version", "999.0.0"), ("host_clients", ["claude-cli"]),
                             ("extra", True)):
            bad = deepcopy(registry)
            bad["providers"][-1][field] = value
            cases.append((field, bad))
        adapters["installed.stubprov"].api_version = 999
        cases.append(("api_version", deepcopy(registry)))
        for index, (field, bad) in enumerate(cases):
            with self.subTest(field=field, case=index):
                adapters["installed.stubprov"].api_version = 999 if index == len(cases) - 1 else 1
                with self.assertRaisesRegex(api["provider_registry"].ConfigurationError, field):
                    self.load(api, bad, catalogue, adapters)
        self.assertTrue(all(not adapter.calls for adapter in adapters.values()))

    @requirements("PP-6", "PP-7")
    def test_catalogue_rejects_duplicate_unknown_and_incompatible_input(self):
        api = self.api()
        registry, catalogue, adapters = configuration()
        cases = []
        for field, value in (("schema_version", 999), ("extra", True)):
            cases.append((field, {**catalogue, field: value}))
        for field, old, new in (
            ("schema_version", '"schema_version": 1', '"schema_version": 1, "schema_version": 1'),
            ("provider", '"provider": "stubprov"', '"provider": "stubprov", "provider": "stubprov"'),
        ):
            cases.append((field, json.dumps(catalogue).replace(old, new, 1)))
        for field, value in (("id", "claude-fixture-1"), ("provider", "missing-provider"),
                             ("client_aliases", {"claude-cli": "wrong-owner"}),
                             ("helper_models", ["claude-fixture-1"]),
                             ("probe_models", ["missing-model"]), ("efforts", ["impossible"]),
                             ("modes", ["contained-write"]), ("extra", True)):
            bad = deepcopy(catalogue)
            bad["models"][-1][field] = value
            cases.append((field, bad))
        bad = deepcopy(catalogue)
        bad["provider_policy"]["stubprov"]["extra"] = True
        cases.append(("extra", bad))
        for index, (field, bad) in enumerate(cases):
            with self.subTest(field=field, case=index):
                with self.assertRaisesRegex(api["provider_registry"].ConfigurationError, field):
                    self.load(api, registry, bad, adapters)
        self.assertTrue(all(not adapter.calls for adapter in adapters.values()))

    @requirements("PP-2", "PP-4", "PP-7")
    def test_unsupported_write_refuses_before_prepare_or_launch(self):
        api = self.api(("providers", "launch_registered"))
        config = configuration()
        context = self.load(api, *config)
        answer = api["providers"].launch_registered(request(mode="contained-write"), **context)
        self.refused(answer, "stubprov", "capability_unsupported")
        self.assertEqual(config[2]["installed.stubprov"].calls, [])

    @requirements("PP-3", "PP-8")
    def test_gate_requires_bound_fresh_allow_and_denies_transport_failure(self):
        api = self.api(("routing", "route_registered"), ("hook_config", "registered_gate"))
        config = configuration()
        context, route = self.routed(api, config)
        adapter = config[2]["installed.stubprov"]
        effect = {"run_id": "run-1", "effect_id": "effect-1", "request_digest": "a" * 64}
        allow = {**effect, "outcome": "allow", "expires_at_ms": NOW + 100}
        gate = api["hook_config"].registered_gate
        invalid = [None, {}, {**allow, "outcome": "deny"}, {**allow, "outcome": "escalate"},
                   {**allow, "expires_at_ms": NOW}, {**allow, "run_id": "other-run"},
                   {**allow, "effect_id": "other-effect"}, {**allow, "request_digest": "b" * 64}]
        for index, decision in enumerate(invalid):
            with self.subTest(decision=index):
                self.assertEqual(gate(route, effect, decision, now_ms=NOW, **context)["decision"], "deny")
        self.assertEqual(adapter.calls, [], "Invalid decisions must not reach the gate transport")
        self.assertEqual(gate(route, effect, allow, now_ms=NOW, **context)["decision"], "allow")
        self.assertEqual(adapter.calls[-1], ("gate", effect, allow, NOW))
        # A failing adapter is installed as configuration, not patched into shared gate code.
        class FailedGateAdapter(StubAdapter):
            def gate(self, effect, decision, *, now_ms):
                raise TimeoutError("fixture transport timeout")
        broken = configuration()
        broken[2]["installed.stubprov"] = FailedGateAdapter("stubprov")
        broken_context, broken_route = self.routed(api, broken)
        self.assertEqual(gate(broken_route, effect, allow, now_ms=NOW, **broken_context)["decision"], "deny")

    @requirements("PP-6")
    def test_shared_ast_has_no_model_prefix_provider_inference(self):
        # All shared runtime/setup modules are eligible. Provider-specific code must
        # move into adapter packages, not gain a filename allowlist here.
        paths = sorted(ORCHESTRATION_ROOT.rglob("*.py"))
        paths += sorted((ROOT / "scripts" / "setup_wizard").rglob("*.py"))
        paths += [ROOT / "scripts" / "setup-wizard.py"]
        offenders = []
        for path in paths:
            relative = path.relative_to(ROOT)
            if "adapters" in relative.parts:
                continue
            source = path.read_text()
            # Only files containing a literal this AST check can match need parsing.
            # This keeps the check under two seconds even with large SQL/store modules.
            exact_literals = tuple(f"{quote}{prefix}{quote}" for quote in ('"', "'")
                                   for prefix in ("gpt", "gpt-", "claude", "claude-"))
            if not any(token in source for token in (*exact_literals, "^gpt", "^claude", r"\Agpt", r"\Aclaude")):
                continue
            tree = ast.parse(source, filename=str(relative))
            lines = source.splitlines()
            for node in ast.walk(tree):
                if isinstance(node, ast.Compare) and any(
                    isinstance(part, ast.Subscript) and isinstance(part.slice, ast.Slice)
                    for part in ast.walk(node)
                ) and any(isinstance(part, ast.Constant) and part.value in ("gpt", "gpt-", "claude", "claude-")
                          for part in (node.left, *node.comparators)):
                    offenders.append(f"{relative}:{node.lineno}: {lines[node.lineno - 1].strip()}")
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr not in {"startswith", "match", "fullmatch", "search", "compile"}:
                    continue
                literals = [part.value for arg in node.args for part in ast.walk(arg)
                            if isinstance(part, ast.Constant) and isinstance(part.value, str)]
                prefixes = ("gpt", "gpt-", "claude", "claude-")
                if node.func.attr == "startswith":
                    matched = any(value in prefixes for value in literals)
                else:
                    matched = any(value.startswith(("^gpt", "^claude", r"\Agpt", r"\Aclaude"))
                                  for value in literals)
                if matched:
                    offenders.append(f"{relative}:{node.lineno}: {lines[node.lineno - 1].strip()}")
        self.assertEqual(offenders, [], "Shared model-prefix checks must use the catalogue:\n" + "\n".join(offenders))


if __name__ == "__main__":
    unittest.main()
