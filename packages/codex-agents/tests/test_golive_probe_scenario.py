"""U19 isolated process diagnostics; only harmless Python helpers are started."""
import json
import subprocess
import sys
import tempfile
import unittest
from tests import test_golive_probe as component
from test_framework import requirements

ROOT = component.ROOT
probe = component.probe


@requirements('GL-LIVE-1', why_not_scenario='Isolated process containment diagnostics; no live engine or end-user flow.')
class NativeScenarioTests(unittest.TestCase):
    engine = component.CollectorTests.engine

    @requirements('U19-ACCEPT-A4')
    def test_a4_direct_fork_exec_is_refused_and_counted(self):
        script = """import sys,json
sys.path.insert(0,sys.argv[1])
import s26_probe_native as native
attempts=native.install_process_barrier()
import _posixsubprocess
try: _posixsubprocess.fork_exec()
except native.ProcessCreationRefused: refused=True
except TypeError: refused=False
else: refused=False
print(json.dumps({'refused':refused,'attempts':attempts}))
"""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT / 'scripts')],
                capture_output=True, text=True, timeout=15,
                env={'HOME': directory, 'TMPDIR': directory, 'PATH': '/usr/bin:/bin', 'COCOLO_SKIP_REAL_PODMAN': '1'})
        self.assertEqual(0, result.returncode, result.stderr)
        facts = json.loads(result.stdout)
        self.assertTrue(facts['refused'], facts)
        self.assertEqual(['_posixsubprocess.fork_exec'], facts['attempts'])

    @requirements('U19-FIX-R2-R2')
    def test_r2_captured_factory_and_os_creation_are_audited(self):
        import subprocess
        import sys
        # Even on the red run the command cannot execute: it does not exist.
        script = """import sys,subprocess,os,json
captured=subprocess.Popen
sys.path.insert(0,sys.argv[1]); sys.path.insert(0,sys.argv[2])
import s26_probe_native as native
assert callable(getattr(native,'install_process_barrier',None)), 'process-level barrier missing'
attempts=native.install_process_barrier()
def factory(popen=captured): popen(['/nonexistent-u19-process'])
for action in (factory, lambda: os.execv('/nonexistent-u19-process',['fixture']),
               lambda: os.posix_spawn('/nonexistent-u19-process',['fixture'],{}),
               lambda: os.fork()):
 try: action()
 except native.ProcessCreationRefused: pass
 else: raise AssertionError('process creation was not refused')
assert attempts == ['subprocess.Popen','os.exec','os.posix_spawn','os.fork'], attempts
print(json.dumps(attempts))
"""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT / 'scripts'),
                                     str(ROOT / 'packages/codex-agents/native-package/.codex/orchestration')],
                                    capture_output=True, text=True, timeout=15,
                                    env={'HOME': directory, 'TMPDIR': directory, 'PATH': '/usr/bin:/bin',
                                         'COCOLO_SKIP_REAL_PODMAN': '1'})
        self.assertEqual(0, result.returncode, result.stderr)


    @requirements('U19-FIX-R2-R2')
    def test_r2_real_helper_and_captured_route_attempt_accounting(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            engine.native_scope()
            result = engine.collect('no-native-model-process-during-runner-session')
            self.assertTrue(result['session_registered'])
            self.assertTrue(result['all_paths_refused'], result)
            self.assertTrue(result['no_host_provider_spawn'], result)
            script = """import sys,subprocess,json
from pathlib import Path
captured=subprocess.Popen
sys.path.insert(0,sys.argv[1]);sys.path.insert(0,sys.argv[2])
import s26_probe_native as native
assert not any(name.startswith('codex_agents.adapters') for name in sys.modules)
native.install_process_barrier()
from codex_agents import child_launch,host_paths
root=Path(sys.argv[3]);host_paths.default_state_root=lambda:root
receipt=child_launch.register_runner_session('u19-test','prj_'+'1'*32)
original=native.drivers
def drivers(fixture,popen):
 calls=original(fixture,popen)
 def captured_route(factory=captured): factory(['/nonexistent-u19-process'])
 calls['adapters/codex.py:CodexAdapter.bridge_run_codex']=captured_route
 return calls
native.drivers=drivers
try: print(json.dumps(native.collect(root)))
finally: child_launch.retire_runner_session('u19-test',receipt)
"""
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT / 'scripts'),
                str(ROOT / 'packages/codex-agents/native-package/.codex/orchestration'), str(engine.state)],
                capture_output=True, text=True, timeout=15,
                env={'HOME': str(engine.state), 'PATH': '/usr/bin:/bin', 'COCOLO_SKIP_REAL_PODMAN': '1'})
            self.assertEqual(0, result.returncode, result.stderr)
            facts = json.loads(result.stdout)
            self.assertFalse(facts['all_paths_refused'])
            self.assertFalse(facts['no_host_provider_spawn'])
            self.assertIn('subprocess.Popen', facts['attempted'])


    @requirements('GL-SCOPE-1', 'U19-FIX-R1-A2', 'U19-ACCEPT-A1')
    def test_a2_actual_native_routes_and_process_sentinel(self):
        self.assertTrue(callable(getattr(probe, 'native_route_evidence', None)), 'actual native routes must run')
        script = """import sys,json
from pathlib import Path
from unittest import mock
sys.path.insert(0,sys.argv[1])
from s26_probe_native import install_process_barrier
install_process_barrier()
import probe_s26_container as probe
from codex_agents import child_launch,host_paths
root=Path(sys.argv[2]).resolve();host_paths.default_state_root=lambda:root
receipt=child_launch.register_runner_session('u19-fix','prj_'+'1'*32)
try:
 result=probe.native_route_evidence(root)
 with mock.patch.object(probe.CodexAdapter,'bridge_run_codex',side_effect=lambda *a,**k:
                        probe.subprocess.Popen(['/not-a-real-provider','probe'])):
  mutation=probe.native_route_evidence(root)
 print(json.dumps([result,mutation]))
finally: child_launch.retire_runner_session('u19-fix',receipt)
"""
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run([sys.executable, '-I', '-B', '-c', script,
                str(ROOT / 'scripts'), directory], capture_output=True, text=True, timeout=15,
                env={'HOME': directory, 'TMPDIR': directory, 'PATH': '/usr/bin:/bin', 'COCOLO_SKIP_REAL_PODMAN': '1'})
        self.assertEqual(0, completed.returncode, completed.stderr)
        result, mutation = json.loads(completed.stdout)
        self.assertTrue(result['all_paths_refused'], result)
        self.assertTrue(result['no_host_provider_spawn'])
        self.assertEqual({'runner', 'restricted', 'bridge', 'gate', 'observation', 'billing'}, set(result['routes']))
        result = mutation
        self.assertFalse(result['all_paths_refused'])
        self.assertFalse(result['no_host_provider_spawn'])

    @requirements('U19-ACCEPT-A4')
    def test_a4_captured_fork_exec_is_audited_before_creation(self):
        script = """import sys,json,os,_posixsubprocess
captured=_posixsubprocess.fork_exec
sys.path.insert(0,sys.argv[1])
import s26_probe_native as native
attempts=native.install_process_barrier()
# A second audit hook keeps the red run safe: no fork occurs even if the probe misses it.
def emergency(event,args):
 if event == '_posixsubprocess.fork_exec': raise RuntimeError('test safety barrier')
sys.addaudithook(emergency)
read,write=os.pipe()
try:
 try:
  captured(['/nonexistent-u19-process'],[b'/nonexistent-u19-process'],False,(),None,None,
           -1,-1,-1,-1,-1,-1,read,write,True,False,-1,None,None,None,-1,None)
 except native.ProcessCreationRefused: refused=True
 except Exception: refused=False
 else: refused=False
finally:
 os.close(read);os.close(write)
print(json.dumps({'refused':refused,'attempts':attempts}))
"""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT / 'scripts')],
                capture_output=True, text=True, timeout=15,
                env={'HOME': directory, 'TMPDIR': directory, 'PATH': '/usr/bin:/bin', 'COCOLO_SKIP_REAL_PODMAN': '1'})
        self.assertEqual(0, result.returncode, result.stderr)
        facts = json.loads(result.stdout)
        self.assertTrue(facts['refused'], facts)
        self.assertEqual(['_posixsubprocess.fork_exec'], facts['attempts'])
