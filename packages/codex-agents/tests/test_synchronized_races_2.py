"""Part 2 of the 0.8.76 split of test_synchronized_races.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_synchronized_races.py."""
from __future__ import annotations

from collections import Counter
from itertools import count
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT
from tests import test_account_launch_claims as launch_fixtures
from tests import test_account_terminal_delivery as terminal_fixtures
from tests.learning_support import generate_test_owner_key, result
from codex_agents.account_claim_contracts import ClaimError
from codex_agents.claim_storage import capture_storage_evidence
from codex_agents.learning_contracts import canonical_json
from codex_agents.learning_store import COLLECTOR_RUNTIME_DIGEST, LearningLedger, LearningState, LedgerError, StateError
from codex_agents.terminal_delivery import capture_terminal_evidence, verify_terminal_receipt
from tests.test_synchronized_races import (  # noqa: E402
    OWNER_KEY_PROCESS,
    raised,
    returned,
    together,
)


class OwnerKeyConfigurationRaceTests(unittest.TestCase):
    """Two first-time configurations of the owner public key for one state root, at once.

    The documented rule (`LearningState.install_owner_public_key`): only the first key is
    installed; the same key may be put back; another key is refused with a StateError.
    """

    THREAD_ROUNDS = 30
    PROCESS_ROUNDS = 60

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.base = Path(cls.temporary.name)
        cls.publics, cls.key_files = [], []
        for number in range(2):
            folder = cls.base / f"key-{number}"
            folder.mkdir()
            private_key, public_key = generate_test_owner_key(folder)
            cls.publics.append(public_key)
            cls.key_files.append(private_key.with_suffix(".pub"))
        cls.lines = [LearningState._owner_signer_content(public_key) for public_key in cls.publics]
        cls.sequence = count(1)

    def fresh_root(self):
        root = self.base / f"state-{next(self.sequence)}"
        LearningState(root)  # The empty, unconfigured root both requests find.
        return root

    def threads(self, keys):
        root = self.fresh_root()
        states = [LearningState(root) for _ in keys]
        raced = together(self, [
            lambda state=state, key=key: state.install_owner_public_key(self.publics[key])
            for state, key in zip(states, keys, strict=True)
        ])
        told = []
        for kind, value in raced:
            if kind == "returned":
                self.assertEqual(states[0].allowed_signers_path, value)
                told.append("installed")
            else:
                told.append("refused" if isinstance(value, StateError) else "filesystem:" + type(value).__name__)
        return root, told

    def processes(self, keys):
        root = self.fresh_root()
        started = [subprocess.Popen(
            [sys.executable, "-I", "-B", "-S", "-c",
             f"import sys;sys.path.insert(0,{str(ORCHESTRATION_ROOT)!r});" + OWNER_KEY_PROCESS,
             str(root), str(self.key_files[key])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for key in keys]
        try:
            for process in started:
                self.assertTrue(select.select([process.stdout], [], [], 20)[0], "fixture process did not start")
                self.assertEqual("ready", process.stdout.readline().strip())
            for process in started:
                process.stdin.write("go\n")
            for process in started:
                process.stdin.flush()
            told = []
            for process in started:
                output, errors = process.communicate(timeout=20)
                self.assertEqual(0, process.returncode, errors)
                told.append(output.strip())
            return root, told
        finally:
            for process in started:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)

    def final_state(self, root, keys, told):
        """What is wrong with one finished round, as short fixed labels; empty when consistent."""
        wrong = []
        state = LearningState(root)
        in_force = state.allowed_signers_path.read_bytes()
        holders = sorted({key for key in keys if self.lines[key] == in_force})
        if len(holders) != 1:
            wrong.append("signer file is not exactly one of the racing keys")
        if 0o600 != state.allowed_signers_path.stat().st_mode & 0o777:
            wrong.append("signer file is not owner-only")
        if [path.name for path in root.iterdir() if path.name.startswith(".owner-allowed-signers")]:
            wrong.append("a temporary signer file was left behind")
        winners = [key for key, answer in zip(keys, told, strict=True) if answer == "installed"]
        if not winners:
            wrong.append("no caller was told its key was installed")
        if any(self.lines[key] != in_force for key in winners):
            wrong.append("a caller was told its key was installed while another key is in force")
        if len(set(winners)) > 1:
            wrong.append("callers with different keys were both told their key was installed")
        ledger = LearningLedger(state)
        try:
            history = [(bytes(row[0]), row[1]) for row in ledger._connection.execute(
                "SELECT signer_line,reason FROM owner_key_history ORDER BY sequence")]
        finally:
            ledger.close()
        if history != [(in_force, "enrolled")]:
            wrong.append("the ledger did not record exactly the key in force as the one enrolled key")
        if state.owner_key_report()["state"] != "ok":
            wrong.append("the owner key report is not ok")
        # After the race the documented sequential rule holds for every racing key.
        for key in sorted(set(keys)):
            try:
                state.install_owner_public_key(self.publics[key])
                again = "installed"
            except StateError:
                again = "refused"
            if again != ("installed" if self.lines[key] == in_force else "refused"):
                wrong.append("a later configuration did not follow the first-key rule")
        if state.allowed_signers_path.read_bytes() != in_force:
            wrong.append("a later configuration changed the key in force")
        return wrong

    def assert_consistent(self, racing, keys, rounds):
        seen, answers = Counter(), Counter()
        for _ in range(rounds):
            root, told = racing(keys)
            answers[tuple(sorted(told))] += 1
            seen.update(self.final_state(root, keys, told))
        self.assertEqual({}, dict(seen), f"inconsistent rounds out of {rounds}; answers seen: {dict(answers)}")

    def test_a_file_left_by_an_interrupted_configuration_is_removed_by_the_next_one(self):
        root = self.fresh_root()
        state = LearningState(root)
        for name in (".owner-allowed-signers.tmp", ".owner-allowed-signers.0123456789abcdef.tmp"):
            (root / name).write_bytes(self.lines[1])  # Another key's line, never the signer file.
        with mock.patch("codex_agents.learning_store.os.replace", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            state.install_owner_public_key(self.publics[0])
        self.assertEqual([], sorted(path.name for path in root.glob(".owner-allowed-signers*")))
        self.assertEqual(b"", state.allowed_signers_path.read_bytes())
        self.assertEqual(state.allowed_signers_path, state.install_owner_public_key(self.publics[0]))
        self.assertEqual(self.lines[0], state.allowed_signers_path.read_bytes())

    def test_two_different_keys_configured_at_once_leave_the_one_key_whose_caller_was_told_it_won(self):
        self.assert_consistent(self.threads, (0, 1), self.THREAD_ROUNDS)

    def test_the_same_key_configured_twice_at_once_is_in_force_once_and_recorded_once(self):
        self.assert_consistent(self.threads, (0, 0), self.THREAD_ROUNDS)

    def test_two_processes_configuring_different_keys_at_once_leave_the_one_key_whose_caller_was_told_it_won(self):
        self.assert_consistent(self.processes, (0, 1), self.PROCESS_ROUNDS)

    def test_the_caller_that_loses_a_configuration_race_gets_the_answer_a_later_caller_would(self):
        # After a first key is installed the function has two answers: the signer path for
        # the same key, a StateError for another. A caller that raced gets one of them too.
        for keys, expected in (((0, 0), ("installed", "installed")), ((0, 1), ("installed", "refused"))):
            with self.subTest(keys=keys):
                answers = Counter()
                for _ in range(self.THREAD_ROUNDS):
                    answers[tuple(sorted(self.threads(keys)[1]))] += 1
                self.assertEqual({expected: self.THREAD_ROUNDS}, dict(answers))


class DuplicateBridgedTerminalRaceTests(unittest.TestCase):
    """A bridged child's returned result bound to its run twice at once."""

    ROUNDS = 3

    def test_a_dispatched_childs_result_recorded_twice_at_once_is_bound_exactly_once(self):
        for number in range(self.ROUNDS):
            with self.subTest(round=number):
                case = launch_fixtures.AccountLaunchClaimsTests("test_concurrent_same_run_claims_consume_exactly_once")
                case.setUp()
                try:
                    claimed = case.claim()

                    def record(case=case, claimed=claimed):
                        return case.ledger.record_dispatch_result(
                            case.project, run_handle=case.arguments["run_handle"], bridge_run_id=claimed["bridge_run_id"],
                            result=result(), fenced=False, reviewed=True, terminal_state=None)

                    with mock.patch.object(case.ledger, "_clock_ms", return_value=case.stamp):
                        raced = together(self, [record, record])
                    self.assertEqual(1, len(returned(raced)), raced)
                    self.assertEqual([LedgerError], [type(error) for error in raised(raced)], raced)
                    self.assertIn("already recorded", str(raised(raced)[0]))
                    self.assertEqual(claimed["bridge_run_id"], returned(raced)[0]["bridge_run_id"])
                    with case.ledger.repository(case.project) as repository:
                        recorded = repository.records("dispatch_result")
                    self.assertEqual(1, len(recorded))
                    rows = [tuple(row) for row in case.ledger._connection.execute(
                        "SELECT bridge_run_id,terminal_record_id FROM capacity_completions")]
                    self.assertEqual([(claimed["bridge_run_id"], recorded[0]["record_id"])], rows)
                    self.assertFalse(case.ledger._connection.in_transaction)
                finally:
                    case.tearDown()
                    self.assertTrue(case.doCleanups())


class AccountTerminalAcceptanceRaceTests(unittest.TestCase):
    """One project terminal submitted to the account ledger by its owner thread and another thread at once.

    The account ledger accepts a project terminal only on the thread that opened it, so
    its service answers simultaneous submissions one after another on that thread.
    """

    ROUNDS = 4

    def accept(self, case):
        storage_binding, storage_evidence = capture_storage_evidence(case.expected, case.bound)
        return case.ledger._accept_project_terminal(
            case.binding.project_id, runtime_digest=COLLECTOR_RUNTIME_DIGEST, caller_scope=case.caller_scope,
            submission=case.submission, storage_binding=storage_binding, storage_evidence=storage_evidence,
            terminal_evidence=capture_terminal_evidence(case.proof))

    def completions(self, case):
        return [tuple(row) for row in case.ledger._connection.execute(
            "SELECT run_id,bridge_run_id,terminal_record_id,terminal_content_digest FROM capacity_completions")]

    def test_one_terminal_submitted_by_the_owner_thread_and_another_thread_at_once_commits_once(self):
        for number in range(self.ROUNDS):
            with self.subTest(round=number):
                case = terminal_fixtures.AccountTerminalDeliveryTests(
                    "test_exact_account_acceptance_and_local_acknowledgement_do_not_release_capacity")
                case.setUp()
                try:
                    raced = together(self, [lambda case=case: self.accept(case) for _ in range(2)], here=0)
                    (owner_kind, receipt), (other_kind, refusal) = raced
                    self.assertEqual(("returned", "raised"), (owner_kind, other_kind), raced)
                    # The other thread is refused with the fixed reason and writes nothing.
                    self.assertIs(ClaimError, type(refusal))
                    self.assertEqual("claim_terminal_unavailable", refusal.reason_code)
                    self.assertEqual(("recorded", False), (receipt["state"], receipt["known"]))
                    self.assertEqual(receipt, verify_terminal_receipt(
                        case.fixture.key, case.grant, case.delivery, canonical_json(receipt)))
                    self.assertEqual([(case.binding.run_id, case.binding.claim_id, case.delivery.record_id,
                                       case.delivery.record_content_digest)], self.completions(case))
                    self.assertEqual(1, case.ledger._connection.execute(
                        "SELECT COUNT(*) FROM account_cleanup_receipts").fetchone()[0])
                    self.assertFalse(case.ledger._connection.in_transaction)
                    # The owner's own repeat is the same receipt, marked as already known.
                    self.assertEqual({**receipt, "known": True}, self.accept(case))
                    self.assertEqual(1, len(self.completions(case)))
                    case.held()
                finally:
                    self.assertTrue(case.doCleanups())
