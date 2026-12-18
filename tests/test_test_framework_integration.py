"""First full-suite integration witnesses (TF-23/24)."""
import json
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import parallel_tests as runner  # noqa: E402
from test_framework import requirements  # noqa: E402

class ReleaseIntegration(unittest.TestCase):
    __why_not_scenario__ = 'Runner integration uses disposable discovery packages and explicit policy controls.'

    @requirements('TF-1')
    def test_discovery_imports_framework_and_preserves_package_names(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'tests').mkdir()
            (root/'tests/__init__.py').write_text('')
            (root/'tests/test_valid.py').write_text('import unittest\nclass Valid(unittest.TestCase):\n def test_ok(self): pass\n')
            (root/'tests/test_framework_user.py').write_text('from test_framework import requirements\nimport unittest\nclass Valid(unittest.TestCase):\n @requirements("TF-1")\n def test_ok(self): pass\n')
            (root/'tests/test_broken.py').write_text('raise ImportError("deliberate discovery control")')
            with mock.patch.dict(runner.SUITES, {'fixture':root}), mock.patch.object(runner, '_CURRENT_DISCOVERY', None):
                found = runner.discover('fixture')
            self.assertEqual(['tests.test_valid.Valid.test_ok'], found['tests.test_valid'])
            self.assertEqual(['tests.test_framework_user.Valid.test_ok'], found.get('tests.test_framework_user'), 'framework import failed during discovery')
            self.assertIn('tests.test_broken', found, 'failed import lost qualified module name')
            self.assertNotIn('test_broken', found)

    @requirements('TF-10', 'TF-12')
    def test_existing_resource_modules_have_correct_layers_and_reasons(self):
        layers=json.loads((ROOT/'scripts/test-layers.json').read_text())
        stages=json.loads((ROOT/'scripts/test-stages.json').read_text())
        expected={'claude:tests.test_journal':'component','claude:tests.test_job_read_tool':'component',
                  'codex:tests.test_service_queue':'component','codex:tests.test_control_loop':'scenario',
                  'root:test_setup_wizard_effects':'scenario'}
        self.assertEqual('unit',layers['root:test_check_identifiers'])
        for name,layer in expected.items():
            with self.subTest(module=name):
                self.assertEqual(layer,layers[name],'existing resource module misclassified: '+name)
                self.assertEqual('integration',stages[name])
        reasons=ROOT/'scripts/test-layer-reasons.json'
        self.assertTrue(reasons.exists(),'resource reclassification lacks why_not reasons')
        reasons=json.loads(reasons.read_text())
        for name in expected:
            self.assertTrue(reasons[name]['why_not_scenario'].strip())

    @requirements('TF-8')
    def test_exclusive_campaigns_wait_for_empty_pool_and_block_other_launches(self):
        can=getattr(runner,'can_launch',None)
        self.assertTrue(callable(can),'missing exclusive campaign scheduling')
        campaign='codex:tests.test_merge_library_contract'
        ordinary='root:test_test_stages'
        self.assertTrue(can(ordinary,[],16))
        self.assertTrue(can(ordinary,[ordinary],16))
        self.assertTrue(can(campaign,[],16))
        self.assertFalse(can(campaign,[ordinary],16))
        self.assertFalse(can(ordinary,[campaign],16))
        self.assertFalse(can(campaign,[campaign],16))
        self.assertFalse(can(ordinary,[ordinary]*16,16))
        with mock.patch.object(runner,'discover',return_value={'tests.test_merge_library_contract':['A.test_a','A.test_b']}):
            planned=runner.units('codex',{campaign:140})
        self.assertEqual(1,len(planned),'campaign fragments multiply fixture contention')
        self.assertEqual(['tests.test_merge_library_contract'],planned[0][2])


