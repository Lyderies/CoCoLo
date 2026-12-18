from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT
from tests.learning_support import attest_provider, generate_test_owner_key, provider_fixture
from test_framework import requirements
from codex_agents import account_service, attestation_capture, learning_engine
from codex_agents.account_service import AccountOwnerViews
from codex_agents.admission_inputs import AdmissionCaptureLimits, AdmissionInputPolicy
from codex_agents.learning_engine import OwnerGrantAuthority
from codex_agents.learning_store import LearningLedger, LearningState, authorize_collector_runtime
from codex_agents.providers import parse_codex_rate_limits
from codex_agents.signature_inputs import SignatureCaptureLimits
from codex_agents.sql_read_budget import SQLReadLimits


# Exact lines observed with real OpenSSH 10.5p1, not substring fragments.
DETERMINISTIC_SIGNATURE_DIAGNOSTICS = (
    b"Couldn't parse signature: missing footer",
    b"Couldn't parse signature: missing header",
    b'sig_verify: sshsig_armor: invalid format',
    b'sshsig_dearmor: decode base64: invalid format',
    b"Couldn't verify signature: invalid format",
    b'sshsig_peek_hashalg: parse signature object: incomplete message',
    b"Couldn't verify signature: namespace does not match",
    b'Signature verification failed: incorrect signature',
)


