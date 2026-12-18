"""S37-R8b-8a: close after an update on real processes, with no substituted store, lane or transport.

The owner's installed 0.8.69 (the vendored `git archive b63b6f5c`, as tests.test_b4t_native_p69) runs its own
collector and service from its launch copy. Its own CLI opens an orchestration. This build's update takes the project
over; then this build's unmodified CLI starts this build's service and closes the orchestration opened before the
update. The earlier-runtime hint must be published by the real host (its writer thread computes the chain) and the
real close must succeed. Run outside the builder sandbox: COCOLO_TEST_B4T_SKIP_SOCKETS=1 is the builder's gate only.
"""
import json
import os
import subprocess
import sys
import unittest

import tests.support  # noqa: F401
from tests import test_b4t_native_p69 as p69
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP, run_installed_takeover
from tests.test_project_start import StarterBase, wait_for
from tests.test_host_commands import install_package
from test_framework import requirements


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary must rerun: this builder is forbidden to run socket tests')
class NativeCloseAfterUpdateTests(StarterBase):
    # The real 0.8.69 launch-copy world of tests.test_b4t_native_p69, reused without collecting its tests here.
    setUp = p69.RealP69LaunchCopyTests.setUp

    def relaunch(self):
        """This build's collector, started by the takeover (p69's relaunch, one constant shorter). The 0.8.69 service it
        replaces ran for seconds, inside START_PROBATION_SECONDS, so its stop counts as a failed start and the starter
        waits START_BACKOFF_FIRST_SECONDS (30 s) before serving the updated project; on a real install the old service
        ran far longer. The first back-off is cut to the test's recheck so the test does not wait on its own timing."""
        if self.collector is not None:
            self.held.append(self.collector)
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 0.5})

    run_update = p69.RealP69LaunchCopyTests.run_update

    def install_update(self, plan):
        """setup's installed step after the takeover (0.8.101: the collector starts here, not in the takeover)."""
        return run_installed_takeover(self.state, self.project, lambda document: self.relaunch())

    def finish_update(self):
        """The rest of the update, as setup does it after the takeover: this build's files are installed into the project,
        its protected runtime copy is written and the collector's launch record names it; the collector's starter then
        serves the project from that copy. Since D-UPD-1 U1 (decision 1026) a service starts only from the project's
        protected or installed runtime, never from a clone, so a project still holding 0.8.69's files gets no service
        from this tree; the takeover alone (run_update) no longer stands for a finished update. On a real install the CLI
        would also start the service from the copy in ~/.codex; here the copy lies under a temporary folder, which a CLI
        refuses as a launch target, so the collector's starter (run with the test's home and temp roots) serves it."""
        from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
        from codex_agents.project_host_client import _hinted_host
        from codex_agents import host_commands
        install_package(self.project)
        with self.located():  # setup's install-codex-rule step: the copy is bound to the clone that ran setup
            copy, _ = host_commands.install_runtime_copy(self.project, {'HOME': str(self.home)},
                                                         host_commands.installer_root(ORCHESTRATION_ROOT))
        self.assertEqual(COLLECTOR_RUNTIME_DIGEST, copy.name)
        # Setup's launch record, through the running collector of this runtime (cli._launch_recorder).
        CollectorClient(self.state.socket, timeout=30).record_launch(self.project, str(copy), copy.name)
        wait_for(self, lambda: (lambda found: found if found is not None and found[2] is True
                                and found[0].runtime_digest == COLLECTOR_RUNTIME_DIGEST else None)(
            _hinted_host(self.paths, self.project, any_runtime=True)), 45,
            lambda: 'this build\'s starter never served the updated project: '
                    + (self.base / 'collector.err').read_text()[-2000:])

    def cli(self, orchestration, command, *args, expected=0):
        env = {k: v for k, v in os.environ.items()
               if not any(s in k.upper() for s in ('API_KEY', 'ACCESS_TOKEN', 'SECRET'))}
        for variable in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID'):
            env.pop(variable, None)
        env.update(CODEX_THREAD_ID='s37g-primary', TMPDIR=SHORT_TMP)
        done = subprocess.run([sys.executable, *self.python_flags('-I', '-S'), str(orchestration / 'cli.py'), command,
                               '--state-root', str(self.state.root), '--project-root', str(self.project), *args],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=90, check=False)
        self.assertEqual(expected, done.returncode, (done.stdout + done.stderr).decode(errors='replace')[-3000:])
        return json.loads(done.stdout)

    @requirements('S37-R8b-8a', 'S37-R8b-1', 'S37-R8b-8',
                  why_not_scenario='Real 0.8.69 service and CLI, the real update, then this build\'s real CLI and '
                                   'service: native enrollment, sockets, writer thread and hint file.')
    def test_R8b_8a_real_host_publishes_the_hint_and_the_real_cli_closes_after_an_update(self):
        from codex_agents.client_runtime import read_earlier_runtimes, read_runtime_hint, runtime_hint_path
        from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST
        from codex_agents.takeover_preflight import read_plan
        # The archived 0.8.69 package tree (an installed copy accepts only the default state root).
        older = self.base / 'p69/packages/codex-agents/native-package/.codex/orchestration'
        opened = self.cli(older, 'learning-open-orchestration', '--request-id', 's37g-open-before-update')
        self.assertEqual(('active', 1, 'codex-host-v1'), (opened['status'], opened['sequence'], opened['client_version']))
        earlier = opened['scope']['runtime_digest']
        self.assertEqual(p69.P69_DIGEST, earlier)
        self.assertNotEqual(COLLECTOR_RUNTIME_DIGEST, earlier)
        handle = opened['orchestration_handle']

        plan = read_plan(self.state, self.project)
        # 0.8.101: the takeover authorizes; the collector starts only when the installer calls installed().
        self.assertEqual('authorized', self.run_update(plan)['phase'])
        self.assertEqual('installed', self.install_update(plan)['phase'])
        self.finish_update()
        target = ('--orchestration-handle', handle)
        # This build's CLI starts this build's service; the orchestration's own scope is the earlier runtime's.
        status = self.cli(ORCHESTRATION_ROOT, 'learning-orchestration-status', *target, expected=2)
        self.assertEqual('history_orchestration_other_scope', status['reason_code'])
        scope = read_runtime_hint(self.paths, self.project)[0]
        self.assertEqual(COLLECTOR_RUNTIME_DIGEST, scope.runtime_digest)

        closed = self.cli(ORCHESTRATION_ROOT, 'learning-close-orchestration', *target, '--status', 'completed',
                          '--request-id', 's37g-close-after-update')
        self.assertEqual((True, 'completed', 2, True), (closed['ready'], closed['status'], closed['sequence'],
                                                         closed['opened_before_update']))
        self.assertEqual('Closed. It was opened before CoCoLo was updated.', closed['message'])
        self.assertEqual(earlier, closed['current']['snapshot']['scope']['runtime_digest'])
        # The real host's published hint names the earlier runtime it took over (S37-R8b-8 on a real install).
        published = json.loads(runtime_hint_path(self.paths, self.project).read_bytes())
        self.assertEqual([earlier], published.get('earlier_runtime_digests'))
        self.assertEqual([earlier], read_earlier_runtimes(self.paths, self.project, scope))
        # Exact replay of the same close is the known receipt, not a second close.
        again = self.cli(ORCHESTRATION_ROOT, 'learning-close-orchestration', *target, '--status', 'completed',
                         '--expected-sequence', '1', '--request-id', 's37g-close-after-update')
        self.assertEqual(('completed', 2, True), (again['status'], again['sequence'], again['known']))


if __name__ == '__main__':
    unittest.main()
