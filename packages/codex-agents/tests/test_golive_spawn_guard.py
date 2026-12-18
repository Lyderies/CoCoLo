"""S26 go-live U9 (GL-LAUNCH-2): the process-wide guard, exercised with real process starts.

Scenario layer: each case runs a fresh Python process that loads the launch boundary (which installs the guard) and
tries to start a stand-in client script named `codex` in a private temporary folder. The real provider client is never
started, the owner's state is never read (the runner-session records live in the temporary folder), nothing else is
switched on.
"""
import json
import subprocess
import sys
import textwrap
import unittest

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from tests import golive_native_paths as paths


class SpawnGuardTests(unittest.TestCase):
    __why_not_scenario__ = 'Real child processes; the provider client is a stand-in script in a private folder.'

    @requirements('GL-LAUNCH-2')
    def test_the_process_wide_guard_refuses_any_provider_spawn_during_a_runner_session(self):
        """The structural backstop: an audit hook in every process that loads the launch boundary refuses a spawn of
        a provider client (subprocess, os.posix_spawn, os.exec*), whatever path asked for it, while a runner session
        exists; other programs still start, and with no session the same provider spawn works as today."""
        folder = paths.private_folder(self)
        client = folder / 'bin' / 'codex'
        client.parent.mkdir()
        ran = folder / 'ran'
        client.write_text(f'#!/bin/sh\necho ran >> {ran}\n')
        client.chmod(0o700)
        script = textwrap.dedent('''
            import json, os, subprocess, sys
            from pathlib import Path
            sys.path.insert(0, sys.argv[1])
            from codex_agents import child_launch, git_plumbing
            root, client = Path(sys.argv[2]), sys.argv[3]
            child_launch.runner_sessions_root = lambda: root
            if sys.argv[4] == 'session':
                child_launch.register_runner_session('sess-guard', 'prj_guard')
            assert child_launch._GUARD_INSTALLED, 'import hook missing'
            results = {}
            def attempt(name, action):
                try:
                    action()
                    results[name] = 'started'
                except Exception as error:
                    results[name] = type(error).__name__ + ':' + str(error)[:80]
            attempt('popen', lambda: subprocess.run([client], check=True))
            attempt('shell', lambda: subprocess.run(client, shell=True, check=True))
            attempt('shell_exec', lambda: subprocess.run('exec ' + client, shell=True, check=True))
            attempt('posix_spawn', lambda: os.waitpid(os.posix_spawn(client, [client], {}), 0))
            attempt('non_git', lambda: subprocess.run(['/usr/bin/getconf', 'ARG_MAX'], env={}, capture_output=True, check=True))
            attempt('other', lambda: git_plumbing.run_git(git_plumbing.git_executable(), root.parent, 'version'))
            if sys.argv[4] == 'session':
                attempt('exec', lambda: os.execv(client, [client]))
            print(json.dumps(results))
        ''')
        def run(mode):
            done = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ORCHESTRATION_ROOT),
                                   str(folder / mode / 'runner-sessions'), str(client), mode],
                                  capture_output=True, text=True, timeout=60, env={'PATH': '/usr/bin:/bin'})
            self.assertEqual(0, done.returncode, done.stderr)
            return json.loads(done.stdout.strip().splitlines()[-1])
        (folder / 'session').mkdir(mode=0o700)
        (folder / 'none').mkdir(mode=0o700)
        refused = run('session')
        for name in ('popen', 'shell', 'shell_exec', 'posix_spawn', 'exec'):
            with self.subTest(spawn=name):
                self.assertTrue(refused[name].startswith('NativeLaunchRefused:'), refused)
        self.assertEqual('started', refused['non_git'], refused)
        self.assertEqual('started', refused['other'], refused)
        self.assertFalse(ran.exists(), 'a provider client ran on the host during a runner session')
        allowed = run('none')
        self.assertEqual({'popen': 'started', 'shell': 'started', 'shell_exec': 'started',
                          'posix_spawn': 'started', 'other': 'started', 'non_git': 'started'},
                         allowed)
        self.assertEqual(4, len(ran.read_text().splitlines()))


if __name__ == '__main__':
    unittest.main()
