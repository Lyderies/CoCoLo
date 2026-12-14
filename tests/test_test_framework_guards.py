"""TF-1, TF-9..13, TF-17: real worker boundary tests with disposable local fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import parallel_tests  # noqa: E402
from test_framework import requirements  # noqa: E402


_worker_cache = None


def _cache():
    """The private bytecode cache, created on first use: other modules reuse this module's test classes
    (test_e2e_process_cleanup imports RunnerIntegrationTests) without running this module's setUpModule."""
    global _worker_cache
    if _worker_cache is None:
        # Each worker still gets its own interpreter and sticky guards. Compile the common framework/Hypothesis
        # imports once into a private cache; -B children can read it without writing into the checkout/venv.
        _worker_cache = tempfile.TemporaryDirectory(prefix='tf-worker-pyc-')
        unittest.addModuleCleanup(_worker_cache.cleanup)
        environment = {key: value for key, value in os.environ.items() if key != 'PYTHONDONTWRITEBYTECODE'}
        subprocess.run([sys.executable, '-X', f'pycache_prefix={_worker_cache.name}', '-c',
                        f'import sys; sys.path.insert(0, {str(ROOT / "scripts")!r}); '
                        'import asyncio, parallel_tests, test_worker; from test_profiles import activate; activate()'],
                       env=environment, capture_output=True, check=True, timeout=15)
    return _worker_cache


def setUpModule():
    from unittest.mock import patch
    unittest.enterModuleContext(patch.dict(os.environ, PYTHONPYCACHEPREFIX=_cache().name))


