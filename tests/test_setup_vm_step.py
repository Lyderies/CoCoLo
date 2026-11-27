"""S19-5: setup's VM step is a pick-list that asks and never acts (SW-10, decision 85).

Pure decisions: no process, no podman, no file. The plan the step returns is data that a later, separately
consented step would run; nothing here runs it.
"""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATION = ROOT / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(1, str(ORCHESTRATION))

from setup_wizard import steps  # noqa: E402
from codex_agents import container_runtime as cr  # noqa: E402
from test_framework import requirements  # noqa: E402

WORKSPACES = "/mnt/cocolo-workspaces"
BASE = "/mnt"  # the workspace base (S19-1a); /mnt does not exist on a Mac, so nothing resolves


class VmStepTests(unittest.TestCase):
    __why_not_scenario__ = "Pure decisions over given values; no podman, process or file."

    def forbid_running(self):
        def boom(*args, **kwargs):
            raise AssertionError("the VM step ran something")
        stack = mock.patch.multiple(subprocess, run=boom, Popen=boom, call=boom, check_call=boom, check_output=boom)
        stack.start()
        self.addCleanup(stack.stop)
        patch = mock.patch("os.system", boom)
        patch.start()
        self.addCleanup(patch.stop)

    @requirements("S19-5")
    def test_on_a_mac_with_podman_and_no_cocolo_machine_it_asks_with_three_sizes_and_not_now(self):
        self.forbid_running()
        question = steps.vm_question("Darwin", "/opt/podman/bin/podman", ["podman-machine-default"])
        self.assertEqual("ask", question.kind)
        self.assertEqual(4, len(question.items))
        self.assertTrue(question.items[-1].startswith("Not now"))
        self.assertIn("Recommended", question.items[question.default])
        text = " ".join(question.items) + question.explanation
        for word in ("memory", "disk"):
            self.assertIn(word, text)
        self.assertIn("your own", question.explanation.lower())  # the owner's machine is named as left alone
        self.assertNotIn("Traceback", text)

    @requirements("S19-5")
    def test_asking_gives_no_plan_and_a_choice_gives_exactly_the_init_command(self):
        self.forbid_running()
        question = steps.vm_question("Darwin", "/opt/podman/bin/podman", [])
        # Choosing nothing yet: the question holds no command anywhere.
        self.assertFalse([value for value in vars(question).values() if isinstance(value, (tuple, list))
                          and value and isinstance(value[0], tuple)])
        not_now = steps.vm_plan(question, len(question.items) - 1, WORKSPACES)
        self.assertIsNone(not_now.argv)
        self.assertIn("read-only", not_now.note)
        chosen = steps.vm_plan(question, question.default, WORKSPACES, BASE)
        self.assertEqual("machine", chosen.argv[0])
        self.assertEqual("init", chosen.argv[1])
        self.assertNotIn("--now", chosen.argv)  # created stopped; starting is the health check's job

    @requirements("S19-5")
    def test_every_size_plan_equals_the_runtimes_own_plan_and_is_not_below_its_minimum(self):
        question = steps.vm_question("Darwin", "/opt/podman/bin/podman", [])
        for index, size in enumerate(steps.VM_SIZES):
            plan = steps.vm_plan(question, index, WORKSPACES, BASE)
            spec = cr.MachineSpec(name="cocolo", workspace_root=WORKSPACES, memory_mib=size.memory_mib,
                                  cpus=size.cpus, disk_gib=size.disk_gib, workspace_base=BASE)
            self.assertEqual(list(cr.machine_init_args(spec)), list(plan.argv), size.key)
        smallest = steps.VM_SIZES[0]
        self.assertEqual((cr.MIN_MACHINE_MEMORY_MIB, cr.MIN_MACHINE_CPUS, cr.MIN_MACHINE_DISK_GIB),
                         (smallest.memory_mib, smallest.cpus, smallest.disk_gib))

    @requirements("S19-5")
    def test_an_unsafe_workspace_folder_gives_no_plan(self):
        question = steps.vm_question("Darwin", "/opt/podman/bin/podman", [])
        for bad in ("/", "/Users", "relative", ""):
            with self.assertRaises(steps.ChoiceError):
                steps.vm_plan(question, 1, bad, BASE)

    @requirements("S19-5")
    def test_an_existing_cocolo_machine_is_kept(self):
        question = steps.vm_question("Darwin", "/opt/podman/bin/podman", ["podman-machine-default", "cocolo"])
        self.assertEqual("keep", question.kind)
        self.assertEqual([], list(question.items))
        self.assertIsNone(steps.vm_plan(question, 0, WORKSPACES).argv)

    @requirements("S19-5")
    def test_no_question_without_podman_or_off_a_mac_and_the_reason_is_plain(self):
        missing = steps.vm_question("Darwin", None, [])
        self.assertEqual("skip", missing.kind)
        self.assertIn("podman is not installed", missing.explanation)
        self.assertIn("read-only", missing.explanation)
        linux = steps.vm_question("Linux", "/usr/bin/podman", [])
        self.assertEqual("skip", linux.kind)
        self.assertIn("no virtual machine", linux.explanation)
        for question in (missing, linux):
            self.assertEqual([], list(question.items))
            self.assertIsNone(steps.vm_plan(question, 0, WORKSPACES).argv)

    @requirements("S19-5")
    def test_a_choice_outside_the_list_is_refused(self):
        question = steps.vm_question("Darwin", "/opt/podman/bin/podman", [])
        for bad in (-1, len(question.items), 99):
            with self.assertRaises(steps.ChoiceError):
                steps.vm_plan(question, bad, WORKSPACES)


    @requirements("S19-5a")
    def test_an_existing_suffixed_cocolo_machine_is_kept_and_named(self):
        self.forbid_running()
        for machines, kept in ((["podman-machine-default", "cocolo-two"], "cocolo-two"),
                               (["cocolo-b", "cocolo-a"], "cocolo-a"), (["cocolo-two", "cocolo"], "cocolo")):
            question = steps.vm_question("Darwin", "/opt/podman/bin/podman", machines)
            self.assertEqual("keep", question.kind, machines)
            self.assertEqual(kept, question.machine)
            self.assertIn(kept, question.explanation)
            self.assertEqual([], list(question.items))
            self.assertIsNone(steps.vm_plan(question, 0, WORKSPACES).argv)
        for machines in (["podman-machine-default"], ["cocolo_x", "Cocolo", "cocolo-", "xcocolo"]):
            self.assertEqual("ask", steps.vm_question("Darwin", "/opt/podman/bin/podman", machines).kind, machines)


