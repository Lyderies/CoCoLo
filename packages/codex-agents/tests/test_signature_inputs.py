from __future__ import annotations

import os
import hashlib
import sqlite3
import subprocess
import json
import time
import tempfile
import threading
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest import mock

from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT
from test_framework import requirements
from tests.learning_support import attest_provider, generate_test_owner_key
from tests.test_owner_key_contracts import public_value

from codex_agents.account_api import ACCOUNT_OPERATIONS, AccountError
from codex_agents.account_service import AccountOwnerViews
from codex_agents.learning_contracts import MAX_RECORD_BYTES
from codex_agents.learning_engine import OwnerGrantAuthority
from codex_agents.learning_store import (
    OWNER_SIGNERS_MAX_BYTES, LearningLedger, LearningState, LedgerError, StateError, authorize_collector_runtime,
)
from codex_agents.signature_inputs import (
    MAX_SIGNATURE_CAPTURE_BYTES, MAX_SIGNATURE_CAPTURE_ROWS,
    SignatureCaptureError, SignatureCaptureLimits, signature_input_size,
)
from codex_agents.sql_read_budget import SQLReadLimits


class _CaptureConnectionTap:
    """Observe fetched preliminary values without hiding assertion failures."""

    def __init__(self, connection):
        self.connection = connection
        self.headers = []
        self.owner_headers = []

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def execute(self, sql, parameters=()):
        cursor = self.connection.execute(sql, parameters)
        owner_metadata = sql.startswith("SELECT CASE WHEN typeof(sequence)")
        if not owner_metadata and not sql.startswith("SELECT typeof(r.record_id)"):
            return cursor
        headers = self.headers
        owner_headers = self.owner_headers

        class Cursor:
            def fetchone(self):
                row = cursor.fetchone()
                owner_headers.append(None if row is None else tuple(row))
                return row

            def fetchall(self):
                rows = cursor.fetchall()
                headers.extend(tuple(row) for row in rows)
                return rows

        return Cursor()


class SignatureCaptureLimitTests(unittest.TestCase):
    def test_limits_are_explicit_exact_integers_with_finite_ceilings(self):
        for rows, size in ((True, 1), (1, False), (0, 1), (1, 0), (-1, 1), (1, -1),
                           (1.0, 1), (1, "CANARY"), (MAX_SIGNATURE_CAPTURE_ROWS + 1, 1),
                           (1, MAX_SIGNATURE_CAPTURE_BYTES + 1)):
            with self.subTest(rows=rows, size=size), self.assertRaises(SignatureCaptureError) as caught:
                SignatureCaptureLimits(rows, size)
            self.assertEqual("signature_capture_invalid_request", str(caught.exception))
        self.assertEqual(1, SignatureCaptureLimits(1, 1).max_bytes)
        limits = SignatureCaptureLimits(MAX_SIGNATURE_CAPTURE_ROWS, MAX_SIGNATURE_CAPTURE_BYTES)
        with self.assertRaises(FrozenInstanceError):
            limits.max_rows = 1

    def test_unknown_error_text_never_becomes_a_reason(self):
        for value in ("CANARY-PRIVATE", {}, True, None):
            self.assertEqual("signature_capture_invalid_request", str(SignatureCaptureError(value)))


