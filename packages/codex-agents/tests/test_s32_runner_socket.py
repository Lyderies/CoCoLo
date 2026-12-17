"""API-1 process/socket proof. PRIMARY ONLY: builder is forbidden to open sockets."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from test_framework import requirements
from tests.runner_owner_support import registered_store
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP, owner_state_environment


class RunnerSocketTests(unittest.TestCase):
    __why_not_scenario__ = 'A headless core is killed while a separate fake-provider runner continues through file commands.'
    @requirements('API-1')
    def test_core_death_does_not_own_runner(self):
        with tempfile.TemporaryDirectory(prefix='s32-', dir=SHORT_TMP) as directory:
            root = Path(directory)
            project = root / 'project'
            project.mkdir(mode=0o700)
            env = {**os.environ, **owner_state_environment(self)}
            store = registered_store(project, Path(env['XDG_STATE_HOME']) / 'codex-agents')
            records = store.root / 'records'
            records.mkdir(mode=0o700)
            socket_dir = root / 's'
            socket_dir.mkdir(mode=0o700)
            address = socket_dir / 'c.sock'
            package_root = Path(os.environ.get('COCOLO_TEST_S32_RUNTIME', str(ORCHESTRATION_ROOT)))
            source = Path(__file__).resolve().parent.parent
            scripts = Path(__file__).resolve().parents[3] / 'scripts'
            bootstrap = ('import sys; sys.path[:0]=sys.argv[1:3]; import tests.support; '
                         'sys.path.insert(0,sys.argv[3]); ')
            runner_code = bootstrap + 'from tests.s32_runner_process import main; sys.exit(main(sys.argv[4],sys.argv[5]))'
            core_code = ('import sys; sys.path.insert(0,sys.argv[1]); from codex_agents.core_api import main; '
                         'sys.exit(main(sys.argv[2:]))')
            log = root / 'fake.jsonl'
            env['FAKE_LOG'] = str(log)
            core = subprocess.Popen([sys.executable, '-I', '-B', '-c', core_code, str(package_root),
                                     '--records', str(records), '--socket', str(address)],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            runner = subprocess.Popen([sys.executable, '-I', '-B', '-c', runner_code, str(source), str(scripts),
                str(package_root), str(project), str(Path(__file__).parent / 'fixtures/s32/fake_agent.py')],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            try:
                def wait_for(predicate):
                    end = time.monotonic() + 8
                    while time.monotonic() < end:
                        if predicate():
                            return
                        self.assertIsNone(runner.poll(), 'fake runner died')
                        time.sleep(0.02)
                    self.fail('fixture did not reach expected durable state')

                wait_for(lambda: address.exists() and log.exists() and '"user"' in log.read_text())
                self.assertIsNone(core.poll(), 'headless core did not start')
                core.kill()
                core.communicate(timeout=3)
                self.assertLess(core.returncode, 0)
                cli = package_root / 'cli.py'
                say = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', str(cli),
                                      'orch', 'say', 'continue after core death', '--project', str(project)],
                                     env=env, capture_output=True, timeout=8)
                self.assertEqual(0, say.returncode, say.stderr.decode())
                wait_for(lambda: 'continue after core death' in log.read_text())
                self.assertIsNone(runner.poll())
                status = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', str(cli),
                                         'orch', 'status', '--project', str(project)], env=env,
                                         capture_output=True, timeout=8)
                self.assertEqual(0, status.returncode, status.stderr.decode())
                self.assertGreaterEqual(json.loads(status.stdout)['responses'], 1)
            finally:
                for proc in (runner, core):
                    if proc.poll() is None:
                        proc.terminate()
                    try:
                        proc.communicate(timeout=6)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.communicate(timeout=3)
