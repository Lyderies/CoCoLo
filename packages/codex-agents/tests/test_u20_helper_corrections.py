"""U20 Stage A: bounded snapshots and identity-bound helper launches."""
import errno
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_runtime as cr, learning_engine as le, process_tree as pt
from codex_agents.signature_execution import _BOOTSTRAP


@requirements('GL-STORE-13', why_not_scenario='Synthetic identity races and real isolated interpreters; no live engine or service.')
class HelperCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def tree(self):
        tree = pt.ProcessTree(41001)
        tree.identified = True
        tree.root_birth = 'old'
        tree.tracked = {41001: 'old'}
        return tree

    def test_identity_swap_before_bound_signal_is_unconfirmed(self):
        tree = self.tree()
        old = (1, 41001, 'old', False)
        records = [old, old, (1, 41001, 'new', False)]
        with mock.patch.object(tree, '_listing', return_value={}), \
                mock.patch.object(pt, 'process_gone', return_value=False), \
                mock.patch.object(tree, 'update'), \
                mock.patch.object(tree, '_record', side_effect=lambda pid: records.pop(0) if records else None), \
                mock.patch.object(pt.os, 'pidfd_open', return_value=98, create=True), \
                mock.patch.object(pt.os, 'close'), \
                mock.patch.object(pt.signal, 'pidfd_send_signal', create=True) as bound, \
                mock.patch.object(pt.os, 'kill') as kill, mock.patch.object(pt.os, 'killpg') as group:
            self.assertFalse(tree.terminate(), 'identity loss must leave cleanup unconfirmed')
            bound.assert_not_called()
            kill.assert_not_called()
            group.assert_not_called()
            self.assertTrue(tree._cleanup_incomplete)

    def test_unbindable_identity_never_uses_numeric_signal(self):
        tree = self.tree()
        with mock.patch.object(tree, '_listing', return_value={}), mock.patch.object(tree, 'update'), \
                mock.patch.object(pt, 'process_gone', return_value=False), \
                mock.patch.object(tree, '_record', return_value=(1, 41001, 'old', False)), \
                mock.patch.object(pt.os, 'pidfd_open', side_effect=OSError(errno.EIO, 'binding failed'), create=True), \
                mock.patch.object(pt.os, 'kill') as kill, mock.patch.object(pt.os, 'killpg') as group:
            self.assertFalse(tree.terminate())
            self.assertEqual([], group.call_args_list + kill.call_args_list,
                             'unbound numeric identities must never be signalled')
            self.assertTrue(tree._cleanup_incomplete)

    def test_platform_without_pidfds_rereads_birth_before_numeric_signal(self):
        tree = self.tree()
        old = (1, 41001, 'old', False)
        with mock.patch.object(pt.os, 'pidfd_open', side_effect=AttributeError('unavailable'), create=True), \
                mock.patch.object(tree, '_record', side_effect=[old, old]), \
                mock.patch.object(pt.os, 'kill') as kill:
            self.assertTrue(tree._signal_bound(41001))
            kill.assert_called_once_with(41001, pt.signal.SIGKILL)

    def test_platform_without_pidfds_refuses_changed_birth(self):
        tree = self.tree()
        with mock.patch.object(pt.os, 'pidfd_open', side_effect=AttributeError('unavailable'), create=True), \
                mock.patch.object(pt, 'process_gone', return_value=False), \
                mock.patch.object(tree, '_record', side_effect=[(1, 41001, 'old', False), None]), \
                mock.patch.object(pt.os, 'kill') as kill:
            self.assertFalse(tree._signal_bound(41001))
            kill.assert_not_called()
            self.assertTrue(tree._cleanup_incomplete)

    def test_owned_unreaped_leader_binds_group_without_pidfds(self):
        import inspect
        tree = self.tree()
        self.assertIn('owned_process', inspect.signature(tree._signal_bound).parameters)
        process = mock.Mock(pid=41001, returncode=None)
        with mock.patch.object(pt.os, 'pidfd_open', side_effect=AttributeError('unavailable'), create=True), \
                mock.patch.object(tree, '_record', return_value=(os.getpid(), 41001, 'old', False)), \
                mock.patch.object(pt.os, 'kill') as kill, mock.patch.object(pt.os, 'killpg') as group:
            self.assertTrue(tree._signal_bound(41001, owned_process=process))
            group.assert_called_once_with(41001, pt.signal.SIGKILL)
            kill.assert_not_called()
        process.wait.assert_not_called()

    def test_signature_launch_uses_private_scratch_for_verification(self):
        import threading
        from codex_agents import signature_execution as execution
        from tests.helper_pins import protected_runtime
        copy = protected_runtime(self)
        context = execution._Context(None, None, 1, threading.Event(), 1, 1)
        context.scratch = self.base
        captured = {}
        def start(factory, command, options):
            captured.update(options)
            captured['command'] = command
            return None, OSError('recorded launch'), False
        try:
            with mock.patch.object(context, 'sample'), mock.patch.object(execution, 'create_child', start):
                with self.assertRaises(OSError):
                    execution._exchange(context, b'V')
            self.assertNotEqual(execution.Path(execution.__file__).parent.parent, context.helper_root,
                                'signature verification must select the real protected copy')
            self.assertEqual(self.base, captured['cwd'],
                             'verification opens payload, allowed-signers and signature relative to private scratch')
            self.assertEqual(copy / '.codex/orchestration', context.helper_root)
            self.assertIn(str(context.helper_root), captured['command'])
            # Exercise the real verifier/ssh exec against a valid signed record
            # from the production-selected cwd. This is body proof, not OS confinement.
            import json
            from tests.test_signature_inputs import SignatureInputOwnerTests
            from codex_agents.owner_record_payload import owner_record_payload
            fixture = SignatureInputOwnerTests()
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            inputs = fixture.capture()
            row = inputs.rows[0]
            for name, content in (
                    ('payload', owner_record_payload(inputs.project_id, json.loads(row[2]))),
                    ('allowed-signers', inputs.signer), ('signature', row[5])):
                path = self.base / name
                path.write_bytes(content)
                path.chmod(0o600)
            code = _BOOTSTRAP.replace('raise SystemExit(main(sys.argv[2:]))',
                                      'from codex_agents.signature_process import _verify; _verify()')
            done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', code, str(context.helper_root)],
                                  cwd=captured['cwd'], capture_output=True, timeout=5)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertTrue(done.stdout.startswith(execution.SIGNATURE_PROCESS_READY + b'V'))
        finally:
            execution._release_runtime_pin(context)


    def test_terminate_and_watch_continue_after_a_descendant_disappears(self):
        for watchdog in (False, True):
            for gone in (False, True):
                with self.subTest(watchdog=watchdog, gone=gone):
                    tree = self.tree()
                    tree.tracked[41002] = 'later'
                    live = {41001: (1, 41001, 'old', False), 41002: (41001, 41002, 'later', False)}
                    signals = []
                    def opening(pid):
                        if pid == 41001:
                            live.pop(pid, None)
                            raise ProcessLookupError(errno.ESRCH, 'reaped')
                        return pid
                    def sent(fd, signum):
                        signals.append(fd)
                        live[fd] = (*live[fd][:3], True)
                    with mock.patch.object(tree, '_listing', return_value={}), \
                            mock.patch.object(tree, 'update'), \
                            mock.patch.object(tree, '_record', side_effect=live.get), \
                            mock.patch.object(pt, 'process_gone', side_effect=lambda pid: gone and pid not in live), \
                            mock.patch.object(pt.os, 'pidfd_open', side_effect=opening, create=True), \
                            mock.patch.object(pt.signal, 'pidfd_send_signal', side_effect=sent, create=True), \
                            mock.patch.object(pt.os, 'close'), mock.patch.object(pt.time, 'sleep'), \
                            mock.patch.object(pt, 'ProcessTree', return_value=tree), \
                            mock.patch.object(tree, 'identify', return_value=True), \
                            mock.patch.object(tree, 'root_exited', return_value=True), \
                            mock.patch.object(pt, 'process_table', return_value={}), \
                            mock.patch.object(tree, 'cleanup_confirmed', return_value=False), \
                            mock.patch.object(pt, 'write_cleanup_marker') as marker:
                        result = pt.watch(41001, 'old', 0, lambda: None, 'marker', 'run') if watchdog else tree.terminate()
                    self.assertEqual([41002], signals, 'a reaped earlier pid must not strand a later descendant')
                    self.assertEqual((pt.WATCHDOG_EXIT_GONE if gone else pt.WATCHDOG_EXIT_TREE_UNCONFIRMED)
                                     if watchdog else gone, result)
                    self.assertEqual(not gone, tree._cleanup_incomplete)
                    marker.assert_not_called()

    def test_pidfd_unavailable_errors_fall_back_through_terminate(self):
        for error in (errno.ENOSYS, errno.EPERM):
            with self.subTest(error=error):
                tree = self.tree()
                record = [1, 41001, 'old', False]
                def killed(pid, sig):
                    record[3] = True
                with mock.patch.object(tree, '_listing', return_value={}), mock.patch.object(tree, 'update'), \
                        mock.patch.object(tree, '_record', side_effect=lambda pid: tuple(record)), \
                        mock.patch.object(pt.os, 'pidfd_open', side_effect=OSError(error, 'unavailable'), create=True), \
                        mock.patch.object(pt.os, 'kill', side_effect=killed) as kill, \
                        mock.patch.object(pt.time, 'sleep'):
                    self.assertTrue(tree.terminate(), 'unavailable kernel binding must use birth recheck')
                    kill.assert_called_once_with(41001, pt.signal.SIGKILL)

    @unittest.skipIf(hasattr(os, 'pidfd_open'), 'real absent-API fallback is a non-pidfd platform check')
    def test_real_absent_pidfd_api_through_terminate(self):
        tree = self.tree()
        record = [1, 41001, 'old', False]
        with mock.patch.object(tree, '_listing', return_value={}), mock.patch.object(tree, 'update'), \
                mock.patch.object(tree, '_record', side_effect=lambda pid: tuple(record)), \
                mock.patch.object(pt.os, 'kill', side_effect=lambda *args: record.__setitem__(3, True)) as kill, \
                mock.patch.object(pt.time, 'sleep'):
            self.assertTrue(tree.terminate())
            kill.assert_called_once_with(41001, pt.signal.SIGKILL)

    def test_operational_root_is_registered_and_outside_writable_locations(self):
        import inspect
        from codex_agents import host_paths, git_admission, session_guard
        self.assertIn('registered_root', inspect.signature(le.run_operational_check_suite).parameters,
                      'QA requires a separately validated registered root')
        registered = self.base / 'registered'
        child = self.base / 'children' / 'workspace'
        other = self.base / 'other'
        for path in (registered, child, other):
            path.mkdir(parents=True)
        child_link, other_link = self.base / 'child-link', self.base / 'other-link'
        child_link.symlink_to(child, target_is_directory=True)
        other_link.symlink_to(other, target_is_directory=True)
        with mock.patch.object(host_paths, 'temp_roots', return_value={child.parent}), \
                mock.patch.object(session_guard, 'scratch_folders', return_value=[]), \
                mock.patch.object(git_admission, 'check_outside_workspaces') as workspaces, \
                mock.patch.object(le, 'operational_sandbox_preflight', return_value=True), \
                mock.patch.object(le, 'load_operational_check_configuration', return_value={'deterministic_checks': [], 'security_checks': []}) as load, \
                mock.patch.object(le, '_qa_file_manifest') as git, mock.patch.object(le.subprocess, 'Popen') as spawn:
            for path, identity in ((child, child), (child_link, child), (other, registered),
                                   (other_link, registered), (registered, None)):
                with self.subTest(path=path, identity=identity), self.assertRaises(le.ContractError):
                    le.run_operational_check_suite(path, scratch_root=self.base / 'state', registered_root=identity)
                load.assert_not_called()
                git.assert_not_called()
                spawn.assert_not_called()
            load.side_effect = RuntimeError('registered configuration reached')
            with self.assertRaisesRegex(RuntimeError, 'registered configuration reached'):
                le.run_operational_check_suite(registered, scratch_root=self.base / 'state', registered_root=registered)
            load.assert_called_once_with(registered)
            workspaces.assert_called_once_with(registered)

    def test_operational_root_refuses_recorded_renamed_workspace(self):
        from codex_agents import host_paths, git_admission, session_guard
        child = self.base / 'child'
        child.mkdir()
        info = child.stat()
        recorded = {'workspaces': {'child': {'root': [str(child), info.st_dev, info.st_ino]}}}
        moved = self.base / 'renamed'
        child.rename(moved)
        with mock.patch.object(host_paths, 'temp_roots', return_value=set()), \
                mock.patch.object(session_guard, 'scratch_folders', return_value=[]), \
                mock.patch.object(git_admission, '_read_history', return_value=recorded), \
                mock.patch.object(le, 'load_operational_check_configuration') as load, \
                mock.patch.object(le.subprocess, 'Popen') as spawn:
            for root in (moved, moved / 'nested'):
                root.mkdir(exist_ok=True)
                with self.assertRaises(le.ContractError):
                    le.run_operational_check_suite(root, registered_root=root, scratch_root=self.base / 'state')
            load.assert_not_called()
            spawn.assert_not_called()

    def test_cli_operational_branches_supply_validated_root(self):
        import cli
        from codex_agents import host_paths
        root = self.base / 'registered'
        root.mkdir()
        state = self.base / 'state'
        state.mkdir(mode=0o700)
        ledger = mock.MagicMock()
        ledger.state.root = state
        ledger._registered_roots.return_value = (root,)
        arguments = ['cli.py', 'learning-run-operational-checks', '--state-root', str(state),
                     '--project-root', str(root), '--host-outcome-digest', 'a' * 64,
                     '--verifier-host-outcome-digest', 'b' * 64]
        def host_run(state_root, project_root, worker, verifier, run_checks, **kwargs):
            self.assertEqual(root, project_root)
            return run_checks([])
        for host in (False, True):
            with self.subTest(host=host), mock.patch.object(sys, 'argv', arguments), \
                    mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
                    mock.patch.object(cli, '_host_qa', return_value=host), \
                    mock.patch.object(cli, '_learning_ledger', return_value=(ledger, 'project')), \
                    mock.patch.object(cli, 'operational_checks_client', side_effect=host_run), \
                    mock.patch.object(cli, '_print'), \
                    mock.patch.object(host_paths, 'temp_roots', return_value={root}), \
                    mock.patch.object(le, 'load_operational_check_configuration') as load, \
                    mock.patch.object(le.subprocess, 'Popen') as spawn:
                self.assertEqual(2, cli.main())
                load.assert_not_called()
                spawn.assert_not_called()
        ledger.issue_operational_check_receipt.assert_not_called()

    def test_children_check_keeps_session_dependency_guard(self):
        import argparse
        import cli
        from codex_agents import runner, runner_check_authority as authority
        args = argparse.Namespace(command='learning-update-check', project_root=self.base, state_root=self.base, policy=None)
        with mock.patch.object(cli, 'PROTECTED_RUNTIME', True), mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None), \
                mock.patch.object(cli, 'BUNDLE_ROOT', self.base), mock.patch.object(cli, 'runtime_copy_problem', return_value=None), \
                mock.patch.object(authority, 'resolve_parent_runner', side_effect=ValueError('unsafe dependency')) as check:
            with self.assertRaises(cli.HostCommandError):
                cli._require_protected_runtime(args)
            check.assert_called_once()
        with mock.patch.dict(os.environ, {'CODEX_THREAD_ID': 'verified-session'}):
            self.assertNotIn('CODEX_THREAD_ID', runner.Runner._children_check_environment())

    def test_end_child_never_signals_after_reap(self):
        process = mock.Mock(pid=41001, returncode=0)
        with mock.patch.object(pt, 'group_empty', return_value=False), \
                mock.patch.object(pt.os, 'killpg') as group:
            self.assertEqual('group_not_empty', pt.end_child(process, wait_s=0, end_group_after_reap=True))
            group.assert_not_called()

    def test_growing_snapshot_stops_at_limit_and_recovers(self):
        source, target = self.base / 'source', self.base / 'target'
        source.write_bytes(b'x')
        reads = []
        def grow(fd, size):
            reads.append(size)
            return b'x' * min(size, 4) if len(reads) <= 10 else b''
        with mock.patch.object(le, 'MAX_COMMITTED_EXECUTABLE_BYTES', 8), \
                mock.patch.object(le.os, 'read', side_effect=grow), \
                mock.patch.object(le.subprocess, 'Popen') as spawn:
            with self.assertRaises(le.ContractError):
                le._snapshot_file(source, '0' * 64, target)
            self.assertLessEqual(len(reads), 3, 'copy must stop as soon as the byte limit is crossed')
            spawn.assert_not_called()
        self.assertFalse(target.exists())
        le._snapshot_file(source, hashlib.sha256(b'x').hexdigest(), target)
        self.assertEqual(b'x', target.read_bytes())

    def test_library_aggregate_refuses_during_copy(self):
        libraries = []
        for name in ('one', 'two'):
            path = self.base / name
            path.write_bytes(b'123456')
            libraries.append(dict(resolved=str(path), sha256=hashlib.sha256(b'123456').hexdigest(), name=name))
        temporary = self.base / 'out'
        temporary.mkdir()
        with mock.patch.object(le, 'MAX_RUNTIME_LIBRARY_BYTES', 8):
            with self.assertRaises(le.ContractError):
                le._snapshot_runtime_libraries(temporary, libraries)
        total = sum(p.stat().st_size for p in (temporary / 'runtime-libraries').iterdir())
        self.assertLessEqual(total, 8, 'aggregate limit must apply before writing excess bytes')

    def test_snapshot_deadline_refuses_before_digest_and_recovers(self):
        source, target = self.base / 'source', self.base / 'target'
        source.write_bytes(b'valid')
        digest = hashlib.sha256(b'valid').hexdigest()
        with mock.patch.object(le.time, 'monotonic', side_effect=[0, 61, 62, 63]):
            with self.assertRaises(le.ContractError):
                le._snapshot_file(source, digest, target)
        self.assertFalse(target.exists())
        le._snapshot_file(source, digest, target)
        self.assertEqual(b'valid', target.read_bytes())

    def test_guard_inline_launch_uses_fixed_cwd_and_ignores_shadow_modules(self):
        sentinel = self.base / 'executed'
        for name in ('select.py', 'subprocess.py', 'pathlib.py'):
            (self.base / name).write_text('open(' + repr(str(sentinel)) + ',"w").close()\n')
        # Real launch under a hostile cwd; observation wrapper never replaces Popen.
        real = subprocess.Popen
        seen = []
        def launch(*args, **kwargs):
            seen.append(kwargs.get('cwd'))
            return real(*args, **kwargs)
        previous = Path.cwd()
        try:
            os.chdir(self.base)
            with mock.patch.object(cr.subprocess, 'Popen', side_effect=launch):
                done = cr.run_guarded(['/bin/echo', 'ok'], timeout=3)
        finally:
            os.chdir(previous)
        self.assertEqual(0, done.returncode)
        self.assertFalse(sentinel.exists())
        self.assertEqual(['/'], seen)

    def test_signature_filter_precedes_bytecode_and_cannot_be_shadowed(self):
        sentinel = self.base / 'executed'
        for name in ('select.py', 'subprocess.py', 'pathlib.py'):
            (self.base / name).write_text('open(' + repr(str(sentinel)) + ',"w").close()\n')
        runtime = self.base / 'runtime'
        runtime.mkdir()
        (runtime / 'codex_agents').mkdir()
        (runtime / 'codex_agents/__init__.py').write_text('')
        for forbidden in ('sqlite3', 'codex_agents.unlisted'):
            (runtime / 'bytecode_runtime.py').write_text('import sys\nsys.path.insert(0,' + repr(str(runtime)) + ')\nimport ' + forbidden + '\n')
            done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', _BOOTSTRAP, str(runtime)],
                                  cwd=self.base, capture_output=True, text=True, timeout=5)
            self.assertNotEqual(0, done.returncode)
            self.assertIn('signature helper dependency refused', done.stderr,
                          'filter must be installed before bytecode_runtime executes')
        self.assertFalse(sentinel.exists())


