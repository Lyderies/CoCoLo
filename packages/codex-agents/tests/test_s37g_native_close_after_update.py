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
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP
from tests.test_project_start import StarterBase
from test_framework import requirements


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary must rerun: this builder is forbidden to run socket tests')
class NativeCloseAfterUpdateTests(StarterBase):
    # The real 0.8.69 launch-copy world of tests.test_b4t_native_p69, reused without collecting its tests here.
    setUp = p69.RealP69LaunchCopyTests.setUp
    relaunch = p69.RealP69LaunchCopyTests.relaunch
    run_update = p69.RealP69LaunchCopyTests.run_update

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

        self.assertEqual('account_done', self.run_update(read_plan(self.state, self.project))['phase'])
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