class SignatureInputOwnerTests(unittest.TestCase):
    def setUp(self):
        from tests.helper_pins import pin_helpers
        pin_helpers(self)
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.state = LearningState(self.base / "state")
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / "cli.py")
        self.key, public = generate_test_owner_key(self.base)
        self.state.install_owner_public_key(public)
        self.ledger = LearningLedger(self.state)
        self.addCleanup(self.ledger.close)
        self.roots = [self.base / name for name in ("project-a", "project-b")]
        for root in self.roots:
            root.mkdir()
        self.projects = [self.ledger.register_project(root, now_ms=i + 1) for i, root in enumerate(self.roots)]
        self.record = attest_provider(self.ledger, self.projects[0], self.key, "codex", "a" * 64)
        self.views = AccountOwnerViews(self.ledger)
        self.limits = SignatureCaptureLimits(8, 65_536)
        self.work_limits = SQLReadLimits(10_000, 1000, MAX_SIGNATURE_CAPTURE_BYTES)

    def capture(self, *, project=None, provider="codex", limits=None, work_limits=None):
        return self.views.capture_signature_inputs(
            self.projects[0] if project is None else project, provider,
            self.limits if limits is None else limits,
            self.work_limits if work_limits is None else work_limits,
        )

    def assert_capture_error(self, reason, action):
        with self.assertRaises(SignatureCaptureError) as caught:
            action()
        self.assertEqual(reason, caught.exception.reason_code)
        self.assertIsNone(caught.exception.__cause__)
        self.assertIsNone(caught.exception.__context__)

    def add_unrelated_history(self):
        connection = self.ledger._connection
        original = dict(connection.execute("SELECT * FROM records WHERE project_id=?",
                                           (self.projects[0],)).fetchone())
        rows = [{**original, "record_id": "CANARY-event-" + str(i), "record_type": "event", "source_sequence": i}
                for i in range(100, 5100)]
        connection.executemany("INSERT INTO records(" + ",".join(original) + ") VALUES(" +
                               ",".join("?" for _ in original) + ")", [tuple(row.values()) for row in rows])

    def test_capture_matches_legacy_inputs_without_crypto_connections_or_writes(self):
        rows = self.ledger._attestation_rows_locked(self.projects[0], "codex")
        owner = self.ledger._owner_generation_locked()
        signer = self.state.allowed_signers_path.read_bytes()
        before = self.ledger._connection.total_changes
        history = [tuple(row) for row in self.ledger._connection.execute("SELECT * FROM owner_key_history")]
        with mock.patch("codex_agents.learning_store.sqlite3.connect", side_effect=AssertionError("second connection")), \
                mock.patch.object(self.state, "digest_key", side_effect=AssertionError("secret key")), \
                mock.patch.object(OwnerGrantAuthority, "verify_owner_record", side_effect=AssertionError("crypto")):
            captured = self.capture()
        self.assertIs(self.ledger._attestation_origin, captured.origin)
        self.assertEqual((self.projects[0], "codex", owner, signer, rows),
                         (captured.project_id, captured.provider, captured.owner, captured.signer, captured.rows))
        self.assertEqual(signature_input_size(self.projects[0], "codex", owner, signer, rows), captured.retained_bytes)
        self.assertEqual(before, self.ledger._connection.total_changes)
        self.assertEqual(history, [tuple(row) for row in self.ledger._connection.execute("SELECT * FROM owner_key_history")])
        self.assertEqual(signer, self.state.allowed_signers_path.read_bytes())
        self.assertFalse(self.ledger._connection.in_transaction)
        self.assertEqual((), self.capture(project=self.projects[1]).rows)
        self.assertEqual({"account.health", "account.project", "account.owner_key", "account.owner_public_key",
                          "account.open_host_run", "account.claim_launch", "account.capacity_status", "account.register_execution", "account.submit_terminal", "account.release_capacity", "account.close_denied_attempt", "account.fence_claim", "account.settle_lost_run", "account.lost_run_closure", "account.run_provenance", "account.open_provenance", "account.observe_provider", "account.record_observation_unavailable", "account.record_rate_limit_event", "account.billing_probe", "account.withdraw_open", "account.provider_state_snapshot",
                          "account.publish_wake",
                          "account.takeover_report"},  # E2a; Approved: decision 170; B4t D2.8/D2.9
                         ACCOUNT_OPERATIONS)

    def test_inputs_are_immutable_hidden_and_never_a_prepared_signature_proof(self):
        captured = self.capture()
        with self.assertRaises(FrozenInstanceError):
            captured.provider = "claude"
        self.assertNotIn(captured.rows[0][0], repr(captured))
        self.assertFalse(hasattr(captured, "verified"))
        with mock.patch.object(self.ledger, "_owner_generation_locked", side_effect=AssertionError("proof backend")):
            with self.assertRaisesRegex(LedgerError, "preparation is stale"):
                self.ledger._prepared_attestations_locked(captured, self.projects[0], "codex")

    def test_exact_field_byte_boundary_and_one_byte_overflow_before_body_copy(self):
        captured = self.capture()
        exact = SignatureCaptureLimits(1, captured.retained_bytes)
        self.assertEqual(captured.rows, self.capture(limits=exact).rows)
        with mock.patch.object(self.ledger, "_attestation_rows_locked", side_effect=AssertionError("body copy")) as copy:
            self.assert_capture_error("signature_capture_limit", lambda: self.capture(
                limits=SignatureCaptureLimits(1, exact.max_bytes - 1)))
        copy.assert_not_called()

    def test_row_overflow_never_truncates_or_calls_body_copy(self):
        attest_provider(self.ledger, self.projects[0], self.key, "codex", "a" * 64, issued_at=2)
        with mock.patch.object(self.ledger, "_attestation_rows_locked", side_effect=AssertionError("body copy")) as copy:
            self.assert_capture_error("signature_capture_limit", lambda: self.capture(
                limits=SignatureCaptureLimits(1, 65_536)))
        copy.assert_not_called()
        captured = self.capture(limits=SignatureCaptureLimits(2, 65_536))
        self.assertEqual(2, len(captured.rows))
        self.assertEqual(self.ledger._attestation_rows_locked(self.projects[0], "codex"), captured.rows)

    def test_O0c_P9_superseded_attestations_are_removed_so_repeated_attesting_never_stops_claims(self):
        """O0c P9 (owner 2026-11-21: delete superseded ones, keep the latest per account and provider): with
        the row limit 2, attesting three times for the same account refuses the capture; one sweep later
        only the latest remains and the capture succeeds. Another account's, another provider's and an
        unsuperseded one are never touched."""
        for issued_at in (2, 3):
            attest_provider(self.ledger, self.projects[0], self.key, "codex", "a" * 64, issued_at=issued_at)
        other_account = attest_provider(self.ledger, self.projects[0], self.key, "codex", "d" * 64, issued_at=2)
        other_provider = attest_provider(self.ledger, self.projects[0], self.key, "claude", "b" * 64, issued_at=2)
        limits = SignatureCaptureLimits(3, 65_536)
        self.assert_capture_error("signature_capture_limit", lambda: self.capture(limits=limits))
        self.assertEqual(2, self.ledger.sweep_superseded_attestations(batch=100))
        self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))  # once only
        kept = [r[0] for r in self.ledger._connection.execute(
            "SELECT record_id FROM records WHERE record_type='billing_attestation' ORDER BY source_sequence")]
        self.assertEqual(3, len(kept))
        self.assertNotIn(self.record["record_id"], kept)
        self.assertIn(other_account["record_id"], kept)
        self.assertIn(other_provider["record_id"], kept)
        captured = self.capture(limits=limits)
        self.assertEqual(2, len(captured.rows))  # the latest codex ones of the two accounts (claude's is other)

    def test_O0c_P9_a_superseded_attestation_that_anything_cites_is_never_deleted(self):
        """Review rev040o0ccapsr1 M2: a record that links to the older attestation, a link from it, a consumed
        grant or a stored file that names it each keep it, though a later one supersedes it. The latest stays too."""
        project, connection = self.projects[0], self.ledger._connection
        older = [self.record]
        for number in range(2, 6):
            older.append(attest_provider(self.ledger, project, self.key, "codex", "a" * 64, issued_at=number))
        latest = attest_provider(self.ledger, project, self.key, "codex", "a" * 64, issued_at=9)
        witness = attest_provider(self.ledger, project, self.key, "claude", "b" * 64, issued_at=1)
        with self.ledger._lock, connection:
            # 1: a record cites older[0] (a link TO it); 2: older[1] links to a record (a link FROM it)
            connection.execute("INSERT INTO record_links VALUES(?,?,?,?)",
                               (project, witness["record_id"], older[0]["record_id"], "cites"))
            connection.execute("INSERT INTO record_links VALUES(?,?,?,?)",
                               (project, older[1]["record_id"], witness["record_id"], "cites"))
            # 3: a stored file names older[2] as its source
            connection.execute("INSERT INTO stored_files VALUES(?,?,?,?,?,?,?)",
                               (project, "f1", "artifact", "f1.bin", "d", older[2]["record_id"], None))
            # 4: a consumed grant names older[3] as its promotion record
            connection.execute("INSERT INTO consumed_grants VALUES(?,?,?,?,?,?)",
                               (project, witness["record_id"], older[3]["record_id"], "c", "promote", 1))
        self.assertEqual(1, self.ledger.sweep_superseded_attestations(batch=100))  # only older[4], uncited
        kept = {r[0] for r in connection.execute("SELECT record_id FROM records WHERE record_type='billing_attestation'")}
        for cited in older[:4]:
            self.assertIn(cited["record_id"], kept)
        self.assertNotIn(older[4]["record_id"], kept)
        self.assertIn(latest["record_id"], kept)

    @requirements('P9-3', why_not_scenario=
                  'Exact stored-input and owner-generation mutations around the derived projection.')
    def test_P9_projection_invalidates_mutations_and_rebuilds_after_restart(self):
        latest = attest_provider(self.ledger, self.projects[0], self.key, 'codex', 'a' * 64, issued_at=2)
        project, connection = self.projects[0], self.ledger._connection
        with self.ledger._held(), connection:
            connection.execute('INSERT INTO record_links VALUES(?,?,?,?)',
                               (project, latest['record_id'], self.record['record_id'], 'cites'))
        self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=2))
        limits = SignatureCaptureLimits(1, 65_536)
        before = connection.total_changes
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', side_effect=AssertionError('capture crypto')):
            self.assertEqual(latest['record_id'], self.capture(limits=limits).rows[0][0])
        self.assertEqual(before, connection.total_changes)
        mutations = (
            ('records', 'content', b'changed', latest['record_id']),
            ('records', 'content_digest', '0' * 64, latest['record_id']),
            ('records', 'source', 'other', latest['record_id']),
            ('records', 'source_sequence', 999, latest['record_id']),
            ('records', 'observed_at_ms', 999, latest['record_id']),
            ('owner_attestations', 'signature', b'changed', latest['record_id']),
            ('owner_attestations', 'signature', b'changed', self.record['record_id']),
        )
        for table, field, value, identifier in mutations:
            with self.subTest(table=table, field=field, record=identifier):
                column = 'subject_record_id' if table == 'owner_attestations' else 'record_id'
                sql = f'UPDATE {table} SET {field}=? WHERE project_id=? AND {column}=?'
                old = connection.execute(f'SELECT {field} FROM {table} WHERE project_id=? AND {column}=?',
                                         (project, identifier)).fetchone()[0]
                try:
                    connection.execute(sql, (value, project, identifier))
                    self.assert_capture_error('signature_capture_limit', lambda: self.capture(limits=limits))
                finally:
                    connection.execute(sql, (old, project, identifier))
        saved_signature = tuple(connection.execute(
            'SELECT * FROM owner_attestations WHERE project_id=? AND subject_record_id=?',
            (project, self.record['record_id'])).fetchone())
        connection.execute('DELETE FROM owner_attestations WHERE project_id=? AND subject_record_id=?',
                           (project, self.record['record_id']))
        self.assert_capture_error('signature_capture_limit', lambda: self.capture(limits=limits))
        connection.execute('INSERT INTO owner_attestations VALUES(?,?,?,?)', saved_signature)
        # A record which is no longer an attestation cannot supersede one.
        connection.execute("UPDATE records SET record_type='event' WHERE project_id=? AND record_id=?",
                           (project, latest['record_id']))
        self.assertEqual(self.record['record_id'], self.capture(limits=limits).rows[0][0])
        connection.execute("UPDATE records SET record_type='billing_attestation' WHERE project_id=? AND record_id=?",
                           (project, latest['record_id']))
        connection.execute('INSERT INTO owner_key_history(signer_line,reason,recorded_at_ms) '
                           'SELECT signer_line,reason,recorded_at_ms+1 FROM owner_key_history '
                           'ORDER BY sequence DESC LIMIT 1')
        self.assert_capture_error('signature_capture_limit', lambda: self.capture(limits=limits))
        for _ in range(2):  # finish the cursor's previous pass, then refresh the two rows
            self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=2))
        self.assertEqual(latest['record_id'], self.capture(limits=limits).rows[0][0])
        self.ledger.close()
        self.ledger = LearningLedger(self.state)
        self.addCleanup(self.ledger.close)
        self.views = AccountOwnerViews(self.ledger)
        self.assert_capture_error('signature_capture_limit', lambda: self.capture(limits=limits))
        self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=2))
        self.assertEqual(latest['record_id'], self.capture(limits=limits).rows[0][0])

    @requirements('P9-3', why_not_scenario=
                  'A transient signature-verifier failure must not become permanent negative projection state.')
    def test_P9_failed_verification_is_retried_on_later_bounded_passes(self):
        with mock.patch('codex_agents.learning_engine.subprocess.run', side_effect=subprocess.TimeoutExpired('ssh-keygen', 1)):
            self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=1))
        self.assertEqual(self.record['record_id'], self.capture().rows[0][0])
        for _ in range(2):
            self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=1))
        self.assertEqual(self.record['record_id'], self.capture().rows[0][0])

    def _add_scale_history(self, count):
        connection, project = self.ledger._connection, self.projects[0]
        original = dict(connection.execute("SELECT * FROM records WHERE record_id=?",
                                           (self.record['record_id'],)).fetchone())
        rows = []
        for number in range(count):
            record = dict(self.record, record_id='scale-' + str(number), observed_at_ms=0)
            content = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
            rows.append(tuple(dict(original, record_id=record['record_id'], source_sequence=number + 2,
                                   observed_at_ms=0, content=content,
                                   content_digest=hashlib.sha256(content).hexdigest()).values()))
        connection.executemany('INSERT INTO records(' + ','.join(original) + ') VALUES(' +
                               ','.join('?' for _ in original) + ')', rows)
        connection.executemany('INSERT INTO owner_attestations VALUES(?,?,?,?)',
                               [(project, 'scale-' + str(i), b'test-signature', 0) for i in range(count)])
        connection.executemany('INSERT INTO record_links VALUES(?,?,?,?)',
                               [(project, self.record['record_id'], 'scale-' + str(i), 'cites') for i in range(count)])

    @requirements('P9-3', why_not_scenario='Instrument exact lock/transaction spans around verifier calls.')
    def test_P9_invalid_verdicts_are_cached_and_verification_holds_no_lock(self):
        self._add_scale_history(99)
        calls = []
        def verify(*args):
            calls.append((self.ledger._lock._is_owned(), self.ledger._connection.in_transaction))
            return False
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', side_effect=verify):
            self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
            self.assertEqual(100, len(calls))
            self.assertEqual([(False, False)] * 100, calls)
            for _ in range(3):
                self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
            self.assertEqual(100, len(calls))
        self.assertEqual((), self.capture().rows)

    @requirements('P9-3', why_not_scenario='A verifier race must not publish a verdict for replaced inputs.')
    def test_P9_verifier_race_and_exceptions_leave_inputs_unchecked(self):
        connection = self.ledger._connection
        def verify(*args):
            connection.execute("UPDATE owner_attestations SET signature=?", (b'changed',))
            return True
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', side_effect=verify):
            self.ledger.sweep_superseded_attestations(batch=100)
        self.assertEqual(1, len(self.capture().rows))
        for error in (subprocess.TimeoutExpired('ssh-keygen', 1), RuntimeError('verifier failed'), OSError('unavailable')):
            with self.subTest(error=type(error)), mock.patch.object(
                    OwnerGrantAuthority, 'verify_owner_record', side_effect=error):
                self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
            self.assertEqual(1, len(self.capture().rows))
        def replace_generation(*args):
            connection.execute('INSERT INTO owner_key_history(signer_line,reason,recorded_at_ms) '
                               'SELECT signer_line,reason,recorded_at_ms+1 FROM owner_key_history '
                               'ORDER BY sequence DESC LIMIT 1')
            return True
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', side_effect=replace_generation):
            self.ledger.sweep_superseded_attestations(batch=100)
        self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM temp.attestation_checks').fetchone()[0])
        def replace_type(*args):
            connection.execute("UPDATE records SET record_type='event'")
            return True
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', side_effect=replace_type):
            self.ledger.sweep_superseded_attestations(batch=100)
        self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM temp.attestation_checks').fetchone()[0])
        connection.execute("UPDATE records SET record_type='billing_attestation'")
        self.assertEqual(1, len(self.capture().rows))

    @requirements('P9-4', why_not_scenario='SQLite VM steps directly measure the claim capture queries at scale.')
    def test_P9_capture_vm_work_is_independent_of_cited_superseded_history(self):
        from codex_agents.admission_inputs import AdmissionCaptureLimits, AdmissionInputPolicy
        connection = self.ledger._connection
        def measure():
            statements = []
            connection.set_trace_callback(statements.append)
            try:
                captured = self.capture(limits=SignatureCaptureLimits(1, 65_536))
                admission = self.views.capture_admission_inputs(
                    self.projects[0], 'codex', AdmissionInputPolicy('0.164.0', '0.164.1', 60),
                    AdmissionCaptureLimits(1, 65_536), self.work_limits)
                self.assertEqual(captured.rows[0][0], admission.rows[0][2])
            finally:
                connection.set_trace_callback(None)
            queries = [sql for sql in statements if sql.startswith('SELECT typeof(r.record_id)') or
                       sql.startswith('SELECT r.record_id,r.source_sequence') or
                       sql.startswith('SELECT r.rowid,typeof(r.project_id)') or
                       sql.startswith('SELECT r.rowid,r.project_id,r.record_id')]
            self.assertEqual(4, len(queries))
            work = []
            for sql in queries:
                connection.execute(sql, {'p': self.projects[0], 'provider': 'codex',
                                         'a': 100000, 'limit': 2}).fetchall()
                steps = []
                connection.set_progress_handler(lambda: steps.append(1) or 0, 1)
                try:
                    rows = connection.execute(sql, {'p': self.projects[0], 'provider': 'codex',
                                                   'a': 100000, 'limit': 2}).fetchall()
                finally:
                    connection.set_progress_handler(None, 0)
                self.assertEqual(1, len(rows))
                work.append(len(steps))
            return work
        self.ledger.sweep_superseded_attestations(batch=100)
        baseline = measure()
        self._add_scale_history(10000)
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', return_value=True):
            self.ledger.sweep_superseded_attestations(batch=10001)
        self.assertEqual(10001, connection.execute("SELECT COUNT(*) FROM records WHERE record_type='billing_attestation'").fetchone()[0])
        grown = measure()
        for before, after in zip(baseline, grown):
            self.assertLessEqual(abs(after - before), 100, (baseline, grown))

    @requirements('P9-2', why_not_scenario='Deletion cursor and SQL VM steps prove bounded cited-row traversal.')
    def test_P9_due_cursor_advances_past_cited_rows_with_bounded_work(self):
        self._add_scale_history(200)
        with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record', return_value=True):
            self.ledger.sweep_superseded_attestations(batch=300)
        positions, work = [], []
        for _ in range(3):
            steps = []
            self.ledger._connection.set_progress_handler(lambda: steps.append(1) or 0, 1)
            try:
                self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=10))
            finally:
                self.ledger._connection.set_progress_handler(None, 0)
            positions.append(getattr(self.ledger, '_attestation_due_after', 0))
            work.append(len(steps))
        self.assertTrue(0 < positions[0] < positions[1] < positions[2], positions)
        self.assertLess(max(work), 20000, work)
        self.ledger._connection.execute("DELETE FROM record_links WHERE to_record_id='scale-150'")
        for _ in range(20):
            self.assertLessEqual(self.ledger.sweep_superseded_attestations(batch=10), 1)
        self.assertIsNone(self.ledger._connection.execute(
            "SELECT 1 FROM records WHERE record_id='scale-150'").fetchone())
        self.assertIsNotNone(self.ledger._connection.execute(
            'SELECT 1 FROM records WHERE record_id=?', (self.record['record_id'],)).fetchone())

    def test_other_provider_history_is_charged_before_filtering(self):
        attest_provider(self.ledger, self.projects[0], self.key, "claude", "b" * 64, issued_at=2)
        self.assert_capture_error("signature_capture_limit", lambda: self.capture(
            limits=SignatureCaptureLimits(1, 65_536)))
        captured = self.capture(limits=SignatureCaptureLimits(2, 65_536))
        self.assertEqual(1, len(captured.rows))
        self.assertEqual(self.record["record_id"], captured.rows[0][0])
        self.assertNotEqual(captured.rows, self.capture(provider="claude").rows)

    def test_utf8_and_nul_in_metadata_cannot_undercharge_before_body_copy(self):
        captured = self.capture()
        self.ledger._connection.execute("UPDATE records SET source=? WHERE project_id=? AND record_id=?",
                                        ("owner\0" + "\U0001f984" * 512, self.projects[0], self.record["record_id"]))
        with mock.patch.object(self.ledger, "_attestation_rows_locked", side_effect=AssertionError("body copy")) as copy:
            self.assert_capture_error("signature_capture_limit", lambda: self.capture(
                limits=SignatureCaptureLimits(1, captured.retained_bytes + 10)))
        copy.assert_not_called()

    def test_invalid_stored_body_and_signature_types_or_sizes_refuse_before_copy(self):
        connection = self.ledger._connection
        original_content = connection.execute("SELECT content FROM records WHERE project_id=? AND record_id=?",
                                              (self.projects[0], self.record["record_id"])).fetchone()[0]
        original_signature = connection.execute(
            "SELECT signature FROM owner_attestations WHERE project_id=? AND subject_record_id=?",
            (self.projects[0], self.record["record_id"]),
        ).fetchone()[0]
        variants = (("content", b"x" * (MAX_RECORD_BYTES + 1)), ("content", "CANARY-TEXT"),
                    ("signature", b"x" * 16_385), ("signature", "CANARY-TEXT"))
        for field, value in variants:
            with self.subTest(field=field, kind=type(value).__name__):
                if field == "content":
                    connection.execute("UPDATE records SET content=? WHERE project_id=? AND record_id=?",
                                       (value, self.projects[0], self.record["record_id"]))
                else:
                    connection.execute("UPDATE owner_attestations SET signature=? WHERE project_id=? AND subject_record_id=?",
                                       (value, self.projects[0], self.record["record_id"]))
                with mock.patch.object(self.ledger, "_attestation_rows_locked", side_effect=AssertionError("body copy")) as copy:
                    self.assert_capture_error("signature_capture_incompatible", self.capture)
                copy.assert_not_called()
                connection.execute("UPDATE records SET content=? WHERE project_id=? AND record_id=?",
                                   (original_content, self.projects[0], self.record["record_id"]))
                connection.execute("UPDATE owner_attestations SET signature=? WHERE project_id=? AND subject_record_id=?",
                                   (original_signature, self.projects[0], self.record["record_id"]))

    def test_invalid_digest_and_backend_exceptions_are_fixed_without_context(self):
        with mock.patch.object(self.ledger, "_attestation_rows_locked", side_effect=LedgerError("CANARY-CONTENT")):
            self.assert_capture_error("signature_capture_incompatible", self.capture)
        with mock.patch.object(self.ledger, "_attestation_rows_locked", side_effect=OSError("CANARY-PATH")):
            self.assert_capture_error("signature_capture_unavailable", self.capture)
        self.ledger._connection.execute("UPDATE records SET content_digest=? WHERE project_id=? AND record_id=?",
                                        ("0" * 64, self.projects[0], self.record["record_id"]))
        self.assert_capture_error("signature_capture_incompatible", self.capture)

    def test_malformed_sequence_never_returns_variable_data_from_preliminary_cursor(self):
        connection = self.ledger._connection
        for value in (b"CANARY" * 11_000, "CANARY" * 11_000, 1.5, 0, -1):
            with self.subTest(kind=type(value).__name__):
                connection.execute("UPDATE records SET source_sequence=? WHERE project_id=? AND record_id=?",
                                   (value, self.projects[0], self.record["record_id"]))
                tap = _CaptureConnectionTap(connection)
                with mock.patch.object(self.ledger, "_connection", tap), mock.patch.object(
                        self.ledger, "_attestation_rows_locked", side_effect=AssertionError("body copy")) as copy:
                    self.assert_capture_error("signature_capture_incompatible", self.capture)
                copy.assert_not_called()
                self.assertEqual(1, len(tap.headers))
                if type(value) is int:
                    self.assertEqual(value, tap.headers[0][8])
                else:
                    self.assertIsNone(tap.headers[0][8])

    def test_invalid_owner_history_refuses_before_fetching_signer_bytes(self):
        connection = self.ledger._connection
        for sequence, (line, timestamp) in enumerate((
                (b"CANARY" * 11_000, 42), ("CANARY-TEXT", 42), (b"", 42),
                (b"CANARY", "CANARY" * 11_000)), start=2):
            with self.subTest(sequence=sequence):
                connection.execute(
                    "INSERT INTO owner_key_history(sequence,signer_line,reason,recorded_at_ms) "
                    "VALUES(?,?,'replaced',?)", (sequence, line, timestamp))
                tap = _CaptureConnectionTap(connection)
                with mock.patch.object(self.ledger, "_connection", tap), \
                        mock.patch.object(self.ledger, "_owner_generation_locked") as owner, mock.patch.object(
                        self.ledger, "_current_signer_bytes") as signer:
                    self.assert_capture_error("signature_capture_incompatible", self.capture)
                owner.assert_not_called()
                signer.assert_not_called()
                self.assertEqual(1, len(tap.owner_headers))
                self.assertEqual(5, len(tap.owner_headers[0]))
                self.assertTrue(all(type(value) is not bytes and (type(value) is not str or len(value) < 16)
                                    for value in tap.owner_headers[0]))
        self.assertGreater(66_000, OWNER_SIGNERS_MAX_BYTES)

    def test_maximal_raw_owner_signer_is_captured_without_canonicalization(self):
        line = b"CANARY".ljust(OWNER_SIGNERS_MAX_BYTES, b"x")
        self.ledger._connection.execute(
            "INSERT INTO owner_key_history(sequence,signer_line,reason,recorded_at_ms) VALUES(2,?,'replaced',42)",
            (line,))
        self.assertEqual(line, self.capture().owner[1])

    def test_nontext_record_metadata_refuses_before_copy(self):
        connection = self.ledger._connection
        original = dict(connection.execute("SELECT * FROM records WHERE project_id=?",
                                           (self.projects[0],)).fetchone())
        for sequence, column in enumerate(("record_id", "content_digest", "source"), start=100):
            with self.subTest(column=column):
                row = {**original, "record_id": "CANARY-" + column, "source_sequence": sequence, column: b"CANARY"}
                connection.execute("INSERT INTO records(" + ",".join(row) + ") VALUES(" +
                                   ",".join("?" for _ in row) + ")", tuple(row.values()))
                try:
                    with mock.patch.object(self.ledger, "_attestation_rows_locked") as copy:
                        self.assert_capture_error("signature_capture_incompatible", self.capture)
                    copy.assert_not_called()
                finally:
                    connection.execute("DELETE FROM records WHERE project_id=? AND record_id=?",
                                       (self.projects[0], row["record_id"]))

    def test_owner_base_quota_refuses_before_fetching_signer_bytes(self):
        with mock.patch.object(self.ledger, "_owner_generation_locked") as owner, mock.patch.object(
                self.ledger, "_current_signer_bytes") as signer:
            self.assert_capture_error("signature_capture_limit", lambda: self.capture(
                limits=SignatureCaptureLimits(1, 1)))
        owner.assert_not_called()
        signer.assert_not_called()

    def test_exact_maximal_body_is_captured_without_crypto(self):
        prefix, suffix = b'{"provider":"codex","padding":"', b'"}'
        body = prefix + b"x" * (MAX_RECORD_BYTES - len(prefix) - len(suffix)) + suffix
        self.assertEqual(MAX_RECORD_BYTES, len(body))
        self.ledger._connection.execute(
            "UPDATE records SET content=?,content_digest=? WHERE project_id=? AND record_id=?",
            (body, hashlib.sha256(body).hexdigest(), self.projects[0], self.record["record_id"]))
        with mock.patch.object(OwnerGrantAuthority, "verify_owner_record", side_effect=AssertionError("crypto")):
            captured = self.capture(limits=SignatureCaptureLimits(1, MAX_SIGNATURE_CAPTURE_BYTES))
        self.assertEqual(body, captured.rows[0][2])

    def test_other_provider_bytes_are_charged_independently_of_row_limit(self):
        attest_provider(self.ledger, self.projects[0], self.key, "claude", "b" * 64, issued_at=2)
        captured = self.capture()
        other = self.ledger._attestation_rows_locked(self.projects[0], "claude")
        total = signature_input_size(self.projects[0], "codex", captured.owner, captured.signer, captured.rows + other)
        self.assertEqual(captured.rows, self.capture(limits=SignatureCaptureLimits(2, total)).rows)
        with mock.patch.object(self.ledger, "_attestation_rows_locked") as copy:
            self.assert_capture_error("signature_capture_limit", lambda: self.capture(
                limits=SignatureCaptureLimits(2, total - 1)))
        copy.assert_not_called()

    def test_postcopy_underestimate_and_extra_rows_are_rejected(self):
        row = self.capture().rows[0]
        bigger = (*row[:4], row[4] + "CANARY", row[5])
        for rows in ((bigger,), (row, row)):
            with self.subTest(count=len(rows)), mock.patch.object(
                    self.ledger, "_attestation_rows_locked", return_value=rows):
                self.assert_capture_error("signature_capture_incompatible", lambda: self.capture(
                    limits=SignatureCaptureLimits(1, 65_536)))

    def test_unsafe_database_hardening_refuses_before_owner_access(self):
        with mock.patch.object(self.state, "harden_database_files", side_effect=StateError("CANARY-PATH")), \
                mock.patch.object(self.ledger, "_owner_generation_locked") as owner:
            self.assert_capture_error("signature_capture_unavailable", self.capture)
        owner.assert_not_called()

    def test_unrelated_history_scan_exhausts_work_before_body_copy_then_recovers(self):
        limits = SignatureCaptureLimits(201, MAX_SIGNATURE_CAPTURE_BYTES)
        self._add_scale_history(200)
        captured = self.capture(limits=limits)
        connection = self.ledger._connection
        before = connection.total_changes
        with mock.patch.object(self.ledger, "_attestation_rows_locked") as copy:
            self.assert_capture_error("signature_capture_work_limit", lambda: self.capture(
                limits=limits, work_limits=SQLReadLimits(4, 1000, MAX_SIGNATURE_CAPTURE_BYTES)))
        copy.assert_not_called()
        self.assertEqual(captured.rows, self.capture(limits=limits).rows)
        self.assertEqual(before, connection.total_changes)
        self.assertEqual(5000, connection.execute("PRAGMA busy_timeout").fetchone()[0])

    def test_capture_deadline_refuses_during_scan_and_restores_the_owner(self):
        limits = SignatureCaptureLimits(201, MAX_SIGNATURE_CAPTURE_BYTES)
        self._add_scale_history(200)
        captured = self.capture(limits=limits)
        connection = self.ledger._connection
        observed = []

        def clock():
            scope = connection._sql_scope
            if scope is not None and scope.callbacks:
                observed.append(scope.callbacks)
                return 1_000_000_000
            return 0

        with mock.patch("codex_agents.sql_read_budget._clock_ns", side_effect=clock), \
                mock.patch.object(self.ledger, "_attestation_rows_locked") as copy:
            self.assert_capture_error("signature_capture_work_limit", lambda: self.capture(limits=limits))
        copy.assert_not_called()
        self.assertTrue(observed)
        self.assertIsNone(connection._sql_scope)
        self.assertFalse(connection._sql_unusable)
        self.assertEqual(captured.rows, self.capture(limits=limits).rows)

    def test_capture_busy_refusal_is_bounded_and_restores_the_previous_timeout(self):
        connection = self.ledger._connection
        # A private rollback-journal fixture makes an exclusive lock observable
        # to a reader; this is not installed WAL concurrency/latency evidence.
        self.assertEqual("delete", connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0])
        locker = sqlite3.connect(self.state.database, isolation_level=None)
        try:
            locker.execute("BEGIN EXCLUSIVE")
            started = time.monotonic()
            # M4b E1a-2 (revision 2, item 3): a busy ledger passes through as busy, answered as
            # account_busy at the reply, no longer as a work limit (requirement-driven, recorded).
            from codex_agents.sql_read_budget import SQLReadError
            with self.assertRaises(SQLReadError) as refused:
                self.capture()
            self.assertEqual("sql_read_busy", refused.exception.reason_code)
            elapsed = time.monotonic() - started
        finally:
            locker.rollback()
            locker.close()
        self.assertLess(elapsed, 2)
        self.assertEqual(5000, connection.execute("PRAGMA busy_timeout").fetchone()[0])
        self.assertEqual(1, len(self.capture().rows))

    def test_capture_poisoning_overrides_a_domain_field_quota_refusal(self):
        connection = self.ledger._connection
        original = connection._pragma_integer
        reached = []

        def pragma(name, value=None):
            if name == "busy_timeout" and value == 5000:
                reached.append(name)
                raise sqlite3.OperationalError("CANARY-RESTORE")
            return original(name, value)

        with mock.patch.object(connection, "_pragma_integer", side_effect=pragma):
            self.assert_capture_error("signature_capture_unavailable", lambda: self.capture(
                limits=SignatureCaptureLimits(1, 1)))
        self.assertEqual(["busy_timeout"], reached)
        self.assertTrue(connection._sql_unusable)
        with self.assertRaises(sqlite3.ProgrammingError):
            sqlite3.Connection.execute(connection, "SELECT 1")

    def test_capture_reports_unavailable_when_deadline_and_actual_restore_step_fail(self):
        connection = self.ledger._connection
        original_harden, original_pragma = self.state.harden_database_files, connection._pragma_integer
        hardened, reached = [], []

        def harden():
            original_harden()
            hardened.append(True)

        def pragma(name, value=None):
            if name == "busy_timeout" and value == 5000:
                reached.append(name)
                raise sqlite3.OperationalError("CANARY-RESTORE")
            return original_pragma(name, value)

        with mock.patch.object(self.state, "harden_database_files", side_effect=harden), \
                mock.patch.object(connection, "_pragma_integer", side_effect=pragma), \
                mock.patch("codex_agents.sql_read_budget._clock_ns", side_effect=lambda: 1_000_000_000 if hardened else 0):
            self.assert_capture_error("signature_capture_unavailable", self.capture)
        self.assertEqual([True], hardened)
        self.assertEqual(["busy_timeout"], reached)
        self.assertTrue(connection._sql_unusable)
        with self.assertRaises(sqlite3.ProgrammingError):
            sqlite3.Connection.execute(connection, "SELECT 1")

    def test_foreign_progress_handler_is_preserved_before_any_capture_read(self):
        connection = self.ledger._connection
        observed = []
        connection.set_progress_handler(lambda: observed.append(1) or 0, 1)
        try:
            with mock.patch.object(self.ledger, "_owner_generation_locked") as owner:
                self.assert_capture_error("signature_capture_unavailable", self.capture)
            owner.assert_not_called()
            connection.execute("SELECT 1").fetchone()
            self.assertGreater(len(observed), 0)
        finally:
            connection.set_progress_handler(None, 0)
        self.assertEqual(1, len(self.capture().rows))

    def test_missing_or_empty_signer_is_not_recreated_or_implicitly_verified(self):
        path = self.state.allowed_signers_path
        line = path.read_bytes()
        before = self.ledger._connection.total_changes
        try:
            path.unlink()
            captured = self.capture()
            self.assertIsNone(captured.signer)
            self.assertEqual(line, captured.owner[1])
            self.assertFalse(path.exists())
            path.write_bytes(b"")
            path.chmod(0o600)
            self.assertIsNone(self.capture().signer)
            self.assertEqual(b"", path.read_bytes())
        finally:
            path.write_bytes(line)
            path.chmod(0o600)
        self.assertEqual(before, self.ledger._connection.total_changes)

    def test_repeated_capture_observes_new_generation_even_with_identical_key(self):
        first = self.capture()
        # Synthetic history recurrence, not permission to re-enroll a retired key.
        self.ledger._connection.execute(
            "INSERT INTO owner_key_history(sequence,signer_line,reason,recorded_at_ms) VALUES(2,?,'replaced',42)",
            (first.owner[1],),
        )
        second = self.capture()
        self.assertEqual(first.owner[1], second.owner[1])
        self.assertEqual(first.rows, second.rows)
        self.assertEqual(2, second.owner[0])
        self.assertEqual(1, first.owner[0])
        self.assertIsNot(first, second)

    def test_legacy_signer_encoding_is_captured_exactly_without_rewriting(self):
        padded = public_value("ssh-rsa", b"\x00\x01\x00\x01", b"\x00\x01" + b"\x55" * 127)
        line = ("codex-agents-owner " + padded + "\n").encode("ascii")
        self.state.allowed_signers_path.write_bytes(line)
        self.ledger._connection.execute(
            "INSERT INTO owner_key_history(sequence,signer_line,reason,recorded_at_ms) VALUES(2,?,'replaced',42)", (line,))
        before = self.ledger._connection.total_changes
        captured = self.capture()
        self.assertEqual(line, captured.owner[1])
        self.assertEqual(line, captured.signer)
        self.assertEqual(line, self.state.allowed_signers_path.read_bytes())
        self.assertEqual(before, self.ledger._connection.total_changes)

    def test_invalid_requests_and_inactive_project_refuse_before_capture(self):
        with mock.patch.object(self.ledger, "_owner_generation_locked", side_effect=AssertionError("owner access")) as owner:
            for provider in (None, True, "CANARY", {}):
                self.assert_capture_error("signature_capture_invalid_request", lambda: self.capture(provider=provider))
            self.assert_capture_error("signature_capture_invalid_request", lambda: self.views.capture_signature_inputs(
                self.projects[0], "codex", {}, self.work_limits))
            self.assert_capture_error("signature_capture_invalid_request", lambda: self.capture(work_limits={}))
            self.ledger._connection.execute("UPDATE projects SET status='deleted' WHERE project_id=?", (self.projects[0],))
            with self.assertRaisesRegex(AccountError, "account_project_not_found"):
                self.capture()
        owner.assert_not_called()

    def test_outer_transaction_refuses_without_body_or_signer_access(self):
        self.ledger._connection.execute("BEGIN")
        try:
            with mock.patch.object(self.ledger, "_current_signer_bytes", side_effect=AssertionError("signer")) as signer:
                self.assert_capture_error("signature_capture_unavailable", self.capture)
            signer.assert_not_called()
        finally:
            self.ledger._connection.rollback()

    def test_maximal_unverified_signature_and_missing_signature_keep_exact_bytes(self):
        signature = b"CANARY-UNVERIFIED".ljust(16_384, b"x")
        self.ledger._connection.execute(
            "UPDATE owner_attestations SET signature=? WHERE project_id=? AND subject_record_id=?",
            (signature, self.projects[0], self.record["record_id"]),
        )
        with mock.patch.object(OwnerGrantAuthority, "verify_owner_record", side_effect=AssertionError("crypto")):
            captured = self.capture()
            self.assertEqual(signature, captured.rows[0][-1])
            self.ledger._connection.execute("DELETE FROM owner_attestations WHERE project_id=?", (self.projects[0],))
            self.assertIsNone(self.capture().rows[0][-1])

    def test_actual_replacement_is_fresh_and_does_not_reverify_old_inputs(self):
        first = self.capture()
        directory = self.base / "new-owner"
        directory.mkdir()
        _, public = generate_test_owner_key(directory)
        self.ledger.replace_owner_key(public, now_ms=42)
        with mock.patch.object(OwnerGrantAuthority, "verify_owner_record", side_effect=AssertionError("crypto")):
            second = self.capture()
        self.assertEqual(first.owner[0] + 1, second.owner[0])
        self.assertNotEqual(first.signer, second.signer)
        self.assertEqual(second.owner[1], second.signer)
        self.assertEqual(first.rows, second.rows)

    def test_unconfigured_owner_is_observed_without_enrollment(self):
        state = LearningState(self.base / "unconfigured")
        authorize_collector_runtime(state, ORCHESTRATION_ROOT / "cli.py")
        ledger = LearningLedger(state)
        self.addCleanup(ledger.close)
        project = ledger.register_project(self.roots[0], now_ms=1)
        views = AccountOwnerViews(ledger)
        state.allowed_signers_path.unlink()
        before = ledger._connection.total_changes
        captured = views.capture_signature_inputs(project, "codex", self.limits, self.work_limits)
        self.assertIsNone(captured.owner)
        self.assertIsNone(captured.signer)
        self.assertEqual((), captured.rows)
        self.assertFalse(state.allowed_signers_path.exists())
        self.assertEqual(before, ledger._connection.total_changes)
        self.assertEqual(0, ledger._connection.execute("SELECT COUNT(*) FROM owner_key_history").fetchone()[0])

    def test_wrong_process_or_thread_never_uses_the_backend(self):
        with mock.patch.object(self.ledger, "_owner_generation_locked", side_effect=AssertionError("owner access")) as owner:
            with mock.patch("codex_agents.account_service.os.getpid", return_value=os.getpid() + 1):
                with self.assertRaisesRegex(AccountError, "account_wrong_owner"):
                    self.capture()
            errors = []

            def attempt():
                try:
                    self.capture()
                except Exception as error:
                    errors.append(error)

            thread = threading.Thread(target=attempt)
            thread.start()
            thread.join(2)
            self.assertFalse(thread.is_alive())
        owner.assert_not_called()
        self.assertEqual(1, len(errors))
        self.assertIs(type(errors[0]), AccountError)
        self.assertEqual("account_wrong_owner", errors[0].reason_code)