@requirements('GL-STORE-12', 'GL-STORE-13', why_not_scenario='Real protected copies, disposable ledger and host hints; no provider or container.')
class ProtectedRouteTests(unittest.TestCase):
    def setUp(self):
        from tests.test_dupd1_service_launch import ServiceLaunchTests
        from tests.test_updfix import UpdateCheckTests
        self.install = ServiceLaunchTests()
        self.install.setUp()
        self.addCleanup(self.install.doCleanups)
        self.project = self.install.installed()
        self.copy = self.install.protected(self.project)
        self.enterContext(self.install.located())
        self.ledger = UpdateCheckTests()
        self.ledger.setUp(pin_runtime=False)
        self.addCleanup(self.ledger.doCleanups)
        self.state = self.ledger.fixture.state_root
        # Child interpreters need the same disposable account-location seam as
        # ServiceLaunchTests.located; all protected-copy validation remains real.
        self.location_bootstrap = self.install.home / 'children-location.py'
        self.location_bootstrap.write_text(
            'import sys,runpy; from pathlib import Path; '
            'entry=sys.argv[1]; sys.argv=sys.argv[1:]; sys.path.append(str(Path(entry).parent)); '
            'from codex_agents import host_commands,session_guard; '
            f'session_guard.account_home=lambda:Path({str(self.install.home)!r}); '
            f'host_commands.account_home=lambda:Path({str(self.install.home)!r}); '
            'host_commands.temp_roots=lambda:set(); runpy.run_path(entry,run_name="__main__")')
        from tests.test_session_guard import SessionFiles, THREAD
        SessionFiles(self.install.home).write(self.project, sandbox='read-only', entries=[], roots=[])
        self.enterContext(mock.patch.dict(os.environ, {'CODEX_THREAD_ID': THREAD}))
        self.sentinel = self.install.base / 'executed'
        code = 'open(' + repr(str(self.sentinel)) + ',"w").close()\n'
        for name in ('sitecustomize.py', 'usercustomize.py', 'cli.py',
                     '.venv/lib/python3.14/site-packages/sitecustomize.py',
                     '.venv/lib/python3.14/site-packages/project.pth'):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('import os; ' + code if name.endswith('.pth') else code)

    def report(self):
        import json
        from codex_agents.installed_helpers import protected_helper
        code = ('import sys,json; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import cli; '
                'print(json.dumps(cli._update_check_report(Path(sys.argv[2]),Path(sys.argv[3]))))')
        with protected_helper('cli.py', self.project) as helper:
            done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', code,
                                   str(helper.parent), str(self.state), str(self.project)],
                                  cwd=self.project, capture_output=True, text=True, timeout=15,
                                  env={**os.environ, 'PYTHONPATH': str(self.project),
                                       'VIRTUAL_ENV': str(self.project / '.venv')})
        self.assertEqual(0, done.returncode, done.stderr)
        result = json.loads(done.stdout)
        self.assertIs(result.get('unreadable'), False, result)
        self.assertIs(result.get('refused'), False, result)
        self.assertFalse(self.sentinel.exists())
        return result

    def test_protected_cli_dispatches_read_only_children_check(self):
        import json
        self.ledger.claim()
        self.ledger.fixture.ledger.close()
        from tests.test_runner_check_authority import protected_runner_check
        report = json.loads(protected_runner_check(self, self.install, self.project, self.state, mode='json'))
        self.assertIs(report['unreadable'], False)
        self.assertIs(report['children_running'], True)
        self.assertFalse(self.sentinel.exists())

    def test_real_children_protected_route_reads_populated_ledger(self):
        self.assertIs(self.report()['children_running'], False)
        self.ledger.claim()
        self.ledger.fixture.ledger.close()
        self.assertIs(self.report()['children_running'], True)
        from tests.test_runner_check_authority import protected_runner_check
        answer = protected_runner_check(self, self.install, self.project, self.state)
        self.assertEqual('open children may be running', answer)
        self.assertFalse(self.sentinel.exists())

    def test_valid_protected_host_tamper_refuses_real_spawn_boundary(self):
        from codex_agents import project_host_client as host
        from tests.support import ORCHESTRATION_ROOT
        # Observe the actual os.posix_spawn boundary; never start a service.
        with mock.patch.object(host.os, 'posix_spawn', side_effect=OSError('recorded boundary')) as spawn:
            host.ensure_project_host(self.install.state.root, ORCHESTRATION_ROOT, self.project, timeout=0.1)
            self.assertTrue(spawn.called, 'valid baseline must reach the real spawn boundary')
            self.assertIn(str(self.copy / '.codex/orchestration/project_host.py'), spawn.call_args.args[1])
            spawn.reset_mock()
            entry = self.copy / '.codex/orchestration/project_host.py'
            entry.write_text(entry.read_text() + '\n# tamper\n')
            self.assertFalse(host.ensure_project_host(self.install.state.root, ORCHESTRATION_ROOT, self.project, timeout=0.1))
            spawn.assert_not_called()

    def test_operational_git_manifest_neutralizes_planted_helpers(self):
        from tests.golive_helper_fixture import HelperFixture
        from tests import golive_native_paths
        from codex_agents import host_paths
        golive_native_paths.sessions_root(self)
        fixture = HelperFixture(self)
        with mock.patch.object(host_paths, 'default_state_root', return_value=fixture.state):
            baseline = le._qa_file_manifest(fixture.root)
            self.assertIsNotNone(baseline, 'valid admitted Git must produce a manifest')
            with (fixture.root / '.git/config').open('a') as stream:
                stream.write('[core]\nfsmonitor = ./helper-fsmonitor\nhooksPath = sub/hooks\n')
            self.assertEqual(baseline, le._qa_file_manifest(fixture.root))
        fixture.assert_no_helpers(self)

    def test_real_protected_report_reads_live_other_version_hint(self):
        import fcntl
        import json
        import socket
        from dataclasses import asdict
        from codex_agents.collector_paths import CollectorPaths
        from codex_agents.client_runtime import runtime_hint_path, runtime_directory
        from codex_agents.control_api import ControlScope
        from codex_agents.learning_contracts import keyed_digest
        state = CollectorPaths(self.state)
        self.assertIs(self.report()['would_replace'], False)
        directory = runtime_directory(state, self.project)
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        endpoints = []
        for name in ('dispatch.sock', 'result.sock'):
            endpoint = directory / name
            sock = self.enterContext(socket.socket(socket.AF_UNIX))
            sock.bind(str(endpoint))
            endpoint.chmod(0o600)
            endpoints.append(str(endpoint))
        lock = self.enterContext((directory / 'host.lock').open('w'))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        hint = runtime_hint_path(state, self.project)
        hint.parent.mkdir(mode=0o700, exist_ok=True)
        scope = ControlScope(self.ledger.project, 'primary', 'supervisor', 1, 'f' * 64)
        hint.write_text(json.dumps(dict(schema_version=1,
            project_root_digest=keyed_digest(state.digest_key(), str(self.project)), scope=asdict(scope),
            dispatch_endpoint=endpoints[0], result_endpoint=endpoints[1])))
        hint.chmod(0o600)
        self.assertIs(self.report()['would_replace'], True)
        hint.write_text('malformed')
        self.assertIs(self.report()['would_replace'], False)
