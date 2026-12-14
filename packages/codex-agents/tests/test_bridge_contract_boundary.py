from __future__ import annotations

import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from test_framework import requirements
from tests import golive_native_paths
from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT


class BridgeContractBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        # D1759: never the developer's real owner state or ~/.codex (a fresh CI runner has neither; the product's
        # session and personal-instructions checks stay live, they read these private places).
        golive_native_paths.sessions_root(self)
        golive_native_paths.account_home(self)

    @requirements("CC-1", "D1759-FRESH-ACCOUNT", why_not_scenario="Exercises dispatch with fixed client identity and a simulated launcher.")
    def test_dispatch_checks_resolved_client_before_claiming_or_launching(self) -> None:
        from codex_agents import bridge, providers
        from tests.learning_support import assignment, result

        for model, version, refusal in (
            ("gpt-6.3-astra", "0.169.0", r'gpt-6\.3-astra.*0\.177\.0.*0\.169\.0'),
            ("gpt-6.3-astra", None, 'provider client version differs from the admitted client'),
            ("gpt-6.3-astra", "0.177.1", None),
            ("gpt-6-astra", "0.169.0", None),
        ):
            with self.subTest(model=model, version=version), tempfile.TemporaryDirectory(dir=TEMP_ROOT) as directory:
                project = Path(directory)
                workspace = project / "scratch"
                workspace.mkdir()
                executable = Path("/fixture/bin/codex")
                identity = {"account_fingerprint": "fixture-account", "client_version": version,
                            "client_path": executable, "client_sha256": "a" * 64}
                ledger = Mock()
                ledger.host_run_admission.return_value = {**identity, "provider": "codex"}
                ledger.verification_worker_result.return_value = None
                ledger.observe_provider.return_value = [identity]
                ledger.admitted_client.return_value = {"client_version": version}
                ledger.client_version_reviewed.return_value = True
                ledger.launch_recheck.return_value = None
                ledger.record_dispatch_intent.return_value = {"bridge_run_id": "bridge-run"}
                ledger._finish_owned_execution.return_value = {"state": "released"}
                assigned = assignment()
                assigned.update(model=model, effort="medium")
                route = {"provider": "codex", "dispatch": "bridge", "sandbox_mode": "read-only",
                         "model": model, "effort": "medium", "bounds": assigned["bounds"]}
                expected = nullcontext() if refusal is None else self.assertRaisesRegex(bridge.BridgeRefused, refusal)
                with (
                    patch.multiple(bridge, validate_assignment=Mock(), _codex_role_prompt=Mock(),
                                   codex_managed_configuration_present=Mock(return_value=False),
                                   private_workspace=Mock(return_value=workspace),
                                   export_committed_snapshot=Mock(return_value={
                                       "file_count": 0, "commit": "b" * 40, "manifest_digest": "c" * 64,
                                   }),
                                   resolve_client=Mock(return_value=(executable, identity["client_sha256"])),
                                   codex_exec_options=Mock(return_value=set(bridge.CODEX_REQUIRED_EXEC_OPTIONS))),
                    patch.object(providers, "launch_registered", return_value=(
                        result(), {"outcome": "result", "observed_model": model},
                    )) as launch,
                    expected,
                ):
                    output = bridge.dispatch(ledger, "project", project_root=project, bundle_root=project,
                                             task={}, route=route, assignment=assigned, parent_grant={},
                                             run_handle="handle", result_schema=b"{}", environ={})
                if refusal is None:
                    self.assertEqual(result(), output["result"])
                    self.assertEqual("result", output["bridge_report"]["outcome"])
                    launch.assert_called_once()
                    self.assertEqual(model, launch.call_args.args[0]["model"])
                    self.assertEqual(version, launch.call_args.args[0]["client_version"])
                    self.assertEqual(2, ledger.record_dispatch_intent.call_count)
                else:
                    launch.assert_not_called()
                    self.assertEqual(1, ledger.record_dispatch_intent.call_count)
                    self.assertIs(ledger.record_dispatch_intent.call_args.kwargs["claim"], False)

    def test_client_observation_callbacks_work_without_loading_persistence(self) -> None:
        program = textwrap.dedent('''
            import importlib.abc
            import sys

            class RefusePersistence(importlib.abc.MetaPathFinder):
                def find_spec(self, fullname, path=None, target=None):
                    if fullname in {"sqlite3", "codex_agents.learning_store"}:
                        raise AssertionError("bridge client loaded persistence: " + fullname)

            sys.meta_path.insert(0, RefusePersistence())
            from codex_agents import bridge
            from codex_agents.contracts import ContractError

            class Client:
                fail = False
                calls = []

                def record_provider_usage(self, project_id, **arguments):
                    self.calls.append(("usage", project_id, arguments))
                    if self.fail:
                        raise ContractError("controlled client failure")

                def record_observation_unavailable(self, project_id, **arguments):
                    self.calls.append(("unavailable", project_id, arguments))
                    if self.fail:
                        raise ContractError("controlled client failure")

            client = Client()
            for fail in (False, True):
                client.fail = fail
                report = {"usage": {"input_tokens": 3, "output_tokens": 2}}
                bridge._record_usage(client, "project", "run", "codex", "gpt-6.1-sol", report)
                assert report["usage_recorded"] is (not fail)
                report = {}
                bridge._record_usage(client, "project", "run", "codex", "gpt-6.1-sol", report)
                assert report["usage_recorded"] is False
                assert report.get("observation_record_failed", False) is fail
                if not fail:
                    assert report["observations_unavailable"] == [
                        {"phase": "after", "reason_code": "usage_unavailable"}
                    ]
            assert len(client.calls) == 4
            assert "sqlite3" not in sys.modules
            assert "codex_agents.learning_store" not in sys.modules
        ''')
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); exec(sys.argv[2])",
             str(ORCHESTRATION_ROOT), program],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_owner_exception_reexport_preserves_existing_client_catches(self) -> None:
        from codex_agents import bridge
        from codex_agents.contracts import LedgerError
        from codex_agents.learning_store import LedgerError as OwnerLedgerError
        from codex_agents.learning_store import ProjectNotRegisteredError

        self.assertIs(LedgerError, OwnerLedgerError)
        self.assertTrue(issubclass(ProjectNotRegisteredError, LedgerError))

        class RefusingClient:
            def record_provider_usage(self, *_args, **_kwargs):
                raise OwnerLedgerError("controlled owner failure")

            def record_observation_unavailable(self, *_args, **_kwargs):
                raise ProjectNotRegisteredError("controlled registration failure")

        report = {"usage": {"input_tokens": 1}}
        bridge._record_usage(RefusingClient(), "project", "run", "codex", "gpt-6.1-sol", report)
        self.assertFalse(report["usage_recorded"])
        report = {}
        bridge._record_unavailable(
            RefusingClient(), "project", "run", "codex", "after", "usage_unavailable", report,
        )
        self.assertTrue(report["observation_record_failed"])