@requirements(why_not_scenario='Negative controls for runner admission, discovery and worker environment.')
class PhaseA1RunnerDefects(unittest.TestCase):
    @requirements('TF-10')
    def test_ci_flag_survives_filter_and_local_flag_is_explicit(self):
        for ci, expected in [('true', '1'), ('', '0')]:
            with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': ci}, clear=True):
                self.assertEqual(expected, runner.worker_environment().get('COCOLO_TEST_CI'))
                self.assertNotIn('GITHUB_ACTIONS', runner.worker_environment())

    @requirements('TF-10')
    def test_test_environment_reads_have_no_dropped_dependencies(self):
        from test_environment_guard import dropped_environment_reads
        failures = []
        # These assertions observe values seeded by their own fixtures, never parent inputs.
        local_fixture_reads = {
            'tests/test_install.py': {'XDG_STATE_HOME'},  # isolate_home() patches this value
            'packages/codex-agents/tests/test_verified_bytecode.py': {'COCOLO_SETUP_COMPILED'},  # _process(run)
            'packages/codex-agents/tests/test_billing_gate.py': {'ANTHROPIC_API_KEY'},  # mutation('api key')
            # LL-3 (D1756): patch.dict seeds XDG_DATA/CONFIG_HOME and private_owner_state sets XDG_STATE_HOME
            'tests/test_linux_limits_check.py': {'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME'},
        }
        for suite in runner.SUITES.values():
            for path in sorted((suite / 'tests').rglob('test_*.py')):
                allowed = runner.WORKER_ENVIRONMENT | local_fixture_reads.get(path.relative_to(ROOT).as_posix(), set())
                failures.extend(f'{path.relative_to(ROOT)}:{line}: {key}' for line, key in
                                dropped_environment_reads(path.read_text(), allowed))
        self.assertEqual([], failures)

    @requirements('TF-10')
    def test_environment_guard_detects_aliases_and_ignores_writes(self):
        from test_environment_guard import dropped_environment_reads
        source = ('import os as system\nfrom os import getenv as read, environ as env\n'
                  'a=system.environ.get("CI")\nb=read("TOKEN")\nc=env["OTHER"]\n'
                  'system.environ["WRITTEN"]="x"\nd=env.get("COCOLO_TEST_CI")\n')
        self.assertEqual([(3, 'CI'), (4, 'TOKEN'), (5, 'OTHER')],
                         dropped_environment_reads(source, runner.WORKER_ENVIRONMENT))

    @requirements('TF-8')
    def test_debt_has_one_authority_and_never_lowered_ceilings(self):
        # One authority; merging the two former files keeps the LARGER ceiling per module (rule 238A: never lowered).
        debt = json.loads((ROOT / 'scripts/test-budget-debt-0850.json').read_text())['modules']
        self.assertFalse((ROOT / 'scripts/test-budget-debt.json').exists())
        for module, ceiling in {'codex:tests.test_bridge': 368.25, 'codex:tests.test_project_driver': 613.02,
                                'root:test_setup_sh': 269.61, 'codex:tests.test_trial_run_driver_bugs': 115.5}.items():
            self.assertGreaterEqual(debt[module], ceiling, module)

    @requirements('TF-1', 'TF-9')
    def test_inventory_and_discovery_timeout_a_hanging_import(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'tests').mkdir()
            (root / 'scripts').mkdir()
            (root / 'scripts/test-layers.json').write_text('{}')
            (root / 'tests/test_hang.py').write_text('import time\ntime.sleep(30)\n')
            with mock.patch.object(runner, 'ROOT', root), mock.patch.object(runner, 'SUITES', {'root': root}), \
                    mock.patch.object(runner, '_CURRENT_DISCOVERY', None), \
                    mock.patch.object(runner, 'DISCOVERY_TIMEOUT_SECONDS', .2, create=True):
                for action in (runner.inventory, lambda: runner.discover('root')):
                    started = time.monotonic()
                    with self.assertRaisesRegex(ValueError, 'root: test discovery timed out'):
                        action()
                    self.assertLess(time.monotonic() - started, 3)

    @requirements('TF-1')
    def test_memory_caps_jobs_and_swap_blocks_only_heavy_runs(self):
        from runner_resources import default_jobs, check_heavy_run
        self.assertEqual(2, default_jobs(10, 2500, 1000))
        self.assertEqual(8, default_jobs(10, 50000, 1000))
        self.assertEqual(1, default_jobs(1, 100, 1000))
        with mock.patch.object(runner.runner_resources.sys, 'platform', 'darwin'), \
                mock.patch.object(runner.runner_resources.subprocess, 'run',
                                  return_value=mock.Mock(stdout='System-wide memory free percentage: 19%')):
            with self.assertRaisesRegex(ValueError, '19%.*20%'):
                check_heavy_run(True, False)
            check_heavy_run(False, False)
            check_heavy_run(True, True)

    @requirements('TF-1')
    def test_stale_swap_with_healthy_pressure_is_allowed_and_threshold_is_inclusive(self):
        resources = runner.runner_resources
        for free in (84, 20):
            with self.subTest(free=free), mock.patch.object(resources.sys, 'platform', 'darwin'), \
                    mock.patch.object(resources, 'swap_usage', return_value=(100, 99)) as swap, \
                    mock.patch.object(resources.subprocess, 'run', return_value=mock.Mock(
                        stdout=f'System-wide memory free percentage: {free}%')) as probe:
                resources.check_heavy_run(True, False)
                swap.assert_not_called()  # 99% swap used never decides admission (review LOW 2)
                probe.assert_called_once_with(['memory_pressure', '-Q'], capture_output=True,
                                              text=True, check=True, timeout=5)

    @requirements('TF-1')
    def test_linux_memavailable_controls_admission_without_swap(self):
        resources = runner.runner_resources
        for available, refuses in ((840, False), (200, False), (199, True)):
            text = (f'MemTotal: 1000 kB\nMemAvailable: {available} kB\n'
                    'MemFree: 1 kB\nSwapTotal: 1000 kB\nSwapFree: 1 kB\n')
            with self.subTest(available=available), mock.patch.object(resources.sys, 'platform', 'linux'), \
                    mock.patch.object(resources.Path, 'read_text', return_value=text) as read, \
                    mock.patch.object(resources.subprocess, 'run') as command:
                if refuses:
                    with self.assertRaisesRegex(ValueError, '19.9%.*20%'):
                        resources.check_heavy_run(True, False)
                else:
                    resources.check_heavy_run(True, False)
                read.assert_called_once_with()
                command.assert_not_called()

    @requirements('TF-1')
    def test_unreadable_memory_probe_skips_heavy_run_and_bypasses_do_not_probe(self):
        resources = runner.runner_resources
        for platform, output in (('darwin', ''), ('darwin', 'System-wide memory free percentage: 101%'),
                                 ('linux', ''), ('linux', 'MemTotal: 0 kB\nMemAvailable: 0 kB\n')):
            with self.subTest(platform=platform, output=output), \
                    mock.patch.object(resources.sys, 'platform', platform), \
                    mock.patch.object(resources.Path, 'read_text', return_value=output), \
                    mock.patch.object(resources.subprocess, 'run', return_value=mock.Mock(stdout=output)):
                with self.assertRaisesRegex(ValueError, 'cannot inspect memory'):
                    resources.check_heavy_run(True, False)
        with mock.patch.object(resources.subprocess, 'run', side_effect=OSError('unreadable')), \
                mock.patch.object(resources.sys, 'platform', 'darwin'):
            with self.assertRaisesRegex(ValueError, 'cannot inspect memory'):
                resources.check_heavy_run(True, False)
            resources.check_heavy_run(False, False)
            resources.check_heavy_run(True, True)

    @requirements('TF-1')
    def test_cli_refuses_heavy_run_before_discovery_and_accepts_swap_override(self):
        with mock.patch.object(runner.runner_resources.sys, 'platform', 'darwin'), \
                mock.patch.object(runner.runner_resources.subprocess, 'run', return_value=mock.Mock(
                    stdout='System-wide memory free percentage: 19%')), \
                mock.patch.dict(os.environ, {'GITHUB_ACTIONS': ''}), \
                mock.patch.object(runner, 'run', return_value=0) as run, \
                contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(1, runner.main(['--jobs', '4', '--affected', '601207c0']))
            run.assert_not_called()
            self.assertIn('19% free; minimum 20%', error.getvalue())
            for flag in ('--ignore-memory-check', '--ignore-swap'):
                run.reset_mock()
                self.assertEqual(0, runner.main(['--jobs', '4', flag, '--affected', '601207c0']))
                run.assert_called_once()
            run.reset_mock()
            with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': 'true'}):
                self.assertEqual(0, runner.main(['--jobs', '4', '--affected', '601207c0']))
            run.assert_called_once()

    @requirements('TF-8')
    def test_partial_ci_rerun_fails_before_discovery(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(runner, 'run') as run, \
                mock.patch.object(runner.framework, 'budget_strikes') as budget, \
                contextlib.redirect_stderr(io.StringIO()) as error:
            paths = [Path(folder) / 'old.json', Path(folder) / 'rerun.json']
            for path, invocation in zip(paths, ['run-1', 'run-2'], strict=True):
                path.write_text(json.dumps({'invocation_id': invocation}))
            self.assertEqual(1, runner.main(['--requirement-gate', *map(str, paths)]))
        run.assert_not_called()
        budget.assert_not_called()
        self.assertIn('rerun the whole workflow', error.getvalue())

    @requirements('TF-8')
    def test_full_ci_rerun_can_still_start(self):
        with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': 'true', 'GITHUB_RUN_ATTEMPT': '2'}), \
                mock.patch.object(runner, 'run', return_value=0) as run:
            self.assertEqual(0, runner.main(['--jobs', '1', '--module', 'root:test_test_framework']))
        run.assert_called_once()

    @requirements('TF-1')
    def test_sampling_skips_pids_vanishing_during_identity_or_environment_reads(self):
        resources = runner.runner_resources
        for platform in ('linux', 'darwin'):
            for point in ('birth', 'environment', 'recheck'):
                for error in (ProcessLookupError, FileNotFoundError, PermissionError):
                    with self.subTest(platform=platform, point=point, error=error.__name__):
                        def birth(pid):
                            if pid == 101 and point == 'birth':
                                raise error('vanished')
                            if pid == 101 and point == 'recheck' and seen:
                                raise error('vanished')
                            return f'birth-{pid}'

                        seen = []
                        def environment(pid):
                            seen.append(pid)
                            if pid == 101 and point == 'environment':
                                raise error('vanished')
                            return {'COCOLO_TEST_CUSTODY': 'ours'}

                        def read(path):
                            env = environment(int(path.parent.name))
                            return b'\0'.join(f'{key}={value}'.encode() for key, value in env.items())

                        class Lib:
                            def proc_listpids(self, kind, unused, buffer, size):
                                if buffer is not None:
                                    buffer[0], buffer[1] = 101, 102
                                return 8

                        with mock.patch.object(resources.sys, 'platform', platform), \
                                mock.patch.object(resources.Path, 'iterdir', return_value=iter([Path('/proc/101'), Path('/proc/102')])), \
                                mock.patch.object(resources.ctypes, 'CDLL', return_value=Lib()), \
                                mock.patch.object(resources, 'identity', side_effect=birth), \
                                mock.patch.object(resources, '_darwin_environment', side_effect=environment), \
                                mock.patch.object(resources.Path, 'read_bytes', read):
                            self.assertEqual({102: ('birth-102', {'COCOLO_TEST_CUSTODY': 'ours'})},
                                             resources.process_samples())

    @requirements('TF-1')
    def test_sweep_tolerates_exit_at_each_identity_check_and_stops_real_leaks(self):
        resources = runner.runner_resources
        import e2e_processes as owned
        for point in range(1, 6):  # sample birth/recheck, sweep match, stop precheck/poll
            for error in (ProcessLookupError, FileNotFoundError, PermissionError):
                with self.subTest(point=point, error=error.__name__):
                    reads = 0
                    stopped = set()
                    def stat(path):
                        nonlocal reads
                        pid = int(path.parent.name)
                        if pid == 101:
                            reads += 1
                            if reads >= point:
                                raise error('vanished')
                        if pid in stopped:
                            raise ProcessLookupError('stopped')
                        return '101 (fixture) ' + ' '.join(['S'] + ['0'] * 18 + [f'birth-{pid}'])

                    def kill(pid, sig):
                        if sig == 0:  # A permission failure after exit must resolve to gone.
                            raise ProcessLookupError('vanished')
                        stopped.add(pid)

                    with mock.patch.object(resources.sys, 'platform', 'linux'), \
                            mock.patch.object(resources.Path, 'iterdir', side_effect=lambda: iter([Path('/proc/101'), Path('/proc/102')])), \
                            mock.patch.object(resources, 'identity', owned.identity), \
                            mock.patch.object(resources.Path, 'read_text', stat), \
                            mock.patch.object(resources.Path, 'read_bytes', return_value=b'COCOLO_TEST_CUSTODY=ours\0'), \
                            mock.patch.object(resources.os, 'kill', side_effect=kill), \
                            mock.patch.object(resources.os, 'waitpid', side_effect=ChildProcessError), \
                            contextlib.redirect_stdout(io.StringIO()) as output:
                        leaks = resources.reap_marked_processes('ours')
                    self.assertIn(102, stopped)
                    self.assertIn(102, [row['pid'] for row in leaks])
                    self.assertIn('pid=102 identity=birth-102 unit=run-end; stopped', output.getvalue())

    @requirements('TF-1')
    def test_marker_custody_checks_birth_identity_and_leaves_unrelated_pid(self):
        import runner_resources as custody
        samples = {101: ('birth-a', {'COCOLO_TEST_CUSTODY': 'ours', 'COCOLO_TEST_UNIT_TOKEN': 'unit'}),
                   102: ('birth-b', {'COCOLO_TEST_CUSTODY': 'other'}),
                   103: ('old-birth', {'COCOLO_TEST_CUSTODY': 'ours', 'COCOLO_TEST_UNIT_TOKEN': 'unit'})}
        with mock.patch.object(custody, 'process_samples', side_effect=[samples, {}]), \
                mock.patch.object(custody, 'identity', side_effect=lambda pid: {101: 'birth-a', 103: 'new-birth'}[pid]), \
                mock.patch.object(custody, 'stop_process') as stop:
            leaks = custody.reap_marked_processes('ours', 'unit')
        self.assertEqual([101], [row['pid'] for row in leaks])
        stop.assert_called_once_with(101, 'birth-a')

    @requirements('TF-1')
    def test_detached_children_are_reaped_and_unrelated_child_survives(self):
        import runner_resources as custody
        try:
            custody.process_samples()
        except PermissionError as error:
            self.skipTest(str(error))
        with tempfile.TemporaryDirectory() as folder:
            marker = 'fixture-' + uuid.uuid4().hex
            pidfile = Path(folder) / 'pid'
            unrelated = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(20)'])
            try:
                for detach in ('os.setsid()', 'os.setsid(); child=os.fork();\nif child: os._exit(0)'):
                    pidfile.unlink(missing_ok=True)  # each round reads only its own child's pid (CI run 47274768485)
                    staged = pidfile.with_name(pidfile.name + '.tmp')
                    code = ('import os,time\nfrom pathlib import Path\n'
                            'if os.fork(): os._exit(0)\n' + detach + '\n'
                            f'Path({str(staged)!r}).write_text(str(os.getpid()))\n'
                            f'os.replace({str(staged)!r}, {str(pidfile)!r})\ntime.sleep(20)\n')
                    launcher = subprocess.Popen([sys.executable, '-B', '-c', code],
                                                env={**os.environ, 'COCOLO_TEST_CUSTODY': marker})
                    pid = None
                    try:
                        launcher.wait(timeout=3)
                        deadline = time.monotonic() + 3
                        while not pidfile.exists() and time.monotonic() < deadline:
                            time.sleep(.01)
                        self.assertTrue(pidfile.exists(), 'the detached child never reported its pid')
                        pid = int(pidfile.read_text())
                        leaks = custody.reap_marked_processes(marker)
                        self.assertIn(pid, [row['pid'] for row in leaks])
                        self.assertIsNone(custody.identity(pid))
                        self.assertIsNone(unrelated.poll())
                    finally:
                        launcher.wait(timeout=3)
                        if pid is not None and custody.identity(pid) is not None:
                            custody.stop_process(pid, custody.identity(pid))
                        pidfile.unlink(missing_ok=True)
            finally:
                unrelated.terminate()
                unrelated.wait(timeout=3)




