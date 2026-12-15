"""S17c round 4 (decision 441): a third provider in stored records, under the records-upgrade rules.

PP-8.4 provider columns, PP-8.5 provider-neutral admission evidence, PP-8.6 signature wire v2 and
PP-8.7 the ledger 18 -> 19 step from a ledger shaped exactly as released 0.8.74 wrote it. The stub
provider is a catalogue entry plus an adapter object; shared writers, queries and codecs are real.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import struct
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests import ledger_0874_shape
from tests import test_account_observation_jobs as jobs_tests
from tests import test_admission_history_growth as growth
from tests.support import ORCHESTRATION_ROOT
from tests.test_s17c_provider_adapters import StubAdapter, configuration
from tests.test_owner_backup_streamed import OwnerBackupStreamedTestsBase, SCRIPT_GLOBALS as OWNER_GLOBALS, TOOL as OWNER_TOOL
from tests.test_owner_backup_streamed import child_runs as owner_child_runs

from codex_agents import learning_store, run_retention
from codex_agents.admission_inputs import AdmissionCaptureLimits
from codex_agents.adapters import installed_adapters
from codex_agents.adapters.read_only import ReadOnlyAdapter
from codex_agents.installed_catalogue import using_context
from codex_agents.learning_store import LearningLedger, LearningState, LedgerError
from codex_agents.model_catalogue import load_catalogue
from codex_agents.provider_registry import ConfigurationError, load_registry
from codex_agents.signature_input_wire import (
    SignatureWireError, SignatureWireLimits, decode_signature_inputs, encode_signature_inputs,
)
from codex_agents.signature_inputs import SignatureInputSnapshot, signature_input_size

WHY = "Component check on a disposable ledger and codec; the real upgrade path has its own test in this module."
DAY_MS = 24 * 60 * 60 * 1000
PROJECT = "prj_" + "1" * 32


def run_id(label):
    return "run:" + hashlib.sha256(("run" + label).encode()).hexdigest()


class BootstrapStub(StubAdapter, ReadOnlyAdapter):
    """A third provider whose billing needs a bootstrap pass (or not): configuration plus this object."""

    needs_billing_probe = False

    def __init__(self, provider_id, *, billing_bootstrap):
        super().__init__(provider_id)
        self.billing_bootstrap = billing_bootstrap


def third_provider_context(*, installed=True, bootstrap=False, disable=(), drop=()):
    """The installed registry and catalogue, plus `stubprov` when `installed`; read from the real config."""
    root = ORCHESTRATION_ROOT / "config"
    registry = json.loads((root / "provider-registry.json").read_text())
    models = json.loads((root / "model-catalogue.json").read_text())
    adapters = dict(installed_adapters())
    if installed:
        adapters["test.stubprov"] = BootstrapStub("stubprov", billing_bootstrap=bootstrap)
        registry["providers"].append({"id": "stubprov", "adapter": "test.stubprov", "adapter_version": "1.0.0",
                                      "enabled": True, "host_clients": ["stubprov-cli"]})
        models["models"].append({"id": "stub-model-1", "provider": "stubprov",
                                 "client_aliases": {"stubprov-cli": "stub-model-1"}, "efforts": ["high"],
                                 "modes": ["read-only"], "helper_models": [], "probe_models": []})
        models["provider_policy"]["stubprov"] = {"label": "Stub", "egress": [], "reviewed_client_range": ">=1.0.0,<2.0.0"}
    for entry in registry["providers"]:
        if entry["id"] in disable:
            entry["enabled"] = False
    registry["providers"] = [entry for entry in registry["providers"] if entry["id"] not in drop]
    gone = {model["id"] for model in models["models"] if model["provider"] in drop}
    models["models"] = [model for model in models["models"] if model["provider"] not in drop]
    for section in ("routes", "roles"):
        models[section] = {name: model for name, model in models[section].items() if model not in gone}
    models["provider_policy"] = {name: value for name, value in models["provider_policy"].items() if name not in drop}
    with tempfile.TemporaryDirectory() as directory:
        (Path(directory) / "registry.json").write_text(json.dumps(registry))
        (Path(directory) / "catalogue.json").write_text(json.dumps(models))
        loaded = load_registry(Path(directory) / "registry.json", trusted_adapters=adapters)
        return loaded, load_catalogue(Path(directory) / "catalogue.json", registry=loaded)


def digest(label):
    return hashlib.sha256(label.encode()).hexdigest()


def new_ledger(test):
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    root = Path(directory.name).resolve()
    ledger = LearningLedger(LearningState(root / "state", create=True))
    test.addCleanup(ledger.close)
    ledger._connection.execute(
        "INSERT INTO projects(project_id,canonical_root,root_digest,status,created_at_ms) VALUES(?,'/p',?, 'active',1)",
        (PROJECT, digest("root")))
    return ledger


def table_sql(connection, name):
    return connection.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]


PROVIDER_COLUMN_TABLES = ("launch_inputs", "active_run_capacity", "account_observation_requests")


class StoredProviderColumnTests(unittest.TestCase):
    def claim(self, ledger, provider, label="a"):
        now = ledger._clock_ms()
        handle, run, bridge = digest("h" + label), run_id(label), "brg_" + hashlib.sha256(label.encode()).hexdigest()[:32]
        ledger._connection.execute("INSERT INTO launch_claims VALUES(?,?,?,'claimed',?,?)",
                                   (PROJECT, handle, run, now, bridge))
        policy = mock.Mock(digest=digest("policy"))
        ledger._reserve_active_capacity_locked(PROJECT, handle, run, bridge, provider, digest("account"), policy, now,
                                               now + 60_000, ledger._capacity_clock_reference())
        return handle

    def launch_inputs(self, provider, label="a"):
        return (PROJECT, digest("h" + label), run_id(label), digest("runtime"), provider, "stub-model-1", "high", 60)

    def observation(self, provider, label="a"):
        return (PROJECT, digest("k" + label), digest("params"), digest("runtime"), "scope", provider, None, None, None,
                1_000, 2_000, "pending", None, digest("seal"))

    @requirements("PP-8.4", why_not_scenario=WHY)
    def test_provider_id_syntax_is_one_rule_shared_by_registry_and_stores(self):
        from codex_agents.stored_providers import valid_provider_id
        good = ("codex", "claude", "stubprov", "a", "x-1_y", "a" * 32)
        bad = ("", "A", "Stub", "1abc", "-a", "a b", "a" * 33, "a.b", "é", "a\n", None, 7, b"codex")
        for value in good:
            self.assertTrue(valid_provider_id(value), value)
        for value in bad:
            self.assertFalse(valid_provider_id(value), value)
        for identifier in ("Stub Prov", "a" * 33, "1abc"):
            registry, models, adapters = configuration(("stubprov",))
            registry["providers"][0]["id"] = identifier
            adapters = {"installed.stubprov": StubAdapter(identifier)}
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(ConfigurationError) as caught:
                (Path(directory) / "registry.json").write_text(json.dumps(registry))
                load_registry(Path(directory) / "registry.json", trusted_adapters=adapters)
            self.assertEqual("field_unknown", caught.exception.reason_code, identifier)

    @requirements("PP-8.4", why_not_scenario=WHY)
    def test_fresh_ledger_provider_columns_name_no_provider(self):
        ledger = new_ledger(self)
        for name in PROVIDER_COLUMN_TABLES:
            sql = table_sql(ledger._connection, name)
            self.assertNotIn("'codex'", sql, name)
            self.assertNotIn("'claude'", sql, name)
            self.assertIn("provider", sql)

    @requirements("PP-8.4", why_not_scenario=WHY)
    def test_each_writer_stores_a_catalogue_provider_and_refuses_an_unknown_one_without_a_row(self):
        from codex_agents.account_claim_contracts import ClaimError
        from codex_agents.account_observation_schema import insert_observation_request
        from codex_agents.stored_providers import StoredProviderError, insert_launch_inputs
        ledger = new_ledger(self)
        connection = ledger._connection
        installed = third_provider_context()
        with using_context(*installed), ledger._account_transaction():
            self.claim(ledger, "stubprov")
            insert_launch_inputs(connection, self.launch_inputs("stubprov"))
            connection.execute("INSERT INTO account_observation_origins VALUES(?,?,?,1000,?)",
                               (PROJECT, digest("ka"), digest("params"), digest("origin")))
            insert_observation_request(connection, self.observation("stubprov"))
        counts = {name: connection.execute(f"SELECT COUNT(*) FROM {name} WHERE provider='stubprov'").fetchone()[0]
                  for name in PROVIDER_COLUMN_TABLES}
        self.assertEqual({name: 1 for name in PROVIDER_COLUMN_TABLES}, counts)
        # Dropped from configuration: no new row, old rows still read exactly as written.
        with using_context(*third_provider_context(installed=False)), ledger._account_transaction():
            for operation in (
                lambda: self.claim(ledger, "stubprov", "b"),
                lambda: insert_launch_inputs(connection, self.launch_inputs("stubprov", "b")),
                lambda: insert_observation_request(connection, self.observation("stubprov", "b"))):
                with self.assertRaises((ClaimError, StoredProviderError)):
                    operation()
        for value in ("Stub", "", None, "codex'--"):
            with using_context(*installed):
                for write in (lambda: insert_launch_inputs(connection, self.launch_inputs(value, "c")),
                              lambda: insert_observation_request(connection, self.observation(value, "c"))):
                    with self.assertRaises(StoredProviderError):
                        write()
        self.assertEqual(counts, {name: connection.execute(f"SELECT COUNT(*) FROM {name} WHERE provider='stubprov'"
                                                           ).fetchone()[0] for name in PROVIDER_COLUMN_TABLES})
        self.assertEqual(("stub-model-1", "high"), tuple(connection.execute(
            "SELECT model,effort FROM launch_inputs WHERE provider='stubprov'").fetchone()))
        self.assertEqual("stubprov", connection.execute("SELECT provider FROM account_observation_requests").fetchone()[0])

    @requirements("PP-8.4", why_not_scenario=WHY)
    def test_the_schema_check_still_refuses_a_malformed_provider_value(self):
        ledger = new_ledger(self)
        connection = ledger._connection
        for value in ("", "Upper", "has space", "a" * 33, 5, None):
            with self.subTest(value=value), self.assertRaises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO launch_inputs VALUES(?,?,?,?,?,?,?,?)",
                                   (PROJECT, digest(str(value)), run_id(str(value)), digest("runtime"), value, "m", "high", 60))


class BootstrapEvidenceTests(unittest.TestCase):
    copies = growth.AdmissionHistoryGrowthTests.copies
    oldest = growth.AdmissionHistoryGrowthTests.oldest

    def setUp(self):
        growth.AdmissionHistoryGrowthTests.setUp(self)
        # The installed routing policy lists only the two installed providers; read it outside the scoped context.
        self.policy = self.jobs._views._claim_policy("codex")

    def captured(self):
        views, ledger = self.jobs._views, self.ledger
        project = self.open.reference.base.scope.project_id
        with ledger._lock:
            snapshot = views._capture_admission_rows_locked(
                project, "codex", self.policy, AdmissionCaptureLimits(4096, 64 * 1_048_576),
                ledger._current_signer_bytes(), None)
        return {row[2] for row in snapshot.rows}, snapshot

    def stub_pass(self, record, now):
        record.update(provider="stubprov", decision="pass", account_fingerprint="e" * 64)

    def stub_reading(self, record, now):
        record.update(provider="stubprov", account_fingerprint="f" * 64)

    def kept_first_and_second_pass(self, *, bootstrap):
        with using_context(*third_provider_context(bootstrap=bootstrap)):
            self.copies("admission_decision", 1, age_ms=30 * DAY_MS, change=self.stub_pass)
            first = self.oldest("admission_decision")
            self.copies("admission_decision", 1, age_ms=20 * DAY_MS, change=self.stub_pass)
            second = self.ledger._connection.execute(
                "SELECT record_id FROM records WHERE record_type='admission_decision' AND observed_at_ms<? "
                "ORDER BY observed_at_ms DESC LIMIT 1", (self.ledger._clock_ms() - 19 * DAY_MS,)).fetchone()[0]
            kept, _ = self.captured()
        return first, second, kept

    @requirements("PP-8.5", why_not_scenario=WHY)
    def test_a_bootstrap_providers_first_passing_decision_is_kept_at_any_age_and_a_later_one_is_not(self):
        first, second, kept = self.kept_first_and_second_pass(bootstrap=True)
        self.assertIn(first, kept)
        self.assertNotIn(second, kept)

    @requirements("PP-8.5", why_not_scenario=WHY)
    def test_a_provider_without_the_bootstrap_flag_keeps_neither(self):
        first, second, kept = self.kept_first_and_second_pass(bootstrap=False)
        self.assertNotIn(first, kept)
        self.assertNotIn(second, kept)

    def older_diagnostic(self, kind, newest):
        """What the store held when no older copy matched (CI 0.8.78 N3): counts only, no record content."""
        connection = self.ledger._connection
        rows = connection.execute("SELECT typeof(content), COUNT(*), SUM(CAST(content AS TEXT) LIKE '%stubprov%'), "
                                  "SUM(content LIKE '%stubprov%'), MIN(observed_at_ms), MAX(observed_at_ms) FROM records "
                                  "WHERE record_type=? GROUP BY 1", (kind,)).fetchall()
        return (f"kind={kind} newest={newest} clock={self.ledger._clock_ms()} sqlite={sqlite3.sqlite_version} "
                f"like_options={[r[0] for r in connection.execute('PRAGMA compile_options') if 'LIKE' in r[0]]} "
                f"(content type, rows, text-LIKE matches, blob-LIKE matches, min/max observed): {[tuple(r) for r in rows]}")

    @requirements("PP-8.5", why_not_scenario=WHY)
    def test_a_bootstrap_providers_latest_older_billing_and_headroom_per_account_are_kept(self):
        for kind in ("provider_billing", "provider_headroom"):
            with self.subTest(kind=kind), using_context(*third_provider_context(bootstrap=True)):
                self.copies(kind, 3, age_ms=10 * DAY_MS, change=self.stub_reading)
                newest = self.ledger._connection.execute(
                    "SELECT record_id FROM records WHERE record_type=? AND observed_at_ms<? "
                    "ORDER BY observed_at_ms DESC LIMIT 1", (kind, self.ledger._clock_ms() - 9 * DAY_MS)).fetchone()[0]
                kept, _ = self.captured()
                self.assertIn(newest, kept)
                older = {row[0] for row in self.ledger._connection.execute(
                    "SELECT record_id FROM records WHERE record_type=? AND observed_at_ms<? AND record_id<>? "
                    "AND CAST(content AS TEXT) LIKE '%stubprov%'", (kind, self.ledger._clock_ms() - 9 * DAY_MS, newest))}
                self.assertTrue(older, self.older_diagnostic(kind, newest))
                self.assertFalse(older & kept)

    @requirements("PP-8.5", why_not_scenario=WHY)
    def test_retention_protects_exactly_what_admission_selects_for_each_installed_bootstrap_set(self):
        from codex_agents.installed_catalogue import bootstrap_providers
        project = self.open.reference.base.scope.project_id
        self.assertEqual(("claude",), bootstrap_providers())

        def protected(record_id):
            row = {"project_id": project, "record_id": record_id}
            return (project, record_id) in run_retention._protected_ids(self.ledger, [(row, {})], self.ledger._clock_ms())
        with using_context(*third_provider_context(bootstrap=True)):
            self.assertEqual(("claude", "stubprov"), bootstrap_providers())
            self.copies("admission_decision", 1, age_ms=30 * DAY_MS, change=self.stub_pass)
            first = self.oldest("admission_decision")
            self.assertTrue(protected(first))
        with using_context(*third_provider_context(bootstrap=False)):
            self.assertEqual(("claude",), bootstrap_providers())
            self.assertFalse(protected(first))

    @requirements("PP-8.5", why_not_scenario=WHY)
    def test_the_index_marks_a_passing_decision_with_an_account_of_any_provider(self):
        def decision(provider, outcome, account="9" * 64):
            def change(record, now):
                record.update(provider=provider, decision=outcome, account_fingerprint=account)
            return change
        cases = (("stubprov", "pass", 1), ("claude", "pass", 1), ("codex", "pass", 1),
                 ("stubprov", "deny", 0), ("stubprov", "pass", None))
        with using_context(*third_provider_context()):
            for number, (provider, outcome, expected) in enumerate(cases):
                change = decision(provider, outcome, None if expected is None else "9" * 64)
                self.copies("admission_decision", 1, age_ms=(40 + number) * DAY_MS, change=change)
                found = self.ledger._connection.execute(
                    "SELECT e.provider,e.bootstrap_pass FROM admission_evidence e JOIN records r "
                    "ON r.project_id=e.project_id AND r.record_id=e.record_id WHERE r.record_type='admission_decision' "
                    "ORDER BY r.observed_at_ms LIMIT 1").fetchone()
                self.assertEqual((provider, 0 if expected is None else expected), tuple(found), (provider, outcome))
        columns = [row[1] for row in self.ledger._connection.execute("PRAGMA table_info(admission_evidence)")]
        self.assertIn("bootstrap_pass", columns)
        self.assertNotIn("claude_pass", columns)


def wire_snapshot(provider, *, rows=(), signer=b"x"):
    project = "prj_" + "0" * 32
    size = signature_input_size(project, provider, None, signer, rows) if type(provider) is str else 100
    return SignatureInputSnapshot(object(), project, provider, None, signer, rows, size)


NONCE = bytes(range(16))


class SignatureWireVersionTwoTests(unittest.TestCase):
    def frame(self, provider, **kwargs):
        inputs = wire_snapshot(provider, **kwargs)
        limits = SignatureWireLimits(8, max(inputs.retained_bytes, 4096))
        return inputs, limits, encode_signature_inputs(inputs, NONCE, limits)

    @requirements("PP-8.6", why_not_scenario=WHY)
    def test_a_third_provider_round_trips_in_a_version_two_frame(self):
        row = ("record:1", 1, b"RAW\x00", hashlib.sha256(b"RAW\x00").hexdigest(), "owner", b"sig")
        for provider in ("stubprov", "a", "x-1_y", "a" * 32):
            with self.subTest(provider=provider):
                inputs, limits, raw = self.frame(provider, rows=(row,))
                self.assertEqual(b"SIGJOB\x00\x02", raw[:8])
                decoded = decode_signature_inputs(raw, limits)
                self.assertEqual(provider, decoded.provider)
                for field in ("project_id", "owner", "signer", "rows", "retained_bytes"):
                    self.assertEqual(getattr(inputs, field), getattr(decoded, field))
                self.assertLessEqual(len(raw), limits.max_wire_bytes_v2)

    @requirements("PP-8.6", why_not_scenario=WHY)
    def test_version_one_stays_byte_identical_for_the_two_historical_providers_and_is_still_read(self):
        inputs = wire_snapshot("codex")
        limits = SignatureWireLimits(1, inputs.retained_bytes)
        raw = encode_signature_inputs(inputs, NONCE, limits)
        self.assertEqual(b"SIGJOB\x00\x01" + NONCE + b"\x00\x00\x00\x24" + ("prj_" + "0" * 32).encode()
                         + b"\x00\x00\x01\x00\x00\x00\x01x\x00\x00\x00\x00", raw)
        for provider in ("codex", "claude"):
            _, limits, raw = self.frame(provider)
            self.assertEqual(b"SIGJOB\x00\x01", raw[:8])
            self.assertEqual(provider, decode_signature_inputs(raw, limits).provider)

    @requirements("PP-8.6", why_not_scenario=WHY)
    def test_a_version_two_frame_attains_the_derived_allowance_and_not_one_byte_more(self):
        inputs = wire_snapshot("stubprov")
        exact = SignatureWireLimits(1, inputs.retained_bytes)
        raw = encode_signature_inputs(inputs, NONCE, exact)
        self.assertEqual(inputs.retained_bytes + 34, len(raw))
        self.assertEqual(exact.max_wire_bytes_v2, len(raw))
        self.assertEqual(inputs.retained_bytes, decode_signature_inputs(raw, exact).retained_bytes)
        with self.assertRaises(SignatureWireError) as caught:
            decode_signature_inputs(raw + b"x", exact)
        self.assertIn(caught.exception.reason_code, ("signature_wire_limit", "signature_wire_invalid_input"))
        small = SignatureWireLimits(1, inputs.retained_bytes - 1)
        with self.assertRaises(SignatureWireError) as caught:
            encode_signature_inputs(inputs, NONCE, small)
        self.assertEqual("signature_wire_limit", caught.exception.reason_code)

    @requirements("PP-8.6", why_not_scenario=WHY)
    def test_a_malformed_truncated_or_non_canonical_provider_is_refused(self):
        _, limits, raw = self.frame("stubprov")
        offset = 8 + 16 + 4 + 36
        self.assertEqual(struct.pack(">I", 8), raw[offset:offset + 4])
        for length in range(len(raw)):
            with self.subTest(length=length), self.assertRaises(SignatureWireError) as caught:
                decode_signature_inputs(raw[:length], limits)
            self.assertEqual("signature_wire_invalid_input", caught.exception.reason_code)
        mutations = {
            "empty": raw[:offset] + struct.pack(">I", 0) + raw[offset + 12:],
            "too long": raw[:offset] + struct.pack(">I", 33) + b"a" * 33 + raw[offset + 12:],
            "huge length": raw[:offset] + struct.pack(">I", 1 << 30) + raw[offset + 4:],
            "uppercase": raw[:offset + 4] + b"STUBPROV" + raw[offset + 12:],
            "leading digit": raw[:offset + 4] + b"1tubprov" + raw[offset + 12:],
            "not utf-8": raw[:offset + 4] + b"\xff" * 8 + raw[offset + 12:],
            "nul": raw[:offset + 4] + b"stub\x00rov" + raw[offset + 12:],
        }
        for name, value in mutations.items():
            with self.subTest(name=name), self.assertRaises(SignatureWireError) as caught:
                decode_signature_inputs(value, limits)
            self.assertEqual("signature_wire_invalid_input", caught.exception.reason_code, name)
        for provider in ("Stub", "", "a" * 33, "stub prov", "1x", 5, None):
            with self.subTest(encode=provider), self.assertRaises(SignatureWireError) as caught:
                encode_signature_inputs(wire_snapshot(provider), NONCE, limits)
            self.assertEqual("signature_wire_invalid_input", caught.exception.reason_code)

    @requirements("PP-8.6", why_not_scenario=WHY)
    def test_the_helper_codec_syntax_equals_the_stored_provider_syntax(self):
        from codex_agents import signature_input_wire
        from codex_agents.stored_providers import PROVIDER_ID_PATTERN
        self.assertEqual(PROVIDER_ID_PATTERN, signature_input_wire._PROVIDER_ID.pattern)
        self.assertEqual(32, signature_input_wire._MAX_PROVIDER_BYTES)

    @requirements("PP-8.6", why_not_scenario=WHY)
    def test_the_real_helper_codec_path_reads_a_third_provider_frame(self):
        from codex_agents.signature_payloads import prepare_signature_payloads
        inputs, limits, raw = self.frame("stubprov")
        reply = prepare_signature_payloads(raw, limits)
        self.assertTrue(reply.startswith(b"SIGPAY"))


def as_0874(ledger):
    """Leave a current ledger exactly as released 0.8.74 (schema 18) wrote it; derived index rebuilt as it did."""
    connection = ledger._connection
    shape = ledger_0874_shape.SQL
    with ledger._account_transaction():
        evidence = connection.execute(
            "SELECT project_id,record_id,record_type,source,observed_at_ms,content FROM records "
            "WHERE record_type IN ('provider_billing','provider_headroom','admission_decision','probe_admission')").fetchall()
        connection.execute("DROP TRIGGER admission_evidence_insert")
        connection.execute("DROP TABLE admission_evidence")
        connection.execute(shape["admission_evidence"])
        for name in ("admission_evidence_live", "admission_evidence_claude_pass", "admission_evidence_account"):
            connection.execute(shape[name])
        connection.execute(shape["admission_evidence_insert"])
        for row in evidence:
            record = json.loads(bytes(row["content"]))
            def text(name):
                return record[name] if isinstance(record.get(name), str) else None
            resets = [w["resets_at"] for w in record.get("windows", []) if isinstance(w, dict)
                      and type(w.get("resets_at")) is int] if isinstance(record.get("windows"), list) else []
            claude_pass = int(record.get("provider") == "claude" and record.get("decision") == "pass"
                              and isinstance(record.get("account_fingerprint"), str))
            connection.execute("INSERT INTO admission_evidence VALUES(?,?,?,?,?,?,?,?,?)",
                               (*tuple(row)[:5], text("provider"), text("account_fingerprint"),
                                max(resets, default=None), claude_pass))
        connection.execute("PRAGMA writable_schema=ON")
        for name in PROVIDER_COLUMN_TABLES:
            connection.execute("UPDATE sqlite_master SET sql=? WHERE type='table' AND name=?", (shape[name], name))
        version = connection.execute("PRAGMA schema_version").fetchone()[0]
        connection.execute(f"PRAGMA schema_version={version + 1}")
        connection.execute("PRAGMA writable_schema=OFF")
        connection.execute("PRAGMA user_version=18")


def snapshot_rows(connection):
    return {name: [tuple(row) for row in connection.execute(f"SELECT * FROM {name} ORDER BY 1,2")]
            for name in ("launch_inputs", "active_run_capacity", "account_observation_requests")}


class LedgerUpgradeTests(unittest.TestCase):
    def build_0874_ledger(self):
        """A ledger with 0.8.74-shaped objects, codex and claude rows in the three provider tables, evidence rows."""
        helper = StoredProviderColumnTests()
        ledger = new_ledger(self)
        with ledger._account_transaction():
            for number, provider in enumerate(("codex", "claude")):
                helper.claim(ledger, provider, "ab"[number])
            for number, provider in enumerate(("codex", "claude")):
                ledger._connection.execute("INSERT INTO launch_inputs VALUES(?,?,?,?,?,?,?,?)",
                    (PROJECT, digest("h" + "ab"[number]), run_id("ab"[number]), digest("runtime"), provider, "m",
                     "high", 60))
            ledger._connection.execute("INSERT INTO account_observation_origins VALUES(?,?,?,1000,?)",
                                       (PROJECT, digest("ka"), digest("params"), digest("origin")))
            ledger._connection.execute("INSERT INTO account_observation_requests VALUES(?,?,?,?,?,'claude',NULL,NULL,"
                                       "NULL,1000,2000,'pending',NULL,?)", (PROJECT, digest("ka"), digest("params"),
                                       digest("runtime"), "scope", digest("seal")))
            self.add_evidence(ledger)
        return ledger

    def add_evidence(self, ledger):
        """Evidence records of each kind, for claude, codex and a not-yet-configured provider, as the trigger indexes them."""
        account = "a" * 64
        cases = (("admission_decision", {"provider": "claude", "decision": "pass", "account_fingerprint": account}),
                 ("admission_decision", {"provider": "claude", "decision": "deny", "account_fingerprint": account}),
                 ("admission_decision", {"provider": "codex", "decision": "pass", "account_fingerprint": account}),
                 ("admission_decision", {"provider": "later", "decision": "pass", "account_fingerprint": account}),
                 ("provider_billing", {"provider": "claude", "account_fingerprint": account}),
                 ("provider_headroom", {"provider": "codex", "account_fingerprint": account,
                                        "windows": [{"resets_at": 5_000, "scope": None}]}),
                 ("probe_admission", {"provider": "claude"}))
        for number, (kind, fields) in enumerate(cases):
            content = json.dumps({"record_id": f"{kind}:{number}", **fields}, sort_keys=True).encode()
            ledger._connection.execute(
                "INSERT INTO records(project_id,record_id,record_type,source,source_sequence,observed_at_ms,"
                "ingested_at_ms,expires_at_ms,content,content_digest,late) VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                (PROJECT, f"{kind}:{number}", kind, "lifecycle", number + 1, 1_000 + number, 1_000 + number, 10**12,
                 content, hashlib.sha256(content).hexdigest()))

    @requirements("PP-8.7", why_not_scenario=WHY)
    def test_a_ledger_shaped_as_0874_wrote_it_upgrades_with_consent_and_only_with_consent(self):
        ledger = self.build_0874_ledger()
        root = ledger.state.root
        as_0874(ledger)
        old = ledger._connection.execute("SELECT COUNT(*) FROM admission_evidence WHERE claude_pass=1").fetchone()[0]
        before = snapshot_rows(ledger._connection)
        pass_rows = {tuple(row) for row in ledger._connection.execute(
            "SELECT project_id,record_id FROM admission_evidence WHERE claude_pass=1")}
        total = ledger._connection.execute("SELECT COUNT(*) FROM admission_evidence").fetchone()[0]
        self.assertEqual(1, old)  # the one passing claude decision; codex's and the later provider's pass are not claude_pass
        self.assertEqual(18, ledger._connection.execute("PRAGMA user_version").fetchone()[0])
        for name in PROVIDER_COLUMN_TABLES:
            self.assertIn("IN ('codex','claude')", table_sql(ledger._connection, name))
        ledger.close()
        with self.assertRaisesRegex(LedgerError, "upgrade requires"):
            LearningLedger(LearningState(root, create=False))
        upgraded = LearningLedger(LearningState(root, create=False), allow_schema_upgrade=True)
        self.addCleanup(upgraded.close)
        connection = upgraded._connection
        self.assertEqual(19, connection.execute("PRAGMA user_version").fetchone()[0])
        self.assertEqual(19, learning_store.LEDGER_SCHEMA_VERSION)
        self.assertEqual(before, snapshot_rows(connection))
        for name in PROVIDER_COLUMN_TABLES:
            self.assertNotIn("'codex'", table_sql(connection, name))
        self.assertEqual("ok", connection.execute("PRAGMA integrity_check").fetchone()[0])
        self.assertEqual([], connection.execute("PRAGMA foreign_key_check").fetchall())
        columns = [row[1] for row in connection.execute("PRAGMA table_info(admission_evidence)")]
        self.assertEqual(["project_id", "record_id", "record_type", "source", "observed_at_ms", "provider",
                          "account_fingerprint", "live_until_ms", "bootstrap_pass"], columns)
        self.assertEqual(total, connection.execute("SELECT COUNT(*) FROM admission_evidence").fetchone()[0])
        # Every earlier claude pass row is a bootstrap pass row of provider claude; no other provider's row changed meaning.
        mapped = {tuple(row) for row in connection.execute(
            "SELECT project_id,record_id FROM admission_evidence WHERE bootstrap_pass=1 AND provider='claude'")}
        self.assertEqual(pass_rows, mapped)
        self.assertEqual(old, len(mapped))
        # Other providers' passes are now marked too (they are selected only when their adapter declares the flag).
        self.assertEqual(3, connection.execute("SELECT COUNT(*) FROM admission_evidence WHERE bootstrap_pass=1").fetchone()[0])
        self.assertIsNone(connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='admission_evidence_claude_pass'").fetchone())
        self.assertIsNotNone(connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='admission_evidence_bootstrap_pass'").fetchone())

    @requirements("PP-8.7", why_not_scenario=WHY)
    def test_after_the_upgrade_a_third_provider_is_stored_and_the_old_rows_still_read(self):
        from codex_agents.stored_providers import insert_launch_inputs
        ledger = self.build_0874_ledger()
        root = ledger.state.root
        as_0874(ledger)
        ledger.close()
        upgraded = LearningLedger(LearningState(root, create=False), allow_schema_upgrade=True)
        self.addCleanup(upgraded.close)
        with using_context(*third_provider_context()), upgraded._account_transaction():
            StoredProviderColumnTests().claim(upgraded, "stubprov", "z")
            insert_launch_inputs(upgraded._connection, StoredProviderColumnTests().launch_inputs("stubprov", "z"))
        providers = sorted(row[0] for row in upgraded._connection.execute(
            "SELECT provider FROM active_run_capacity"))
        self.assertEqual(["claude", "codex", "stubprov"], providers)
        # A second open of the upgraded ledger needs no consent and changes nothing.
        upgraded.close()
        again = LearningLedger(LearningState(root, create=False))
        self.addCleanup(again.close)
        self.assertEqual(19, again._connection.execute("PRAGMA user_version").fetchone()[0])

    @requirements("PP-8.7", why_not_scenario=WHY)
    def test_a_runtime_that_knows_schema_18_refuses_the_new_store_as_newer(self):
        ledger = new_ledger(self)
        root = ledger.state.root
        ledger.close()
        with mock.patch.object(learning_store, "LEDGER_SCHEMA_VERSION", 18):
            with self.assertRaisesRegex(LedgerError, "newer than this package"):
                LearningLedger(LearningState(root, create=False), allow_schema_upgrade=True)

    @requirements("PP-8.7", why_not_scenario=WHY)
    def test_a_half_converted_ledger_is_refused_and_left_unchanged(self):
        ledger = self.build_0874_ledger()
        root = ledger.state.root
        as_0874(ledger)
        with ledger._account_transaction():  # an 18 ledger whose launch_inputs layout is not the released one
            ledger._connection.execute("PRAGMA writable_schema=ON")
            changed = table_sql(ledger._connection, "launch_inputs").replace("('codex','claude')", "('codex')")
            ledger._connection.execute("UPDATE sqlite_master SET sql=? WHERE name='launch_inputs'", (changed,))
            version = ledger._connection.execute("PRAGMA schema_version").fetchone()[0]
            ledger._connection.execute(f"PRAGMA schema_version={version + 1}")
            ledger._connection.execute("PRAGMA writable_schema=OFF")
        ledger.close()
        with self.assertRaises(LedgerError):
            LearningLedger(LearningState(root, create=False), allow_schema_upgrade=True)
        with closing(sqlite3.connect(root / "ledger.sqlite3" if (root / "ledger.sqlite3").exists()
                                     else LearningState(root, create=False).database)) as db:
            self.assertEqual(18, db.execute("PRAGMA user_version").fetchone()[0])
            self.assertIsNotNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='admission_evidence_claude_pass'").fetchone())


class ReleasedLayoutTests(unittest.TestCase):
    @requirements("PP-8.7", why_not_scenario=WHY)
    def test_the_legacy_layouts_regenerate_exactly_the_text_released_0874_created(self):
        from codex_agents.account_observation_schema import OBSERVATION_SCHEMA
        from codex_agents.active_run_capacity import CAPACITY_SCHEMA
        from codex_agents.admission_evidence_schema import ADMISSION_EVIDENCE_OBJECTS, LEGACY_ADMISSION_EVIDENCE_OBJECTS
        from codex_agents.provider_schema_step import legacy_variant
        shape = ledger_0874_shape.SQL
        def norm(sql):
            return " ".join(sql.replace("IF NOT EXISTS ", "").split())
        for _kind, name, sql in LEGACY_ADMISSION_EVIDENCE_OBJECTS:
            self.assertEqual(norm(shape[name]), norm(sql), name)
        for name, sql in (("launch_inputs", learning_store._LAUNCH_INPUTS_SCHEMA), ("active_run_capacity", CAPACITY_SCHEMA),
                          ("account_observation_requests", OBSERVATION_SCHEMA)):
            self.assertEqual(norm(shape[name]), norm(legacy_variant(name, sql)), name)
            self.assertNotEqual(norm(shape[name]), norm(sql), name)
        self.assertNotEqual({n for _k, n, _s in LEGACY_ADMISSION_EVIDENCE_OBJECTS},
                            {n for _k, n, _s in ADMISSION_EVIDENCE_OBJECTS})


class InstallerPathUpgradeTests(unittest.TestCase):
    """The owner's real path: `learning-register --upgrade-ledger` on a ledger 0.8.74 wrote."""

    def setUp(self):
        from tests import learning_cli_support as legacy_cli
        from tests.helper_pins import pin_helper_processes
        pin_helper_processes(self)
        self.cli = legacy_cli.LearningCliBase(methodName="runTest")
        self.addCleanup(self.cli.doCleanups)
        self.cli.setUp()
        self.addCleanup(self.cli.tearDown)
        self.database = LearningState(self.cli.state_root, create=False).database

    def user_version(self):
        with closing(sqlite3.connect(f"file:{self.database}?mode=ro", uri=True)) as db:
            return db.execute("PRAGMA user_version").fetchone()[0]

    @requirements("PP-8.7", why_not_scenario=WHY)
    def test_register_refuses_a_schema_18_ledger_until_the_owner_upgrades_it(self):
        ledger = LearningLedger(LearningState(self.cli.state_root, create=False))
        as_0874(ledger)
        ledger.close()
        self.assertEqual(18, self.user_version())
        self.cli._run("learning-register", expected=2)
        self.assertEqual(18, self.user_version())
        self.cli._run("learning-register", "--upgrade-ledger")
        self.cli._stop_collector()
        self.assertEqual(19, self.user_version())
        with closing(sqlite3.connect(f"file:{self.database}?mode=ro", uri=True)) as db:
            self.assertEqual("ok", db.execute("PRAGMA integrity_check").fetchone()[0])
            self.assertNotIn("'codex'", table_sql(db, "launch_inputs"))
            self.assertIn("bootstrap_pass", [row[1] for row in db.execute("PRAGMA table_info(admission_evidence)")])

    @requirements("PP-8.9", why_not_scenario=WHY)
    def test_the_upgrade_takes_a_whole_ledger_copy_that_equals_the_ledger_before_the_step(self):
        ledger = LearningLedger(LearningState(self.cli.state_root, create=False))
        as_0874(ledger)
        ledger.close()

        def picture(path):
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
                tables = [row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                return (db.execute("PRAGMA user_version").fetchone()[0],
                        sorted(tuple(row) for row in db.execute("SELECT type,name,sql FROM sqlite_master")),
                        {name: sorted((tuple(row) for row in db.execute(f'SELECT * FROM "{name}"')), key=repr)
                         for name in tables})
        before = picture(self.database)
        report = self.cli._run("learning-register", "--upgrade-ledger")
        self.cli._stop_collector()
        self.assertIsNotNone(report["ledger_copy"])
        self.assertEqual(before, picture(report["ledger_copy"]))
        self.assertEqual(19, self.user_version())
        self.assertEqual(18, before[0])

    def copies(self):
        folder = self.cli.state_root / learning_store.UPGRADE_COPY_FOLDER
        return sorted(folder.glob("*.sqlite3")) if folder.exists() else []

    @requirements("PP-8.9", why_not_scenario=WHY)
    def test_learning_migrate_project_copies_an_18_ledger_before_the_step(self):
        ledger = LearningLedger(LearningState(self.cli.state_root, create=False))
        as_0874(ledger)
        ledger.close()
        self.assertEqual([], self.copies())
        self.cli._run("learning-migrate-project")
        self.cli._stop_collector()
        copies = self.copies()
        self.assertEqual(1, len(copies))
        with closing(sqlite3.connect(f"file:{copies[0]}?mode=ro", uri=True)) as db:
            self.assertEqual(18, db.execute("PRAGMA user_version").fetchone()[0])
            self.assertIn("IN ('codex','claude')", table_sql(db, "launch_inputs"))
        self.assertEqual(19, self.user_version())

    @requirements("PP-8.9", why_not_scenario=WHY)
    def test_a_failed_18_to_19_registration_tells_the_owner_where_the_copy_is_and_success_names_the_step(self):
        import contextlib
        import io
        import sys as system
        import cli
        ledger = LearningLedger(LearningState(self.cli.state_root, create=False))
        as_0874(ledger)
        ledger.close()
        stdout = io.StringIO()
        arguments = ["cli.py", "learning-register", "--state-root", str(self.cli.state_root),
                     "--project-root", str(self.cli.project), "--upgrade-ledger"]
        with mock.patch.object(system, "argv", arguments), contextlib.redirect_stdout(stdout), \
                mock.patch.object(cli, "authorize_collector_runtime", side_effect=OSError("disk")):
            self.assertEqual(2, cli.main())
        report = json.loads(stdout.getvalue())
        self.assertEqual("registration_incomplete_after_upgrade", report["reason_code"])
        self.assertEqual(18, report["ledger_schema_version"])
        self.assertTrue(Path(report["ledger_copy"]).is_file())
        self.assertIn("keep the copy", report["error"])
        self.assertEqual(19, self.user_version())

    @requirements("PP-8.9", why_not_scenario=WHY)
    def test_a_successful_18_to_19_registration_reports_the_schema_it_upgraded_from(self):
        ledger = LearningLedger(LearningState(self.cli.state_root, create=False))
        as_0874(ledger)
        ledger.close()
        report = self.cli._run("learning-register", "--upgrade-ledger")
        self.cli._stop_collector()
        self.assertEqual(18, report["ledger_upgraded_from"])


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "learning"


class OlderProjectBackupTests(unittest.TestCase):
    """PP-8.8: a project backup written before schema 19 still verifies after the upgrade."""

    @requirements("PP-8.8", why_not_scenario=WHY)
    def test_backups_written_by_the_0874_era_code_verify_at_schemas_12_17_and_18(self):
        from codex_agents import project_backup
        meta = json.loads((FIXTURES / "project-backup-fixtures.json").read_text())
        for version, name in meta["files"].items():
            with self.subTest(schema=version):
                path = FIXTURES / name
                with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
                    self.assertEqual(int(version), db.execute(
                        "SELECT ledger_schema_version FROM cocolo_backup_manifest").fetchone()[0])
                    self.assertIn("IN ('codex','claude')", table_sql(db, "launch_inputs") if int(version) >= 8 else "IN ('codex','claude')")
                result = project_backup.verify(path, project_id=meta["project_id"], schema_version=int(version))
                self.assertEqual(int(version), result["ledger_schema_version"])

    @requirements("PP-8.8", why_not_scenario=WHY)
    def test_backups_written_now_verify_at_every_supported_schema_and_differ_only_in_the_provider_check(self):
        from codex_agents import project_backup
        ledger = new_ledger(self)
        with tempfile.TemporaryDirectory() as directory:
            for version in (12, 17, 18, 19):
                with self.subTest(schema=version):
                    path = Path(directory) / f"backup{version}.sqlite3"
                    project_backup.write(ledger._connection, path, PROJECT, version)
                    self.assertEqual(version, project_backup.verify(path, project_id=PROJECT, schema_version=version)
                                     ["ledger_schema_version"])
        old, new = project_backup._reference_objects(18), project_backup._reference_objects(19)
        changed = {name for _kind, name, _sql in old ^ new}
        self.assertEqual({"launch_inputs", "active_run_capacity", "account_observation_requests"}, changed)


class WholeLedgerCopyTests(unittest.TestCase):
    """PP-8.9: the whole-ledger copy precedes every step that edits the store; project consent stays off for 18."""

    @requirements("PP-8.9", why_not_scenario=WHY)
    def test_the_copy_predicate_reports_18_and_the_records_predicate_does_not(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "ledger.sqlite3"
            # Decision 520 (PP-8.16): 16 and 17 now pass the 18 -> 19 step, so they are copied too (was (None, None)).
            expected = {15: (15, 15), 16: (None, 16), 17: (None, 17), 18: (None, 18), 19: (None, None)}
            for version, (behind, edited) in expected.items():
                with closing(sqlite3.connect(path)) as db:
                    db.execute(f"PRAGMA user_version={version}")
                self.assertEqual(behind, learning_store._schema_behind(path), version)
                self.assertEqual(edited, learning_store._schema_edited(path), version)

    @requirements("PP-8.9", why_not_scenario=WHY)
    def test_adoption_copies_an_18_ledger_before_the_step_without_asking_for_project_backups(self):
        from codex_agents import takeover_owner
        calls = []
        owner = object.__new__(takeover_owner.OwnerOperations)
        owner.state = mock.Mock(lock="lock")

        class Recorder:
            def __init__(self, state, **options):
                calls.append(("ledger", options))

            def close(self):
                calls.append(("closed",))

        with mock.patch.object(takeover_owner, "stop_until_excluded", lambda stop, attempt, **kw: attempt()), \
                mock.patch("codex_agents.takeover_preflight._lock_held", return_value=False), \
                mock.patch.object(learning_store, "ledger_schema_behind",
                                  side_effect=lambda state, edited=False: 18 if edited else None), \
                mock.patch.object(learning_store, "copy_ledger_before_upgrade",
                                  side_effect=lambda state, version: calls.append(("copy", version))), \
                mock.patch.object(learning_store, "LearningLedger", Recorder):
            owner.adopt_ledger(mock.Mock())
        self.assertEqual("copy", calls[0][0])
        self.assertEqual(18, calls[0][1])
        self.assertEqual(("ledger", True, False), (calls[1][0], calls[1][1]["allow_schema_upgrade"],
                                                    calls[1][1]["backup_before_upgrade"]))


class StepHardeningTests(unittest.TestCase):
    """PP-8.11: exact post-check, quick_check, SQLite errors refused, NUL refused, one canonical wire encoding."""

    def legacy_ledger(self):
        ledger = new_ledger(self)
        as_0874(ledger)
        return ledger

    class Proxy:
        """A connection whose chosen statements do nothing, or fail, or answer differently."""

        def __init__(self, connection, *, skip=(), fail=(), answer=None):
            self.connection, self.skip, self.fail, self.answer = connection, skip, fail, answer or {}

        @property
        def in_transaction(self):
            return self.connection.in_transaction

        def execute(self, sql, *arguments):
            if any(sql.startswith(prefix) for prefix in self.fail):
                raise sqlite3.OperationalError("not authorized (fixture)")
            if any(sql.startswith(prefix) for prefix in self.skip):
                return self.connection.execute("SELECT 1 WHERE 0")
            for prefix, value in self.answer.items():
                if sql.startswith(prefix):
                    return self.connection.execute("SELECT ?", (value,))
            return self.connection.execute(sql, *arguments)

    @requirements("PP-8.11", why_not_scenario=WHY)
    def test_a_step_that_changed_nothing_is_not_accepted_by_the_post_check(self):
        from codex_agents.provider_schema_step import upgrade_18_to_19
        ledger = self.legacy_ledger()
        before = {name: table_sql(ledger._connection, name) for name in PROVIDER_COLUMN_TABLES}
        with ledger._account_transaction():
            with self.assertRaises(ValueError):
                upgrade_18_to_19(self.Proxy(ledger._connection, skip=("UPDATE sqlite_master",)))
        self.assertEqual(before, {name: table_sql(ledger._connection, name) for name in PROVIDER_COLUMN_TABLES})
        self.assertEqual(18, ledger._connection.execute("PRAGMA user_version").fetchone()[0])

    @requirements("PP-8.11", why_not_scenario=WHY)
    def test_quick_check_must_be_ok_inside_the_transaction(self):
        from codex_agents.provider_schema_step import upgrade_18_to_19
        ledger = self.legacy_ledger()
        with ledger._account_transaction():
            ledger._connection.execute("SAVEPOINT s")
            with self.assertRaises(ValueError):
                upgrade_18_to_19(self.Proxy(ledger._connection, answer={"PRAGMA quick_check": "row 1 missing from index"}))
            ledger._connection.execute("ROLLBACK TO s")
        self.assertIn("IN ('codex','claude')", table_sql(ledger._connection, "launch_inputs"))

    @requirements("PP-8.11", why_not_scenario=WHY)
    def test_a_sqlite_error_in_the_step_is_the_normal_refusal_and_leaves_18(self):
        ledger = self.legacy_ledger()
        root = ledger.state.root
        ledger.close()
        with mock.patch.object(learning_store, "upgrade_provider_schema",
                               side_effect=sqlite3.OperationalError("attempt to write a readonly database")):
            with self.assertRaises(LedgerError):
                LearningLedger(LearningState(root, create=False), allow_schema_upgrade=True)
        with closing(sqlite3.connect(LearningState(root, create=False).database)) as db:
            self.assertEqual(18, db.execute("PRAGMA user_version").fetchone()[0])
            self.assertIn("IN ('codex','claude')", table_sql(db, "launch_inputs"))

    @requirements("PP-8.11", why_not_scenario=WHY)
    def test_the_provider_check_refuses_an_embedded_nul(self):
        ledger = new_ledger(self)
        for value in ("a\x00b", "\x00", "codex\x00"):
            with self.subTest(value=repr(value)), self.assertRaises(sqlite3.IntegrityError):
                ledger._connection.execute("INSERT INTO launch_inputs VALUES(?,?,?,?,?,?,?,?)",
                    (PROJECT, digest("nul"), run_id("nul"), digest("runtime"), value, "m", "high", 60))

    @requirements("PP-8.11", why_not_scenario=WHY)
    def test_a_version_two_frame_naming_a_version_one_provider_is_refused(self):
        inputs = wire_snapshot("stubprov")
        limits = SignatureWireLimits(1, inputs.retained_bytes + 4)
        raw = encode_signature_inputs(inputs, NONCE, limits)
        offset = 8 + 16 + 4 + 36
        for provider in (b"codex", b"claude"):
            forged = raw[:offset] + struct.pack(">I", len(provider)) + provider + raw[offset + 12:]
            with self.subTest(provider=provider):
                with self.assertRaises(SignatureWireError) as caught:
                    decode_signature_inputs(forged, limits)
                self.assertEqual("signature_wire_invalid_input", caught.exception.reason_code)


class DisabledBootstrapProviderTests(unittest.TestCase):
    """PP-8.10: bootstrap evidence stays protected whether or not its provider is enabled or even configured."""

    copies = growth.AdmissionHistoryGrowthTests.copies
    oldest = growth.AdmissionHistoryGrowthTests.oldest
    captured = BootstrapEvidenceTests.captured
    setUp = BootstrapEvidenceTests.setUp

    def claude_pass(self, record, now):
        record.update(provider="claude", decision="pass", account_fingerprint="c" * 64)

    def protected(self, record_id):
        project = self.open.reference.base.scope.project_id
        row = {"project_id": project, "record_id": record_id}
        return (project, record_id) in run_retention._protected_ids(self.ledger, [(row, {})], self.ledger._clock_ms())

    @requirements("PP-8.10", why_not_scenario=WHY)
    def test_disabling_or_removing_claude_does_not_unprotect_its_first_passing_decision(self):
        self.copies("admission_decision", 1, age_ms=30 * DAY_MS, change=self.claude_pass)
        first = self.oldest("admission_decision")
        self.assertTrue(self.protected(first))
        for name, context in (("disabled", third_provider_context(installed=False, disable=("claude",))),
                              ("removed", third_provider_context(installed=False, drop=("claude",)))):
            with self.subTest(claude=name), using_context(*context):
                self.assertTrue(self.protected(first))
                kept, _ = self.captured()
                if name == "disabled":
                    self.assertIn(first, kept)
        kept, _ = self.captured()
        self.assertIn(first, kept)  # re-enabled: the evidence is still there for the next admission

    @requirements("PP-8.10", why_not_scenario=WHY)
    def test_a_disabled_third_providers_bootstrap_evidence_is_protected_too(self):
        def stub_pass(record, now):
            record.update(provider="stubprov", decision="pass", account_fingerprint="e" * 64)
        self.copies("admission_decision", 1, age_ms=30 * DAY_MS, change=stub_pass)
        first = self.oldest("admission_decision")
        with using_context(*third_provider_context(bootstrap=True, disable=("stubprov",))):
            self.assertTrue(self.protected(first))


class RegisteredModeScopeTests(unittest.TestCase):
    """PP-8.12: the write-mode refusal belongs to adapter dispatch, not to native route selection."""

    @requirements("PP-8.12", why_not_scenario=WHY)
    def test_dispatch_maps_the_sandbox_mode_explicitly_and_an_adapter_without_write_refuses_it(self):
        from codex_agents import bridge
        from codex_agents.installed_catalogue import installed_context
        from codex_agents.providers import launch_registered
        self.assertEqual("read-only", bridge._registered_launch_mode("read-only"))
        self.assertEqual("contained-write", bridge._registered_launch_mode("workspace-write"))
        with self.assertRaises(bridge.BridgeRefused):
            bridge._registered_launch_mode("danger-full-access")
        registry, catalogue = installed_context()
        model = next(name for name, entry in catalogue.models.items() if entry["provider"] == "codex")
        answer = launch_registered({"provider": "codex", "model": model, "effort": "high",
                                    "mode": bridge._registered_launch_mode("workspace-write"),
                                    "client_version": "0.165.0"}, registry=registry, catalogue=catalogue,
                                   dispatch_context={})
        self.assertEqual("deny", answer["decision"])
        self.assertEqual("capability_unsupported", answer["reason_code"])


class ObservationEntryShapeTests(unittest.TestCase):
    @requirements("PP-8.13", why_not_scenario=WHY)
    def test_the_codex_adapter_calls_the_public_observation_entry_with_the_root_positional(self):
        from codex_agents import providers
        from codex_agents.installed_catalogue import provider_adapter
        seen = []

        def entry(root, **keywords):  # the shape instrumentation wrapping providers.observe_codex relies on
            seen.append((root, keywords))
            return []
        with mock.patch.object(providers, "observe_codex", new=entry):
            self.assertEqual([], provider_adapter("codex").observe_snapshot(
                project_root=Path("/project"), run_id="run-1", phase="before", digest_key=b"k", observed_at_ms=1))
        self.assertEqual([(Path("/project"), {"run_id": "run-1", "phase": "before", "digest_key": b"k",
                                               "observed_at_ms": 1})], seen)


class GateFieldChecksTests(unittest.TestCase):
    @requirements("PP-3.1", "PP-8.1", why_not_scenario=WHY)
    def test_field_invalid_decisions_that_the_authority_would_accept_are_refused_by_the_product_itself(self):
        from tests.test_s17c_provider_adapters import NOW, request, write_configuration
        from codex_agents.hook_config import registered_gate
        from codex_agents.routing import route_registered
        with tempfile.TemporaryDirectory() as directory:
            config = write_configuration()
            (Path(directory) / "registry.json").write_text(json.dumps(config[0]))
            (Path(directory) / "catalogue.json").write_text(json.dumps(config[1]))
            registry = load_registry(Path(directory) / "registry.json", trusted_adapters=config[2])
            catalogue = load_catalogue(Path(directory) / "catalogue.json", registry=registry)
            adapter = config[2]["installed.stubprov"]
            route = route_registered(request(mode="contained-write"), registry=registry, catalogue=catalogue)
            effect = {"run_id": "run-1", "effect_id": "effect-1", "request_digest": "a" * 64}
            allow = {**effect, "outcome": "allow", "expires_at_ms": NOW + 100}
            variants = [{**allow, "outcome": "deny"}, {**allow, "expires_at_ms": NOW}, {**allow, "expires_at_ms": "later"},
                        {**allow, "run_id": "other"}, {**allow, "request_digest": "b" * 64}, {**allow, "extra": 1}]
            for decision in variants:
                with self.subTest(decision=decision):
                    adapter.issue(decision)
                    self.assertTrue(adapter.verify_gate_authority(route, effect, decision, now_ms=NOW))
                    reply = registered_gate(route, effect, decision, now_ms=NOW, registry=registry, catalogue=catalogue)
                    self.assertEqual("gate_decision_invalid", reply["reason_code"])
            self.assertEqual([], adapter.calls)
            self.assertEqual([], adapter.effects)


class ObservationFailureKindsTests(unittest.TestCase):
    """PP-8.14: expected observation failures stay `observation_unavailable`; programming errors are not hidden by it."""

    def capture(self):
        from codex_agents.account_observation import _CapturedProbe
        ledger = new_ledger(self)
        return _CapturedProbe("codex", 1_000, None, None, str(Path(ledger.state.root).resolve()),
                              str(Path(ledger.state.root).resolve()), (), b"k" * 32, "C.UTF-8")

    @requirements("PP-8.14", why_not_scenario=WHY)
    def test_expected_failures_are_unavailable_and_programming_errors_reach_the_worker_fault_path(self):
        from codex_agents import providers
        from codex_agents.account_observation import run_observation_probe
        from codex_agents.provider_observation_contracts import ObservationError
        capture = self.capture()
        for error in (ObservationError("observation_unavailable"), OSError("no client"), TimeoutError("slow"),
                      ValueError("bad output")):
            with self.subTest(error=type(error).__name__), mock.patch.object(providers, "observe_codex", side_effect=error):
                completion = run_observation_probe(capture)
                self.assertEqual("observation_unavailable", completion.reason)
        for error in (TypeError("shape"), AttributeError("name"), NameError("n"), KeyError("k"), IndexError("i"),
                      AssertionError("a")):
            with self.subTest(error=type(error).__name__), mock.patch.object(providers, "observe_codex", side_effect=error):
                with self.assertRaises(type(error)):
                    run_observation_probe(capture)


class ObservationWorkerFaultVisibleTests(unittest.TestCase):
    setUp = jobs_tests.AccountObservationJobTests.setUp
    stop_jobs = jobs_tests.AccountObservationJobTests.stop_jobs
    request = jobs_tests.AccountObservationJobTests.request
    begin = jobs_tests.AccountObservationJobTests.begin
    wait = jobs_tests.AccountObservationJobTests.wait

    @requirements("PP-8.14", why_not_scenario=WHY)
    def test_a_programming_error_in_the_probe_path_is_published_as_a_worker_fault_with_its_type(self):
        from codex_agents import providers
        with mock.patch.object(providers, "observe_codex", side_effect=TypeError("call shape")):
            self.begin()
            self.wait(lambda: self.jobs.health.view()["faulted"])
        view = self.jobs.health.view()
        self.assertEqual(("observation_worker_failed", "TypeError"),
                         (view["last_failure"]["cause"], view["last_failure"]["type"]))
        self.assertNotIn("call shape", repr(view))
        self.keeps_custody = True



class OwnerBackupHelperSchemaTests(OwnerBackupStreamedTestsBase):
    """PP-8.15 (decision 520): the standalone helper backs up a ledger at its own schema's exact inventory."""

    def evidence_columns(self):
        return [row[1] for row in self.source._connection.execute("PRAGMA table_xinfo(admission_evidence)")]

    def backed_up(self, file_id, version):
        from codex_agents import project_backup
        report = self.owner_backup(file_id)
        self.assertEqual(version, report["ledger_schema_version"])
        self.assertEqual([file_id + ".sqlite3"], self.partition_files())
        self.assertEqual(report["backup_sha256"], self.registered(file_id)["content_digest"])
        path = self.source.state.backups / self.project / (file_id + ".sqlite3")
        self.assertEqual(version, project_backup.verify(path, project_id=self.project, schema_version=version)
                         ["ledger_schema_version"])

    def refused_by_parent_and_child(self, file_id, version):
        with self.assertRaisesRegex(RuntimeError, "admission_evidence exactly"):
            OWNER_TOOL["check_inventory"](self.source._connection, version)  # the parent's exact check (_main)
        self.refused_inventory(file_id, "admission_evidence exactly")  # backup_partition's check, before anything
        launched = []
        with mock.patch.dict(OWNER_GLOBALS, {"check_inventory": lambda *a, **k: None}), owner_child_runs(launched=launched):
            self.refused_inventory(file_id + "_child", "admission_evidence exactly")  # the isolated child's own check
        self.assertEqual(1, len(launched))
        self.assert_nothing_left(file_id + "_child")

    @requirements("PP-8.15", why_not_scenario=WHY)
    def test_a_ledger_as_released_0874_and_0875_wrote_it_is_backed_up_by_the_helper(self):
        as_0874(self.source)
        self.assertEqual(18, self.source._connection.execute("PRAGMA user_version").fetchone()[0])
        self.assertIn("claude_pass", self.evidence_columns())
        OWNER_TOOL["check_inventory"](self.source._connection, 18)  # the parent's exact check passes
        self.backed_up("schema18_helper", 18)

    @requirements("PP-8.15", why_not_scenario=WHY)
    def test_the_helpers_inventory_equals_the_runtimes_at_every_supported_schema(self):
        for version in range(5, 20):
            self.assertEqual(learning_store.other_table_columns(version), OWNER_GLOBALS["_other_table_columns"](version))
        self.assertEqual("claude_pass", learning_store.other_table_columns(18)["admission_evidence"][-1])
        self.assertEqual("bootstrap_pass", learning_store.other_table_columns(19)["admission_evidence"][-1])

    @requirements("PP-8.15", why_not_scenario=WHY)
    def test_a_schema_19_ledger_is_backed_up_by_the_helper(self):
        self.assertEqual(19, self.source._connection.execute("PRAGMA user_version").fetchone()[0])
        self.assertIn("bootstrap_pass", self.evidence_columns())
        OWNER_TOOL["check_inventory"](self.source._connection, 19)
        self.backed_up("schema19_helper", 19)

    @requirements("PP-8.15", why_not_scenario=WHY)
    def test_a_column_of_another_schema_version_is_refused_by_the_parent_and_the_child(self):
        self.source._connection.execute("PRAGMA user_version=18")  # schema 18 holding schema 19's bootstrap_pass
        self.refused_by_parent_and_child("schema18_with_19_columns", 18)
        as_0874(self.source)
        self.source._connection.execute("PRAGMA user_version=19")  # schema 19 holding schema 18's claude_pass
        self.assertIn("claude_pass", self.evidence_columns())
        self.refused_by_parent_and_child("schema19_with_18_columns", 19)

    @requirements("PP-8.15", why_not_scenario=WHY)
    def test_the_runtimes_own_upgrade_backup_of_a_released_layout_selects_the_same_inventory(self):
        from codex_agents import project_backup
        as_0874(self.source)  # admission_evidence as every release before schema 19 wrote it (claude_pass)
        for version in (15, 18):
            with self.subTest(schema=version):
                self.source._connection.execute(f"PRAGMA user_version={version}")
                project_backup.check_inventory(self.source._connection)
                _project, file_id, path = self.source._write_upgrade_backup(self.project, version, 1_000 + version)
                self.assertEqual(version, project_backup.verify(path, project_id=self.project, schema_version=version)
                                 ["ledger_schema_version"])
        self.source._connection.execute("PRAGMA user_version=19")  # a schema-19 ledger holding claude_pass
        with self.assertRaisesRegex(learning_store.LedgerError, "admission_evidence exactly"):
            project_backup.check_inventory(self.source._connection)


class OlderStartWholeLedgerCopyTests(unittest.TestCase):
    """PP-8.16 (decision 520): a chain that passes 18 -> 19 is copied whole first, from 16 and 17 too."""

    setUp = InstallerPathUpgradeTests.setUp
    user_version = InstallerPathUpgradeTests.user_version

    def older_ledger(self, version):
        ledger = LearningLedger(LearningState(self.cli.state_root, create=False))
        as_0874(ledger)
        ledger.close()
        with closing(sqlite3.connect(self.database)) as db:
            if version < 17:  # the 16 -> 17 step adds the machine-local owner epoch (RSF-S2)
                for table in ("runtime_floor", "runtime_lineage", "runtime_takeover"):
                    db.execute(f"DROP TABLE IF EXISTS {table}")
            db.execute(f"PRAGMA user_version={version}")

    def picture(self, path):
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            tables = [row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            return (db.execute("PRAGMA user_version").fetchone()[0],
                    sorted(tuple(row) for row in db.execute("SELECT type,name,sql FROM sqlite_master")),
                    {name: sorted((tuple(row) for row in db.execute(f'SELECT * FROM "{name}"')), key=repr)
                     for name in tables})

    def upgraded_with_a_copy(self, version):
        self.older_ledger(version)
        before = self.picture(self.database)
        self.assertEqual(version, before[0])
        self.assertIsNone(learning_store._schema_behind(self.database))  # no per-project record backups
        report = self.cli._run("learning-register", "--upgrade-ledger")
        self.cli._stop_collector()
        self.assertIsNotNone(report["ledger_copy"])
        self.assertEqual(before, self.picture(report["ledger_copy"]))
        self.assertEqual(19, self.user_version())

    @requirements("PP-8.16", why_not_scenario=WHY)
    def test_a_schema_17_ledger_is_copied_whole_before_its_upgrade_to_19(self):
        self.upgraded_with_a_copy(17)

    @requirements("PP-8.16", why_not_scenario=WHY)
    def test_a_schema_16_ledger_is_copied_whole_before_its_upgrade_to_19(self):
        self.upgraded_with_a_copy(16)


if __name__ == "__main__":
    unittest.main()
