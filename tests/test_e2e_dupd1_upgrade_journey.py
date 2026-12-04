"""D-UPD-1 U3 (owner decision 1026): install from clone A, update from clone B, idle and busy.

The owner's 0.8.84 was installed by its own setup from one clone; its setup started the project service from that clone's
SOURCE entry (`<clone>/packages/codex-agents/native-package/.codex/orchestration/project_host.py`). Every later update, from
another clone or the same one, was refused `predecessor_unproven` while the service sat idle (decision 1025).

Here, in a throwaway World: clone A is `git archive 270680d1` (the 0.8.84 build of the defect, catalogue digest dd7fe221),
installed by its own `setup.sh --answers`; its service is then running from clone A's source entry exactly as on the
owner's machine (the World's stand-in interpreter hides the entry, so the harness starts that same entry with the
installer's real launch line: a harness step, not product). Clone B is this checkout, run as `setup.sh --update`.
- idle: one update succeeds by itself; the old service is gone, the collector is this build's, and the project's new
  service runs from neither clone (U1);
- busy (a child really running): the update is refused `predecessor_unproven`, the old service and its child keep
  running, nothing is installed or journaled; once the child has ended, the next update succeeds with no hand stop.
Part of the e2e stage (the lifecycle journey set run before every install request, LIFECYCLE-0.4.0.md 2 and 4)."""
import json
import os
import signal
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import e2e_support  # noqa: E402
import e2e_checks_recovery as recovery  # noqa: E402
import e2e_checks_update_history as uh  # noqa: E402
from e2e_checks_run import trusted_interpreter_checks  # noqa: E402
from e2e_checks_update_safety import arm_gated, listing  # noqa: E402
from e2e_core import CLAUDE_MODEL, PROBE  # noqa: E402
from test_framework import requirements  # noqa: E402

FROM_REF = "270680d1"  # Batch 0.8.84: the build the owner installed (runtime digest dd7fe221, runtime-releases.json)
FROM_VERSION = "0.8.84"
SOURCE_ENTRY = Path("packages/codex-agents/native-package/.codex/orchestration/project_host.py")
SCENARIO = "This is the scenario: real setups of two clones in a World, a real service and child, judged by the process table."
MAC_ONLY = "the real launch line needs the World's macOS interposer (World.real_service); CI's macOS job runs it"


def state_root(world) -> Path:
    return world.home / ".local" / "state" / "codex-agents"


def wait(predicate, seconds: float, what: str):
    end = time.monotonic() + seconds
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > end:
            raise AssertionError(what)
        time.sleep(0.2)


def install_from_clone_a(world) -> tuple[Path, int]:
    """0.8.84's own setup from clone A, then its service running from clone A's source entry; (clone A, service pid)."""
    trusted_interpreter_checks(world)
    clone_a = uh.archive_tag(world, FROM_REF)
    if (clone_a / uh.VERSION_PATH).read_text().strip() != FROM_VERSION:
        raise e2e_support.HarnessError("clone A is not the 0.8.84 build")
    answers = world.answers(providers={"codex": "on", "claude": "on", "claude_models": CLAUDE_MODEL, "bridge": "off"})
    done = world.terminal(["/bin/bash", str(clone_a / "setup.sh"), "--answers", str(answers)], label="old_setup")
    if done.code != 0:
        raise e2e_support.HarnessError("0.8.84's setup did not finish: " + e2e_support.diagnostic_tail(done.text, 1500))
    ((stand_in, command),) = listing(world, "project_host.py", world.project)
    arguments = e2e_support.service_arguments(command, str(state_root(world)), str(world.project))
    os.kill(stand_in, signal.SIGTERM)  # the World's own stand-in process
    wait(lambda: not recovery.alive(stand_in), 35, "the stand-in service did not stop")
    service = world.real_service(clone_a / SOURCE_ENTRY, *arguments)
    threading.Thread(target=service.wait, daemon=True).start()  # reaped when the update stops it
    wait(lambda: world._service_answers(state_root(world)) or service.poll() is not None, 30, "never served")
    if service.poll() is not None:
        raise e2e_support.HarnessError("the clone-A service ended at once")
    ((pid, command),) = listing(world, "project_host.py", world.project)
    if pid != service.pid or str(clone_a / SOURCE_ENTRY) not in command:
        raise e2e_support.HarnessError("the service does not run from clone A's source entry")
    world.claude_frames(e2e_support.claude_probe_frames())
    world.cli("provider-observe", "--provider", "codex")
    world.cli("provider-observe", "--provider", "claude")
    world.host_cli("claude", *PROBE)
    return clone_a, pid


