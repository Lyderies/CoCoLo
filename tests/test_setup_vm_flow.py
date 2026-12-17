"""S19b-4: setup's numbered flow asks about CoCoLo's machine and runs its init only after an explicit yes.

The wizard runs in-process with a recording terminal; its command runner is a fake (no init, no podman), and the
whole step runs with every process start refused. The setting is stored by this setup's own `user_settings` in a
temporary state folder, then resolved by the runtime's own resolver.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATION = ROOT / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(1, str(ORCHESTRATION))

from setup_wizard import effects, flow, steps  # noqa: E402
from setup_wizard.terminal import STEP_NAMES  # noqa: E402
from codex_agents import container_launch, container_runtime as cr, user_settings  # noqa: E402
from test_framework import requirements  # noqa: E402

PODMAN = "/opt/podman/bin/podman"


class Term:
    """What the VM step uses of the terminal: menus answered from a list, every line and body kept."""

    def __init__(self, answers):
        self.answers, self.menus, self.lines, self.bodies = list(answers), [], [], []
        self.stat, self.step, self.names, self.no_pauses = {}, 5, STEP_NAMES, False

    def menu(self, default, items):
        self.menus.append((default, list(items)))
        if not self.answers:
            raise AssertionError("an unexpected question: %r" % (items,))
        return self.answers.pop(0)

    def body(self, text):
        self.bodies.append(text)

    def list_add(self, kind, text):
        self.lines.append((kind, text))

    def list_sub(self, text):
        self.lines.append(("sub", text))

    def render(self):
        pass

    def screen_reset(self):
        pass


class VmFlowTests(unittest.TestCase):
    __why_not_scenario__ = "The wizard's own step in-process with a fake runner; no podman, no machine."

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(os.path.realpath(folder.name))
        self.state = self.tmp / "state"
        self.state.mkdir(mode=0o700)
        self.base = self.tmp / "cache"
        self.root = self.base / "codex-agents-scratch"
        self.base.mkdir()
        self.ran, self.status = [], 0
        self.names = ["podman-machine-default"]
        self.patch(effects, "containers_on", lambda: True)
        self.patch(effects, "podman_path", lambda: PODMAN)
        self.patch(effects, "machine_names", lambda podman: self.names)
        self.patch(effects, "vm_workspace", lambda: (str(self.root), str(self.base)))
        self.patch(effects.attest(), "default_state_root", lambda: self.state)
        self.patch(flow.platform, "system", lambda: "Darwin")

        def boom(*args, **kwargs):
            raise AssertionError("the VM step started a process")
        for name in ("run", "Popen", "call", "check_call", "check_output"):
            self.patch(subprocess, name, boom)
        self.patch(os, "system", boom)
        self.patch(cr, "run_guarded", boom)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def wizard(self, answers, *, update=False):
        term = Term(answers)
        wizard = flow.Wizard(term, start="", python=sys.executable, owner_path="", bash_version="5", update=update)

        def run(label, argv, **options):
            self.ran.append(list(argv))
            return self.status
        wizard.run = run
        return wizard, term

    def plan(self, index=steps._VM_DEFAULT):
        question = steps.vm_question("Darwin", PODMAN, [])
        return [PODMAN, *steps.vm_plan(question, index, str(self.root), str(self.base)).argv]

    @requirements("S19b-4")
    def test_the_collector_step_offers_the_vm_step(self):
        source = (ROOT / "scripts" / "setup_wizard" / "flow.py").read_text()
        step = source[source.index("    def step_collector("):source.index("    def login_start_step(")]
        self.assertIn("self.login_start_step()\n            self.vm_step()", step)

    @requirements("S19b-4", "CI113-1")
    def test_a_size_and_an_explicit_yes_run_exactly_the_plan_and_store_the_setting(self):
        wizard, term = self.wizard([steps._VM_DEFAULT, 0])
        wizard.vm_step()
        self.assertEqual([self.plan()], self.ran)
        question, confirm = term.menus
        self.assertEqual(4, len(question[1]))
        self.assertEqual(["Yes, create it", "No, not now"], confirm[1])
        self.assertEqual(1, confirm[0])  # the default is No: only an explicit yes creates it
        self.assertIn(" ".join(self.plan()[1:]), term.bodies[-1])
        self.assertEqual("ok", term.lines[-1][0])
        size = steps.VM_SIZES[steps._VM_DEFAULT]
        stored = user_settings.load(self.state).machine
        self.assertEqual(user_settings.MachineSetting("cocolo", size.memory_mib, size.cpus, size.disk_gib,
                                                      str(self.root), str(self.base)), stored)
        self.assertTrue(self.root.is_dir())
        spec = stored.spec()
        running = cr.MachineState(name=spec.name, running=True, memory_mib=spec.memory_mib,
                                  cpus=spec.cpus, disk_gib=spec.disk_gib, shares=(spec.workspace_root,))
        with mock.patch.object(cr, "inspect_machine", return_value=running) as inspect:
            self.assertEqual(stored.spec(), container_launch.machine_for(self.state, system="darwin"))
        inspect.assert_called_once_with(mock.ANY, spec)

    @requirements("S19b-4")
    def test_no_after_a_size_runs_and_stores_nothing(self):
        wizard, term = self.wizard([0, 1])
        wizard.vm_step()
        self.assertEqual([], self.ran)
        self.assertFalse((self.state / user_settings.FILENAME).exists())
        self.assertEqual("skip", term.lines[-1][0])
        self.assertIn("nothing ran", term.lines[-1][1])

    @requirements("S19b-4")
    def test_not_now_runs_nothing_and_says_read_only(self):
        wizard, term = self.wizard([len(steps.VM_SIZES)])
        wizard.vm_step()
        self.assertEqual(([], 1), (self.ran, len(term.menus)))
        self.assertIn("read-only", term.lines[-1][1])
        self.assertFalse((self.state / user_settings.FILENAME).exists())

    @requirements("S19b-4")
    def test_a_failed_init_stores_nothing(self):
        self.status = 125
        wizard, term = self.wizard([2, 0])
        wizard.vm_step()
        self.assertEqual([self.plan(2)], self.ran)
        self.assertEqual("warn", term.lines[-1][0])
        self.assertIn("nothing was stored", term.lines[-1][1])
        self.assertFalse((self.state / user_settings.FILENAME).exists())

    @requirements("S19b-4")
    def test_the_switch_off_or_an_update_shows_and_runs_nothing(self):
        def never():
            raise AssertionError("the VM step read something")
        self.patch(effects, "podman_path", never)
        for update, switch in ((False, False), (True, True)):
            self.patch(effects, "containers_on", lambda switch=switch: switch)
            wizard, term = self.wizard([], update=update)
            wizard.vm_step()
            self.assertEqual(([], [], [], []), (term.menus, term.lines, term.bodies, self.ran))
        self.assertFalse((self.state / user_settings.FILENAME).exists())

    @requirements("S19b-4")
    def test_a_kept_machine_is_never_created_again(self):
        self.names = ["podman-machine-default", "cocolo"]
        wizard, term = self.wizard([])
        wizard.vm_step()
        self.assertEqual(([], []), (term.menus, self.ran))
        self.assertEqual("warn", term.lines[-1][0])
        self.assertIn("does not name it", term.lines[-1][1])
        user_settings.store_machine(self.state, {"name": "cocolo", "memory_mib": 4096, "cpus": 2, "disk_gib": 30,
                                                 "workspace_root": str(self.root), "workspace_base": str(self.base)})
        wizard, term = self.wizard([])
        wizard.vm_step()
        self.assertEqual(("ok", []), (term.lines[-1][0], self.ran))

    @requirements("S19b-4")
    def test_a_listing_that_fails_or_no_podman_asks_nothing(self):
        self.names = None
        wizard, term = self.wizard([])
        wizard.vm_step()
        self.assertEqual(([], "warn"), (term.menus, term.lines[-1][0]))
        self.patch(effects, "podman_path", lambda: None)
        wizard, term = self.wizard([])
        wizard.vm_step()
        self.assertEqual(([], "skip"), (term.menus, term.lines[-1][0]))
        self.assertIn("podman is not installed", term.lines[-1][1])
        self.assertEqual([], self.ran)

    @requirements("S19b-4")
    def test_the_machine_listing_is_read_only_and_names_are_plain(self):
        calls = []

        def guarded(argv, timeout):
            calls.append(list(argv))
            return cr.PodmanResult(0, "podman-machine-default*\ncocolo\n\n", "")
        self.patch(cr, "run_guarded", guarded)
        self.assertEqual(["podman-machine-default", "cocolo"], REAL_MACHINE_NAMES(PODMAN))
        self.assertEqual([[PODMAN, "machine", "list", "--format", "{{.Name}}"]], calls)
        self.patch(cr, "run_guarded", lambda argv, timeout: cr.PodmanResult(125, "", "Error"))
        self.assertIsNone(REAL_MACHINE_NAMES(PODMAN))

    @requirements("S19b-4")
    def test_the_switch_follows_the_runtimes_own_setting(self):
        self.patch(effects, "containers_on", REAL_CONTAINERS_ON)
        self.assertIsNone(container_launch.SETTINGS)
        self.assertFalse(effects.containers_on())
        with mock.patch.object(container_launch, "SETTINGS", object()):
            self.assertTrue(effects.containers_on())


REAL_MACHINE_NAMES = effects.machine_names
REAL_CONTAINERS_ON = effects.containers_on


if __name__ == "__main__":
    unittest.main()