class P9bAttestationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.state = LearningState(self.base / 'state')
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / 'cli.py')
        self.key, public = generate_test_owner_key(self.base)
        self.state.install_owner_public_key(public)
        self.ledger = LearningLedger(self.state)
        self.addCleanup(lambda: self.ledger.close())
        root = self.base / 'project'
        root.mkdir()
        self.project = self.ledger.register_project(root, now_ms=1)
        self.record = self.attest()

    def attest(self, *, issued_at=1, account='a', provider='codex'):
        return attest_provider(self.ledger, self.project, self.key, provider, account * 64,
                               issued_at=issued_at)

    def capture_ids(self, provider='codex'):
        captured = AccountOwnerViews(self.ledger).capture_signature_inputs(
            self.project, provider, SignatureCaptureLimits(64, 1_048_576),
            SQLReadLimits(100_000, 1000, 1_048_576))
        return {row[0] for row in captured.rows}

    def assert_unchecked_then_recovered(self, record):
        connection = self.ledger._connection
        self.assertIsNone(connection.execute('SELECT valid FROM temp.attestation_checks WHERE record_id=?',
                                             (record['record_id'],)).fetchone())
        self.assertIn(record['record_id'], self.capture_ids())
        self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
        self.assertEqual((1, 1), tuple(connection.execute(
            'SELECT valid,current FROM temp.attestation_checks WHERE record_id=?',
            (record['record_id'],)).fetchone()))
        self.assertIn(record['record_id'], self.capture_ids())

    @requirements('P9b-1', why_not_scenario='Real signed rows are swept with unsafe verifier metadata, then retried.')
    def test_unsafe_verifier_leaves_genuine_rows_unchecked_until_repaired(self):
        executable = learning_engine.SSH_KEYGEN_PATH
        lstat, is_symlink = Path.lstat, Path.is_symlink
        cases = [('executable-writable', executable, 'mode'),
                 ('executable-owner', executable, 'owner'),
                 ('executable-symlink', executable, 'symlink'),
                 ('parent-writable', executable.parent, 'mode'),
                 ('parent-owner', executable.parent, 'owner'),
                 ('parent-symlink', executable.parent, 'symlink')]
        for number, (name, target, problem) in enumerate(cases):
            with self.subTest(case=name):
                record = self.attest(account='012345'[number])
                def unsafe_stat(path, *args, **kwargs):
                    result = lstat(path, *args, **kwargs)
                    fields = list(result)
                    if path == target:
                        if problem == 'mode':
                            fields[0] |= stat.S_IWGRP | stat.S_IWOTH
                        elif problem == 'owner':
                            fields[4] = 12345
                    return os.stat_result(fields)
                def unsafe_symlink(path):
                    return (path == target and problem == 'symlink') or is_symlink(path)
                with mock.patch.object(Path, 'lstat', unsafe_stat), \
                        mock.patch.object(Path, 'is_symlink', unsafe_symlink):
                    self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
                self.assert_unchecked_then_recovered(record)

    @requirements('P9b-1', why_not_scenario='Exercise nonzero subprocess outcomes at the real maintenance boundary.')
    def test_failed_verifier_process_is_retryable_without_restart(self):
        outcomes = [(-9, b''), (137, b''), (1, b'internal error'),
                    (255, b'Cannot allocate memory\n'),
                    (255, b'Signature verification failed: incorrect signature\ninternal error\n')]
        for number, (returncode, stderr) in enumerate(outcomes):
            with self.subTest(returncode=returncode, stderr=stderr):
                record = self.attest(account='bcdef'[number])
                completed = subprocess.CompletedProcess(['ssh-keygen'], returncode, b'', stderr)
                with mock.patch.object(learning_engine.subprocess, 'run', return_value=completed):
                    self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
                self.assert_unchecked_then_recovered(record)

    @requirements('P9b-1', why_not_scenario='A real cryptographic mismatch must still cache a definitive negative.')
    def test_clean_signature_invalid_is_cached(self):
        other = self.attest(account='b')
        connection = self.ledger._connection
        connection.execute('UPDATE owner_attestations SET signature=(SELECT signature FROM owner_attestations '
                           'WHERE subject_record_id=?) WHERE subject_record_id=?',
                           (other['record_id'], self.record['record_id']))
        with mock.patch.object(learning_engine.subprocess, 'run', wraps=subprocess.run) as run:
            self.ledger.sweep_superseded_attestations(batch=100)
            calls = run.call_count
            self.assertEqual(2, calls)
            self.ledger.sweep_superseded_attestations(batch=100)
            self.assertEqual(calls, run.call_count)
        self.assertEqual((0, 1), tuple(connection.execute(
            'SELECT valid,current FROM temp.attestation_checks WHERE record_id=?',
            (self.record['record_id'],)).fetchone()))
        self.assertEqual({other['record_id']}, self.capture_ids())

    def assert_invalid_cached_once(self):
        with mock.patch.object(learning_engine.subprocess, 'run', wraps=subprocess.run) as run:
            self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
            self.assertEqual(1, run.call_count)
            self.assertEqual((0, 1), tuple(self.ledger._connection.execute(
                'SELECT valid,current FROM temp.attestation_checks WHERE record_id=?',
                (self.record['record_id'],)).fetchone()))
            self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
            self.assertEqual(1, run.call_count)
        self.assertNotIn(self.record['record_id'], self.capture_ids())

    @requirements('P9b-1', why_not_scenario='Rotate a real owner key and verify the previous key signature with real ssh-keygen.')
    def test_previous_owner_key_signature_is_cached_invalid_without_reverification(self):
        replacement = self.base / 'replacement'
        replacement.mkdir()
        _, public = generate_test_owner_key(replacement)
        self.ledger.replace_owner_key(public, now_ms=42)
        self.assert_invalid_cached_once()

    @requirements('P9b-1', why_not_scenario='Truncate a real SSH signature and exercise the actual parser and maintenance cache.')
    def test_truncated_signature_is_cached_invalid_without_reverification(self):
        connection = self.ledger._connection
        signature = connection.execute('SELECT signature FROM owner_attestations WHERE subject_record_id=?',
                                       (self.record['record_id'],)).fetchone()[0]
        connection.execute('UPDATE owner_attestations SET signature=? WHERE subject_record_id=?',
                           (signature[:len(signature) // 2], self.record['record_id']))
        self.assert_invalid_cached_once()

    @requirements('P9b-1', why_not_scenario='Sign the real record in the wrong namespace and exercise the maintenance cache.')
    def test_wrong_namespace_signature_is_cached_invalid_without_reverification(self):
        payload = OwnerGrantAuthority.owner_record_payload(self.project, self.record)
        completed = subprocess.run(
            [str(learning_engine.SSH_KEYGEN_PATH), '-Y', 'sign', '-f', str(self.key),
             '-n', 'wrong-namespace'], input=payload, capture_output=True, check=True)
        self.ledger._connection.execute(
            'UPDATE owner_attestations SET signature=? WHERE subject_record_id=?',
            (completed.stdout, self.record['record_id']))
        self.assert_invalid_cached_once()

    @requirements('P9b-1', why_not_scenario='Pin exact observed diagnostics independently of the installed OpenSSH version.')
    def test_deterministic_malformed_signature_diagnostics_are_definitive(self):
        authority = OwnerGrantAuthority(self.state.allowed_signers_path, raise_verifier_failures=True)
        for diagnostic in DETERMINISTIC_SIGNATURE_DIAGNOSTICS:
            for terminator in (b'', b'\n', b'\r\n'):
                with self.subTest(diagnostic=diagnostic, terminator=terminator):
                    completed = subprocess.CompletedProcess(['ssh-keygen'], 255,
                        b'Could not verify signature.' + terminator, diagnostic + terminator)
                    with mock.patch.object(learning_engine.subprocess, 'run', return_value=completed):
                        self.assertFalse(authority.verify_owner_record(self.project, self.record, b'bad-signature'))
        completed = subprocess.CompletedProcess(['ssh-keygen'], 255, b'Could not verify signature.\n',
            b'\r\n'.join(DETERMINISTIC_SIGNATURE_DIAGNOSTICS) + b'\r\n')
        with mock.patch.object(learning_engine.subprocess, 'run', return_value=completed):
            self.assertFalse(authority.verify_owner_record(self.project, self.record, b'bad-signature'))

    @requirements('P9b-1', why_not_scenario='Exact stdout and every stderr line are required for a definitive invalid verdict.')
    def test_rejection_requires_exact_stdout_and_only_allowlisted_stderr_lines(self):
        authority = OwnerGrantAuthority(self.state.allowed_signers_path, raise_verifier_failures=True)
        rejection = b'Could not verify signature.\n'
        outcomes = [(stdout, diagnostic + b'\n')
                    for diagnostic in DETERMINISTIC_SIGNATURE_DIAGNOSTICS
                    for stdout in (b'', b' Could not verify signature.\n', rejection + b'extra\n',
                                   rejection + b'\n')]
        outcomes += [(rejection, diagnostic)
                     for diagnostic in (b"Couldn't parse signature: invalid format\n",
                         b'invalid format\n', b"Couldn't verify signature: invalid format extra\n",
                         b"couldn't verify signature: invalid format\n",
                         b" Couldn't verify signature: invalid format\n",
                         b"Couldn't verify signature: invalid format\n\n")]
        for stdout, stderr in outcomes:
            with self.subTest(stdout=stdout, stderr=stderr):
                completed = subprocess.CompletedProcess(['ssh-keygen'], 255, stdout, stderr)
                with mock.patch.object(learning_engine.subprocess, 'run', return_value=completed):
                    with self.assertRaises(OSError):
                        authority.verify_owner_record(self.project, self.record, b'bad-signature')

    @requirements('P9b-1', why_not_scenario='Transient and unknown stderr must leave real signed rows unchecked until an unmocked retry.')
    def test_unallowlisted_stderr_is_not_cached_and_recovers_without_restart(self):
        diagnostics = (b'memory allocation failed', b'libcrypto error: x', b'error in libcrypto',
                       b'Unable to open allowed keys file F: Too many open files',
                       b'Unable to open allowed keys file F: Input/output error',
                       b"Couldn't read signature file: Input/output error", b'unknown extra line')
        for number, diagnostic in enumerate(diagnostics):
            for mixed in (False, True):
                with self.subTest(diagnostic=diagnostic, mixed=mixed):
                    record = self.attest(account='0123456789bcdef'[2 * number + int(mixed)])
                    stderr = ((DETERMINISTIC_SIGNATURE_DIAGNOSTICS[0] + b'\n') if mixed else b'')
                    completed = subprocess.CompletedProcess(['ssh-keygen'], 255,
                        b'Could not verify signature.\n', stderr + diagnostic + b'\n')
                    with mock.patch.object(learning_engine.subprocess, 'run', return_value=completed):
                        self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
                        self.assertIsNone(self.ledger._connection.execute(
                            'SELECT valid FROM temp.attestation_checks WHERE record_id=?',
                            (record['record_id'],)).fetchone())
                    self.assert_unchecked_then_recovered(record)

    @requirements('P9b-1', why_not_scenario='Infrastructure diagnostics override rejection text; ambiguous results remain unchecked and retryable.')
    def test_infrastructure_and_ambiguous_results_raise_and_leave_rows_unchecked(self):
        authority = OwnerGrantAuthority(self.state.allowed_signers_path, raise_verifier_failures=True)
        rejection = b'Could not verify signature.\n'
        infrastructure = [b'Cannot open signer', b'No such file or directory', b'Permission denied',
                          b'Cannot allocate memory', b'Out of memory', b'Internal error', b'Killed by signal 9']
        outcomes = [subprocess.CompletedProcess(['ssh-keygen'], 255, rejection,
                    b"Couldn't parse signature: invalid format\n" + diagnostic) for diagnostic in infrastructure]
        outcomes += [subprocess.CompletedProcess(['ssh-keygen'], code, rejection, b'invalid format')
                     for code in (-15, -9, 1, 2, 137)]
        outcomes += [subprocess.CompletedProcess(['ssh-keygen'], 255, stdout, b'unknown diagnostic')
                     for stdout in (b'', b' Could not verify signature.\n', rejection + b'extra\n')]
        outcomes.append(subprocess.TimeoutExpired(['ssh-keygen'], 5))
        for outcome in outcomes:
            with self.subTest(outcome=outcome):
                patch = ({'side_effect': outcome} if isinstance(outcome, Exception)
                         else {'return_value': outcome})
                with mock.patch.object(learning_engine.subprocess, 'run', **patch):
                    with self.assertRaises((OSError, subprocess.SubprocessError)):
                        authority.verify_owner_record(self.project, self.record, b'bad-signature')
                    self.assertEqual(0, self.ledger.sweep_superseded_attestations(batch=100))
                self.assertIsNone(self.ledger._connection.execute(
                    'SELECT valid FROM temp.attestation_checks WHERE record_id=?',
                    (self.record['record_id'],)).fetchone())
                self.assertIn(self.record['record_id'], self.capture_ids())
        self.assert_unchecked_then_recovered(self.record)

    @requirements('P9b-2', why_not_scenario='Inspect the actual admission union plan and count rows entering its final sort on overflowing history.')
    def test_admission_union_uses_indexes_and_bounds_rows_before_final_sort(self):
        connection = self.ledger._connection
        original = dict(connection.execute('SELECT * FROM records WHERE record_id=?',
                                           (self.record['record_id'],)).fetchone())
        # Interleave both union branches with unrelated records so the bounded
        # result must retain the exact rowid prefix across branch boundaries.
        connection.executemany('INSERT INTO records(' + ','.join(original) + ') VALUES(' +
                               ','.join('?' for _ in original) + ')',
            [tuple(dict(original, record_id='union-' + str(i),
                        record_type=('billing_attestation', 'provider_identity', 'event')[i % 3],
                        source_sequence=i + 2).values()) for i in range(3000)])
        scope = {'p': self.project, 'provider': 'codex', 'a': 1, 'limit': 3}
        # An always-true predicate counts every union row reaching the final
        # joins/sort. A SELECT expression would only count top-N insertions.
        query = 'SELECT r.rowid,a.signature' + account_service._ADMISSION_INPUT_JOIN.replace(
            'WHERE r.rowid=c.record_rowid',
            'WHERE r.rowid=c.record_rowid AND p9b_sort_input(c.record_rowid)')
        sort_inputs = []
        connection.create_function('p9b_sort_input', 1, lambda rowid: sort_inputs.append(rowid) or rowid)
        self.addCleanup(lambda: connection.create_function('p9b_sort_input', 1, None))
        plan = [row[3] for row in connection.execute('EXPLAIN QUERY PLAN ' + query, scope)]
        self.assertTrue(any(detail.startswith('SEARCH ') and 'capture_candidates USING' in detail
                            for detail in plan), plan)
        # U3: the non-attestation evidence branch seeks its windows through the
        # record type/time index (was the record type/project index).
        self.assertTrue(any(detail.startswith('SEARCH records USING') and 'records_type_observed' in detail
                            for detail in plan), plan)
        self.assertFalse(any(detail.startswith('SCAN r') or detail.startswith('SCAN records')
                             for detail in plan), plan)
        # Count predicate evaluations before SQLite's final ORDER BY/LIMIT
        # discards overflow.
        rows = connection.execute(query, scope).fetchall()
        expected = connection.execute("SELECT rowid FROM records WHERE project_id=? AND record_type IN "
            "('billing_attestation','provider_identity') ORDER BY rowid LIMIT ?",
            (self.project, scope['limit'])).fetchall()
        self.assertEqual([row[0] for row in expected], [row[0] for row in rows])
        self.assertGreaterEqual(len(sort_inputs), scope['limit'])
        self.assertLessEqual(len(sort_inputs), 2 * scope['limit'])

    @requirements('P9b-2', why_not_scenario='Measure the actual per-open TEMP rebuild at SQLite VM instruction granularity.')
    def test_candidate_count_and_open_rebuild_ignore_non_attestation_history(self):
        def reopen():
            self.ledger.close()
            steps = []
            initialize = attestation_capture.initialize
            def measured(connection):
                connection.set_progress_handler(lambda: steps.append(1) or 0, 1)
                try:
                    initialize(connection)
                finally:
                    connection.set_progress_handler(None, 0)
            with mock.patch.object(attestation_capture, 'initialize', side_effect=measured):
                self.ledger = LearningLedger(self.state)
            count = self.ledger._connection.execute('SELECT COUNT(*) FROM temp.capture_candidates').fetchone()[0]
            self.assertEqual(2, count)
            return len(steps)
        before = reopen()
        connection = self.ledger._connection
        original = dict(connection.execute('SELECT * FROM records WHERE record_id=?',
                                           (self.record['record_id'],)).fetchone())
        connection.executemany('INSERT INTO records(' + ','.join(original) + ') VALUES(' +
                               ','.join('?' for _ in original) + ')',
                               [tuple(dict(original, record_id='history-' + str(i),
                                           record_type=('event' if i % 2 else 'candidate'),
                                           source_sequence=i + 2).values()) for i in range(10000)])
        inserted_count = connection.execute('SELECT COUNT(*) FROM temp.capture_candidates').fetchone()[0]
        after = reopen()
        self.assertEqual(2, inserted_count)
        self.assertLessEqual(abs(after - before), 100, (before, after))
        self.assertEqual({self.record['record_id']}, self.capture_ids())

    @requirements('P9b-2', why_not_scenario='Record-type transitions must maintain attestation-only membership atomically.')
    def test_candidate_membership_tracks_record_type_changes(self):
        connection = self.ledger._connection
        for checked in (False, True):
            with self.subTest(checked=checked):
                if checked:
                    self.ledger.sweep_superseded_attestations(batch=100)
                connection.execute("UPDATE records SET record_type='event'")
                self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM temp.capture_candidates').fetchone()[0])
                connection.execute("UPDATE records SET record_type='billing_attestation'")
                self.assertIn(self.record['record_id'], self.capture_ids())

    @requirements('P9b-2', why_not_scenario='Public admission retains non-attestation evidence while excluding unrelated events.')
    def test_admission_keeps_other_evidence_outside_candidate_table(self):
        now = 10_000_000_000
        observations = parse_codex_rate_limits(json.loads(provider_fixture('codex-rate-limits.json')),
            digest_key=self.state.digest_key(), observed_at_ms=now,
            client=('/usr/bin/fixture-codex', 'f' * 64), client_version='0.164.0')
        self.ledger._store_provider_observations(self.project, observations, timestamp=now)
        with mock.patch.object(self.ledger, '_clock_ms', return_value=now):
            captured = AccountOwnerViews(self.ledger).capture_admission_inputs(self.project, 'codex',
                AdmissionInputPolicy('0.164.0', '0.164.1', 60), AdmissionCaptureLimits(64, 1_048_576),
                SQLReadLimits(100_000, 1000, 1_048_576))
        self.assertEqual({'billing_attestation', 'provider_identity', 'provider_billing', 'provider_headroom'},
                         {row[4] for row in captured.rows})
        self.assertEqual({'billing_attestation'}, {row[0] for row in self.ledger._connection.execute(
            'SELECT DISTINCT record_type FROM temp.capture_candidates')})

    def admission_in_flight(self):
        """An admission capture a signature job holds (an open's or a billing probe's), and the open's final check of it."""
        from types import SimpleNamespace
        from codex_agents import account_original_open
        from codex_agents.signature_job_intake import SignatureIntakeLimits, SignatureJobIntake
        intake = SignatureJobIntake(AccountOwnerViews(self.ledger), SignatureIntakeLimits(2, 4, 512, 262_144, 2))
        work = SQLReadLimits(100_000, 1000, 1_048_576)
        handle = intake.capture_admission(self.project, 'codex', work)
        snapshot = intake._jobs[handle].admission
        request = SimpleNamespace(project_id=self.project, opened_at_ms=0, observation_deadline_at_ms=1 << 62,
                                  execution=SimpleNamespace(model='gpt-6.1-sol', worker_expires_at_ms=None))

        def final_check():
            with self.ledger._account_transaction():
                return account_original_open._fresh_admission(self.ledger, request, intake, snapshot, work)
        return intake, handle, final_check

    @requirements('P9b-3', why_not_scenario='D1655: maintenance supersession must not change the inputs of an open or probe in flight.')
    def test_supersession_waits_for_an_in_flight_admission_and_resumes_when_idle(self):
        newest = self.attest(issued_at=2)  # supersedes self.record (same account) once both are verified
        intake, handle, final_check = self.admission_in_flight()
        self.assertEqual({self.record['record_id'], newest['record_id']}, self.capture_ids())
        final_check()
        self.ledger.sweep_superseded_attestations(batch=100)  # collector maintenance, while the capture is held
        final_check()  # the open's own final comparison still accepts what it judged
        self.assertEqual({self.record['record_id'], newest['record_id']}, self.capture_ids())
        self.assertEqual('released', intake.cancel(handle))
        self.ledger.sweep_superseded_attestations(batch=100)  # idle: the supersession is published as before
        self.assertEqual({newest['record_id']}, self.capture_ids())

    @requirements('P9b-3', why_not_scenario='D1655 negative control: a genuinely changed input is still refused.')
    def test_a_genuinely_changed_input_is_still_refused_while_supersession_waits(self):
        from codex_agents import claim_admission
        from codex_agents.account_open_contracts import OpenError
        older = self.attest(issued_at=2)
        intake, handle, final_check = self.admission_in_flight()
        final_check()
        newest = self.attest(issued_at=3)  # another writer: a new attestation after the capture
        self.ledger.sweep_superseded_attestations(batch=100)
        # The deferral did not publish: every superseded row is still captured, so it cannot hide the new row.
        self.assertEqual({self.record['record_id'], older['record_id'], newest['record_id']}, self.capture_ids())
        answers, real = [], claim_admission.same_admission_inputs

        def spy(expected, current):
            answers.append(real(expected, current))
            return answers[-1]
        with mock.patch.object(claim_admission, 'same_admission_inputs', side_effect=spy):
            with self.assertRaisesRegex(OpenError, '^open_preparation_stale$'):
                final_check()
        # The refusal is the freshness comparison's own answer (freshness is neither disabled nor bypassed).
        self.assertEqual([False], answers)
        self.assertEqual('released', intake.cancel(handle))
        self.ledger.sweep_superseded_attestations(batch=100)
        self.assertEqual({newest['record_id']}, self.capture_ids())  # only the newest survives once idle

    @requirements('P9b-3', why_not_scenario='D1657: the open path keeps its capture job held through its own freshness comparison.')
    def test_the_open_comparison_runs_while_its_job_is_still_held(self):
        from codex_agents import account_original_open
        intake, handle, final_check = self.admission_in_flight()
        seen = []
        real = account_original_open._fresh_admission
        def spy(*args, **kwargs):
            seen.append(intake.jobs_held())
            return real(*args, **kwargs)
        with mock.patch.object(account_original_open, '_fresh_admission', side_effect=spy):
            final_check()
        self.assertEqual([True], seen)
        self.assertTrue(intake.jobs_held())  # still held after it: the owner discards only after the open finishes

    @requirements('P9b-3', why_not_scenario='D1657 round 2: a held job defers supersession only up to a bounded age.')
    def test_deferral_is_bounded_and_publishing_past_the_cap_fails_the_held_admission_closed(self):
        from codex_agents import claim_admission
        from codex_agents.account_open_contracts import OpenError
        older = self.attest(issued_at=2)
        newest = self.attest(issued_at=3)
        intake, handle, final_check = self.admission_in_flight()
        everything = {self.record['record_id'], older['record_id'], newest['record_id']}
        cap, clock = attestation_capture.SUPERSESSION_DEFER_MAX_NS, [10 * 10**9]
        with mock.patch.object(attestation_capture, '_now_ns', side_effect=lambda: clock[0]):
            self.ledger.sweep_superseded_attestations(batch=100)  # first deferral starts the window
            self.assertEqual(clock[0], self.ledger._supersession_deferred_since_ns)
            clock[0] += cap - 1
            self.ledger.sweep_superseded_attestations(batch=100)  # within the cap: still deferred
            self.assertEqual(everything, self.capture_ids())
            clock[0] += 1
            self.ledger.sweep_superseded_attestations(batch=100)  # at the cap: published although the job is held
        self.assertTrue(intake.jobs_held())
        self.assertEqual({newest['record_id']}, self.capture_ids())
        self.assertIsNone(self.ledger._supersession_deferred_since_ns)  # a new window starts at the next deferral
        answers, real = [], claim_admission.same_admission_inputs

        def spy(expected, current):
            answers.append(real(expected, current))
            return answers[-1]
        with mock.patch.object(claim_admission, 'same_admission_inputs', side_effect=spy):
            with self.assertRaisesRegex(OpenError, '^open_preparation_stale$'):
                final_check()  # fail closed: the held capture no longer matches, never admitted with stale inputs
        self.assertEqual([False], answers)

    @requirements('P9b-3', why_not_scenario='D1657 round 2: the deferral window resets once nothing is held.')
    def test_deferral_window_resets_when_the_job_is_released(self):
        self.attest(issued_at=2)
        intake, handle, final_check = self.admission_in_flight()
        with mock.patch.object(attestation_capture, '_now_ns', return_value=5):
            self.ledger.sweep_superseded_attestations(batch=100)
            self.assertEqual(5, self.ledger._supersession_deferred_since_ns)
            self.assertEqual('released', intake.cancel(handle))
            self.ledger.sweep_superseded_attestations(batch=100)
        self.assertIsNone(self.ledger._supersession_deferred_since_ns)

    @requirements('P9b-3', why_not_scenario='D1657 round 2: one intake per ledger, so the sweep consults the only one.')
    def test_a_second_intake_on_the_same_ledger_is_refused_and_the_first_stays_consulted(self):
        from codex_agents.signature_job_intake import SignatureIntakeLimits, SignatureJobError, SignatureJobIntake
        intake, handle, final_check = self.admission_in_flight()
        with self.assertRaises(SignatureJobError) as raised:
            SignatureJobIntake(AccountOwnerViews(self.ledger), SignatureIntakeLimits(2, 4, 512, 262_144, 2))
        self.assertEqual('signature_job_unavailable', raised.exception.reason_code)
        self.assertIs(intake, self.ledger._signature_job_intake)
        self.assertTrue(self.ledger._signature_job_intake.jobs_held())

    @requirements('P9b-3', why_not_scenario='D1657 round 2: jobs_held reads copies, so owner-thread mutation cannot break it.')
    def test_jobs_held_is_safe_while_the_owner_thread_reserves_and_releases(self):
        import threading
        intake, handle, final_check = self.admission_in_flight()
        stop, errors = threading.Event(), []

        def churn():
            try:
                while not stop.is_set():
                    other = intake._reserve(self.project, 'codex')
                    intake._release(other)
            except BaseException as error:  # pragma: no cover
                errors.append(error)
        worker = threading.Thread(target=churn)
        worker.start()
        try:
            for _ in range(3000):
                self.assertTrue(intake.jobs_held())
        finally:
            stop.set()
            worker.join()
        self.assertEqual([], errors)

    @requirements('P9b-3', why_not_scenario='D1657: a job whose worker result expired is no longer an open or probe in flight.')
    def test_an_expired_or_cancelled_job_does_not_hold_supersession_back(self):
        from types import SimpleNamespace
        from codex_agents.signature_worker_pool import SignatureWorkerResult
        newest = self.attest(issued_at=2)
        intake, handle, final_check = self.admission_in_flight()
        job = intake._jobs[handle]
        job.state = 'returned'
        expired = SignatureWorkerResult('signature_execution_expired', (), None, 0, False)
        intake._signature_worker_pool = SimpleNamespace(_returned={handle: expired})
        self.addCleanup(lambda: delattr(intake, '_signature_worker_pool'))
        self.assertFalse(intake.jobs_held())
        self.ledger.sweep_superseded_attestations(batch=100)
        self.assertEqual({newest['record_id']}, self.capture_ids())
        # A completed returned job is still held.
        intake._signature_worker_pool = SimpleNamespace(_returned={handle: SignatureWorkerResult(
            'signature_execution_completed', (), None, 0, False)})
        self.assertTrue(intake.jobs_held())
        job.cancel_requested = True  # a cancelled job's capture is never compared again
        self.assertFalse(intake.jobs_held())
        job.cancel_requested = False

    @requirements('P9b-3', why_not_scenario='D1657: no silent fallback when the intake attribute is missing.')
    def test_sweep_does_not_guess_when_the_intake_hook_is_missing(self):
        self.attest(issued_at=2)
        self.assertIsNone(self.ledger._signature_job_intake)  # a declared default, not an absent attribute
        broken = type('Broken', (), {'jobs_held': lambda self: (_ for _ in ()).throw(RuntimeError('boom'))})()
        self.ledger._signature_job_intake = broken
        self.addCleanup(lambda: setattr(self.ledger, '_signature_job_intake', None))
        with self.assertRaisesRegex(RuntimeError, 'boom'):  # the guard is called directly, never skipped
            self.ledger.sweep_superseded_attestations(batch=100)

    @requirements('P9b-3', why_not_scenario='Both SQL deletion and public expiry restore the surviving account/provider predecessor.')
    def test_deleting_newest_restores_predecessor_for_every_record_delete_path(self):
        for number, path in enumerate(('sql', 'sql-without-foreign-keys', 'expiry', 'expiry-report')):
            with self.subTest(path=path):
                older = self.attest(account='bcde'[number])
                newest = self.attest(account='bcde'[number], issued_at=2)
                connection = self.ledger._connection
                # Retain the predecessor without linking its lifetime to newest.
                connection.execute('INSERT INTO stored_files VALUES(?,?,?,?,?,?,?)',
                    (self.project, 'keep-' + str(number), 'artifact', 'keep-' + str(number),
                     'd', older['record_id'], None))
                self.ledger.sweep_superseded_attestations(batch=100)
                self.assertNotIn(older['record_id'], self.capture_ids())
                self.assertIn(newest['record_id'], self.capture_ids())
                with mock.patch.object(OwnerGrantAuthority, 'verify_owner_record',
                                       side_effect=AssertionError('deletion must reuse exact checks')):
                    if path.startswith('sql'):
                        if path == 'sql-without-foreign-keys':
                            connection.execute('PRAGMA foreign_keys=OFF')
                        try:
                            connection.execute('DELETE FROM records WHERE record_id=?', (newest['record_id'],))
                        finally:
                            connection.execute('PRAGMA foreign_keys=ON')
                    else:
                        connection.execute('UPDATE records SET expires_at_ms=2 WHERE record_id=?',
                                           (newest['record_id'],))
                        removed = (self.ledger.expire(self.project, now_ms=3) if path == 'expiry' else
                                   self.ledger.expire_report(self.project, now_ms=3)['removed'])
                        self.assertEqual(1, removed)
                    self.assertIn(older['record_id'], self.capture_ids())
                    self.assertNotIn(newest['record_id'], self.capture_ids())
                    self.assertEqual({self.record['record_id']} | {
                        row[0] for row in connection.execute(
                            "SELECT record_id FROM records WHERE record_type='billing_attestation'")},
                        self.capture_ids())
