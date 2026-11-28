"""OwnRootTests part b: other roots, state and policy are refused before any work.

Part of the 0.8.75 split of test_host_commands.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_host_commands.py; this module runs only the tests defined here.
"""
from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import unittest



from tests.test_host_commands import (
    OwnRootTestsBase,
)


class OwnRootTests(OwnRootTestsBase):

    def test_other_roots_state_and_policy_are_refused_before_any_work(self) -> None:
        own, other, state = str(self.project), str(self.other), str(self.other_state)
        context = ("--assignment", "a.json", "--task", "t.json", "--parent-grant", "g.json")
        lifecycle = {
            "dispatch-preflight": context,
            "dispatch": (*context, "--route", "r.json", "--run-handle", "h"),
            "provider-observe": ("--provider", "claude", "--billing-probe"),
            "learning-open-host-run": (
                *context, "--route", "r.json", "--orchestration-handle", "o",
            ),
            "learning-run-operational-checks": (
                "--host-outcome-digest", "0" * 64, "--verifier-host-outcome-digest", "1" * 64,
            ),
            "learning-status": (),
            "learning-open-orchestration": (),
            "learning-route": ("--task", "t.json"),
        }
        for command, extra in lifecycle.items():
            with self.subTest(command=command):
                self.assert_refused("--project-root", command, *extra, "--project-root", other)
                self.assert_refused(
                    "--state-root", command, *extra, "--project-root", own, "--state-root", state,
                )
                # argparse keeps the last value; that is the one checked.
                self.assert_refused(
                    "--project-root", command, *extra,
                    "--project-root", own, "--project-root", other,
                )
                # Abbreviations reach the same option.
                self.assert_refused("--project-root", command, *extra, "--proj", other)
        self.assert_refused("--root", "validate", "--root", other)
        self.assert_refused("--root", "inventory", "--root", other)
        self.assert_refused("--root", "route", "--task", "t.json", "--root", other)
        self.assert_refused("--policy", "route", "--task", "t.json", "--policy", "p.json")
        self.assert_refused("--policy", "inventory", "--policy", "p.json")
        self.assert_refused("--policy", "dispatch-preflight", *context,
                            "--project-root", own, "--policy", "p.json")
        for command in ("validate-assignment", "result-preflight", "validate-result"):
            with self.subTest(command=command):
                result = ("--result", "r.json") if command == "validate-result" else ()
                self.assert_refused("--policy", command, *context, *result, "--pol", "p.json")
                self.assert_refused(
                    "--project-root", command, *context, *result, "--project-root", other,
                )
                self.assert_refused(
                    "--state-root", command, *context, *result, "--state-root", state,
                )
        self.assertFalse(self.marker.exists(), "an installed CLI ran git in another project")
        self.assertFalse(self.other_state.exists())


if __name__ == "__main__":
    unittest.main()