class VmRootTests(unittest.TestCase):
    """S19-1a in setup: vm_plan refuses the same roots as the runtime (the real home, ~, a symlink to it, outside
    the base) and plans the resolved root."""

    __why_not_scenario__ = "Real folders under a temporary directory; no podman, process or file write outside it."

    def setUp(self):
        import os
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.base = os.path.join(self.tmp, "base")
        self.root = os.path.join(self.base, "ws")
        os.makedirs(self.root)
        self.home = str(Path.home())
        os.symlink(self.home, os.path.join(self.base, "home-link"))
        os.symlink(self.root, os.path.join(self.base, "alias"))
        self.question = steps.vm_question("Darwin", "/opt/podman/bin/podman", [])

    @requirements("S19-1a")
    def test_vm_plan_refuses_the_home_its_parents_and_roots_outside_the_base(self):
        import os
        for root in (self.home, "~", "~/", os.path.join(self.base, "home-link"), os.path.dirname(self.home), "/",
                     self.base, self.tmp, os.path.join(self.root, "..", "..", "..")):
            with self.assertRaises(steps.ChoiceError, msg=root):
                steps.vm_plan(self.question, 1, root, self.base)
        with self.assertRaises(steps.ChoiceError):
            steps.vm_plan(self.question, 1, self.root)  # no base set

    @requirements("S19-1a")
    def test_vm_plan_carries_the_resolved_root_and_agrees_with_the_runtime(self):
        import os
        for given in (self.root, self.root + "/", os.path.join(self.base, "alias")):
            plan = steps.vm_plan(self.question, 1, given, self.base)
            self.assertIn(f"{self.root}:{self.root}", plan.argv)
        for root in (self.root, self.root + "/", os.path.join(self.base, "alias"), self.home, "~", self.base, "/",
                     os.path.join(self.base, "home-link"), os.path.dirname(self.home), "relative", ""):
            spec = cr.MachineSpec(name="cocolo", workspace_root=root, memory_mib=4096, cpus=2, disk_gib=30,
                                  workspace_base=self.base)
            runtime = cr.machine_init_args(spec)
            try:
                setup = list(steps.vm_plan(self.question, 1, root, self.base).argv)
            except steps.ChoiceError:
                setup = None
            self.assertEqual(None if isinstance(runtime, cr.Refusal) else list(runtime), setup, root)

    @requirements("S19-1d")
    def test_vm_plan_never_folds_case_on_a_case_sensitive_volume(self):
        import os
        base = os.path.join(self.tmp, "WorkspaceBase")
        os.makedirs(os.path.join(base, "ws"))

        def exact(path):
            here = "/"
            for part in [part for part in path.split("/") if part]:
                try:
                    if part not in os.listdir(here):
                        return None
                except OSError:
                    return None
                here = os.path.join(here, part)
            info = os.stat(here)
            return info.st_dev, info.st_ino
        with mock.patch.object(steps, "_vm_canonical", os.path.realpath), \
                mock.patch.object(steps, "_vm_identity", exact, create=True):
            with self.assertRaises(steps.ChoiceError):
                steps.vm_plan(self.question, 1, os.path.join(self.tmp, "workspacebase", "ws"), base)
            plan = steps.vm_plan(self.question, 1, os.path.join(base, "ws"), base)  # positive control
            self.assertIn(f"{base}/ws:{base}/ws", plan.argv)

if __name__ == "__main__":
    unittest.main()
