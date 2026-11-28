"""S19 HM-5: the CoCoLo podman machine is running, mounts only the workspace root, has its memory size.

Fake podman only (`MachineFake`); no real machine is read, started or changed.
"""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest

import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from tests.test_container_machine import FORBIDDEN_VERBS, MachineFake, ROOT_DIR, spec
from tests.test_container_runtime import FakeHostFiles
from codex_agents import health_monitor as hm
from codex_agents import health_vm
from test_framework import requirements


def context(seconds=5.0):
    return hm.CheckContext(deadline=time.monotonic() + seconds, now_ms=time.time_ns() // 1_000_000,
                           since_last_pass_ms=None)


class VmCheckCase(unittest.TestCase):
    __why_not_scenario__ = 'A fake podman client; no real machine.'

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.state = Path(os.path.realpath(folder.name))
        self.host = FakeHostFiles()
        self.podman = MachineFake(self.host)
        self.podman.add_machine()
        self.live = False
        self.machine = spec()

    def check(self, **options):
        values = dict(spec=lambda: self.machine, runner=self.podman, host_files=self.host, runs_live=lambda: self.live)
        values.update(options)
        return health_vm.VmCheck(self.state, **values)

    def run_check(self, **options):
        return list(self.check(**options).run(context()))

    def codes(self, findings):
        return [(item.reason_code, item.outcome) for item in findings]


class StartTests(VmCheckCase):
    @requirements('S19-6')
    def test_a_stopped_machine_with_no_run_live_is_started(self):
        self.podman.add_machine(state='stopped')
        findings = self.run_check()
        self.assertEqual([('vm_started', 'fixed')], self.codes(findings))
        self.assertIn(('machine', 'start', 'cocolo'), [call[:3] for call in self.podman.calls])
        self.assertEqual('running', self.podman.machines['cocolo']['State'])
        self.assertEqual('machine', findings[0].scope)

    @requirements('S19-6')
    def test_a_start_that_fails_is_reported_and_tried_again_next_pass(self):
        self.podman.add_machine(state='stopped')
        self.podman.machine_fails_to_start = True
        check = self.check()
        self.assertEqual([('vm_start_failed', 'reported')], self.codes(check.run(context())))
        self.podman.machine_fails_to_start = False
        self.assertEqual([('vm_started', 'fixed')], self.codes(check.run(context())))

    @requirements('S19-7')
    def test_a_stopped_machine_with_a_run_live_is_reported_and_not_started(self):
        self.podman.add_machine(state='stopped')
        self.live = True
        findings = self.run_check()
        self.assertEqual([('vm_stopped_runs_live', 'reported')], self.codes(findings))
        self.assertNotIn('start', self.podman.verbs())
        self.assertEqual('stopped', self.podman.machines['cocolo']['State'])

    @requirements('S19-7')
    def test_a_live_run_that_cannot_be_told_counts_as_live(self):
        self.podman.add_machine(state='stopped')

        def unknown():
            raise OSError('unreadable')
        findings = self.run_check(runs_live=unknown)
        self.assertEqual([('vm_stopped_live_unknown', 'reported')], self.codes(findings))  # S19-7a (round 2)
        self.assertNotIn('start', self.podman.verbs())


class ReportTests(VmCheckCase):
    @requirements('S19-8')
    def test_a_healthy_running_machine_reports_nothing(self):
        self.assertEqual([], self.run_check())

    @requirements('S19-1')
    @requirements('S19-8')
    def test_an_extra_mount_is_reported_and_says_runs_are_refused(self):
        self.podman.machines['cocolo']['shares'] = [ROOT_DIR, '/mnt/owner-home']
        self.podman._sync_mounts('cocolo')
        findings = self.run_check()
        self.assertEqual([('vm_mounts', 'reported')], self.codes(findings))
        self.assertIn('refused', findings[0].text)
        self.assertNotIn('/mnt/owner-home', findings[0].text)  # a path of the owner's is not repeated

    @requirements('S19-2')
    def test_a_memory_size_other_than_set_is_reported(self):
        self.podman.machines['cocolo']['Memory'] = 8192
        self.assertEqual([('vm_memory', 'reported')], self.codes(self.run_check()))

    @requirements('S19-8')
    def test_a_missing_machine_is_reported_and_never_created(self):
        del self.podman.machines['cocolo']
        findings = self.run_check()
        self.assertEqual([('vm_missing', 'reported')], self.codes(findings))
        self.assertIn('setup', findings[0].text)
        self.assertFalse(self.podman.verbs() & set(FORBIDDEN_VERBS))

    @requirements('S19-8')
    def test_podman_not_answering_is_reported(self):
        self.podman.unreachable = True
        self.assertEqual([('vm_unreachable', 'reported')], self.codes(self.run_check()))

    @requirements('S19-3')
    def test_a_machine_that_is_not_cocolos_is_never_touched(self):
        self.podman.add_machine('podman-machine-default', state='stopped')
        self.machine = spec(name='podman-machine-default')
        findings = self.run_check()
        self.assertEqual([('vm_not_cocolo', 'reported')], self.codes(findings))
        self.assertEqual([], self.podman.machine_calls())

    @requirements('S19-8')
    def test_no_machine_setting_means_no_podman_call(self):
        self.assertEqual([], self.run_check(spec=lambda: None))
        self.assertEqual([], self.podman.calls)

    @requirements('S19-9')
    def test_only_inspect_start_and_reads_are_ever_issued(self):
        self.podman.add_machine(state='stopped')
        check = self.check()
        check.run(context())
        self.podman.machines['cocolo']['shares'] = ['/x']
        self.podman._sync_mounts('cocolo')
        check.run(context())
        self.assertFalse(self.podman.verbs() & set(FORBIDDEN_VERBS), self.podman.machine_calls())
        self.assertLessEqual(self.podman.verbs(), {'inspect', 'start', 'ssh'})

    @requirements('S19-8')
    def test_a_check_that_is_cut_short_leaves_its_worker_and_is_never_doubled(self):
        gate, starts = [], []

        class Slow(MachineFake):
            def __call__(self, args, timeout):
                if tuple(args[:2]) == ('machine', 'start'):
                    starts.append(1)
                    while not gate:
                        time.sleep(0.01)
                return super().__call__(args, timeout)
        self.podman = Slow(self.host)
        self.podman.add_machine(state='stopped')
        check = self.check()
        self.assertEqual([], list(check.run(context(0.3))))  # cut at its share; the start goes on
        self.assertEqual([], list(check.run(context(0.3))))  # still running: never a second worker
        self.assertEqual(1, len(starts))
        gate.append(1)
        deadline = time.monotonic() + 5
        found = []
        while not found and time.monotonic() < deadline:
            found = list(check.run(context(0.5)))
        self.assertEqual([('vm_started', 'fixed')], self.codes(found))