class RetainedAttestationClaimTests(unittest.TestCase):
    """Public deferred claim, actual signature workers, and collector maintenance."""

    def setUp(self):
        from tests import test_account_claim_jobs as claim_fixture
        self.fixture = claim_fixture.AccountClaimJobTests(
            'test_actual_deferred_claim_verifies_off_owner_and_uses_original_atomic_receipt')
        self.fixture.setUp()
        self.addCleanup(lambda: self.assertTrue(self.fixture.doCleanups()))
        self.addCleanup(self.fixture.tearDown)
        self.ledger, self.project = self.fixture.ledger, self.fixture.project

    @requirements('P9-1', 'P9-2', 'P9-3', 'P9-4', why_not_scenario=
                  'Canonical P9 public claim scenario with real signature workers and collector sweep cycles.')
    def test_public_claim_with_two_attestation_limit_keeps_cited_tied_history(self):
        self._exercise_retained_history(deferred=False)

    @requirements('P9-1', why_not_scenario=
                  'The same P9 public scenario through real deferred signature helpers; requires OS sandbox support.')
    def test_public_deferred_claim_uses_the_same_two_attestation_candidates(self):
        self._exercise_retained_history(deferred=True)

    def _exercise_retained_history(self, *, deferred):
        from codex_agents import learning_store
        from codex_agents.account_api import decode_account_response
        from codex_agents.learning_contracts import content_digest
        from codex_agents.claim_admission import admission_signature_rows

        fixture, ledger, project = self.fixture, self.ledger, self.project
        bridge = fixture.fixture.fixture.fixture
        key = bridge.owner_key
        fingerprint = fixture.fixture.identity['account_fingerprint']
        with ledger.repository(project) as repository:
            first = repository.records('billing_attestation')[0]
        second = attest_provider(ledger, project, key, 'codex', fingerprint, issued_at=2)
        latest = attest_provider(ledger, project, key, 'codex', fingerprint, issued_at=2,
                                 credits_spending_disabled=True)
        invalid = attest_provider(ledger, project, key, 'codex', fingerprint, issued_at=3)
        import json
        rate_limits_path = bridge.tools / 'codex-result.json'
        rate_limits = json.loads(rate_limits_path.read_text())
        rate_limits['rateLimits']['credits']['hasCredits'] = True
        rate_limits_path.write_text(json.dumps(rate_limits))
        identity = fixture.fixture.observe()[0]
        self.assertEqual(fixture.fixture.launch.identity_digest, content_digest(identity))
        witness = attest_provider(ledger, project, key, 'claude', 'b' * 64, issued_at=5)
        other = [attest_provider(ledger, project, key, 'codex', 'd' * 64, issued_at=i)
                 for i in range(1, 5)]
        connection = ledger._connection
        with ledger._held(), connection:
            connection.execute('UPDATE owner_attestations SET signature=? WHERE project_id=? AND subject_record_id=?',
                               (b'invalid-newer-signature', project, invalid['record_id']))
            for record in (first, second):
                connection.execute('INSERT INTO record_links VALUES(?,?,?,?)',
                                   (project, witness['record_id'], record['record_id'], 'cites'))
        views = fixture.views
        limits = SignatureCaptureLimits(2, 65_536)
        work = SQLReadLimits(100_000, 1000, MAX_SIGNATURE_CAPTURE_BYTES)
        # This is the attestation boundary, independent of the deferred job's
        # larger aggregate budget for identities, decisions and billing rows.
        with self.assertRaises(SignatureCaptureError):
            views.capture_signature_inputs(project, 'codex', limits, work)
        removed = []
        sweep = ledger.sweep_superseded_attestations

        def bounded_sweep():
            count = sweep(batch=2)
            removed.append(count)
            return count

        collector = learning_store.CollectorServer(ledger)

        class SweepClock:
            now = 0.0

            def wait(self, delay):
                self.now += delay
                return self.is_set()

            def is_set(self):
                return len(removed) >= 12

        clock = SweepClock()
        # Run the collector's actual scheduled loop. Only its clock/wait and
        # unrelated health reporting are substituted; no sockets are needed.
        with mock.patch.object(ledger, 'sweep_superseded_attestations', side_effect=bounded_sweep), \
                mock.patch.object(collector, '_sweeps_stop', clock), \
                mock.patch.object(learning_store.time, 'monotonic', side_effect=lambda: clock.now), \
                mock.patch.object(collector, '_run_health_pass'):
            collector._sweep_loop()
        self.assertGreaterEqual(clock.now, 12 * learning_store.WORKER_RESULT_SWEEP_SECONDS)
        captured = views.capture_signature_inputs(project, 'codex', limits, work)
        self.assertEqual({latest['record_id'], other[-1]['record_id']}, {row[0] for row in captured.rows})
        self.assertEqual(captured.rows, views.capture_signature_inputs(
            project, 'codex', SignatureCaptureLimits(2, captured.retained_bytes), work).rows)
        for quota in (SignatureCaptureLimits(1, 65_536), SignatureCaptureLimits(2, captured.retained_bytes - 1)):
            with self.subTest(quota=quota), mock.patch.object(
                    ledger, '_attestation_rows_locked', side_effect=AssertionError('body copy')):
                with self.assertRaises(SignatureCaptureError) as caught:
                    views.capture_signature_inputs(project, 'codex', quota, work)
                self.assertEqual('signature_capture_limit', caught.exception.reason_code)
        self.assertEqual(3, sum(removed))
        self.assertTrue(all(0 <= count <= 2 for count in removed))
        self.assertEqual(0, removed[-1])
        with ledger.repository(project) as repository:
            kept = {record['record_id']: record for record in repository.records('billing_attestation')}
            for record in (first, second, latest, invalid, witness, other[-1]):
                self.assertEqual({k: v for k, v in record.items() if not k.startswith('_')},
                                 {k: v for k, v in kept[record['record_id']].items() if not k.startswith('_')})
        for record in (first, second):
            self.assertIsNotNone(connection.execute(
                'SELECT signature FROM owner_attestations WHERE project_id=? AND subject_record_id=?',
                (project, record['record_id'])).fetchone())
        self.assertEqual(2, connection.execute('SELECT COUNT(*) FROM record_links WHERE project_id=?',
                                               (project,)).fetchone()[0])
        captured_admission = []
        original = views.capture_admission_inputs

        def capture_admission(*args, **kwargs):
            snapshot = original(*args, **kwargs)
            self.assertEqual(captured.rows, admission_signature_rows(snapshot))
            self.assertLessEqual(len(admission_signature_rows(snapshot)), limits.max_rows)
            captured_admission.append(snapshot)
            return snapshot

        from codex_agents import providers
        evaluator = mock.patch.object(providers, 'evaluate_launch', wraps=providers.evaluate_launch)
        launch_check = self.enterContext(evaluator)
        if deferred:
            with mock.patch.object(views, 'capture_admission_inputs', side_effect=capture_admission):
                ticket = fixture.begin()
                result = decode_account_response(fixture.pump(ticket), fixture.request())
        else:
            from codex_agents.admission_inputs import AdmissionCaptureLimits
            capture_admission(project, 'codex', views._claim_policy('codex'),
                              AdmissionCaptureLimits(128, 262_144), work)
            # The synchronous public reference service still performs real owner
            # signature verification. Enforce the two-attestation capture at its
            # preparation boundary as well as checking admission capture above.
            prepare = ledger._prepare_attestations

            def bounded_prepare(project_id, provider):
                inputs = views.capture_signature_inputs(project_id, provider, limits, work)
                self.assertEqual(captured.rows, inputs.rows)
                return prepare(project_id, provider)

            with mock.patch.object(ledger, '_prepare_attestations', side_effect=bounded_prepare):
                result = fixture.fixture.call()
        self.assertEqual('claimed', result['state'])
        self.assertTrue(captured_admission)
        self.assertEqual(1, launch_check.call_count)
        selected = launch_check.call_args.kwargs['attestations']
        applicable = [(record, digest) for record, digest in selected
                      if record['provider'] == 'codex' and record['account_fingerprint'] == fingerprint]
        self.assertEqual([(latest, content_digest(latest))], applicable)
        self.assertTrue(any(record['has_credits'] is True and record['paid_usage_usable'] is True
                            for record, _ in launch_check.call_args.kwargs['billing']))
