"""Learning CLI tests: status, collector and registration commands (CI round 6 split; the register, unregistered-status and concurrent-command tests moved verbatim to test_learning_cli_2 for the CI budget; the other parts are test_learning_cli_host, _records and _keys_upgrade)."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import time
import unittest
from unittest import mock


from codex_agents.contracts import ContractError
from codex_agents.learning_store import (
    CollectorServer,
    CollectorError,
    CollectorRestartError,
    LearningLedger,
    LearningState,
)
from cli import _RestartingLedger, _close_ledger
from cli import main as cli_main
from codex_agents.providers import AdmissionDenied
from codex_agents.bridge import BridgeRefused
from tests.learning_cli_support import LearningCliBase  # noqa: F401


class LearningCliTests(LearningCliBase):
    def test_committed_ledger_operation_reports_restart_failure_explicitly(self) -> None:
        ledger = mock.Mock()
        maintenance = mock.Mock()
        maintenance.resume.side_effect = CollectorError("restart unavailable")
        managed = _RestartingLedger(ledger, maintenance)

        with self.assertRaisesRegex(
            CollectorRestartError,
            "ledger operation completed; collector restart failed",
        ):
            managed.close(operation_completed=True)

        ledger.close.assert_called_once_with()
        maintenance.resume.assert_called_once_with()

    def test_operation_error_is_not_masked_by_restart_failure(self) -> None:
        ledger = mock.Mock()
        maintenance = mock.Mock()
        maintenance.resume.side_effect = CollectorError("restart unavailable")
        managed = _RestartingLedger(ledger, maintenance)

        with self.assertRaisesRegex(ContractError, "operation failed"):
            try:
                raise ContractError("operation failed")
            finally:
                _close_ledger(managed)

    def test_missing_billing_attestation_names_the_wizard_option(self) -> None:
        for failure, field, reason in (
            (AdmissionDenied("billing_attestation_missing"),
             "reason_code", "billing_attestation_missing"),
            (BridgeRefused("launch denied: billing_attestation_missing"),
             "reason", "launch denied: billing_attestation_missing"),
        ):
            # The refusal comes back from the account service; the hint is the CLI's.
            with self.subTest(field=field), mock.patch(
                "cli.observe_provider_client", side_effect=failure
            ):
                report = self._observe("claude", expected=2)
                self.assertEqual(reason, report[field])
                self.assertIn('"Re-run the billing attestation only"', report["hint"])

    def test_status_allows_time_for_owner_signature_verification(self) -> None:
        ledger = LearningLedger(LearningState(self.state_root, create=False))
        server = CollectorServer(ledger)
        original = ledger.provider_attestation_status

        def slow_report(project_id):
            time.sleep(0.35)  # Longer than the hook client's short delivery timeout.
            return original(project_id)

        server.start()
        try:
            with mock.patch.object(ledger, "provider_attestation_status", side_effect=slow_report):
                # This bare collector serves no account API, so the owner-key part
                # (and with it the exit status) is unavailable; the slow part is not.
                report = self._run("learning-status", expected=1)
            self.assertEqual("status_account_unavailable", report["reason_code"])
            self.assertEqual("present", report["provider_attestations"]["codex"]["state"])
        finally:
            server.stop()
            ledger.close()

    def test_unavailable_collector_does_not_claim_hooks_have_never_delivered(self) -> None:
        stdout = io.StringIO()
        arguments = ["cli.py", "learning-status", "--state-root", str(self.state_root),
                     "--project-root", str(self.project)]
        with mock.patch.object(sys, "argv", arguments), contextlib.redirect_stdout(stdout), \
                mock.patch("cli.ensure_collector", side_effect=CollectorError(
                    "unavailable", code="transport_unavailable")):
            self.assertEqual(1, cli_main())
        report = json.loads(stdout.getvalue())
        self.assertEqual("unavailable", report["ingestion"]["ingestion_state"])
        self.assertEqual("unavailable", report["ingestion"]["freshness"]["state"])
        self.assertNotIn("/hooks", report["ingestion"]["freshness"]["message"])
        self.assertEqual("unavailable", report["provider_attestations"]["codex"]["state"])

    def test_status_recovers_collector_and_direct_command_restarts_it(self) -> None:
        try:
            first = self._run("learning-status")
            self.assertTrue(first["ready"])
            self.assertTrue(first["active"])
            self.assertEqual("present", first["provider_attestations"]["codex"]["state"])
            self.assertEqual("identity_missing", first["provider_attestations"]["claude"]["state"])
            self.assertEqual(
                "awaiting_hook_review_or_first_event",
                first["ingestion"]["freshness"]["state"],
            )
            self.assertEqual("active", first["ingestion"]["registered_project_state"])

            self._run(
                "learning-analyze",
                "--as-of-ms",
                "1000",
                "--max-age-ms",
                "1000",
            )
            after_maintenance = self._run("learning-status")
            self.assertTrue(after_maintenance["active"])

            self._stop_collector()
            recovered = self._run("learning-status")
            self.assertTrue(recovered["ready"])
            self.assertTrue(recovered["active"])
        finally:
            self._stop_collector()


if __name__ == "__main__":
    unittest.main()
