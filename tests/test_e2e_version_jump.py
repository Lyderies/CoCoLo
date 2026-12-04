"""VJ: a project on the installed 0.8.74 build (source 018e6970, formerly 46ee2492) updates straight to this build in ONE setup run.

Requirements (docs/requirements/version-jump/RESULT.md):
 VJ-1 the update from the 0.8.74 source over a project it installed succeeds (exit 0) without an intermediate build.
 VJ-2 the installed version afterwards is this build's version and its manifest says so.
 VJ-3 history is kept: every ledger row/record id of before is still there (setup adds only its own check rows).
 VJ-4 the project's installed CLI reads status afterwards and the run lifecycle works on the updated build.
 VJ-5 no __pycache__ under the project's .codex after the run.
Red first: with COCOLO_JUMP_FROM set to a ref that does not exist the test must fail (harness error), and judged
checks fail on a scene where the version stayed old (see test_a_jump_that_kept_the_old_version_fails)."""
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import e2e_support  # noqa: E402
import e2e_checks_update_history as uh  # noqa: E402
from e2e_checks_run import drive_lifecycle  # noqa: E402
from e2e_core import CLAUDE_MODEL, PROBE  # noqa: E402
from test_framework import requirements  # noqa: E402

FROM_REF = os.environ.get("COCOLO_JUMP_FROM", "018e6970")  # the 0.8.74 install source (46ee2492 before the 2026-12-04 history clean-up; same product code)
HEAD_VERSION = uh.HEAD_VERSION
JUDGE_WHY = 'Pure judge functions over fixed scenes; the real lifecycle is VersionJumpTests.'


def judge_jump(before: dict, after: dict, old_version: str, new_version: str, manifest_version: str, pycache: list):
    """The pure judges of VJ-2, VJ-3 and VJ-5: a list of failed requirement ids."""
    failed = []
    if new_version != HEAD_VERSION or manifest_version != HEAD_VERSION or new_version == old_version:
        failed.append("VJ-2")
    moved = uh.setup_additions(before, after)
    if any(moved["lost"]["tables"].values()) or any(moved["lost"]["types"].values()):
        failed.append("VJ-3")
    if pycache:
        failed.append("VJ-5")
    return failed


class JudgeTests(unittest.TestCase):
    @requirements('VJ-2', why_not_scenario=JUDGE_WHY)
    def test_a_jump_that_kept_the_old_version_fails(self):
        keys = {"t": frozenset({"a"})}
        side = {"keys": keys, "record_keys": {"r": frozenset({"x"})}}
        self.assertEqual(["VJ-2"], judge_jump(side, side, "0.8.74", "0.8.74", "0.8.74", []))

    @requirements('VJ-3', 'VJ-5', why_not_scenario=JUDGE_WHY)
    def test_a_lost_row_and_planted_bytecode_fail(self):
        before = {"keys": {"t": frozenset({"a", "b"})}, "record_keys": {"r": frozenset({"x"})}}
        after = {"keys": {"t": frozenset({"a"})}, "record_keys": {"r": frozenset({"x"})}}
        self.assertEqual(["VJ-3", "VJ-5"], judge_jump(before, after, "0.8.74", HEAD_VERSION, HEAD_VERSION, ["x"]))

    @requirements('VJ-2', 'VJ-3', 'VJ-5', why_not_scenario=JUDGE_WHY)
    def test_the_honest_jump_passes(self):
        side = {"keys": {"t": frozenset({"a"})}, "record_keys": {"r": frozenset({"x"})}}
        self.assertEqual([], judge_jump(side, side, "0.8.74", HEAD_VERSION, HEAD_VERSION, []))


LINUX_SKIP = ("the 0.8.74 build's validate runs an operational sandbox preflight that cannot pass on a Linux runner "
              "(macOS sandbox tooling; 'Operational checks need macOS today'); the version jump is proven on macOS (decision 789), "
              "where the macOS full job of CI runs it")


