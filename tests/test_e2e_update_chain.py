"""R110S-3 (T1): successive real updates, one after another, as the owner runs them.

Real setup processes (each release's own setup.sh from `git archive`, on a pseudo-terminal) in a throwaway World (isolated
HOME and project); no hand-over function is called here and no record is built by hand.
 CH-1 install N-2, update to N-1, update to this build: both updates complete every step (two consecutive good updates).
 CH-2 an update to N-1 killed once its hand-over reached `prepared`, then this build (a different runtime) updates.
 CH-3 an update to N-1 killed while `preparing` with its stage built, then this build updates.
Runtime: real macOS World like the version-jump test (about three updates per scene, each about a minute); skipped elsewhere.
The kills are one explicit source rewrite of the earlier release's copy (never of the product under test)."""
import hashlib
import json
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
from e2e_core import CLAUDE_MODEL  # noqa: E402
from test_framework import requirements  # noqa: E402

OLDER = ("dafacf106", "0.8.107")  # the build before the previous one
PREVIOUS = ("7587a480", "0.8.108")  # the build the owner updated from last
SCENARIO = "This is the scenario: real setups of three releases in a World, judged by each update's own steps and the installed version."
FLOW = Path("scripts/setup_wizard/flow.py")
AFTER_VERIFIED = "                ticket = prepared(self.last_reply) if prepared else None\n"
KILL = "                if {}: __import__('os')._exit(75)\n"


def kill_update_of(release: Path, *, after: str) -> None:
    """The earlier release's own wizard stops hard at one point of its hand-over: `prepared` (verified, never entered) or
    `preparing` (stage built, never verified)."""
    path = release / FLOW
    text = path.read_text()
    if text.count(AFTER_VERIFIED) != 1:
        raise e2e_support.HarnessError("the earlier release's hand-over line is not where the rewrite expects it")
    before = KILL.format("prepared")
    behind = AFTER_VERIFIED + KILL.format("ticket")
    path.write_text(text.replace(AFTER_VERIFIED, behind if after == "prepared" else before + AFTER_VERIFIED))


def update_with(world, release: Path, *, refuses: bool = False):
    answers = world.answers(upgrade_records=True, providers={
        "codex": "on", "claude": "on", "claude_models": CLAUDE_MODEL, "bridge": "off"})
    return world.terminal(["/bin/bash", str(release / "setup.sh"), "--answers", str(answers)],
                          label="update_" + release.name, refuses=refuses)


def as_installed(world) -> None:
    """E2EREAL-1 (harness step): the service an update started through the stand-in interpreter is replaced by the same entry
    started as the installer starts it, so the next update's launch proof can accept it."""
    listing = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    pids = [int(line.split()[0]) for line in listing.splitlines()
            if str(world.base) in line and "project_host.py" in line]
    if len(pids) == 1:
        world.replace_service_as_installed(pids[0], world.home / ".local" / "state" / "codex-agents")


def assert_updated(case, world, run, version: str) -> None:
    case.assertFalse(run.timed_out, run.text[-1500:])
    case.assertEqual(0, run.code, run.text[-3000:])
    states = uh.summary(run.text)
    case.assertEqual(list(range(1, 10)), sorted(states), run.text[-2000:])
    case.assertEqual([], [n for n, s in states.items() if s[0] == "FAIL"], run.text[-2000:])
    manifest = json.loads((world.project / ".codex/orchestration/install-manifest.json").read_text())
    case.assertEqual(version, manifest["version"])
    case.assertEqual(version, uh.status(world).get("collector_runtime_version"))
    as_installed(world)


def assert_stopped(case, run) -> None:
    case.assertFalse(run.timed_out, run.text[-1500:])
    case.assertEqual(75, run.code, run.text[-1500:])


def hand_over_record(world, run=None) -> dict:
    """Read the on-disk hand-over record (the active one, or a named run) read-only; no hand-over function is called."""
    folder = world.home / ".codex" / "cocolo-setup" / hashlib.sha256(str(world.project.resolve()).encode()).hexdigest()
    run = run or (folder / "active").read_text().split(":")[0]
    return json.loads((folder / (run + ".json")).read_bytes())


@unittest.skipIf(sys.platform != "darwin", "the World's launch interposer is macOS only; CI's macOS job runs it")
class UpdateChainTests(unittest.TestCase):
    def installed_older(self, world):
        """The older release's own scripted setup, its project service started as an installer starts one (the harness
        step of the version-jump test, E2EREAL-1), and the previous release unpacked."""
        release = uh.archive_tag(world, OLDER[0])
        done = world.terminal(["/bin/bash", str(release / "setup.sh"), "--answers",
                               str(world.answers(upgrade_records=False))], label="old_setup")
        self.assertEqual(0, done.code, done.text[-1500:])
        scene = SimpleNamespace(world=world, steps={}, files={}, digests={}, failed=None)
        world.claude_frames(e2e_support.claude_probe_frames())
        world.cli("provider-observe", "--provider", "codex")
        world.cli("provider-observe", "--provider", "claude")
        drive_lifecycle(scene, "claude", earlier_release=True)
        self.assertIsNone(scene.failed, "the older release's own lifecycle failed at " + str(scene.failed))
        listing = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
        pids = [int(line.split()[0]) for line in listing.splitlines()
                if str(world.base) in line and "project_host.py" in line]
        self.assertEqual(1, len(pids), listing)
        command = subprocess.run(["/bin/ps", "-p", str(pids[0]), "-o", "command="], capture_output=True,
                                 text=True).stdout
        service = uh.replace_service_as_released(world, pids[0], command, world.home / ".local" / "state" / "codex-agents")
        threading.Thread(target=service.wait, daemon=True).start()
        return uh.archive_tag(world, PREVIOUS[0])

    @requirements("R110S-3", why_not_scenario=SCENARIO)
    def test_two_consecutive_updates_both_complete(self):
        with e2e_support.World() as world:
            previous = self.installed_older(world)
            assert_updated(self, world, update_with(world, previous), PREVIOUS[1])
            assert_updated(self, world, update_with(world, ROOT), uh.HEAD_VERSION)

    @requirements("R110S-3", "R110S-1", why_not_scenario=SCENARIO)
    def test_an_update_killed_after_prepared_does_not_stop_a_different_release(self):
        with e2e_support.World() as world:
            previous = self.installed_older(world)
            kill_update_of(previous, after="prepared")
            assert_stopped(self, update_with(world, previous, refuses=True))
            killed = hand_over_record(world)
            self.assertEqual("prepared", killed["phase"])
            self.assertIn("stage", killed)
            assert_updated(self, world, update_with(world, ROOT), uh.HEAD_VERSION)
            self.assertEqual("fenced", hand_over_record(world, killed["run"])["phase"])

    @requirements("R110S-3", "R110S-2", why_not_scenario=SCENARIO)
    def test_an_update_killed_while_preparing_with_a_stage_does_not_stop_a_different_release(self):
        with e2e_support.World() as world:
            previous = self.installed_older(world)
            kill_update_of(previous, after="preparing")
            assert_stopped(self, update_with(world, previous, refuses=True))
            killed = hand_over_record(world)
            self.assertEqual("preparing", killed["phase"])
            self.assertTrue(killed["stage"].startswith(".cocolo-stage-"))
            assert_updated(self, world, update_with(world, ROOT), uh.HEAD_VERSION)
            self.assertNotEqual(killed["run"], hand_over_record(world)["run"])


if __name__ == "__main__":
    unittest.main()