def child_provider(run) -> str:
    route = run.route or {}
    return route.get("provider") or ("claude" if str(route.get("model", "")).startswith("claude") else "codex")


def arm_held_child(ctl, run, gate: Path) -> None:
    """The fake client the route chose holds the child until `gate` exists, then answers it correctly."""
    from e2e_checks_run import child_answer
    if child_provider(run) == "claude":
        arm_gated(ctl, run, gate)
        return
    template = (ctl.host("result-preflight", *run.common)[1] or {}).get("template")
    if template is None:
        raise e2e_support.HarnessError("the result preflight gave no template")
    answer = child_answer(template, False)
    keys = ("execution_state", "semantic_verdict", "admission_state", "retry", "usage")
    tools = ctl.view.tools
    (tools / "codex-frames.jsonl").write_text(json.dumps({"wait_for": str(gate)}) + "\n"
                                             + json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1}}) + "\n")
    (tools / "codex-last-message.json").write_text(json.dumps({**{key: None for key in keys}, **answer}))


def release_client_frames(world, run) -> None:
    """Once the held child has read its frames, the fake client's other calls (setup's sign-in check) must not wait
    on the gate: the frames file is removed (the held child keeps its open copy)."""
    if child_provider(run) == "claude":
        return
    log = world.tools / "codex-invocations.jsonl"
    wait(lambda: log.exists() and any("exec" in json.loads(line)["argv"] for line in log.read_text().splitlines()),
         40, "the codex child never started")
    time.sleep(1.0)  # it opens its frames right after logging the call
    (world.tools / "codex-frames.jsonl").unlink()


def update_from_clone_b(world, *, refuses=False):
    return world.terminal(["/bin/bash", str(e2e_support.SETUP), "--update", str(world.project)], label="setup_update",
                          refuses=refuses)


def manifest_version(world) -> str:
    return json.loads((world.project / ".codex/orchestration/install-manifest.json").read_text())["version"]


@unittest.skipIf(sys.platform != "darwin", MAC_ONLY)
class UpgradeJourneyTests(unittest.TestCase):
    """The idle journey; the busy one is test_e2e_dupd1_upgrade_journey_busy (one World each, under the layer budget)."""

    def assert_handed_over(self, world, clone_a, old_pid, updated):
        self.assertEqual(0, updated.code, updated.text[-3000:])
        self.assertNotIn("predecessor_unproven", updated.text)
        wait(lambda: not recovery.alive(old_pid), 30, "the clone-A service is still running after the update")
        _, status, _ = world.cli("learning-status")
        self.assertEqual(uh.HEAD_VERSION, (status or {}).get("collector_runtime_version"))
        self.assertEqual(uh.HEAD_VERSION, manifest_version(world))
        self.assertFalse((state_root(world) / "update-takeover.json").exists(), "the hand-over is unfinished")
        # U1: this build's setup started the project's new service, never from either clone.
        services = wait(lambda: listing(world, "project_host.py", world.project), 30, "no project service after the update")
        for _pid, command in services:
            self.assertNotIn(str(ROOT) + "/", command)
            self.assertNotIn(str(clone_a) + "/", command)
            self.assertTrue(str(world.project / ".codex/orchestration/project_host.py") in command
                            or "/.codex/agent-orchestration/" in command, command)

    @requirements("DUPD1-U3", "DUPD1-U1", "DUPD1-U2", why_not_scenario=SCENARIO)
    def test_idle_service_started_from_clone_a_is_handed_over_by_an_update_from_clone_b(self):
        with e2e_support.World() as world:
            clone_a, old_pid = install_from_clone_a(world)
            updated = update_from_clone_b(world)
            self.assert_handed_over(world, clone_a, old_pid, updated)


if __name__ == "__main__":
    unittest.main()
