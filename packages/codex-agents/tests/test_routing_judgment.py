"""RT-21 Phase 0: real policy cells, truthful records and bounded quality retries."""
from __future__ import annotations

# ruff: noqa: I001 -- support bootstraps the native package.
import json
import os
from test_framework import requirements
from test_golden import compare_json
import unittest
from copy import deepcopy

from tests.support import FIXTURES_ROOT, ORCHESTRATION_ROOT, resolved_codex
from tests.test_routing_risk import (
    GOLDEN_PATH, POLICY_PATH, SEMANTIC, base_task, enable_providers,
    golden_buckets, load_from_disk, short, with_failures,
)
from codex_agents.contracts import ContractError, validate_task
from codex_agents.learning_contracts import content_digest
from codex_agents.routing import PolicyError, load_policy, route_task

LEGACY_PATH = FIXTURES_ROOT / "routing-policy-v5.json"
LEGACY_GOLDEN = FIXTURES_ROOT / "routing-policy-v5-golden.json"


def _band(codex_effort, claude_model, claude_effort):
    return [{"provider": "codex", "model": "gpt-6.1-sol", "effort": codex_effort},
            {"provider": "claude", "model": claude_model, "effort": claude_effort}]


# S46r RT2-REVIEW-5 (D1361): the shipped research risk bands.
RESEARCH_BANDS = {
    ("exploratory", "low"): _band("low", "claude-haiku-5-5", "medium"),
    ("exploratory", "medium"): _band("medium", "claude-sonnet-5-5", "medium"),
    ("judgment", "low"): _band("medium", "claude-sonnet-5-5", "medium"),
    ("judgment", "medium"): _band("medium", "claude-sonnet-5-5", "medium"),
}


def judgment(**overrides):
    return base_task(operation="review", acceptance_strength="independent_judgment",
                     deterministic_validation=False, **overrides)


class JudgmentRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shipped = load_policy(POLICY_PATH)

    def setUp(self):
        self.policy = enable_providers(deepcopy(self.shipped))

    def route(self, task=None, policy=None, *, codex_version="0.177.1"):
        selected = policy or self.policy
        return route_task(task or judgment(), selected, primary_provider="claude",
                          replay=selected['version'] < 6, **resolved_codex(codex_version))

    def test_low_medium_judgment_routes_codex_first_per_family(self):
        expected = {
            ("coding", "exploratory"): [("claude", "claude-sonnet-5-5", "medium"), ("codex", "gpt-6.2-sol", "medium")],
            ("coding", "judgment"): [("claude", "claude-sonnet-5-5", "high"), ("codex", "gpt-6.1-sol", "high")],
            ("research", "exploratory", "low"): [("codex", "gpt-6.1-sol", "low"), ("claude", "claude-sonnet-5-5", "medium")],
            ("research", "exploratory", "medium"): [("codex", "gpt-6.1-sol", "medium"), ("claude", "claude-sonnet-5-5", "medium")],
            ("research", "judgment"): [("claude", "claude-sonnet-5-5", "medium"), ("codex", "gpt-6.1-sol", "medium")],
            ("planning", "synthesis"): [("claude", "claude-opus-5-5", "medium"), ("codex", "gpt-6.3-astra", "low")],
        }
        for family, key in (("coding", "exploratory"), ("coding", "judgment"),
                            ("research", "exploratory"), ("research", "judgment"),
                            ("planning", "synthesis")):
            for risk in ("low", "medium"):
                with self.subTest(family=family, key=key, risk=risk):
                    rows = expected.get((family, key, risk), expected.get((family, key)))
                    cells = self.policy["risk_candidates"][family][key][risk]
                    self.assertEqual(rows, [short(row) for row in cells])
                    task = judgment(family=family, risk=risk,
                                    complexity="medium" if key == "exploratory" else "extreme")
                    route = self.route(task)
                    self.assertEqual(rows[0], short(route))
                    self.assertEqual(risk, route["routing_basis"]["risk_band"])
                    fallback = deepcopy(self.policy)
                    fallback["provider_routing"]["providers"][rows[0][0]]["enabled"] = False
                    fallback["provider_config_digest"] = content_digest(fallback["provider_routing"])
                    self.assertEqual(rows[1], short(self.route({**task, "meaningful": False}, fallback)))

    def test_medium_complexity_review_reaches_the_banded_cell(self):
        for family in ("coding", "research", "planning"):
            for risk in ("low", "medium"):
                with self.subTest(family=family, risk=risk):
                    medium = self.route(judgment(family=family, risk=risk, complexity="medium"))
                    extreme = self.route(judgment(family=family, risk=risk, complexity="extreme"))
                    for route, key in ((medium, "exploratory"), (extreme, "judgment")):
                        shape = "synthesis" if family == "planning" else key
                        self.assertEqual(short(self.policy["risk_candidates"][family][shape][risk][0]), short(route))
                        self.assertEqual(risk, route["routing_basis"]["risk_band"])

    @requirements("RT-RX-21", why_not_scenario="Pure legacy route golden comparison.")
    def test_v6_high_critical_routes_match_d1361_golden(self):
        actual = golden_buckets(self.shipped)
        high = {key: value for key, value in actual.items()
                if "/high/" in key or "/critical/" in key}
        self.assertEqual(108, len(high))
        for path in (GOLDEN_PATH,):
            compare_json(path=path, actual=high, keys=high, requirement="RT-RX-21",
                         declared={"RT-RX-21"}, known={"RT-RX-21"}, environ=os.environ)

    def test_missing_cell_falls_back_and_records_it(self):
        policy = deepcopy(self.policy)
        policy.get("risk_candidates", {}).get("coding", {}).get("judgment", {}).pop("low", None)
        task = judgment(risk="low", complexity="extreme")
        route = self.route(task, policy)
        self.assertEqual(tuple(policy["provider_candidates"]["coding"]["judgment"][0].values()), short(route))
        self.assertNotIn("risk_band", route.get("routing_basis", {}))
        self.assertEqual("provider_candidates", route["routing_basis"]["risk_cell_fallback"])

    def test_worker_advertises_sonnet_verifier_for_codex_worker_low_medium(self):
        for risk in ("low", "medium"):
            with self.subTest(risk=risk):
                task = judgment(risk=risk)
                worker = self.route(task)
                self.assertEqual("claude", worker["provider"])
                self.assertEqual(("codex", "gpt-6.1-sol", "medium"), short(worker["verifier"]))
                verify = base_task(family="verification", operation="review", risk=risk,
                                   verification_for_family="coding", verification_for_provider="claude",
                                   verification_for_outcome="a" * 64)
                self.assertEqual(short(worker["verifier"]), short(self.route(verify)))
                for admission in ({"enabled": False}, {"enabled": True, "models": []}):
                    blocked = deepcopy(self.policy)
                    blocked["provider_routing"]["providers"]["codex"] = admission
                    blocked["provider_config_digest"] = content_digest(blocked["provider_routing"])
                    # Same-provider fallback (owner decision 17), recorded as not independent.
                    fallback = self.route(task, blocked)
                    self.assertEqual("claude", fallback["verifier"]["provider"])
                    self.assertIs(False, fallback["verifier"]["independent"])
                    self.assertEqual("claude", self.route(verify, blocked)["provider"])

    def test_high_security_verifier_stays_opus(self):
        for risk in ("high", "critical"):
            route = self.route(judgment(family="security", risk=risk))
            self.assertEqual(("claude", "claude-opus-5-5", "high"), short(route))
            self.assertEqual(("codex", "gpt-6.3-astra", "medium"), short(route["verifier"]))

    @requirements("AS-9", why_not_scenario="Escalation follows a deterministic policy ladder.")
    def test_confirmed_quality_failure_escalates_once_to_next_rung(self):
        for family in ("coding", "research", "planning"):
            for risk in ("low", "medium"):
                with self.subTest(family=family, risk=risk):
                    task = judgment(family=family, risk=risk, complexity="extreme")
                    initial = self.route(task)
                    retry = self.route(with_failures(task, 1))
                    record = retry["routing_basis"]["escalation"]
                    self.assertEqual("next", record["step"])
                    self.assertEqual(2, record["attempt"])
                    ladder = [short(rung) for rung in self.policy["escalation"]["ladders"][family]]
                    self.assertEqual(ladder[ladder.index(short(initial)) + 1], short(retry))
                    expected_next = {
                        "coding": ("codex", "gpt-6.1-sol", "high"),
                        "research": ("codex", "gpt-6.1-sol", "medium"),
                        "planning": ("codex", "gpt-6.3-astra", "low"),
                    }
                    self.assertEqual(expected_next[family], short(retry))
                    required = [
                        ("codex", "gpt-6.1-sol", "medium"),
                        ("claude", "claude-sonnet-5-5", "medium"),
                        ("codex", "gpt-6.1-sol", "high"),
                        ("claude", "claude-sonnet-5-5", "high"),
                        ("claude", "claude-opus-5-5", "high"),
                        ("codex", "gpt-6.3-astra", "high"),
                    ] if family == "planning" else [
                        ("claude", "claude-sonnet-5-5", "medium"),
                        ("codex", "gpt-6.1-sol", "medium"),
                        ("claude", "claude-sonnet-5-5", "high"),
                        ("codex", "gpt-6.1-sol", "high"),
                        ("claude", "claude-opus-5-5", "high"),
                        ("codex", "gpt-6.3-astra", "high"),
                    ]
                    self.assertEqual(required, [rung for rung in ladder if rung in required])
                    self.assertEqual(short(initial), short(record["from"]))
                    self.assertEqual(short(retry), short(record["to"]))

    @requirements("CC-1", why_not_scenario="A cached version and verified failure exercise the deterministic ladder.")
    def test_retry_preserves_astra_effort_ladder_on_an_older_client(self):
        self.policy["provider_routing"]["providers"]["claude"]["enabled"] = False
        self.policy["provider_config_digest"] = content_digest(self.policy["provider_routing"])
        task = judgment(family="planning", risk="low", complexity="extreme")
        initial = self.route(task, codex_version="0.169.0")
        self.assertEqual(("codex", "gpt-6-astra", "low"), short(initial))
        for failures, effort in ((1, "medium"), (2, "high")):
            with self.subTest(failures=failures):
                retry = self.route(with_failures(task, failures), codex_version="0.169.0")
                self.assertEqual(("codex", "gpt-6-astra", effort), short(retry))
                self.assertEqual(short(retry), short(retry["routing_basis"]["escalation"]["to"]))

    def test_code_not_ready_without_event_does_not_escalate(self):
        self.assertNotIn("escalation", self.route().get("routing_basis", {}))

    def test_unlisted_or_unadjudicated_failure_is_held(self):
        for reason in ("transient", "result_contract"):
            with self.subTest(reason=reason):
                event = {"attempt": 1, "reason": reason, "evidence_refs": ["host:not-ready"]}
                retry = self.route(judgment(failed_attempts=1, failure_events=[event]))
                self.assertEqual(short(self.route()), short(retry))
                self.assertEqual("held_judgment", retry["routing_basis"]["escalation"]["step"])
        for reason in ("semantic", "reasoning"):
            retry = self.route(judgment(failed_attempts=1, failure_events=[
                {**SEMANTIC, "reason": reason, "evidence_refs": ["host:unconfirmed"]}]))
            self.assertEqual(short(self.route()), short(retry))
            self.assertEqual("held_judgment", retry["routing_basis"]["escalation"]["step"])

    def test_second_failure_goes_to_strongest_and_third_is_refused(self):
        retry = self.route(with_failures(judgment(complexity="extreme"), 2))
        self.assertEqual(("codex", "gpt-6.3-astra", "high"), short(retry))
        self.assertEqual("strongest", retry["routing_basis"]["escalation"]["step"])
        with self.assertRaisesRegex(ContractError, "0 to 2"):
            self.route(judgment(failed_attempts=3))

    def test_no_ladder_family_never_escalates(self):
        for family in ("security", "inventory"):
            task = judgment(family=family)
            first = self.route(task)
            retry = self.route(with_failures(task, 1))
            self.assertEqual(first, retry)
            self.assertNotIn("escalation", retry.get("routing_basis", {}))

    @requirements("RT-RX-21", why_not_scenario="Pure legacy route golden comparison.")
    def test_policy_v6_loads_and_old_policy_still_routes(self):
        self.assertEqual(6, self.shipped["version"])
        legacy = load_policy(LEGACY_PATH, replay=True)
        self.assertEqual(5, legacy["version"])
        compare_json(path=LEGACY_GOLDEN, actual=golden_buckets(legacy), requirement="RT-RX-21",
                     declared={"RT-RX-21"}, known={"RT-RX-21"}, environ=os.environ)
        legacy_high = {key: value for key, value in golden_buckets(legacy).items()
                       if '/high/' in key or '/critical/' in key}
        compare_json(path=LEGACY_GOLDEN, actual=legacy_high, keys=legacy_high,
                     requirement='RT-RX-21', declared={'RT-RX-21'}, known={'RT-RX-21'}, environ=os.environ)
        # Already shipped bounded coding remains byte-for-byte identical, including retries.
        legacy = enable_providers(legacy)
        for risk in ("low", "medium"):
            for failed in (0, 1, 2):
                task = with_failures(base_task(risk=risk), failed)
                self.assertEqual(('codex', 'gpt-6-sol', 'medium'), short(self.route(task, legacy)))

    def test_v5_policy_is_replay_only_for_live_routing(self):
        with self.assertRaisesRegex(PolicyError, 'replay-only'):
            load_policy(LEGACY_PATH)
        legacy = load_policy(LEGACY_PATH, replay=True)
        retired = {'gpt-5.6-sol', 'gpt-6-sol', 'gpt-6-astra'}
        self.assertTrue(retired & set(legacy['models']))
        with self.assertRaisesRegex(PolicyError, 'replay-only'):
            route_task(base_task(), legacy)

    def test_ladder_must_contain_every_candidate(self):
        for family in ("coding", "research", "planning"):
            with self.subTest(family=family):
                policy = deepcopy(self.policy)
                ladder = policy.get("escalation", {}).get("ladders", {}).get(family)
                self.assertIsNotNone(ladder)
                policy["escalation"]["ladders"][family] = [rung for rung in ladder
                    if rung["model"] != ("claude-opus-5-5" if family == "planning" else "claude-sonnet-5-5")]
                with self.assertRaisesRegex(PolicyError, "ladder"):
                    load_from_disk(policy)

    def test_high_band_below_first_choice_still_refused(self):
        for family in ("coding", "research"):
            for risk in ("high", "critical"):
                with self.subTest(family=family, risk=risk):
                    policy = deepcopy(self.policy)
                    policy.setdefault("risk_candidates", {}).setdefault(family, {}).setdefault("judgment", {})[risk] = [
                        {"provider": "codex", "model": "gpt-6.1-sol", "effort": "medium"}]
                    if family == "research":
                        policy["risk_candidates"][family]["judgment"][risk][0]["provider"] = "claude"
                        policy["risk_candidates"][family]["judgment"][risk][0]["model"] = "claude-haiku-5-5"
                        policy["risk_candidates"][family]["judgment"][risk][0]["effort"] = "medium"
                    with self.assertRaisesRegex(PolicyError, "first choice"):
                        load_from_disk(policy)

    def test_route_record_carries_phase_parent_and_band(self):
        fields = dict(review_phase="confirmation", parent_review_id="review-1", expanded_scope=False)
        task = judgment(**fields)
        route = self.route(task)
        basis = route["routing_basis"]
        self.assertEqual("medium", basis["risk_band"])
        for name, value in fields.items():
            self.assertEqual(value, basis[name])
        for name in fields:
            self.assertNotIn(name, self.route()["routing_basis"])
        self.assertEqual({key: route[key] for key in ("provider", "model", "effort")}, basis["requested_setting"])
        self.assertIsNone(basis["observed_setting"])
        self.assertIsNone(basis["usage"])
        self.assertEqual(dict(admission_state=None, execution_state=None, semantic_verdict=None), basis["verdict_axes"])
        self.assertEqual(short(self.route()), short(route))
        schema = json.loads((ORCHESTRATION_ROOT / "schemas/task.schema.json").read_text())
        self.assertEqual(["first", "delta", "confirmation"], schema["properties"]["review_phase"]["enum"])
        self.assertEqual("boolean", schema["properties"]["expanded_scope"]["type"])
        for name, value in (("review_phase", "final"), ("review_phase", []),
                            ("parent_review_id", ""), ("parent_review_id", 3),
                            ("expanded_scope", 1), ("expanded_scope", None)):
            with self.subTest(name=name, value=value):
                with self.assertRaises(ContractError):
                    validate_task(judgment(**{name: value}))
        for phase in ("first", "delta", "confirmation"):
            self.assertEqual(phase, validate_task(judgment(review_phase=phase))["review_phase"])

    def test_retry_keeps_parent_lineage_and_failure_evidence(self):
        task = with_failures(judgment(id="review-retry", parent_review_id="review-root",
                                     review_phase="delta", expanded_scope=True), 1)
        route = self.route(task)
        self.assertEqual("review-retry", route["task_id"])
        basis = route["routing_basis"]
        self.assertEqual("review-root", basis["parent_review_id"])
        self.assertEqual(1, basis["failed_attempts"])
        self.assertEqual(task["failure_events"], basis["failure_events"])
        self.assertEqual(2, basis["escalation"]["attempt"])
        self.assertTrue(basis["expanded_scope"])

    def test_scope_validation_and_legacy_unadjudicated_failure(self):
        for version, scope in ((5, "risk_banded_judgment"), (6, "all"), (6, [])):
            with self.subTest(version=version, scope=scope):
                policy = deepcopy(self.policy)
                policy["version"] = version
                policy["escalation"]["scope"] = scope
                with self.assertRaisesRegex(PolicyError, "scope"):
                    if version == 5:
                        import tempfile
                        from pathlib import Path
                        with tempfile.TemporaryDirectory() as directory:
                            path = Path(directory) / 'policy.json'
                            path.write_text(json.dumps({k: v for k, v in policy.items()
                                                        if k not in ('provider_routing', 'provider_config_digest')}))
                            load_policy(path, replay=True)
                    else:
                        load_from_disk(policy)
        legacy = enable_providers(load_policy(LEGACY_PATH, replay=True))
        with self.assertRaisesRegex(ContractError, "verification record digests"):
            self.route(judgment(failed_attempts=1, failure_events=[
                {**SEMANTIC, "evidence_refs": ["host:unconfirmed"]}]), legacy)

    def test_unadjudicated_failure_is_rejected_by_default_validation(self):
        # M1: only a caller that opts in (policy v6 routing) may carry an unadjudicated claim.
        task = judgment(failed_attempts=1, failure_events=[
            {**SEMANTIC, "evidence_refs": ["host:unconfirmed"]}])
        with self.assertRaisesRegex(ContractError, "verification record digests"):
            validate_task(task)
        validate_task(task, allow_unadjudicated_failures=True)

    def test_same_provider_fallback_is_marked_on_a_default_codex_only_install(self):
        # M2: the shipped policy without provider_routing (default install) still records it.
        for risk in ("low", "medium"):
            with self.subTest(risk=risk):
                worker = route_task(judgment(risk=risk), self.shipped, primary_provider="codex")
                self.assertEqual("codex", worker["verifier"]["provider"])
                self.assertIs(False, worker["verifier"]["independent"])

    def test_verification_route_records_the_same_provider_fallback(self):
        # M3: the route of the verifier that is actually dispatched carries the marker.
        verify = base_task(family="verification", operation="review", risk="low",
                           verification_for_family="coding", verification_for_provider="codex",
                           verification_for_outcome="a" * 64)
        blocked = deepcopy(self.policy)
        blocked["provider_routing"]["providers"]["claude"] = {"enabled": False}
        blocked["provider_config_digest"] = content_digest(blocked["provider_routing"])
        self.assertIs(False, self.route(verify, blocked)["independent"])
        self.assertNotIn("independent", self.route(verify))

    def test_older_confirmed_failure_does_not_confirm_the_latest_attempt(self):
        task = with_failures(judgment(), 2)
        task["failure_events"][1] = {"attempt": 2, "reason": "transient",
                                     "evidence_refs": ["host:capacity"]}
        route = self.route(task)
        self.assertEqual(short(self.route()), short(route))
        self.assertEqual("held_judgment", route["routing_basis"]["escalation"]["step"])

    def test_review_labels_are_not_rewritten_by_routing(self):
        task = judgment(risk="low")
        original = deepcopy(task)
        route = self.route(task)
        self.assertEqual(original, task)
        self.assertEqual("coding", route["routed_family"])
        self.assertNotEqual("bounded_executable_work", route["reason"])
        for key in ("family", "operation", "acceptance_strength", "context_breadth", "routing_evidence_refs"):
            self.assertEqual(task[key], route["routing_basis"][key])