class JournalLiveTests(VmCheckCase):
    """The default live-run test reads the launch journals of the state root (read only)."""

    def journal(self, *tokens):
        folder = self.state / 'projects' / ('prj_' + 'a' * 32) / 'launches'
        folder.mkdir(parents=True)
        for path in (folder.parent.parent, folder.parent, folder):
            os.chmod(path, 0o700)
        for token in tokens:
            (folder / (token + '.json')).write_text('{}')

    @requirements('S19-7')
    def test_a_container_entry_in_a_project_journal_is_a_live_run(self):
        self.journal('lnc_' + '1' * 32)
        self.podman.add_machine(state='stopped')
        findings = list(health_vm.VmCheck(self.state, spec=lambda: self.machine, runner=self.podman,
                                          host_files=self.host).run(context()))
        self.assertEqual([('vm_stopped_runs_live', 'reported')], self.codes(findings))
        self.assertNotIn('start', self.podman.verbs())

    @requirements('S19-6')
    def test_no_journal_entry_and_no_projects_folder_is_no_live_run(self):
        self.podman.add_machine(state='stopped')
        findings = list(health_vm.VmCheck(self.state, spec=lambda: self.machine, runner=self.podman,
                                          host_files=self.host).run(context()))
        self.assertEqual([('vm_started', 'fixed')], self.codes(findings))


class LiveUnknownTests(VmCheckCase):
    """S19-7a (round 2, review HIGH-1): a live set that cannot be told never starts the machine, never says fixed."""

    def project(self, name='prj_' + 'a' * 32):
        folder = self.state / 'projects' / name
        folder.mkdir(parents=True)
        for path in (folder.parent, folder):
            os.chmod(path, 0o700)
        return folder

    def default_check(self):
        return health_vm.VmCheck(self.state, spec=lambda: self.machine, runner=self.podman, host_files=self.host)

    def assert_unknown_and_not_started(self, findings):
        self.assertEqual([('vm_stopped_live_unknown', 'reported')], self.codes(findings))
        self.assertNotIn('start', self.podman.verbs())
        self.assertEqual('stopped', self.podman.machines['cocolo']['State'])
        self.assertNotIn('fixed', [item.outcome for item in findings])
        self.assertIn('could not be told', findings[0].text)

    @requirements('S19-7a')
    def test_a_journal_folder_container_tokens_cannot_read_is_unknown(self):
        from codex_agents.launch_journal import container_tokens
        launches = self.project() / 'launches'
        launches.mkdir()
        os.chmod(launches, 0o755)  # not owner-only: container_tokens answers None (its real contract)
        (launches / ('lnc_' + '1' * 32 + '.json')).write_text('{}')
        self.assertIsNone(container_tokens(launches))
        self.podman.add_machine(state='stopped')
        self.assert_unknown_and_not_started(list(self.default_check().run(context())))

    @requirements('S19-7a')
    def test_a_launches_path_that_is_not_a_folder_is_unknown(self):
        (self.project() / 'launches').write_text('not a folder')
        self.podman.add_machine(state='stopped')
        self.assert_unknown_and_not_started(list(self.default_check().run(context())))

    @requirements('S19-7a')
    def test_a_projects_folder_that_cannot_be_listed_is_unknown(self):
        self.project()
        projects = self.state / 'projects'
        os.chmod(projects, 0o000)
        self.addCleanup(os.chmod, projects, 0o700)
        self.podman.add_machine(state='stopped')
        self.assert_unknown_and_not_started(list(self.default_check().run(context())))

    @requirements('S19-7a')
    def test_an_answer_that_is_not_true_or_false_is_unknown(self):
        def raises():
            raise OSError('unreadable')
        for answer in (lambda: None, lambda: 'maybe', lambda: 1, lambda: set(), raises):
            self.podman = MachineFake(self.host)
            self.podman.add_machine(state='stopped')
            self.assert_unknown_and_not_started(self.run_check(runs_live=answer))

    @requirements('S19-7a')
    def test_a_project_with_no_launches_folder_holds_no_run(self):
        self.project()
        self.podman.add_machine(state='stopped')
        self.assertEqual([('vm_started', 'fixed')], self.codes(list(self.default_check().run(context()))))


class RegisterTests(VmCheckCase):
    @requirements('S19-8')
    def test_register_adds_the_check_to_a_monitor(self):
        class Monitor:
            checks = []

            def register(self, check):
                self.checks.append(check)

        class State:
            root = self.state
        monitor = Monitor()
        check = health_vm.register(monitor, State(), spec=lambda: None)
        self.assertEqual([check], monitor.checks)
        self.assertEqual('vm', check.name)


if __name__ == '__main__':
    unittest.main()