@unittest.skipIf(sys.platform != "darwin", LINUX_SKIP)
class VersionJumpTests(unittest.TestCase):
    @requirements('VJ-1', 'VJ-2', 'VJ-3', 'VJ-4', 'VJ-5', 'VJ-6',
                  why_not_scenario='This is the scenario: a real World install of 0.8.74 and the one-run update, judged end to end.')
    def test_install_074_then_update_straight_to_this_build(self):
        with e2e_support.World() as world:
            release = uh.archive_tag(world, FROM_REF)
            old_version = (release / uh.VERSION_PATH).read_text().strip()
            self.assertEqual("0.8.74", old_version)
            # the 0.8.74 build's own scripted setup, as its owner ran it
            old_answers = world.answers(upgrade_records=False)
            done = world.terminal(["/bin/bash", str(release / "setup.sh"), "--answers", str(old_answers)],
                                  label="old_setup")
            self.assertEqual(0, done.code, done.text[-1500:])
            manifest = json.loads((world.project / ".codex/orchestration/install-manifest.json").read_text())
            self.assertEqual("0.8.74", manifest["version"])
            scene = SimpleNamespace(world=world, steps={}, files={}, digests={}, failed=None)
            world.claude_frames(e2e_support.claude_probe_frames())
            world.cli("provider-observe", "--provider", "codex")
            world.cli("provider-observe", "--provider", "claude")
            drive_lifecycle(scene, "claude", earlier_release=True)
            self.assertIsNone(scene.failed, "the lifecycle on 0.8.74 failed at " + str(scene.failed) + ": "
                              + e2e_support.diagnostic_tail(repr(scene.steps.get(scene.failed)), 1500)
                              + " | last output: " + e2e_support.diagnostic_tail(world.outputs[-1] if world.outputs else "", 1500))
            # E2EREAL-1: the stand-in interpreter puts .e2e-bin/boot.py in the service's argument line, which the takeover's
            # launch proof refuses by design; run the 0.8.74 service as the installer starts one (harness step, not product).
            listing = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
            pids = [int(line.split()[0]) for line in listing.splitlines() if str(world.base) in line and "project_host.py" in line]
            self.assertEqual(1, len(pids), listing)
            command = subprocess.run(["/bin/ps", "-p", str(pids[0]), "-o", "command="], capture_output=True,
                                     text=True).stdout
            state_root = world.home / ".local" / "state" / "codex-agents"
            service = uh.replace_service_as_released(world, pids[0], command, state_root)
            threading.Thread(target=service.wait, daemon=True).start()  # reap it when the update stops it
            before = uh.counts_by_kind(world)
            ledger = uh.ledger_path(world)
            state_dir = ledger.parent

            def user_version() -> int:
                import sqlite3
                connection = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)
                try:
                    return connection.execute("PRAGMA user_version").fetchone()[0]
                finally:
                    connection.close()
            version_before = user_version()
            old_status = uh.status(world, earlier_release=True)
            # ONE update straight to this build, records consent given
            updated = world.setup(world.answers(upgrade_records=True, providers={
                "codex": "on", "claude": "on", "claude_models": CLAUDE_MODEL, "bridge": "off"}))
            self.assertEqual(0, updated.code, updated.text[-3000:])
            after = uh.counts_by_kind(world)
            version_after = user_version()
            self.assertGreater(version_after, version_before, "VJ-6: the records store was not upgraded")
            backups = sorted(str(p.relative_to(state_dir)) for name in ("ledger-before-upgrade", "backups")
                             for p in (state_dir / name).rglob("*") if p.is_file())
            self.assertTrue(backups, "VJ-6: no ledger copy was taken before the records upgrade: " + str(sorted(os.listdir(state_dir))))
            backups = backups[:6]
            new_status = uh.status(world)
            manifest = json.loads((world.project / ".codex/orchestration/install-manifest.json").read_text())
            pycache = [str(p) for p in (world.project / ".codex").rglob("__pycache__")]
            failed = judge_jump(before, after, old_version, new_status.get("collector_runtime_version", ""),
                                manifest["version"], pycache)
            self.assertEqual([], failed, f"{failed}\nstatus={new_status}\n{updated.text[-3000:]}")
            # VJ-4: the updated build works for a run
            world.claude_frames(e2e_support.claude_probe_frames())
            code, _probe, text = world.host_cli("claude", *PROBE)
            self.assertEqual(0, code, text[-1500:])
            after_run = SimpleNamespace(world=world, steps={}, files={}, digests={}, failed=None)
            drive_lifecycle(after_run, "claude")
            self.assertIsNone(after_run.failed, "lifecycle on the updated build failed at " + str(after_run.failed))
            print("VJ_EVIDENCE", json.dumps({"from": FROM_REF, "old_version": old_version,
                  "old_status_version": old_status.get("collector_runtime_version"),
                  "new_version": new_status.get("collector_runtime_version"), "manifest": manifest["version"],
                  "records_after": after["types"], "records_before": before["types"],
                  "ledger_version": [version_before, version_after], "backups": backups, "setup_tail": updated.text[-1200:]}, default=str))


if __name__ == "__main__":
    unittest.main()