class WorkerTests(unittest.TestCase):
    def denied_probes(self, bodies, layer, bootstrap=''):
        """Independent negative cases in one real guarded worker per layer.

        Keep each case's markers and sticky violations separate: another case's
        denial or a nonzero aggregate exit must never hide an allowed operation.
        Import/bootstrap/allowed-operation probes still use separate workers.
        """
        with tempfile.TemporaryDirectory(prefix='tf-') as folder:
            root = Path(folder)
            source = ('import json as _probe_json, os as _probe_os, unittest\n'
                      'from pathlib import Path as _ProbePath\nclass Probe(unittest.TestCase):\n')
            names = []
            for index, body in enumerate(bodies):
                name = f'test_{index:03}'
                names.append(f'test_probe.Probe.{name}')
                case = root / name
                case.mkdir()
                source += (f'    def {name}(self):\n        _probe_os.chdir({str(case)!r})\n        try:\n' +
                           textwrap.indent(body, '            ') + '\n        finally:\n' +
                           "            _ProbePath('markers.json').write_text(_probe_json.dumps({n: _ProbePath(n).exists() for n in "
                           "('child', 'reached', 'fixture.sock', 'async-reached', 'elapsed-ok')}))\n")
            (root / 'test_probe.py').write_text(source)
            environment = {**os.environ, 'COCOLO_TEST_STAGE': 'unit' if layer == 'unit' else 'integration',
                           'COCOLO_TEST_LAYER': layer, 'COCOLO_TEST_MODULE': 'root:test_probe',
                           'COCOLO_TEST_RESULTS': str(root / 'results.json'), 'TMPDIR': folder}
            completed = subprocess.run([sys.executable, '-B', '-c', bootstrap + '\n' + parallel_tests._RUNNER, 'test_probe'],
                                       cwd=root, env=environment, capture_output=True, text=True, timeout=15)
            output = completed.stdout + completed.stderr
            self.assertTrue((root / 'results.json').is_file(), output)
            result = json.loads((root / 'results.json').read_text())
            self.assertEqual(len(bodies), result['tests'], output)
            self.assertEqual(set(names), set(result['outcomes']), output)
            replies = []
            for name in names:
                violations = [v for v in result['violations'] if v['test'] == name]
                self.assertTrue(violations, f'{name} did not trigger its own guard: {output}')
                self.assertEqual('failed', result['outcomes'][name], output)
                markers = json.loads((root / name.rsplit('.', 1)[-1] / 'markers.json').read_text())
                replies.append((completed.returncode, output, {'violations': violations, 'markers': markers}))
            return replies

    def probe(self, body, layer, before='', bootstrap=''):
        with tempfile.TemporaryDirectory(prefix='tf-') as folder:
            root = Path(folder)
            (root / 'test_probe.py').write_text(before + '\nimport unittest\nclass Probe(unittest.TestCase):\n' +
                                               '    def test_value(self):\n' + textwrap.indent(body, '        ') + '\n')
            environment = {**os.environ, 'COCOLO_TEST_STAGE': 'unit' if layer == 'unit' else 'integration',
                           'COCOLO_TEST_LAYER': layer, 'COCOLO_TEST_MODULE': 'root:test_probe',
                           'COCOLO_TEST_RESULTS': str(root / 'results.json'), 'TMPDIR': folder,
                           'PYTHONPYCACHEPREFIX': _cache().name}
            completed = subprocess.run([sys.executable, '-B', '-c', bootstrap + '\n' + parallel_tests._RUNNER, 'test_probe'],
                                       cwd=root, env=environment, capture_output=True, text=True, timeout=15)
            result = json.loads((root / 'results.json').read_text()) if (root / 'results.json').exists() else None
            if result is not None:
                result['markers'] = {name: (root / name).exists() for name in ('child', 'reached', 'fixture.sock', 'async-reached', 'elapsed-ok')}
            return completed.returncode, completed.stdout + completed.stderr, result

    @requirements('TF-10', why_not_scenario='Verify process apis are denied in unit and component before os effects using isolated framework fixtures.')
    def test_process_apis_are_denied_in_unit_and_component_before_os_effects(self):
        child = "from pathlib import Path; Path('child').write_text('started')"
        args = '[sys.executable, "-c", ' + repr(child) + ']'
        attempts = ['import subprocess,sys; subprocess.run(' + args + ')',
                    'import subprocess,sys; subprocess.Popen(' + args + ').wait()',
                    "import subprocess; subprocess.run(['/usr/bin/git', '--version'])",
                    "import os; os.system(" + repr('"' + sys.executable + '" -c "from pathlib import Path; Path(\'child\').write_text(\'started\')"') + ')']
        for name in ('spawnv', 'spawnve', 'spawnvp', 'spawnvpe'):
            if hasattr(os, name):
                attempts.append('import os,sys; os.' + name + '(os.P_WAIT, sys.executable, ' + args + (', os.environ' if name.endswith('e') else '') + ')')
        for name in ('execv', 'execve', 'execvp', 'execvpe'):
            if hasattr(os, name):
                attempts.append('import os,sys; os.' + name + '(sys.executable, ' + args + (', os.environ' if name.endswith('e') else '') + ')')
        for family in ('spawn', 'exec'):
            for suffix in ('l', 'le', 'lp', 'lpe'):
                name = family + suffix
                if hasattr(os, name):
                    prefix = 'os.P_WAIT, ' if family == 'spawn' else ''
                    attempts.append('import os,sys; os.' + name + '(' + prefix + 'sys.executable, sys.executable, "-c", ' + repr(child) + (', os.environ' if suffix.endswith('e') else '') + ')')
        for name in ('posix_spawn', 'posix_spawnp'):
            if hasattr(os, name):
                attempts.append('import os,sys; p=os.' + name + '(sys.executable,' + args + ',os.environ); os.waitpid(p,0)')
        for name in ('fork', 'forkpty'):
            if hasattr(os, name):
                attempts.append('import os\nfrom pathlib import Path\np = os.' + name + '()' + ('[0]' if name == 'forkpty' else '') + "\nif p == 0:\n    Path('child').write_text('started'); os._exit(0)\nelse:\n    os.waitpid(p,0)")
        for layer in ('unit', 'component'):
            for body, (code, output, result) in zip(attempts, self.denied_probes(attempts, layer), strict=True):
                with self.subTest(layer=layer, body=body):
                    self.assertIsNotNone(result, output)
                    self.assertFalse(result['markers']['child'], 'prohibited child actually started')
                    self.assertNotEqual(0, code, output)
                    self.assertIn(layer, output)
                    self.assertIn('root:test_probe', output)

    @requirements('TF-10', 'TF-11', why_not_scenario='Verify import time and caught denials still fail the worker using isolated framework fixtures.')
    def test_import_time_and_caught_denials_still_fail_the_worker(self):
        for layer in ('unit', 'component'):
            code, output, _ = self.probe('self.assertTrue(True)', layer,
                                       "import subprocess; subprocess.run(['true'])")
            self.assertNotEqual(0, code, output)
            first, second = self.denied_probes([
                'import socket\ntry:\n    socket.socket()\nexcept Exception:\n    pass\nfrom pathlib import Path\nPath("reached").write_text("yes")\nself.assertTrue(True)',
                "import subprocess\ntry:\n    subprocess.run(['true'])\nexcept Exception:\n    pass\nfrom pathlib import Path\nPath('reached').write_text('yes')"], layer)
            code, output, result = first
            self.assertNotEqual(0, code, output)
            self.assertTrue(result['violations'])
            self.assertTrue(result['markers']['reached'])
            code, output, result = second
            self.assertNotEqual(0, code, output)
            self.assertTrue(result['violations'])
            self.assertTrue(result['markers']['reached'])

    @requirements('TF-11', why_not_scenario='Verify socket creation pair bind and resolution are denied using isolated framework fixtures.')
    def test_socket_creation_pair_bind_and_resolution_are_denied(self):
        bodies = ("import socket; socket.socket()", "import socket; socket.socketpair()",
                  "import socket; socket.getaddrinfo('localhost', 80)",
                  "import socket; s=socket.socket(socket.AF_UNIX); s.bind('fixture.sock')")
        for layer in ('unit', 'component'):
            for body, (code, output, _) in zip(bodies, self.denied_probes(bodies, layer), strict=True):
                with self.subTest(layer=layer, body=body):
                    self.assertNotEqual(0, code, output)
                    self.assertIn('socket', output)


    @requirements('TF-11', why_not_scenario='Verify inherited socket methods and asyncio have no guard exemption using isolated framework fixtures.')
    def test_inherited_socket_methods_and_asyncio_have_no_guard_exemption(self):
        methods = [(name, args) for name, args in [('listen', '1'), ('accept', ''), ('sendmsg', "[b'fixture']")]
                   if hasattr(__import__('socket').socket, name)]
        bootstrap = f'import socket,builtins; builtins.TF_PAIRS = [socket.socketpair() for _ in range({len(methods)})]'
        bodies = [f'import builtins\nbuiltins.TF_PAIR = builtins.TF_PAIRS[{index}]\ntry:\n    builtins.TF_PAIR[0].' +
                  method + '(' + args + ')\nexcept Exception:\n    pass\nfinally:\n'
                  '    [s.close() for s in builtins.TF_PAIR]\nself.assertTrue(True)' for index, (method, args) in enumerate(methods)]
        for code, output, result in self.denied_probes(bodies, 'component', bootstrap):
            self.assertNotEqual(0, code, output)
            self.assertTrue(result['violations'])
        for layer in ('unit', 'component'):
            for api in ("asyncio.open_unix_connection('fixture.sock')", "asyncio.start_unix_server(lambda r,w: None,'fixture.sock')"):
                bootstrap = 'import asyncio,builtins; builtins.TF_LOOP=asyncio.new_event_loop()'
                body = ("import asyncio,builtins\nfrom pathlib import Path\nasync def exercise():\n    Path('async-reached').write_text('yes')\n    await " + api +
                        "\ntry:\n    builtins.TF_LOOP.run_until_complete(exercise())\nexcept Exception:\n    pass\nfinally:\n    builtins.TF_LOOP.close()")
                code, output, result = self.probe(body, layer, bootstrap=bootstrap)
                self.assertTrue(result['markers']['async-reached'], 'p04 Unix coroutine not reached')
                self.assertNotEqual(0, code, 'p04 Unix operation allowed: ' + api)
                self.assertIn('socket', output)
                self.assertTrue(any('socket' in v['operation'] for v in result['violations']))
                self.assertFalse(any('socketpair' in v['operation'] for v in result['violations']))
                self.assertFalse(result['markers']['fixture.sock'])

    @requirements('TF-12', why_not_scenario='Verify blocking unit waits fail but ready events and nonblocking polls pass using isolated framework fixtures.')
    def test_blocking_unit_waits_fail_but_ready_events_and_nonblocking_polls_pass(self):
        bodies = ('import time; time.sleep(.01)', 'import threading; threading.Event().wait(.01)',
                  'import select; select.select([], [], [], .01)',
                  'import threading\nc=threading.Condition()\nwith c:\n    c.wait(.01)')
        for body, (code, output, _) in zip(bodies, self.denied_probes(bodies, 'unit'), strict=True):
            with self.subTest(body=body):
                self.assertNotEqual(0, code, output)
        code, output, _ = self.probe(
            'import threading, select\ne=threading.Event()\ne.set()\nself.assertTrue(e.wait(10))\n'
            'self.assertEqual(([], [], []), select.select([], [], [], 0))', 'unit')
        self.assertEqual(0, code, output)

    @requirements('TF-13', why_not_scenario='Verify real process git and local socket contracts still work in allowed layers using isolated framework fixtures.')
    def test_real_process_git_and_local_socket_contracts_still_work_in_allowed_layers(self):
        body = ("import subprocess, socket, sys\n"
                "self.assertEqual(0, subprocess.run([sys.executable, '-c', 'pass']).returncode)\n"
                "self.assertEqual(0, subprocess.run(['git', '--version'], capture_output=True).returncode)\n"
                "a,b=socket.socketpair()\ntry:\n    a.send(b'ok'); self.assertEqual(b'ok', b.recv(2))\n"
                "finally:\n    a.close(); b.close()")
        for layer in ('crash', 'scenario', 'soak'):
            with self.subTest(layer=layer):
                code, output, _ = self.probe(body, layer)
                self.assertEqual(0, code, output)

    @requirements('TF-1', 'TF-5', 'TF-9', why_not_scenario='Verify machine results distinguish pass skip failure and import error using isolated framework fixtures.')
    def test_machine_results_distinguish_pass_skip_failure_and_import_error(self):
        for body, status in [('self.assertTrue(True)', 'passed'), ('self.skipTest("fixture")', 'skipped'),
                             ('self.assertEqual(1, 2)', 'failed')]:
            code, output, result = self.probe(body, 'component')
            self.assertIsNotNone(result, output)
            self.assertEqual(status, result['outcomes']['test_probe.Probe.test_value'])
            self.assertEqual(status != 'failed', code == 0, output)
        code, output, result = self.probe('pass', 'component', 'raise ValueError("broken import")')
        self.assertNotEqual(0, code)
        self.assertIn('error', result['outcomes'].values())
        # A failed batch must not hide a case that never hit its own guard.
        with self.assertRaisesRegex(AssertionError, 'did not trigger its own guard'):
            self.denied_probes(['import time; time.sleep(.01)', 'pass'], 'unit')

    @requirements('TF-17', why_not_scenario='Verify a failing hypothesis machine retains its reproducer and nonzero exit using isolated framework fixtures.')
    def test_a_failing_hypothesis_machine_retains_its_reproducer_and_nonzero_exit(self):
        before = ("from hypothesis import settings\nfrom hypothesis.stateful import RuleBasedStateMachine, rule\n"
                  "class Broken(RuleBasedStateMachine):\n    @rule()\n    def advance(self):\n        assert False\n"
                  "print('loaded profile', settings().max_examples, settings().derandomize, settings().deadline)\n"
                  "Generated=Broken.TestCase\n")
        code, output, result = self.probe('self.assertTrue(True)', 'component', before)
        self.assertNotEqual(0, code)
        self.assertIn('state.advance()', output)
        self.assertIn('loaded profile 100 True None', output)
        self.assertIn('failed', result['outcomes'].values())

    @requirements('TF-12', why_not_scenario='Verify review B1 thread start handshake and B2 cached selectors using isolated framework fixtures.')
    def test_review_B1_thread_start_handshake_and_B2_cached_selectors(self):
        code, output, result = self.probe('import threading\nt = threading.Thread(target=lambda: None)\nt.start()\nt.join(0)\nself.assertFalse(t.is_alive())', 'unit')
        self.assertEqual(0, code, output)
        selectors = [name for name in ('DefaultSelector', 'SelectSelector', 'PollSelector', 'EpollSelector')
                     if hasattr(__import__('selectors'), name)]
        bodies = ['import selectors\nwith selectors.' + name + '() as selector:\n    selector.select(1)' for name in selectors]
        for code, output, result in self.denied_probes(bodies, 'unit'):
            self.assertNotEqual(0, code, output)
            self.assertTrue(result['violations'])

    @requirements('TF-10', 'TF-11', why_not_scenario='Verify review A9 discovery hooks keep the declared guard using isolated framework fixtures.')
    def test_review_A9_discovery_hooks_keep_the_declared_guard(self):
        for layer in ('unit', 'component'):
            for action in ('socket.socket()', "subprocess.run(['true'])"):
                with self.subTest(layer=layer, action=action), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    (root / 'tests').mkdir()
                    (root / 'tests/test_hook.py').write_text('import unittest, socket, subprocess\ndef load_tests(loader, tests, pattern):\n    try:\n        ' + action + '\n    except Exception:\n        pass\n    return tests\n')
                    code = 'import sys,json; sys.path.insert(0,' + repr(str(ROOT / 'scripts')) + '); from test_framework import inventory_suite; print(json.dumps(inventory_suite("root", {"root:test_hook": ' + repr(layer) + '})))'
                    result = subprocess.run([sys.executable, '-B', '-c', code], cwd=root, capture_output=True, text=True, timeout=10)
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertIn('__import_guard__', result.stdout)

    @requirements('TF-11', why_not_scenario='Verify review C5 inherited and convenience socket apis in both layers using isolated framework fixtures.')
    def test_review_C5_inherited_and_convenience_socket_apis_in_both_layers(self):
        bodies = ["builtins.TF_SOCKET.bind('fixture.sock')", "builtins.TF_SOCKET.connect('absent.sock')",
                  "builtins.TF_SOCKET.connect_ex('absent.sock')", "builtins.TF_UDP.sendto(b'x',('127.0.0.1',9))",
                  "socket.create_connection(('127.0.0.1',9))", "socket.create_server(('127.0.0.1',0))",
                  "socket.fromfd(builtins.TF_SOCKET.fileno(),socket.AF_UNIX,socket.SOCK_STREAM)",
                  "socket.gethostbyname('localhost')", "socket.gethostbyaddr('127.0.0.1')",
                  "socket.getnameinfo(('127.0.0.1',9),0)"]
        bootstrap = ('import socket,builtins; builtins.TF_SOCKETS=[(socket.socket(socket.AF_UNIX), '
                     f'socket.socket(socket.AF_INET,socket.SOCK_DGRAM)) for _ in range({len(bodies)})]')
        cases = [f'import builtins\nbuiltins.TF_SOCKET,builtins.TF_UDP=builtins.TF_SOCKETS[{index}]\n'
                 'import socket,builtins,asyncio\ntry:\n    ' + body + '\nexcept Exception:\n    pass\nfinally:\n'
                 '    builtins.TF_SOCKET.close(); builtins.TF_UDP.close()' for index, body in enumerate(bodies)]
        for layer in ('unit', 'component'):
            for body, (code, output, result) in zip(bodies, self.denied_probes(cases, layer, bootstrap), strict=True):
                with self.subTest(layer=layer, body=body):
                    self.assertNotEqual(0, code, output)
                    self.assertTrue(result['violations'])
                    self.assertFalse(result['markers']['fixture.sock'])
            for api in ("asyncio.open_connection('127.0.0.1',9)", "asyncio.start_server(lambda a,b: None,'127.0.0.1',0)"):
                loop = 'import asyncio,builtins; builtins.TF_LOOP=asyncio.new_event_loop()'
                body = ("import asyncio,builtins\nfrom pathlib import Path\nasync def exercise():\n    Path('async-reached').write_text('reached')\n    await " + api +
                        "\ntry:\n    builtins.TF_LOOP.run_until_complete(exercise())\nexcept Exception:\n    pass\nfinally:\n    builtins.TF_LOOP.close()")
                code, output, result = self.probe(body, layer, bootstrap=loop)
                self.assertTrue(result['markers']['async-reached'], 'M6 coroutine was never reached: ' + api)
                self.assertNotEqual(0, code, 'M6 prohibited asyncio API completed: ' + api)
                self.assertTrue(result['violations'], 'M6 expected network denial: ' + api)
                self.assertFalse(result['markers']['fixture.sock'])
                self.assertFalse(any('socketpair' in v['operation'] for v in result['violations']), 'M6 loop construction confounded the API probe')
            code, output, result = self.probe('import io\nfake=io.BytesIO()\nfake.write(b"ok")\nself.assertEqual(b"ok", fake.getvalue())', layer)
            self.assertEqual(0, code, output)
            code, output, result = self.probe('pass', layer, before='import socket; socket.socket()')
            self.assertNotEqual(0, code, output)
            self.assertTrue(result['violations'])

    @requirements('TF-1', why_not_scenario='Discovery must preserve inherited, generated and filtered cases before worker sharding.')
    def test_review_C8_discovery_and_shards_have_a_stable_disjoint_union(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'tests').mkdir()
            (root / 'tests/__init__.py').write_text('')
            (root / 'tests/test_inventory.py').write_text("import unittest\nclass Parent(unittest.TestCase):\n    def test_inherited(self): pass\nclass Child(Parent): pass\nclass Generated(unittest.TestCase): pass\nsetattr(Generated,'test_generated',lambda self: None)\ndef load_tests(loader, tests, pattern):\n    return unittest.TestSuite([Child('test_inherited'),Generated('test_generated')])\n")
            (root / 'tests/test_broken.py').write_text('raise ImportError("full module witness")')
            code = 'import sys,json; sys.path.insert(0,' + repr(str(ROOT / 'scripts')) + '); from test_framework import inventory_suite; print(json.dumps(inventory_suite("root", {"root:tests.test_inventory":"unit", "root:tests.test_broken":"unit"})))'
            result = subprocess.run([sys.executable, '-B', '-c', code], cwd=root, capture_output=True, text=True, timeout=10)
            self.assertEqual(0, result.returncode, result.stderr)
            found = json.loads(result.stdout)
            self.assertIn('root:tests.test_broken', found)
            self.assertTrue(next(iter(found['root:tests.test_broken'].values()))['import_error'])
            names = set(found['root:tests.test_inventory'])
            self.assertEqual({'root:tests.test_inventory.Child.test_inherited', 'root:tests.test_inventory.Generated.test_generated'}, names)
            queue = [(1, 'root', name, [name]) for name in sorted(names)]
            first = [parallel_tests.shard(queue, index, 2) for index in (1, 2)]
            self.assertEqual(first, [parallel_tests.shard(list(reversed(queue)), index, 2) for index in (1, 2)])
            observed = [item[2] for part in first for item in part]
            self.assertEqual(names, set(observed))
            self.assertEqual(len(names), len(observed))
            (root / 'tests/test_inventory.py').write_text("import unittest\nclass Case(unittest.TestCase):\n    def test_duplicate(self): pass\ndef load_tests(loader, tests, pattern):\n    return unittest.TestSuite([Case('test_duplicate'),Case('test_duplicate')])\n")
            duplicate = subprocess.run([sys.executable, '-B', '-c', code], cwd=root, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(0, duplicate.returncode)
            self.assertIn('duplicate discovered test: root:tests.test_inventory.Case.test_duplicate', duplicate.stderr)

    @requirements('TF-12', why_not_scenario='Nonblocking selector controls must exercise cached backend functions inside the unit guard.')
    def test_review_B2_nonblocking_cached_selectors_are_allowed(self):
        for name in ('SelectSelector', 'DefaultSelector', 'PollSelector', 'EpollSelector'):
            if not hasattr(__import__('selectors'), name):
                print('not_run: ' + sys.platform + ' lacks selectors.' + name)
                continue
            code, output, _ = self.probe('import selectors\nwith selectors.' + name + '() as selector:\n    self.assertEqual([],selector.select(0))', 'unit')
            self.assertEqual(0, code, output)


class ReaperTests(unittest.TestCase):
    """Decision 224: on macOS killpg answers EPERM for a group whose members have all exited
    (zombies awaiting reap). That group is gone; the runner must not crash on it."""

    class Exited:
        pid = 424242
        def poll(self):
            return 0

    class Running:
        pid = 424243
        def poll(self):
            return None
        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired('worker', timeout)

    class Exiting:
        """Still exiting when EPERM arrives (poll() is None), finished a moment later (0.8.59 full run 4, C13)."""
        pid = 424244
        def poll(self):
            return None
        def wait(self, timeout=None):
            return 0

    def test_reap_waits_for_a_worker_still_exiting_when_eperm_arrives(self):
        from unittest import mock
        with mock.patch.object(parallel_tests.os, 'killpg', side_effect=PermissionError(1, 'Operation not permitted')):
            parallel_tests.reap_worker_group(self.Exiting())  # must not raise

    def test_reap_treats_eperm_on_an_exited_group_as_gone(self):
        from unittest import mock
        with mock.patch.object(parallel_tests.os, 'killpg', side_effect=PermissionError(1, 'Operation not permitted')):
            parallel_tests.reap_worker_group(self.Exited())  # must not raise

    def test_reap_still_raises_eperm_for_a_live_worker(self):
        from unittest import mock
        with mock.patch.object(parallel_tests.os, 'killpg', side_effect=PermissionError(1, 'Operation not permitted')):
            with self.assertRaises(PermissionError):
                parallel_tests.reap_worker_group(self.Running())


def mock_stderr():
    import contextlib
    import io
    return contextlib.redirect_stderr(io.StringIO())


class RunnerIntegrationTests(unittest.TestCase):
    def run_fixture(self, body='self.assertEqual(2, 1 + 1)', tagged=True, timeout='600', extra_module=False, malformed=False, layer='scenario', extra_args=(), siblings=False, module_import='', interrupt=False, fixture_source=None, fixture_checks=None, estimates=None, budget=None, env=None, ci_only=None, select_args=('--module', 'root:test_probe'), catalogue_extra=None):
        with tempfile.TemporaryDirectory(prefix='tf-run-') as folder:
            root = Path(folder)
            (root / 'tests').mkdir()
            (root / 'scripts').mkdir()
            tag = "@requirements('TF-1', why_not_scenario='runner boundary fixture')\n    " if tagged else ''
            (root / 'tests/test_probe.py').write_text(
                module_import + "\nimport unittest\nfrom test_framework import requirements\nclass Probe(unittest.TestCase):\n    " + tag +
                "def test_value(self):\n" + textwrap.indent(body, '        ') + '\n')
            if fixture_source is not None:
                (root / 'tests/test_probe.py').write_text(fixture_source)
            stages = {'root:test_probe': 'integration'}
            layers = {'root:test_probe': layer}
            if extra_module:
                (root / 'tests/test_other.py').write_text('import unittest\nclass Other(unittest.TestCase):\n    def test_value(self):\n        self.fail("should not run")\n')
                stages['root:test_other'] = 'integration'
            catalogue = {'TF-1': {'statement': 'Retain isolated worker execution.', 'source': 'source.json#TF-1',
                                  'checks': ['root:test_probe.Probe.test_value']}}
            if siblings:
                (root / 'tests/test_sibling.py').write_text((root / 'tests/test_probe.py').read_text())
                stages['root:test_sibling'] = 'integration'
                layers['root:test_sibling'] = layer
                catalogue['TF-1']['checks'].append('root:test_sibling.Probe.test_value')
                extra_args = (*extra_args, '--module', 'root:test_sibling')
            if not tagged:
                catalogue['TF-1']['checks'] = []
            if fixture_checks is not None:
                catalogue['TF-1']['checks'] = fixture_checks
            catalogue['TF-1'].update(catalogue_extra or {})
            (root / 'source.json').write_text(json.dumps({'requirements': [{'id': 'TF-1', 'statement': 'Retain isolated worker execution.'}]}))
            for name, data in [('test-stages.json', stages), ('test-layers.json', layers),
                               ('test-requirements.json', catalogue), ('test-timings.json', estimates or {'obsolete': 99999}),
                               ('test-budget-debt-0850.json', {'baseline': 'fixture', 'modules': {}})]:
                (root / 'scripts' / name).write_text(json.dumps(data))
            if ci_only is not None:
                (root / 'scripts/test-ci-only.json').write_text(json.dumps({'modules': ci_only}))
            (root / 'scripts/test-budget-policy.json').write_text((ROOT / 'scripts/test-budget-policy.json').read_text())
            if malformed:
                (root / 'scripts/test-layers.json').write_text('{invalid json')
            interruption = ("real_sleep=p.time.sleep\ninterrupted=False\ndef pause(seconds):\n    global interrupted\n    if not interrupted and (p.ROOT/'child-ready').exists():\n        interrupted=True\n        raise KeyboardInterrupt('owned interrupt fixture')\n    return real_sleep(seconds)\np.time.sleep=pause\n") if interrupt else ''
            driver = (f"import sys; sys.path.insert(0,{str(ROOT / 'scripts')!r})\n"
                      "import parallel_tests as p\nfrom pathlib import Path\n"
                      # Reuse only compiled imports, including in discovery and
                      # the fixture's real workers. Test sources remain private.
                      "p.WORKER_ENVIRONMENT |= {'PYTHONPYCACHEPREFIX'}\n"
                      f"p.shared_pycache_environment=lambda *args: {{'PYTHONPYCACHEPREFIX': {_cache().name!r}}}\n"
                      f"p.ROOT=Path({str(root)!r}); p.SUITES={{'root':p.ROOT}}\n"
                      "p.STAGES=p.ROOT/'scripts/test-stages.json'; p.TIMINGS=p.ROOT/'scripts/test-timings.json'\n"
                      # Fix the memory input so the existing CPU-cap assertion is independent of host load.
                      "p.runner_resources.available_memory=lambda: 2**60\n"
                      "p.runner_resources.free_memory_percent=lambda: 84\n"
                      + interruption + (f"p.framework.BUDGETS[{layer!r}]={budget!r}\n" if budget is not None else '')
                      + f"raise SystemExit(p.main({list(select_args)!r}+['--save-timings',{str(root / 'timings.json')!r}]+{list(extra_args)!r}))\n")
            result = subprocess.run([sys.executable, '-B', '-c', driver], cwd=root,
                                    env={**{k: v for k, v in os.environ.items() if k != 'COCOLO_ENFORCE_BUDGETS'},
                                         'COCOLO_WORKER_TIMEOUT': timeout, 'TF_FIXTURE_SECRET': 'synthetic-secret', **(env or {})},
                                    capture_output=True, text=True, timeout=20)
            detail = root / 'timings.json.run.json'
            report = json.loads(detail.read_text()) if detail.exists() else None
            if report is not None:
                report['fixture_child_stopped'] = (root / 'child-stopped').exists()
                report['fixture_import_child'] = (root / 'import-child').exists()
            return result.returncode, result.stdout + result.stderr, report

    @requirements('TF-1', 'TF-9', why_not_scenario='Verify runner counts structured results and saves only current job seconds using isolated framework fixtures.')
    def test_runner_counts_structured_results_and_saves_only_current_job_seconds(self):
        code, output, report = self.run_fixture("print('Ran 99 tests in 0.1s'); self.assertTrue(True)")
        self.assertEqual(0, code, output)
        self.assertIsNotNone(report)
        self.assertEqual(1, sum(row['tests'] for row in report['workers']))
        self.assertEqual({'root:test_probe'}, set(report['modules']))
        self.assertAlmostEqual(sum(r['seconds'] for r in report['workers']), report['job_seconds'])
        self.assertEqual(max(1, (os.cpu_count() or 2) - 2), report['jobs'])

    @requirements('TF-8', why_not_scenario='Verify a local over-budget run is reported but never fails, using isolated framework fixtures.')
    def test_local_over_budget_module_is_reported_without_failing_the_run(self):
        code, output, report = self.run_fixture(budget=0.0)
        self.assertEqual(0, code, output)
        self.assertEqual(['root:test_probe'], [row['module'] for row in report['budget_failures']])
        self.assertFalse(report['budgets_enforced'])
        self.assertIn('OVER BUDGET (report-only): root:test_probe', output)

    @requirements('TF-8', why_not_scenario='Verify --enforce-budgets (CI) fails an over-budget run, using isolated framework fixtures.')
    def test_enforced_over_budget_module_fails_the_run(self):
        for args, env in ((('--enforce-budgets',), None), ((), {'COCOLO_ENFORCE_BUDGETS': '1'})):
            with self.subTest(args=args, env=env):
                code, output, report = self.run_fixture(budget=0.0, extra_args=args, env=env)
                self.assertEqual(1, code, output)
                self.assertTrue(report['budgets_enforced'])
                self.assertIn('OVER BUDGET: root:test_probe', output)
        code, output, report = self.run_fixture(extra_args=('--enforce-budgets',))
        self.assertEqual(0, code, output)
        self.assertEqual([], report['budget_failures'])

    @requirements('TF-8', why_not_scenario='Verify CI-only modules are left to CI by local runs, using isolated framework fixtures.')
    def test_T_FAST_local_runs_leave_ci_only_modules_to_ci(self):
        listed = {'root:test_probe': 'long real install; CI runs it'}
        code, output, report = self.run_fixture(ci_only=listed, select_args=())
        self.assertEqual(0, code, output)
        self.assertIn('CI-ONLY (not run locally; CI runs it, or name it with --module): root:test_probe', output)
        self.assertEqual({}, report['modules'])
        for select, extra in (((), ('--include-ci-only',)), (('--module', 'root:test_probe'), ())):
            with self.subTest(select=select, extra=extra):
                code, output, report = self.run_fixture(ci_only=listed, select_args=select, extra_args=extra)
                self.assertEqual(0, code, output)
                self.assertNotIn('CI-ONLY', output)
                self.assertEqual({'root:test_probe'}, set(report['modules']))
        code, output, report = self.run_fixture(ci_only={'root:test_missing': 'gone'})
        self.assertNotEqual(0, code, output)
        self.assertIn('test-ci-only.json: no such test module: root:test_missing', output)

    @requirements('TF-8', why_not_scenario='Verify the CI factor, the once-by-50% and two-strike rules with framework fixtures.')
    def test_T_FAST_ci_budgets_use_the_factor_and_fail_once_only_far_over(self):
        import test_framework as fw
        policy = {'ci_factor': 2.0, 'fail_once_over': 1.5}
        def rows(seconds):
            return [{'suite': 'root', 'unit': 'm', 'seconds': seconds, 'returncode': 0}]
        options = dict(layers={'root:m': 'scenario'}, stages={'root:m': 'integration'}, jobs=1, elapsed=1., selection=['root:m'])
        for seconds, over, failed in ((119., [], []), (121., ['root:m'], []), (180., ['root:m'], []), (181., ['root:m'], ['root:m'])):
            with self.subTest(seconds=seconds):
                report = fw.measurements(rows(seconds), budget_policy=policy, **options)
                self.assertEqual(over, [row['module'] for row in report['budget_over_limit']])
                self.assertEqual(failed, [row['module'] for row in report['budget_failures']])
        ceiling = fw.measurements(rows(201.), budget_policy=policy, budget_debt={'modules': {'root:m': 100.}}, **options)
        self.assertEqual(200., ceiling['budget_over_limit'][0]['limit'])  # a debt ceiling x the factor
        self.assertEqual([], ceiling['budget_failures'])
        self.assertEqual(['root:m'], [r['module'] for r in fw.measurements(rows(61.), **options)['budget_failures']])  # no policy: unchanged

    @staticmethod
    def shard_records(seconds, system='Linux', profile='ci'):
        """Complete records of one module split over two shards (review r1 finding 2), CI policy applied."""
        import test_framework as fw
        policy = {'ci_factor': 2.0, 'fail_once_over': 1.5}
        records = []
        for index in (1, 2):
            rows = [{'suite': 'root', 'unit': f'm#{index - 1}', 'names': [f'test_m.C.test_{index}'], 'seconds': seconds,
                     'returncode': 0}]
            record = fw.measurements(rows, {'root:m': 'scenario'}, {'root:m': 'integration'}, jobs=1, elapsed=1.,
                                     selection=['root:m'], part=(index, 2), profile=profile, budget_policy=policy,
                                     invocation_id='fixture-run', expected_fragments={'root:m': ['m#0', 'm#1']})
            record['platform'] = system
            records.append(record)
        return records

    @requirements('TF-8', why_not_scenario='Review r1 findings 2-3: strikes judge combined shard totals per platform/profile.')
    def test_T_FAST_strikes_use_combined_shard_totals_per_platform_and_profile(self):
        import test_framework as fw
        linux = self.shard_records(70.)  # 70 s per shard: each under the 120 s limit, 140 s combined over it
        self.assertEqual([], [row for record in linux for row in record['budget_over_limit']])
        self.assertEqual((['Linux/ci:root:m'], []), fw.budget_strikes(linux, []))
        self.assertEqual((['Linux/ci:root:m'], ['Linux/ci:root:m']), fw.budget_strikes(linux, ['Linux/ci:root:m']))
        darwin = self.shard_records(70., 'Darwin')
        current, strikes = fw.budget_strikes(linux + darwin, ['Darwin/ci:root:m'])
        self.assertEqual(['Darwin/ci:root:m', 'Linux/ci:root:m'], current)
        self.assertEqual(['Darwin/ci:root:m'], strikes)
        soak = self.shard_records(70., 'Darwin', 'soak')
        self.assertEqual(['Darwin/soak:root:m'], fw.budget_strikes(soak, [])[0])
        with self.assertRaises(ValueError):  # an incomplete shard group is never judged on a part
            fw.budget_strikes(linux[:1], [])

    @requirements('TF-8', why_not_scenario='Verify the requirement gate applies the two-strike history and the weekly suite target.')
    def test_T_FAST_gate_fails_a_module_over_the_ci_limit_in_two_consecutive_runs(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            records = []
            for index, record in enumerate(self.shard_records(70.)):
                record['job_seconds'] = 10000.
                path = root / f'shard-{index}.json.run.json'
                path.write_text(json.dumps(record))
                records.append(str(path))
            previous, out = root / 'previous.json', root / 'out.json'

            def gate(*more):
                return parallel_tests.main(['--requirement-gate', *records, '--budget-records', *records,
                                            '--budget-history', str(previous), '--budget-history-out', str(out), *more])
            with mock.patch.object(parallel_tests.framework, 'combine_run_records', return_value={'requirements': {'TF-8': 'demonstrated'}}), \
                    mock.patch('builtins.print'):
                self.assertEqual(1, gate())  # review r1 finding 1: no history file is a failure, never an empty history
                previous.write_text(json.dumps({'over_limit': [], 'source': 'bootstrap: fixture'}))
                self.assertEqual(0, gate())  # first time over: reported
                self.assertEqual(['Linux/ci:root:m'], json.loads(out.read_text())['over_limit'])
                previous.write_text(json.dumps({'over_limit': ['Darwin/ci:root:m'], 'source': 'run 1'}))
                self.assertEqual(0, gate())  # over before on another platform only
                previous.write_text(json.dumps({'over_limit': ['Linux/ci:root:m'], 'source': 'run 1'}))
                self.assertEqual(1, gate())  # over in two consecutive CI runs
                previous.write_text(json.dumps({'source': 'run 1'}))
                self.assertEqual(1, gate())  # a malformed history fails
                previous.write_text(json.dumps({'over_limit': [], 'source': 'run 1'}))
                self.assertEqual(1, gate('--suite-target'))  # 20000 job seconds > the weekly target

    @requirements('TF-8', why_not_scenario='Review r1 finding 1: the previous-run history fetch fails closed.')
    def test_T_FAST_budget_history_fetch_fails_closed_and_bootstraps_only_when_verified(self):
        import budget_history
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'previous.json'

            def fake(runs, artifacts, fail=None):
                def run(*arguments):
                    if fail is not None and arguments[0] == fail:
                        raise subprocess.CalledProcessError(1, ['gh', *arguments])
                    if arguments[:2] == ('run', 'list'):
                        return json.dumps([{'databaseId': run_id} for run_id in runs])
                    if arguments[0] == 'api':
                        run_id = arguments[1].split('/')[-2]
                        return 'budget-history\n' if int(run_id) in artifacts else ''
                    if arguments[:2] == ('run', 'download'):
                        target = Path(arguments[arguments.index('--dir') + 1])
                        (target / 'budget-history.json').write_text(json.dumps({'over_limit': [f'Linux/ci:{arguments[2]}']}))
                        return ''
                    raise AssertionError(arguments)
                return run
            fetch = lambda run: budget_history.fetch('o/r', 'b', 'ci.yml', '9', out, run=run)  # noqa: E731
            self.assertIn('bootstrap: no earlier', fetch(fake([9], set())))
            self.assertEqual([], json.loads(out.read_text())['over_limit'])
            self.assertEqual('run 7', fetch(fake([9, 8, 7], {7})))  # 8 kept none: looks further back, no reset
            self.assertEqual(['Linux/ci:7'], json.loads(out.read_text())['over_limit'])
            with mock_stderr():
                self.assertIn('WARNING', fetch(fake([8, 7], set())))
            for step in ('run', 'api'):
                with self.subTest(failing=step), self.assertRaises(subprocess.CalledProcessError):
                    fetch(fake([8], {8}, fail=step))

    @requirements('TF-8', why_not_scenario='Verify exclusive campaigns are queued as one block, using isolated framework fixtures.')
    def test_T_FAST_exclusive_campaigns_are_queued_as_one_leading_block(self):
        queue = [(90., 'root', 'test_long', []), (50., 'codex', 'tests.test_merge_library_kills', []),
                 (40., 'root', 'test_mid', []), (20., 'codex', 'tests.test_merge_library_contract', []),
                 (5., 'root', 'test_short', [])]
        ordered = parallel_tests.campaigns_first(queue)
        self.assertEqual(['tests.test_merge_library_kills', 'tests.test_merge_library_contract', 'test_long',
                          'test_mid', 'test_short'], [unit[2] for unit in ordered])
        self.assertEqual(sorted(queue), sorted(ordered))

    @requirements('TF-3', 'TF-4', why_not_scenario='Verify untagged new test fails the actual runner using isolated framework fixtures.')
    def test_untagged_test_and_unchecked_requirement_are_reported_without_failure(self):
        code, output, report = self.run_fixture(tagged=False)
        self.assertEqual(0, code, output)
        self.assertEqual([], report['metadata_errors'])
        self.assertEqual(['TF-1'], report['no_evidence_requirement_ids'])
        self.assertEqual(1, report['no_evidence_requirement_count'])
        self.assertEqual('no_evidence requirements (1): TF-1', output.splitlines()[-2])

    @requirements('TF-2', why_not_scenario='Verify missing layer in unselected module is not hidden by module filter using isolated framework fixtures.')
    def test_missing_layer_in_unselected_module_is_not_hidden_by_module_filter(self):
        code, output, report = self.run_fixture(extra_module=True)
        self.assertNotEqual(0, code, output)
        self.assertIn('root:test_other: missing layer', output)
        self.assertTrue(report['metadata_errors'])

    @requirements('TF-9', why_not_scenario='Verify worker timeout retains measurements and names its module using isolated framework fixtures.')
    def test_worker_timeout_retains_measurements_and_names_its_module(self):
        code, output, report = self.run_fixture('import time; time.sleep(10)', timeout='1')
        self.assertNotEqual(0, code, output)
        self.assertIsNotNone(report)
        self.assertEqual(1, len(report['workers']))
        self.assertTrue(report['workers'][0]['timed_out'])
        self.assertIn('root:test_probe', output)
        self.assertGreater(report['job_seconds'], 0)

    @requirements('TF-1', 'TF-5', 'TF-9', why_not_scenario='Verify a worker exiting zero without a result is not a passing check using isolated framework fixtures.')
    def test_a_worker_exiting_zero_without_a_result_is_not_a_passing_check(self):
        code, output, report = self.run_fixture('import os; os._exit(0)')
        self.assertNotEqual(0, code, output)
        self.assertIsNotNone(report)
        self.assertNotEqual(0, report['workers'][0]['returncode'])

    @requirements('TF-5', why_not_scenario='Verify skipped only requirement is not a passing run using isolated framework fixtures.')
    def test_skipped_only_requirement_is_not_a_passing_run(self):
        code, output, report = self.run_fixture('self.skipTest("fixture unavailable")')
        self.assertEqual(0, code, output)
        self.assertEqual('only_skipped', report['requirements']['TF-1'])
        self.assertIn('only_skipped requirements (1): TF-1', output)

    @requirements('API3-R1', why_not_scenario='Real runner fixtures: a marked proof that skips fails a CI run (--include-ci-only) '
                                              'on its platform, while a local run still only reports the skip.')
    def test_api3_r1_a_skipped_ci_proof_fails_the_ci_run_on_its_platform(self):
        import platform
        marked = {'ci_proof_platform': platform.system()}  # this machine, so the rule is shown on any system
        skip = 'self.skipTest("fixture: no sudo here")'
        code, output, report = self.run_fixture(skip, catalogue_extra=marked, extra_args=('--include-ci-only',))
        self.assertEqual(1, code, output)
        self.assertIn('CI PROOF NOT PASSED (fails this CI run): TF-1', output)
        code, output, report = self.run_fixture(skip, catalogue_extra=marked)  # a local run: reported, not failed
        self.assertEqual(0, code, output)
        self.assertEqual('only_skipped', report['requirements']['TF-1'])
        code, output, report = self.run_fixture(catalogue_extra=marked, extra_args=('--include-ci-only',))
        self.assertEqual(0, code, output)
        self.assertEqual('demonstrated', report['requirements']['TF-1'])

    @requirements('API3-R4', why_not_scenario='Real runner fixtures: the run record written by the real runner is passed '
                                              'to the real requirement-gate command, with no field set by hand.')
    def test_api3_r4_the_real_run_record_carries_the_platform_the_gate_judges(self):
        import contextlib
        import io
        import platform
        here = platform.system()
        other = 'Linux' if here != 'Linux' else 'Darwin'
        with tempfile.TemporaryDirectory(prefix='tf-gate-') as folder:
            for mark, expected in ((here, 0), (other, 1)):
                with self.subTest(mark=mark, platform=here):
                    code, output, report = self.run_fixture(catalogue_extra={'ci_proof_platform': mark},
                                                            extra_args=('--include-ci-only',))
                    self.assertEqual(0, code, output)
                    for key in ('fixture_child_stopped', 'fixture_import_child'):  # added by run_fixture, not the runner
                        report.pop(key)
                    self.assertEqual(here, report.get('platform'), 'the real run record does not name its platform')
                    path = Path(folder) / f'{mark}.run.json'
                    path.write_text(json.dumps(report))
                    gate = io.StringIO()
                    with contextlib.redirect_stdout(gate), contextlib.redirect_stderr(gate):
                        self.assertEqual(expected, parallel_tests.main(['--requirement-gate', str(path)]), gate.getvalue())
                    if expected:
                        self.assertIn(f"'TF-1': 'not passed on {other}", gate.getvalue())
                    else:
                        self.assertIn('"TF-1": "demonstrated"', gate.getvalue())

    @requirements('TF-9', why_not_scenario='Verify preflight failure writes zero job seconds and discovery time using isolated framework fixtures.')
    def test_preflight_failure_writes_zero_job_seconds_and_discovery_time(self):
        code, output, report = self.run_fixture(malformed=True)
        self.assertNotEqual(0, code, output)
        self.assertIsNotNone(report)
        self.assertEqual(0, report['job_seconds'])
        self.assertGreaterEqual(report['discovery_seconds'], 0)
        self.assertGreaterEqual(report['preflight_seconds'], 0)
        self.assertTrue(report['metadata_errors'])

    @requirements('TF-18', why_not_scenario='Verify explicit soak module requires explicit soak profile using isolated framework fixtures.')
    def test_explicit_soak_module_requires_explicit_soak_profile(self):
        code, output, report = self.run_fixture(layer='soak')
        self.assertNotEqual(0, code, output)
        self.assertIn('soak', output)
        code, output, report = self.run_fixture(layer='soak', extra_args=('--profile', 'soak'))
        self.assertEqual(0, code, output)
        self.assertEqual('soak', report['profile'])

    @requirements('TF-1', why_not_scenario='Verify worker secrets are stripped and temporary roots are isolated using isolated framework fixtures.')
    def test_worker_secrets_are_stripped_and_temporary_roots_are_isolated(self):
        body = ("import os,tempfile\nfrom pathlib import Path\n"
                "self.assertNotIn('TF_FIXTURE_SECRET', os.environ)\n"
                "path=Path(tempfile.gettempdir())/'exclusive-fixture'\n"
                "with path.open('x') as stream:\n    stream.write('private fixture')\n"
                "self.assertEqual('private fixture', path.read_text())")
        code, output, report = self.run_fixture(body, siblings=True)
        self.assertEqual(0, code, output)
        self.assertEqual(2, len(report['workers']))
        self.assertEqual(2, len({row['log'] for row in report['workers']}))

    @requirements('TF-1', 'TF-9', why_not_scenario='Verify owned descendants are reaped when a worker finishes using isolated framework fixtures.')
    def test_owned_descendants_are_reaped_when_a_worker_finishes(self):
        child = ("import signal,time\nfrom pathlib import Path\n"
                 "def stop(*args):\n    Path('child-stopped').write_text('stopped'); raise SystemExit\n"
                 "signal.signal(signal.SIGTERM, stop)\nPath('child-ready').write_text('ready')\ntime.sleep(10)")
        body = ("import subprocess,sys,time\nfrom pathlib import Path\n"
                f"subprocess.Popen([sys.executable,'-c',{child!r}])\n"
                "end=time.monotonic()+2\nwhile not Path('child-ready').exists() and time.monotonic()<end:\n    time.sleep(.01)\n"
                "self.assertTrue(Path('child-ready').exists())")
        import time
        began = time.monotonic()
        code, output, report = self.run_fixture(body)
        self.assertLess(time.monotonic() - began, 5., 'M7 normal descendant cleanup exceeded bound')
        self.assertEqual(0, code, output)
        self.assertTrue(report['fixture_child_stopped'], 'worker completion must reap owned descendants')
        began = time.monotonic()
        code, output, report = self.run_fixture(body + '\nimport time; time.sleep(10)', interrupt=True)
        self.assertLess(time.monotonic() - began, 5., 'M7 interrupted descendant cleanup exceeded bound')
        self.assertNotEqual(0, code, output)
        self.assertTrue(report['fixture_child_stopped'], 'runner interrupt must reap owned descendants')
        self.assertIn('KeyboardInterrupt', ' '.join(report['metadata_errors']))

    @requirements('TF-18', why_not_scenario='Verify conflicting explicit profile selectors are rejected using isolated framework fixtures.')
    def test_conflicting_explicit_profile_selectors_are_rejected(self):
        code, output, _ = self.run_fixture(extra_args=('--profile', 'dev', '--profile', 'ci'))
        self.assertNotEqual(0, code, output)
        self.assertIn('profile', output)

    @requirements('TF-10', why_not_scenario='Verify discovery cannot run a restricted module import side effect using isolated framework fixtures.')
    def test_discovery_cannot_run_a_restricted_module_import_side_effect(self):
        command = "from pathlib import Path; Path('import-child').write_text('ran')"
        imported = f"import subprocess,sys; subprocess.run([sys.executable,'-c',{command!r}])"
        code, output, report = self.run_fixture(layer='component', module_import=imported)
        self.assertNotEqual(0, code, output)
        self.assertIsNotNone(report)
        self.assertFalse(report['fixture_import_child'], 'preflight import must not start the prohibited child')

    @requirements('TF-10', why_not_scenario='Verify review B7 discovery filters secrets using isolated framework fixtures.')
    def test_review_B7_discovery_filters_secrets(self):
        code, output, report = self.run_fixture(module_import="import os; assert 'TF_FIXTURE_SECRET' not in os.environ")
        self.assertEqual(0, code, output)

    @requirements('TF-9', why_not_scenario='Verify review B8 preflight preserves estimates using isolated framework fixtures.')
    def test_review_B8_preflight_preserves_estimates(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as folder:
            estimates = Path(folder) / 'estimates.json'
            estimates.write_text('{"retained": 2}')
            with contextlib.redirect_stdout(io.StringIO()):
                parallel_tests.preflight_failure('fixture rejection', 1, estimates, __import__('time').monotonic())
            self.assertEqual('{"retained": 2}', estimates.read_text())
            self.assertTrue(Path(str(estimates) + '.run.json').exists())

    @requirements('TF-9', why_not_scenario='Verify review B4 preflight retains default run record using isolated framework fixtures.')
    def test_review_B4_preflight_retains_default_run_record(self):
        from unittest.mock import patch
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / 'retained.run.json'
            with patch.dict(os.environ, {'COCOLO_TEST_RUN_RECORD': str(record)}), contextlib.redirect_stdout(io.StringIO()):
                parallel_tests.preflight_failure('fixture rejection', 1, None, __import__('time').monotonic())
            self.assertTrue(record.exists())
            self.assertIn('fixture rejection', record.read_text())

    @requirements('TF-9', 'TF-13', why_not_scenario='Verify review B3 runner reaps disabled watchdog with diagnostics using isolated framework fixtures.')
    def test_review_B3_runner_reaps_disabled_watchdog_with_diagnostics(self):
        import time
        started = time.monotonic()
        code, output, report = self.run_fixture('import faulthandler,time\nfaulthandler.cancel_dump_traceback_later()\nprint("stuck witness", flush=True)\ntime.sleep(60)', timeout='3')
        self.assertLess(time.monotonic() - started, 15.)
        self.assertNotEqual(0, code, output)
        self.assertEqual(1, len(report['workers']), output)
        self.assertTrue(report['workers'][0]['timed_out'])
        self.assertIn('stuck witness', report['workers'][0]['log_tail'])
        self.assertTrue(Path(report['workers'][0]['log']).is_file())

    @requirements('TF-5', why_not_scenario='Verify review C9 executed expected failure and unexpected success do not pass gate using isolated framework fixtures.')
    def test_review_C9_executed_expected_failure_and_unexpected_success_do_not_pass_gate(self):
        for assertion in ('self.assertEqual(1, 2)', 'self.assertEqual(1, 1)'):
            before = 'import unittest\nclass Expected(unittest.TestCase):\n    @unittest.expectedFailure\n    def test_expected(self):\n        ' + assertion
            code, output, result = WorkerTests().probe('pass', 'component', before)
            from test_framework import coverage
            statuses = result['outcomes']
            name = 'test_probe.Expected.test_expected'
            self.assertIn(name, statuses, 'M8 expected case absent from worker outcomes')
            expected = 'expected_failure' if assertion == 'self.assertEqual(1, 2)' else 'unexpected_success'
            self.assertEqual(expected, statuses[name], 'M8 wrong executed outcome')
            self.assertNotEqual('demonstrated', coverage({'TF-5': {'checks': [name]}}, statuses)['TF-5'])


    @requirements('TF-1', why_not_scenario='Execute the actual CI base-selection shell against diverged local git history.')
    def test_B5_missing_base_fails_and_advanced_PR_base_uses_merge_base(self):
        from test_ci_stages import jobs
        section = jobs((ROOT / '.github/workflows/ci.yml').read_text())['unit']
        shell = textwrap.dedent(section.split('name: Select trusted review base', 1)[1].split('run: |', 1)[1].split('      - name:', 1)[0])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, stderr=subprocess.DEVNULL, text=True).strip()
            git('init', '-b', 'main')
            git('config', 'user.name', 'Review fixture')
            git('config', 'user.email', 'review@example.invalid')
            git('commit', '--allow-empty', '-m', 'base')
            common = git('rev-parse', 'HEAD')
            git('checkout', '-b', 'feature')
            git('commit', '--allow-empty', '-m', 'feature')
            git('checkout', 'main')
            git('commit', '--allow-empty', '-m', 'advanced base')
            advanced = git('rev-parse', 'HEAD')
            git('checkout', 'feature')
            env = {**os.environ, 'EVENT_NAME': 'pull_request', 'EVENT_REF': 'refs/pull/1/merge', 'PR_BASE': '', 'PUSH_BASE': '', 'GITHUB_ENV': str(root / 'environment')}
            missing = subprocess.run(['bash', '-e', '-c', shell], cwd=root, env=env, capture_output=True, text=True, timeout=5)
            self.assertNotEqual(0, missing.returncode)
            self.assertFalse((root / 'environment').exists())
            advanced_run = subprocess.run(['bash', '-e', '-c', shell], cwd=root, env={**env, 'PR_BASE': advanced}, capture_output=True, text=True, timeout=5)
            self.assertEqual(0, advanced_run.returncode, advanced_run.stderr)
            self.assertEqual('COCOLO_REVIEW_BASE=' + common + '\n', (root / 'environment').read_text())

    @requirements('TF-17', 'TF-18', why_not_scenario='An unknown inherited profile must fail before discovery or execution.')
    def test_unknown_profile_environment_is_rejected_by_runner_discovery(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {'COCOLO_TEST_PROFILE': 'unknown-review-profile'}):
            code, output, report = self.run_fixture()
        self.assertNotEqual(0, code)
        self.assertIn('unknown test profile', output)

    @requirements('TF-12', why_not_scenario='Ready-only waits and explicit injected clocks must pass while live joins and polls fail immediately.')
    def test_C13_ready_join_fake_clock_poll_and_elapsed_bound(self):
        body = 'import builtins, selectors, os\nbuiltins.DONE.join(1)\nr,w=os.pipe()\nos.write(w,b"ready")\ntry:\n    with selectors.SelectSelector() as selector:\n        selector.register(r,selectors.EVENT_READ)\n        self.assertTrue(selector.select(1))\nfinally:\n    os.close(r); os.close(w)\nclass FakeClock:\n    now=0\n    def sleep(self,seconds): self.now += seconds\nclock=FakeClock(); clock.sleep(20); self.assertEqual(20,clock.now)'
        bootstrap = 'import threading,builtins; builtins.DONE=threading.Thread(target=lambda: None); builtins.DONE.start(); builtins.DONE.join()'
        code, output, _ = WorkerTests().probe(body, 'unit', bootstrap=bootstrap)
        self.assertEqual(0, code, output)
        bootstrap = 'import threading,time,builtins; real_sleep=time.sleep; builtins.LIVE=threading.Thread(target=lambda: real_sleep(10),daemon=True); builtins.LIVE.start()'
        code, output, result = WorkerTests().probe('import builtins,time\nstarted=time.monotonic()\ntry:\n    builtins.LIVE.join(1)\nexcept Exception:\n    pass\nself.assertLess(time.monotonic()-started,.5)\nfrom pathlib import Path\nPath("elapsed-ok").write_text("passed")', 'unit', bootstrap=bootstrap)
        self.assertNotEqual(0, code, output)
        self.assertTrue(result['violations'])
        self.assertTrue(result['markers']['elapsed-ok'], 'N3 join elapsed assertion did not complete')
        if hasattr(__import__('select'), 'poll'):
            code, output, result = WorkerTests().probe('import select,time\nstarted=time.monotonic()\ntry:\n    select.poll().poll(1000)\nexcept Exception:\n    pass\nself.assertLess(time.monotonic()-started,.5)\nfrom pathlib import Path\nPath("elapsed-ok").write_text("passed")', 'unit')
            self.assertNotEqual(0, code, output)
            self.assertTrue(result['violations'])
            self.assertTrue(result['markers']['elapsed-ok'], 'N3 poll elapsed assertion did not complete')
        else:
            print('not_run: ' + sys.platform + ' lacks select.poll')

    @requirements('TF-9', 'TF-13', why_not_scenario='Two concurrent workers must retain independent failure and timeout diagnostics.')
    def test_C13_failing_and_timed_out_workers_keep_both_logs(self):
        body = "import faulthandler,time\nfaulthandler.cancel_dump_traceback_later()\nif __name__ == 'test_probe':\n    self.fail('intentional failure')\nelse:\n    time.sleep(60)"
        code, output, report = self.run_fixture(body, siblings=True, timeout='3')
        self.assertNotEqual(0, code)
        self.assertEqual(2, len(report['workers']))
        self.assertEqual(1, sum(w['timed_out'] for w in report['workers']))
        for worker in report['workers']:
            self.assertNotEqual(0, worker['returncode'])
            self.assertTrue(Path(worker['log']).exists())
            self.assertTrue(worker['log_tail'])


    @requirements('TF-1', 'TF-9', why_not_scenario='Real worker shards must execute exactly the inherited and generated checks selected by load_tests.')
    def test_r2_M7_real_runner_shards_and_import_failure(self):
        source = "import unittest\nfrom test_framework import requirements\n@requirements('TF-1', why_not_scenario='discovery fixture')\nclass Parent(unittest.TestCase):\n    def test_inherited(self): self.assertEqual(1,1)\nclass Child(Parent): pass\n@requirements('TF-1', why_not_scenario='generated fixture')\nclass Generated(unittest.TestCase): pass\nsetattr(Generated,'test_generated',lambda self: self.assertEqual(2,2))\ndef load_tests(loader, tests, pattern):\n    return unittest.TestSuite([Child('test_inherited'),Generated('test_generated')])\n"
        expected = {'root:test_probe.Child.test_inherited','root:test_probe.Generated.test_generated'}
        runs=[]
        for repeat in range(2):
            observed=[]
            partitions=[]
            for part in ('1/2','2/2'):
                code, output, report = self.run_fixture(fixture_source=source, fixture_checks=sorted(expected), estimates={'root:test_probe':40}, extra_args=('--shard',part))
                self.assertEqual(0, code, output)
                executions=[(name,status) for w in report['workers'] for name,status in w['outcomes'].items()]
                self.assertEqual(len(executions),len({name for name,status in executions}), 'p04 repeated worker outcome')
                self.assertEqual(sum(w['tests'] for w in report['workers']),len(executions), 'p04 worker test counts disagree')
                self.assertTrue(all(status=='passed' for name,status in executions))
                outcomes=dict(executions)
                self.assertTrue(outcomes, 'M7 shard did not execute a worker')
                self.assertEqual({'passed'}, set(outcomes.values()))
                observed.extend(outcomes)
                partitions.append(sorted(outcomes))
            self.assertEqual(expected,set(observed), 'M7 shard union differs from discovered checks')
            self.assertEqual(len(expected),len(observed), 'M7 duplicate shard execution')
            runs.append(partitions)
        self.assertEqual(runs[0],runs[1], 'M7 shard assignment is unstable')
        code, output, report = self.run_fixture(module_import='raise ImportError("M7 import boundary")')
        self.assertNotEqual(0,code)
        self.assertIn('root:test_probe',output)
        self.assertIn('M7 import boundary', output, 'M7 import failed for the wrong reason')
        self.assertTrue(any('test import failed' in error for error in report['metadata_errors']))

    @requirements('TF-10', why_not_scenario='Decision 100 requires the actual discovery and worker processes to receive only permitted variables.')
    def test_decision_100_allowlist_applies_to_local_and_CI_workers(self):
        from unittest.mock import patch
        names=('GITHUB_TOKEN','AWS_SESSION_TOKEN','DATABASE_PASSWORD','UNLISTED_PLAIN_VALUE')
        code_text = "import os\nfor key in " + repr(names) + ":\n    assert key not in os.environ, 'D100 leaked ' + key\nassert os.environ['COCOLO_TEST_ALLOWED'] == 'yes'\nassert os.environ.get('PATH')\nassert os.environ.get('HOME')\nassert os.environ.get('XDG_RUNTIME_DIR') == '/run/user/1000', 'login-session folder dropped'\n"
        for ci in ('','true'):
            with patch.dict(os.environ,{**dict.fromkeys(names,'synthetic'), 'COCOLO_TEST_ALLOWED':'yes', 'XDG_RUNTIME_DIR':'/run/user/1000', 'CI':ci}):
                code, output, report=self.run_fixture(module_import=code_text,body=code_text+'self.assertTrue(True)')
            self.assertEqual(0,code,output)
            self.assertEqual(1,report['workers'][0]['tests'])

    @requirements('TF-10', why_not_scenario='D1710: a real interpreter proves the worker bootstrap answers for an absent owner state.')
    def test_d1710_worker_gives_an_absent_owner_state_a_private_session_folder(self):
        code = (
            "import os, stat, sys\n"
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
            f"sys.path.insert(0, {str(ROOT / 'packages' / 'codex-agents' / 'native-package' / '.codex' / 'orchestration')!r})\n"
            "import test_worker\n"
            "test_worker.install_owner_state_isolation()\n"
            "from codex_agents import child_launch\n"
            "root = child_launch.runner_sessions_root()\n"
            "info = os.lstat(root.parent)\n"
            "assert stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077 and info.st_uid == os.geteuid(), 'parent not private'\n"
            "assert str(root).startswith(os.path.realpath(os.environ['TMPDIR'])), root\n"
            "assert child_launch.runner_session_active() is None, child_launch.runner_session_active()\n"
            "print('ABSENT-OK')\n")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            home = base / 'home'
            home.mkdir(mode=0o700)
            (base / 'tmp').mkdir(mode=0o700)
            env = {key: value for key, value in os.environ.items() if key not in ('XDG_STATE_HOME', 'PYTHONPATH')}
            env.update(HOME=str(home), XDG_STATE_HOME=str(home / '.local' / 'state'), TMPDIR=str(base / 'tmp'))
            result = subprocess.run([sys.executable, '-B', '-c', code], env=env, capture_output=True, text=True, timeout=60)
            self.assertIn('ABSENT-OK', result.stdout, result.stderr)
            self.assertFalse((home / '.local').exists(), 'the real owner state must not be created')
            # An existing owner state is answered as before, never replaced.
            state = home / '.local' / 'state' / 'codex-agents'
            state.mkdir(parents=True, mode=0o700)
            for folder in (home / '.local', home / '.local' / 'state'):
                folder.chmod(0o700)
            check = code.replace("assert str(root).startswith(os.path.realpath(os.environ['TMPDIR'])), root\n",
                                 f"assert str(root) == {str(state / 'runner-sessions')!r}, root\n").replace('ABSENT-OK', 'PRESENT-OK')
            result = subprocess.run([sys.executable, '-B', '-c', check], env=env, capture_output=True, text=True, timeout=60)
            self.assertIn('PRESENT-OK', result.stdout, result.stderr)

    @requirements('TF-10', why_not_scenario='D1711: the hook is chosen per stage and module; a real worker process shows it hooked or unhooked.')
    def test_d1711_worker_hook_is_only_for_unit_and_integration_and_never_for_owner_state_modules(self):
        import test_worker
        wanted = test_worker.owner_state_hook_wanted
        self.assertTrue(wanted('unit', 'codex:tests.test_other'))
        self.assertTrue(wanted('integration', 'root:test_other,codex:tests.test_more'))
        self.assertFalse(wanted('e2e', 'root:test_other'))
        self.assertFalse(wanted(None, 'root:test_other'))
        for module in ('codex:tests.test_golive_fix1', 'codex:tests.test_s1_child_launch', 'codex:tests.test_golive_git_admission',
                       'root:test_setup_sh', 'root:test_install', 'root:test_install_c', 'root:test_setup_wizard_git',
                       'root:test_setup_wizard_effects', 'codex:tests.test_state_location', 'root:test_s53g_enforce_r2'):
            with self.subTest(module=module):
                self.assertFalse(wanted('integration', module))
                self.assertFalse(wanted('unit', 'codex:tests.test_other,' + module))
        probe = ("import unittest\n"
                 "from codex_agents import child_launch, git_admission\n"
                 "class Probe(unittest.TestCase):\n"
                 "    def test_origin(self):\n"
                 "        print('SESSIONS', child_launch.runner_sessions_root.__module__)\n"
                 "        print('AUTHORITY', git_admission.authority_root.__module__)\n")
        runner = ("import sys\n"
                  f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
                  f"sys.path.insert(0, {str(ROOT / 'packages' / 'codex-agents' / 'native-package' / '.codex' / 'orchestration')!r})\n"
                  "import test_worker\n"
                  "sys.exit(test_worker.main(['probe_d1711']))\n")
        expected = {('integration', 'codex:tests.test_other'): 'test_worker', ('unit', 'root:test_other'): 'test_worker',
                    ('e2e', 'codex:tests.test_other'): 'codex_agents',
                    ('integration', 'codex:tests.test_s1_child_launch'): 'codex_agents',
                    ('integration', 'root:test_setup_wizard_git'): 'codex_agents',
                    ('integration', 'root:test_s53g_enforce_r2'): 'codex_agents'}
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            (base / 'probe_d1711.py').write_text(probe)
            (base / 'tmp').mkdir(mode=0o700)
            for (stage, module), origin in expected.items():
                with self.subTest(stage=stage, module=module):
                    env = {key: value for key, value in os.environ.items() if key not in ('PYTHONPATH',)}
                    env.update(COCOLO_TEST_STAGE=stage, COCOLO_TEST_MODULE=module, COCOLO_TEST_LAYER='scenario',
                               TMPDIR=str(base / 'tmp'))
                    result = subprocess.run([sys.executable, '-B', '-c', runner], env=env, cwd=base,
                                            capture_output=True, text=True, timeout=90)
                    self.assertIn(f'SESSIONS {origin}', result.stdout, result.stdout + result.stderr)
                    self.assertIn(f'AUTHORITY {origin}', result.stdout, result.stdout + result.stderr)

    @requirements('TF-10', why_not_scenario='D1718: the hook choice is a pure function of stage and module names.')
    def test_d1718_the_installer_hook_rendering_modules_are_hooked_though_they_share_the_install_prefix(self):
        import test_worker
        wanted = test_worker.owner_state_hook_wanted
        # test_installer and test_installer_2 test hook rendering, not owner-state initialization: a runner without an owner
        # state must give them the same private session folder it gives every other module.
        for module in ('codex:tests.test_installer', 'codex:tests.test_installer_2', 'codex:tests.test_installer#1'):
            with self.subTest(module=module):
                self.assertTrue(wanted('integration', module))
                self.assertTrue(wanted('unit', module))
                self.assertFalse(wanted('e2e', module))
        # Everything else under the prefixes stays unhooked, and a worker listing one of them with an installer module too.
        for module in ('root:test_install', 'root:test_install_c', 'root:test_setup_wizard_git'):
            with self.subTest(module=module):
                self.assertFalse(wanted('integration', module))
                self.assertFalse(wanted('integration', 'codex:tests.test_installer,' + module))

    @requirements('TF-10', why_not_scenario='D1711: a real interpreter shows the session wrapper never replaces a root whose history witness survives.')
    def test_d1711_session_wrapper_keeps_a_root_whose_git_admission_witness_survives(self):
        code = (
            "import os, sys\n"
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
            f"sys.path.insert(0, {str(ROOT / 'packages' / 'codex-agents' / 'native-package' / '.codex' / 'orchestration')!r})\n"
            "import test_worker\n"
            "test_worker.install_owner_state_isolation()\n"
            "from codex_agents import child_launch\n"
            "root = child_launch.runner_sessions_root()\n"
            "assert not str(root).startswith(os.path.realpath(os.environ['TMPDIR'])), 'replaced: ' + str(root)\n"
            "assert 'cannot rule out a session' in child_launch.runner_session_active(), child_launch.runner_session_active()\n"
            "print('WITNESS-KEPT')\n")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            home = base / 'home'
            home.mkdir(mode=0o700)
            (base / 'tmp').mkdir(mode=0o700)
            state = home / '.local' / 'state'
            witness = state / '.codex-agents-git-admission-history'
            witness.mkdir(parents=True, mode=0o700)
            (witness / 'git-admissions.json').write_text('{"version": 1, "workspaces": {}}\n')
            (witness / 'git-admissions.json').chmod(0o600)
            for folder in (home / '.local', state):
                folder.chmod(0o700)
            env = {key: value for key, value in os.environ.items() if key not in ('XDG_STATE_HOME', 'PYTHONPATH')}
            env.update(HOME=str(home), XDG_STATE_HOME=str(state), TMPDIR=str(base / 'tmp'))
            result = subprocess.run([sys.executable, '-B', '-c', code], env=env, capture_output=True, text=True, timeout=60)
            self.assertIn('WITNESS-KEPT', result.stdout, result.stderr)
            self.assertFalse((state / 'codex-agents').exists())

    @requirements('TF-10', why_not_scenario='The actual discovery and worker must both receive the explicit CI allowance.')
    def test_phase_a1_ci_flag_reaches_discovery_and_worker(self):
        control = "import os\nassert os.environ.get('COCOLO_TEST_CI') == '1'\nassert 'GITHUB_ACTIONS' not in os.environ\n"
        code, output, report = self.run_fixture(module_import=control, body=control + 'self.assertTrue(True)',
                                              env={'GITHUB_ACTIONS': 'true'})
        self.assertEqual(0, code, output)
        self.assertEqual(1, report['workers'][0]['tests'])

    @requirements('TF-9', why_not_scenario='Memory sizing needs recorded worker RSS rather than CPU count alone.')
    def test_phase_a1_worker_records_measured_peak_rss(self):
        code, output, report = self.run_fixture()
        self.assertEqual(0, code, output)
        self.assertGreater(report['workers'][0].get('peak_rss_bytes', 0), 0)

    @requirements('TF-1', why_not_scenario='Runner custody must stop an unregistered descendant outside the worker group.')
    def test_phase_a1_runner_reaps_detached_child_after_unit(self):
        child = ('import signal,time\nfrom pathlib import Path\n'
                 'def stop(*args):\n    Path("child-stopped").write_text("yes")\n    raise SystemExit(0)\n'
                 'signal.signal(signal.SIGTERM,stop)\nPath("child-ready").write_text("yes")\ntime.sleep(5)\n')
        body = (f'import subprocess,sys,time\nfrom pathlib import Path\n'
                f'subprocess.Popen([sys.executable,"-B","-c",{child!r}], start_new_session=True, '
                'stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n'
                'deadline=time.monotonic()+2\n'
                'while not Path("child-ready").exists() and time.monotonic()<deadline: time.sleep(.01)\n'
                'self.assertTrue(Path("child-ready").exists())')
        code, output, report = self.run_fixture(body=body)
        self.assertEqual(0, code, output)
        self.assertTrue(report['fixture_child_stopped'], output)
        self.assertEqual(1, len(report['process_leaks']))


if __name__ == '__main__':
    unittest.main()
