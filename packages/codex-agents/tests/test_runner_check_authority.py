"""U20 Stage E: runner authority, current permissions and fixed helper contract."""
import argparse
import fcntl
import importlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from test_framework import requirements
from codex_agents import runner, session_guard as sg
from tests.test_session_guard import SessionFiles, THREAD, path_entry, special_entry


@requirements('U20-E1', 'U20-E2', 'U20-E3', 'U20-E4', 'U20-E5',
              why_not_scenario='Private disposable records and process identities; no model or engine is enabled.')
class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / 'home'
        self.home.mkdir(mode=0o700)
        self.project = self.base / 'project'
        self.project.mkdir()
        self.copy = self.home / '.codex/copy'
        self.clone = self.home / '.clone'
        self.state = self.home / '.state'
        self.files = SessionFiles(self.home)
        self.files.write(self.project, sandbox='read-only', roots=[], entries=[])
        self.enterContext(mock.patch.object(sg, 'account_home', return_value=self.home))
        self.enterContext(mock.patch.dict(os.environ, {'CODEX_THREAD_ID': THREAD}))

    def authority(self):
        return importlib.import_module('codex_agents.runner_check_authority')

    def admitted(self):
        a = self.authority()
        self.enterContext(mock.patch.object(a, 'account_home', return_value=self.home))
        self.enterContext(mock.patch.object(a.host_commands, 'runtime_copy_problem', return_value=None))
        self.enterContext(mock.patch.object(a.host_commands, 'runtime_binding', return_value={
            'project_root': str(self.project), 'clone_root': str(self.clone), 'runtime_digest': 'a' * 64}))
        self.enterContext(mock.patch.object(a, 'runtime_root', return_value=self.copy))
        self.enterContext(mock.patch.object(a.launch_journal, 'process_record', side_effect=
            lambda pid: (1, pid, 'birth-1', False)))
        self.enterContext(mock.patch.object(a.launch_journal, 'boot_identity', return_value='a' * 32))
        return a, a.admit_protected_runner(self.copy, self.clone, self.project, self.state)

    def registered(self):
        a, admission = self.admitted()
        lock = self.enterContext((self.project / 'runner.lock').open('w'))
        os.chmod(lock.name, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.addCleanup(a.retire_protected_runner, receipt)
        self.enterContext(mock.patch.object(a.os, 'getppid', return_value=os.getpid()))
        return a, receipt, lock

    def resolve(self, a, **kw):
        return a.resolve_parent_runner(kw.get('project', self.project), kw.get('runtime', self.copy),
                                       kw.get('state', self.state))

    def test_E1_environment_has_exactly_five_fixed_values(self):
        with mock.patch.dict(os.environ, {'CODEX_THREAD_ID': THREAD, 'SECRET': 'canary', 'TMPDIR': '/evil',
                                         'HOME': '/evil', 'XDG_STATE_HOME': '/evil', 'PYTHONPATH': '/evil'}):
            env = runner.Runner._children_check_environment()
        self.assertEqual({'HOME', 'USER', 'LOGNAME', 'PATH', 'LANG'}, set(env))
        self.assertNotIn('/evil', env.values())

    def test_E2_explicit_subject_rereads_permissions_and_tmpdir(self):
        context = sg.dependency_context(self.copy, self.clone)
        record = sg.check_session(THREAD, self.copy, self.clone, self.project, dependency_context=context)
        self.assertEqual(THREAD, record.thread_id)
        for target in (self.copy, self.clone, self.state, self.project.parent, self.project / '.codex',
                       self.project / '.agents', self.project / '.git', self.home / '.codex'):
            with self.subTest(target=target):
                self.files.write(self.project, entries=[path_entry(target)], roots=[])
                with self.assertRaises(sg.SessionRefused):
                    sg.check_session(THREAD, self.copy, self.clone, self.project, dependency_context=context)
        context['tmpdir'] = str(self.copy)
        self.files.write(self.project, entries=[special_entry('tmpdir')], roots=[])
        with mock.patch.dict(os.environ, {'TMPDIR': str(self.base / 'harmless')}), self.assertRaises(sg.SessionRefused):
            sg.check_session(THREAD, self.copy, self.clone, self.project, dependency_context=context)

    def test_E3_registration_resolution_retirement_and_permission_revocation(self):
        a, receipt, lock = self.registered()
        self.assertEqual(THREAD, self.resolve(a).thread_id)
        self.files.write(self.project, sandbox='danger-full-access', entries=[], roots=[])
        with self.assertRaises(ValueError):
            self.resolve(a)
        a.retire_protected_runner(receipt)
        with self.assertRaises(ValueError):
            self.resolve(a)
        with self.assertRaises(BlockingIOError):
            other = os.open(lock.name, os.O_RDONLY)
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(other)

    def test_E3_unsafe_records_and_wrong_bindings_fail_closed(self):
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        raw = path.read_bytes()
        value = json.loads(raw)
        for key, replacement in [('runner', {'pid': os.getpid(), 'birth': 'stale', 'boot': 'stale'}),
                                 ('project', str(self.base)), ('runtime', str(self.base)), ('state', str(self.base))]:
            with self.subTest(key=key):
                path.write_text(json.dumps({**value, key: replacement}))
                with self.assertRaises(ValueError):
                    self.resolve(a)
        for content in (b'{', b'x' * 65537):
            path.write_bytes(content)
            with self.assertRaises(ValueError):
                self.resolve(a)
        path.write_bytes(raw)
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.resolve(a)
        path.chmod(0o600)
        path.unlink()
        os.mkfifo(path, 0o600)
        with self.assertRaises(ValueError):
            self.resolve(a)
        path.unlink()
        path.symlink_to(self.project / 'forged')
        with self.assertRaises(ValueError):
            self.resolve(a)
        path.unlink()
        path.write_bytes(raw)
        path.chmod(0o600)
        fcntl.flock(lock, fcntl.LOCK_UN)
        with self.assertRaises(ValueError):
            self.resolve(a)

    def test_E3_replacement_receipt_and_stale_pid_recovery(self):
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        raw = path.read_bytes()
        path.unlink()
        path.write_bytes(raw)
        path.chmod(0o600)
        a.retire_protected_runner(receipt)
        self.assertTrue(path.exists(), 'retirement must never remove a replacement inode')
        value = json.loads(raw)
        value['runner']['birth'] = 'old-incarnation'
        path.write_text(json.dumps(value))
        _, admission = self.admitted()
        replacement = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.assertEqual(THREAD, self.resolve(a).thread_id)
        a.retire_protected_runner(replacement)
        self.assertFalse(path.exists())

    def forced_inode(self, a, path, receipt):
        """Every fstat of the file now at `path` reports the receipt's (device, inode): a reused inode, with no birth time."""
        real_fstat = os.fstat
        real = os.stat(path).st_ino

        class Forced:
            def __init__(self, info):
                self._info, self.st_dev, self.st_ino = info, receipt.device, receipt.inode

            def __getattr__(self, name):
                return getattr(self._info, name)

        return mock.patch.object(a.os, 'fstat', side_effect=lambda fd: (
            Forced(real_fstat(fd)) if real_fstat(fd).st_ino == real else real_fstat(fd)))

    def test_GL_RCA_1R_replacement_registration_with_reused_inode_is_never_retired(self):
        """A second registration (same bytes except its nonce) that got the old (device, inode) survives the old receipt."""
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        path.unlink()
        _, admission = self.admitted()
        replacement = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.assertNotEqual(receipt.raw, replacement.raw)
        with self.forced_inode(a, path, receipt):
            a.retire_protected_runner(receipt)
        self.assertTrue(path.exists(), 'a replacement that reused the inode must survive retirement')
        a.retire_protected_runner(replacement)
        self.assertFalse(path.exists())

    def test_GL_RCA_1R_retiring_a_stale_receipt_never_displaces_the_live_record(self):
        """The canonical name resolves to the live record during the whole retirement (no rename-away window)."""
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        path.unlink()
        _, admission = self.admitted()
        replacement = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        live, real_read = path.read_bytes(), a._read
        seen = []

        def watching(directory, name):
            seen.append(path.exists())
            return real_read(directory, name)

        with mock.patch.object(a, '_read', side_effect=watching):
            a.retire_protected_runner(receipt)
        self.assertTrue(seen and all(seen), 'the live record vanished from its canonical name during retirement')
        self.assertEqual(live, path.read_bytes())
        self.assertEqual([], [n for n in os.listdir(path.parent) if n.startswith('.')])
        a.retire_protected_runner(replacement)
        self.assertFalse(path.exists())

    def test_GL_RCA_1R_registration_and_retirement_share_one_private_lock(self):
        import threading
        import time
        a, receipt, lock = self.registered()
        folder = self.home / '.codex/runner-check-authorities'
        path = folder / (str(os.getpid()) + '.json')
        self.assertEqual(0o700, folder.stat().st_mode & 0o777)
        done = threading.Event()
        with a._directory(wait=True):
            worker = threading.Thread(target=lambda: (a.retire_protected_runner(receipt), done.set()))
            worker.start()
            time.sleep(0.3)
            self.assertFalse(done.is_set(), 'retirement must wait for the directory lock')
            self.assertTrue(path.exists())
        worker.join(15)
        self.assertTrue(done.is_set())
        self.assertFalse(path.exists())

    def test_GL_RCA_1R_a_registration_in_progress_has_no_canonical_record(self):
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        a.retire_protected_runner(receipt)
        _, admission = self.admitted()
        real_write, during = a.os.write, []

        def writing(fd, data):
            during.append(path.exists())
            return real_write(fd, data)

        with mock.patch.object(a.os, 'write', side_effect=writing):
            fresh = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.assertEqual([False], during, 'a half-written record must never be visible under the canonical name')
        a.retire_protected_runner(fresh)
        # a failure before the link leaves no canonical record and no temporary file
        _, admission = self.admitted()
        with mock.patch.object(a.os, 'link', side_effect=OSError(5, 'crash')):
            with self.assertRaises(a.AuthorityRefused):
                a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.assertEqual([], os.listdir(path.parent))

    def register_with_fault(self, a, fault):
        """Register once with `fault` injected after the link; return (path, error)."""
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        _, admission = self.admitted()
        lock = self.enterContext((self.project / ('fault%d.lock' % len(os.listdir(self.project)))).open('w'))
        os.chmod(lock.name, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with fault:
            with self.assertRaises(ValueError) as caught:
                a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        return path, lock, admission, caught.exception

    def assert_can_register_again(self, a, path, lock, admission):
        again = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.assertTrue(path.exists())
        a.retire_protected_runner(again)
        self.assertFalse(path.exists())

    def test_GL_RCA_1R_failure_after_the_link_rolls_back_the_canonical_record(self):
        import stat as stat_module
        a = self.authority()
        real_fsync, real_close, real_unlink, real_open = os.fsync, os.close, os.unlink, os.open
        writers = []

        def fsync(fd):
            if stat_module.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(5, 'directory fsync')
            return real_fsync(fd)

        def opening(*args, **kwargs):
            fd = real_open(*args, **kwargs)
            if len(args) > 1 and args[1] & os.O_WRONLY and str(args[0]).startswith('.register-'):
                writers.append(fd)
            return fd

        def closing(fd):
            real_close(fd)
            if fd in writers:
                writers.remove(fd)
                raise OSError(5, 'close')

        def unlinking(name, *args, **kwargs):
            if str(name).startswith('.register-'):
                raise OSError(5, 'temporary unlink')
            return real_unlink(name, *args, **kwargs)

        for label, fault in (('fsync', mock.patch.object(a.os, 'fsync', side_effect=fsync)),
                             ('close', mock.patch.multiple(a.os, open=opening, close=closing)),
                             ('unlink', mock.patch.object(a.os, 'unlink', side_effect=unlinking))):
            with self.subTest(label):
                writers.clear()
                path, lock, admission, error = self.register_with_fault(a, fault)
                self.assertFalse(path.exists(), label + ': a failed registration left a canonical record')
                for stray in os.listdir(path.parent):  # a stray temporary is allowed only where its unlink failed
                    if label == 'unlink' and stray.startswith('.register-'):
                        real_unlink(path.parent / stray)
                    else:
                        self.fail('unexpected leftover ' + stray)
                self.assert_can_register_again(a, path, lock, admission)

    def test_GL_RCA_1R_rollback_preserves_a_replacement_of_the_canonical_name(self):
        import stat as stat_module
        a = self.authority()
        real_fsync = os.fsync
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')

        def fsync(fd):
            if stat_module.S_ISDIR(os.fstat(fd).st_mode) and path.exists() and not getattr(fsync, 'done', False):
                fsync.done = True
                os.unlink(path)
                path.write_bytes(b'{"foreign": true}')
                path.chmod(0o600)
                raise OSError(5, 'directory fsync')
            return real_fsync(fd)

        _, lock, admission, error = self.register_with_fault(a, mock.patch.object(a.os, 'fsync', side_effect=fsync))
        self.assertEqual(b'{"foreign": true}', path.read_bytes(), 'rollback must not remove a replacement')

    def test_GL_RCA_1R_busy_directory_lock_refuses_readers_at_once_and_writers_after_the_wait(self):
        import time
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        with a._directory(wait=True):
            started = time.monotonic()
            with self.assertRaises(a.AuthorityRefused):
                a.resolve_parent_runner(self.project, self.copy, self.state)
            self.assertLess(time.monotonic() - started, 2)
            with mock.patch.object(a, 'LOCK_WAIT_SECONDS', 0.3):
                started = time.monotonic()
                with self.assertRaises(a.AuthorityRefused):
                    a.retire_protected_runner(receipt)
                self.assertGreaterEqual(time.monotonic() - started, 0.25)
        self.assertTrue(path.exists(), 'a refused writer must not mutate anything')

    def test_GL_RCA_1R_a_killed_registration_leaves_no_canonical_record_and_does_not_block(self):
        import signal
        a, receipt, lock = self.registered()
        a.retire_protected_runner(receipt)
        _, admission = self.admitted()
        folder = self.home / '.codex/runner-check-authorities'
        with mock.patch.object(a.os, 'link', side_effect=lambda *x, **y: os.kill(os.getpid(), signal.SIGKILL)):
            child = os.fork()
            if child == 0:
                try:
                    a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
                finally:
                    os._exit(0)
        _, status = os.waitpid(child, 0)
        self.assertTrue(os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL)
        self.assertEqual([], [n for n in os.listdir(folder) if not n.startswith('.register-')])
        for stray in os.listdir(folder):  # an abrupt termination may leave a private temporary; it blocks nothing
            os.unlink(folder / stray)
        fresh = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        self.assertTrue((folder / (str(os.getpid()) + '.json')).exists())
        a.retire_protected_runner(fresh)

    def test_GL_RCA_1R_record_without_a_nonce_is_retired_by_the_old_rule(self):
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / (str(os.getpid()) + '.json')
        value = json.loads(path.read_bytes())
        del value['nonce']
        raw = json.dumps(value, sort_keys=True).encode()
        path.write_bytes(raw)
        info = os.stat(path)
        old = a.Receipt(path.name, info.st_dev, info.st_ino, raw)
        a.retire_protected_runner(old)
        self.assertFalse(path.exists())

    def test_E4_forged_thread_and_child_callers_refuse_before_report(self):
        import cli
        args = argparse.Namespace(command='learning-update-check', project_root=self.project, state_root=self.state, policy=None)
        with mock.patch.object(cli, 'PROTECTED_RUNTIME', True), mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None), \
                mock.patch.object(cli, 'BUNDLE_ROOT', self.project), mock.patch.object(cli, 'runtime_copy_problem', return_value=None), \
                mock.patch.object(cli, 'check_current_session') as outer:
            with self.assertRaises(cli.HostCommandError):
                cli._require_protected_runtime(args)
            outer.assert_not_called()
            with mock.patch.object(cli, '_inside_container', return_value=True), self.assertRaises(cli.HostCommandError):
                cli._require_protected_runtime(args)

    def test_E4_unit_policy_guard_refuses_before_parent_resolution(self):
        import cli
        a = self.authority()
        args = argparse.Namespace(command='learning-update-check', project_root=self.project,
                                  state_root=self.state, policy=self.project / 'policy.json')
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(cli, '_inside_container', return_value=False), \
                mock.patch.object(cli, 'PROTECTED_RUNTIME', True), \
                mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None), \
                mock.patch.object(cli, 'BUNDLE_ROOT', self.project), \
                mock.patch.object(cli, 'runtime_copy_problem', return_value=None) as verified, \
                mock.patch.object(a, 'resolve_parent_runner') as resolve:
            with self.assertRaises(cli.HostCommandError) as caught:
                cli._require_protected_runtime(args)
            self.assertEqual('children check roots differ from the protected runtime', str(caught.exception))
            verified.assert_called_once()
            resolve.assert_not_called()

    # M3: `learning-update-check` returns before `check_current_session` by design (the runner's recorded session is the
    # authority). The replacement is `resolve_parent_runner`, which re-runs `session_guard.check_session` on the
    # runner's recorded thread, so a session that can now write a guarded folder still refuses the command.
    def test_m3_update_check_enforces_the_runner_session_through_resolve_parent_runner(self):
        import cli
        a, receipt, lock = self.registered()
        args = argparse.Namespace(command='learning-update-check', project_root=self.project, state_root=self.state,
                                  policy=None)
        with mock.patch.object(cli, 'PROTECTED_RUNTIME', True), mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None), \
                mock.patch.object(cli, 'BUNDLE_ROOT', self.project), \
                mock.patch.object(cli, 'ORCHESTRATION_ROOT', self.copy / '.codex' / 'orchestration'), \
                mock.patch.object(cli, '_BINDING', {'clone_root': str(self.clone)}), \
                mock.patch.object(cli, '_inside_container', return_value=False), \
                mock.patch.object(cli, 'runtime_copy_problem', return_value=None), \
                mock.patch.object(cli, 'check_current_session') as outer, \
                mock.patch.object(sg, 'check_session', wraps=sg.check_session) as inner:
            self.assertIsNone(cli._require_protected_runtime(args))
            inner.assert_called()
            self.files.write(self.project, entries=[path_entry(self.state)], roots=[])
            with self.assertRaises(cli.HostCommandError):
                cli._require_protected_runtime(args)
        outer.assert_not_called()

    def test_E5_refused_report_is_never_clean(self):
        from tests.helper_pins import pin_helpers
        from codex_agents import runner_proc
        pin_helpers(self)
        r = object.__new__(runner.Runner)
        r.project, r._settings_root = self.project, self.state
        r.policy = {'children_check': list(runner.CHILDREN_CHECK_FORMS[0])}
        with mock.patch.object(runner.orch_proc, 'run', return_value=runner_proc.Result(
                0, b'{"unreadable":false,"children_running":false,"refused":true}', b'', False, False)):
            self.assertTrue(r.gather_children().startswith('unknown'))

    def test_E3_missing_kernel_identity_refuses_publication(self):
        a, admission = self.admitted()
        with mock.patch.object(a.launch_journal, 'runner_identity', return_value=None):
            with self.assertRaises(ValueError):
                a.register_protected_runner(admission, -1, self.project / 'runner.lock')
        self.assertFalse((self.home / '.codex/runner-check-authorities').exists())

    def test_E3_occupied_record_write_failure_and_replaced_lock(self):
        a, receipt, lock = self.registered()
        _, admission = self.admitted()
        with self.assertRaises(ValueError):
            a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        path = Path(lock.name)
        path.unlink()
        path.write_text('replacement')
        with self.assertRaises(ValueError):
            self.resolve(a)
        a.retire_protected_runner(receipt)
        fcntl.flock(lock, fcntl.LOCK_UN)
        with path.open('r') as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(a.os, 'fsync', side_effect=OSError('disk failure')):
                with self.assertRaises(ValueError):
                    a.register_protected_runner(admission, held.fileno(), path)
        self.assertFalse((self.home / '.codex/runner-check-authorities' / receipt.name).exists())

    def test_E3_real_kernel_identity_is_available_for_native_lifecycle(self):
        from codex_agents import launch_journal
        identity = launch_journal.runner_identity()
        self.assertIsNotNone(identity, 'needs native run when sandbox denies kernel process/boot inspection')
        self.assertEqual(os.getpid(), identity['pid'])

    def test_E4_runner_dispatch_carries_admission_to_owner_command(self):
        from codex_agents import runner_store
        token = argparse.Namespace(project=self.project, state=self.state)
        with mock.patch.object(runner_store, 'open_owner_store', return_value=None), \
                mock.patch.object(runner, '_owner_command', return_value=0) as command:
            self.assertEqual(0, runner.main(['status', '--project', str(self.project)], admission=token))
        self.assertIs(token, command.call_args.kwargs['admission'])

    def test_E3_publication_size_limit_recovers_without_persistent_quota(self):
        from dataclasses import replace
        a, admission = self.admitted()
        lock = self.enterContext((self.project / 'runner.lock').open('w'))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        context = {**admission.subject.context, 'folders': [['copy', str(self.copy)]] * 2000}
        huge = replace(admission, subject=replace(admission.subject, context=context))
        with self.assertRaises(ValueError):
            a.register_protected_runner(huge, lock.fileno(), Path(lock.name))
        receipt = a.register_protected_runner(admission, lock.fileno(), Path(lock.name))
        a.retire_protected_runner(receipt)

    def test_E3_startup_marker_error_retires_before_lock_release(self):
        a, admission = self.admitted()
        r = object.__new__(runner.Runner)
        r.project, r.state_dir, r._settings_root = self.project, self.project, self.state
        r._check_admission, r._check_receipt = admission, None
        with mock.patch.object(r, '_marker', side_effect=OSError('marker failed')):
            with self.assertRaises(OSError):
                r.acquire_lock()
        self.assertIsNone(r._lock_fd)
        self.assertFalse((self.home / '.codex/runner-check-authorities' / (str(os.getpid())+'.json')).exists())

    def test_E3_each_process_identity_field_and_record_owner_is_checked(self):
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / receipt.name
        raw = path.read_bytes()
        value = json.loads(raw)
        for field, replacement in (('pid', os.getpid()+1), ('birth', 'different-birth'), ('boot', 'b'*32)):
            with self.subTest(field=field):
                changed = {**value, 'runner': {**value['runner'], field: replacement}}
                path.write_text(json.dumps(changed))
                with self.assertRaises(a.AuthorityRefused):
                    self.resolve(a)
        path.write_bytes(raw)
        with mock.patch.object(a.os, 'getuid', return_value=os.getuid()+1):
            with self.assertRaises(a.AuthorityRefused):
                self.resolve(a)
        with mock.patch.object(a, '_identity', return_value=None):
            with self.assertRaises(a.AuthorityRefused):
                self.resolve(a)

    def test_E3_every_registered_dependency_is_revalidated(self):
        a, receipt, lock = self.registered()
        targets = (self.copy, self.clone, self.state, self.home, self.home / '.codex',
                   self.project.parent, self.project / '.codex', self.project / '.agents', self.project / '.git')
        for target in targets:
            with self.subTest(target=target):
                self.files.write(self.project, entries=[path_entry(target)], roots=[])
                with self.assertRaises(a.AuthorityRefused):
                    self.resolve(a)
        self.files.write(self.project, sandbox='read-only', entries=[], roots=[])
        self.assertEqual(THREAD, self.resolve(a).thread_id)

    def test_E4_stripped_container_marker_and_failed_admission_publish_nothing(self):
        import cli
        a = self.authority()
        args = argparse.Namespace(command='learning-update-check', project_root=self.project,
                                  state_root=self.state, policy=None)
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(cli, '_inside_container', return_value=True), \
                mock.patch.object(a, 'resolve_parent_runner') as resolve:
            with self.assertRaises(cli.HostCommandError):
                cli._require_protected_runtime(args)
            resolve.assert_not_called()
        with mock.patch.object(a, 'account_home', return_value=self.home), \
                mock.patch.object(a.host_commands, 'runtime_copy_problem', return_value='untrusted'):
            with self.assertRaises(a.AuthorityRefused):
                a.admit_protected_runner(self.copy, self.clone, self.project, self.state)
        self.assertFalse((self.home / '.codex/runner-check-authorities').exists())

    def test_E3_shutdown_error_still_retires_authority_before_unlock(self):
        a, receipt, lock = self.registered()
        r = runner.Runner(self.project, runner.load_policy(), registry=mock.Mock(), catalogue=mock.Mock())
        r._check_receipt, r._lock_fd = receipt, os.dup(lock.fileno())
        with mock.patch.object(r, 'record_stop', side_effect=RuntimeError('stop record failed')):
            with self.assertRaises(RuntimeError):
                r.shutdown()
        self.assertIsNone(r._check_receipt)
        self.assertIsNone(r._lock_fd)
        self.assertTrue(r._checks_stopped)
        self.assertFalse((self.home / '.codex/runner-check-authorities' / receipt.name).exists())

    def test_E3_unfinished_helper_retains_authority_and_lock_until_reaped(self):
        a, receipt, lock = self.registered()
        r = object.__new__(runner.Runner)
        r._check_receipt, r._lock_fd = receipt, os.dup(lock.fileno())
        with mock.patch.object(runner.orch_proc, 'retry_unfinished'), \
                mock.patch.object(runner.orch_proc, 'outstanding', return_value=[object()]):
            with self.assertRaises(ValueError):
                r._release_check_authority()
        self.assertIs(receipt, r._check_receipt)
        self.assertIsNotNone(r._lock_fd)
        self.assertEqual('unknown (runner is stopping)', r.gather_children())
        with mock.patch.object(runner.orch_proc, 'retry_unfinished'), \
                mock.patch.object(runner.orch_proc, 'outstanding', return_value=[]):
            r._release_check_authority()
        self.assertIsNone(r._lock_fd)

    def test_E3_authority_directory_cannot_be_project_symlink(self):
        a, admission = self.admitted()
        directory = self.home / '.codex/runner-check-authorities'
        directory.symlink_to(self.project, target_is_directory=True)
        with self.assertRaises(ValueError):
            with a._directory(create=True):
                self.fail('project-controlled namespace accepted')

    def test_E3_hardlinked_record_refuses_and_reparenting_refuses(self):
        a, receipt, lock = self.registered()
        path = self.home / '.codex/runner-check-authorities' / receipt.name
        alias = path.with_name('alias')
        os.link(path, alias)
        with self.assertRaises(ValueError):
            self.resolve(a)
        alias.unlink()
        with mock.patch.object(a.os, 'getppid', side_effect=[os.getpid(), os.getpid()+1]):
            with self.assertRaises(ValueError):
                self.resolve(a)


def protected_runner_check(case, install, project, state, *, mode='gather', callsite='direct'):
    """Owner-prepared fixture install: only account location changes before signing its manifest;
    the disposable account is then authorized (production authorizer) for exactly that runtime.

    The subprocess enters the real protected CLI admission and runner dispatch. The
    run-loop seam avoids starting a model; admission, construction, runner.lock,
    publication, installed-helper argv/environment and retirement are production.
    There is no bootstrap in the helper argv and no replacement of its launcher.
    """
    import hashlib
    import subprocess
    import sys
    import textwrap
    orchestration = project / '.codex/orchestration'
    paths = orchestration / 'codex_agents/host_paths.py'
    # Install the location seam before any from-import aliases are captured in
    # either interpreter. Runner's five-value environment reads pwd directly.
    paths.write_text(paths.read_text() + '\n# Disposable owner account fixture, installed before copy verification.\n'
                     '_fixture_getpwuid = pwd.getpwuid\n'
                     'def _fixture_owner(uid):\n'
                     '    account = _fixture_getpwuid(uid)\n'
                     '    if uid == os.getuid():\n'
                     f'        return pwd.struct_passwd((*account[:5], {str(install.home)!r}, account.pw_shell))\n'
                     '    return account\n'
                     'pwd.getpwuid = _fixture_owner\n'
                     f'def account_home():\n    return Path({str(install.home)!r})\n'
                     'def temp_roots():\n    return set()\n'
                     f'def default_state_root(*args, **kwargs):\n    return Path({str(state)!r})\n')
    manifest = orchestration / 'install-manifest.json'
    value = json.loads(manifest.read_text())
    value['files']['.codex/orchestration/codex_agents/host_paths.py'] = hashlib.sha256(paths.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(value))
    from codex_agents import collector_runtime, collector_client
    from codex_agents.runtime_files import RUNTIME_FILES, runtime_digest
    digest = runtime_digest({name: (orchestration / name).read_bytes() for name in RUNTIME_FILES})
    with mock.patch.object(collector_runtime, 'COLLECTOR_RUNTIME_DIGEST', digest), \
            mock.patch.object(collector_client, 'COLLECTOR_RUNTIME_DIGEST', digest):
        copy = install.protected(project)
    # Provenance (U20-DIAG): one version has exactly one runtime digest. The ledger fixture authorized the
    # unmodified checkout runtime; this account runs the fixture runtime above, so its records must be
    # authorized for that runtime by the production authorizer, run from the protected copy itself (which
    # computes its own digest). Without this, takeover preflight correctly refuses predecessor_unverified.
    authorized = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', textwrap.dedent('''
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from codex_agents.learning_store import LearningState, authorize_collector_runtime
        state = LearningState(Path(sys.argv[2]), create=False)
        state.collector_authorization.unlink()
        print(authorize_collector_runtime(state, Path(sys.argv[1]) / 'cli.py')['runtime_digest'])
    '''), str(copy / '.codex/orchestration'), str(state)], cwd=project, capture_output=True, text=True, timeout=30,
        env={**{key: value for key, value in os.environ.items() if key != 'CODEX_HOME'}, 'HOME': str(install.home)})
    case.assertEqual(0, authorized.returncode, authorized.stdout + authorized.stderr)
    case.assertEqual(digest, authorized.stdout.strip(), 'fixture runtime identity must be the authorized one')
    SessionFiles(install.home).write(project, sandbox='read-only', entries=[], roots=[])
    script = textwrap.dedent('''
        import sys, json, os, subprocess
        from pathlib import Path
        from unittest import mock
        sys.path.insert(0, sys.argv[1])
        import cli
        from codex_agents import runner, runner_store, container_launch
        project, state = Path(sys.argv[2]), Path(sys.argv[3])
        mode, callsite = sys.argv[4:6]
        assert container_launch.SETTINGS is None
        policy = runner.load_policy()
        policy['children_check'] = next(list(f) for f in runner.CHILDREN_CHECK_FORMS if '{state_root}' in f)
        def inspect_run(self, **kwargs):
            self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            assert self._check_admission is not None, 'protected entry must supply admission'
            assert self.acquire_lock(), 'needs native run: actual runner identity/lock admission refused'
            try:
                assert set(self._children_check_environment()) == {'HOME','USER','LOGNAME','PATH','LANG'}
                from codex_agents import host_paths
                assert self._children_check_environment()['HOME'] == str(host_paths.account_home())
                if mode.startswith('refuse:'):
                    from codex_agents.installed_helpers import protected_helper
                    action = mode.split(':', 1)[1]
                    arguments = ['learning-update-check','--state-root',str(state),'--project-root',str(project)]
                    env = self._children_check_environment()
                    # Prove this exact parent/helper/account works before changing one predicate.
                    with protected_helper('cli.py', project) as helper:
                        baseline = subprocess.run([sys.executable,'-I','-B','-S','-X','pycache_prefix=/dev/null',
                            str(helper),*arguments], cwd=helper.parent,env=env,capture_output=True,timeout=15)
                    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
                    report = json.loads(baseline.stdout)
                    assert report['unreadable'] is False and report['refused'] is False, report
                    authority_path = host_paths.account_home()/'.codex/runner-check-authorities'/f'{os.getpid()}.json'
                    saved = authority_path.with_suffix('.saved')
                    corrupt_record = action.startswith('record-')
                    if corrupt_record:
                        authority_path.rename(saved)
                        raw = saved.read_bytes()
                        value = json.loads(raw)
                        kind = action.removeprefix('record-')
                        if kind == 'fifo':
                            os.mkfifo(authority_path, 0o600)
                        elif kind == 'symlink':
                            forged = project/'forged-authority.json'
                            forged.write_bytes(raw)
                            authority_path.symlink_to(forged)
                        else:
                            if kind in ('birth', 'boot'):
                                value['runner'][kind] = 'b'*32
                            elif kind == 'lock':
                                value['lock']['identity'] = [0, 0]
                            content = (b'x'*65537 if kind == 'oversize' else
                                       b'{' if kind == 'malformed' else json.dumps(value).encode())
                            authority_path.write_bytes(content)
                            authority_path.chmod(0o644 if kind == 'mode' else 0o600)
                    if action == 'state':
                        arguments[2] = str(project)
                    elif action == 'project':
                        arguments[4] = str(project.parent)
                    elif action == 'child':
                        env[cli.CHILD_SESSION_MARKER] = '1'
                    elif action.startswith('writes-') or action == 'unsandboxed':
                        target = action.removeprefix('writes-')
                        targets = {'copy': Path(cli.ORCHESTRATION_ROOT).parent.parent,
                            'state': state, 'ancestor': project.parent,
                            **{name: project / name for name in ('.codex', '.agents', '.git')}}
                        rollout = next((host_paths.account_home()/'.codex/sessions').rglob('rollout-*.jsonl'))
                        lines = [json.loads(line) for line in rollout.read_text().splitlines()]
                        context = lines[-1]['payload']
                        if action == 'unsandboxed':
                            context['sandbox_policy']['type'] = 'danger-full-access'
                        else:
                            context['file_system_sandbox_policy']['entries'] = [
                                {'path': {'type':'path','path':str(targets[target])},'access':'write'}]
                        rollout.write_text(''.join(json.dumps(line)+'\\n' for line in lines))
                    with protected_helper('cli.py', project) as helper:
                        argv = [sys.executable,'-I','-B','-S','-X','pycache_prefix=/dev/null',str(helper),*arguments]
                        if action == 'unrelated':
                            # The grandchild has no authority for its direct parent; a forged thread cannot help.
                            env['CODEX_THREAD_ID'] = '019a2b3c-4d5e-7f60-8a9b-0c1d2e3f4a5b'
                            argv = [sys.executable,'-I','-B','-S','-c',
                                'import subprocess,sys; raise SystemExit(subprocess.run(sys.argv[1:]).returncode)',*argv]
                        result = subprocess.run(argv, cwd=helper.parent,env=env,capture_output=True,timeout=15)
                    if corrupt_record:
                        authority_path.unlink()
                        saved.rename(authority_path)
                    assert result.returncode == 2, result.stdout + result.stderr
                    assert not result.stderr, result.stderr
                    refusal = json.loads(result.stdout)
                    expected = 'children check runner authority is unavailable or unsafe'
                    if action == 'project':
                        expected = 'children check roots differ from the protected runtime'
                    elif action == 'child':
                        expected = 'a CoCoLo child session cannot run the primary-host commands; only the primary session can'
                    elif action in ('unrelated', 'record-symlink'):
                        expected = 'children check runner authority is unavailable or busy'
                    elif action in ('record-fifo', 'record-oversize', 'record-malformed', 'record-mode'):
                        expected = 'invalid children check runner record'
                    elif action.startswith('writes-') or action == 'unsandboxed':
                        expected = 'children check runner authority refused'
                    assert refusal == {'ready': False, 'error': expected}, refusal
                    assert b'"children_running"' not in result.stdout, result.stdout
                    print('refused')
                elif mode == 'unregistered-plan':
                    from codex_agents.takeover_preflight import read_plan
                    from codex_agents.learning_store import LearningState
                    from codex_agents.update_takeover import TakeoverError
                    try:
                        read_plan(LearningState(state, create=False), project)
                    except TakeoverError as error:
                        assert error.code == 'predecessor_unverified', error.code
                    else:
                        raise AssertionError('unregistered live root must refuse')
                    print('predecessor_unverified')
                elif mode == 'json':
                    from codex_agents.installed_helpers import protected_helper
                    with protected_helper('cli.py', project) as helper:
                        result = subprocess.run([sys.executable,'-I','-B','-S','-X','pycache_prefix=/dev/null',str(helper),
                            'learning-update-check','--state-root',str(state),'--project-root',str(project)],
                            cwd=helper.parent, env=self._children_check_environment(),capture_output=True,timeout=15)
                    assert result.returncode == 0, result.stdout + result.stderr
                    assert not result.stderr, result.stderr
                    print(result.stdout.decode())
                elif callsite == 'window':
                    with mock.patch.object(self, 'sync_records'), mock.patch.object(self, '_record'), \
                         mock.patch.object(self, 'resume_text', return_value='resume'), \
                         mock.patch.object(self, 'end_session'), mock.patch.object(self, 'window_alert'), \
                         mock.patch.object(self, 'log_event'), mock.patch.object(self, 'save_state'):
                        self.codex_blocked({'reason':'codex_window_reached','resets_at':9999999999})
                    print(self.open_children)
                elif callsite == 'handoff':
                    self.session.adapter = mock.Mock(blocked=None)
                    with mock.patch.object(self, 'save_state'), mock.patch.object(self, 'dispatch_block', return_value=None), \
                         mock.patch.object(self, 'log_event'), mock.patch.object(self, '_new_turn'), \
                         mock.patch.object(self, 'wait_idle', return_value=True), mock.patch.object(self, 'stopping', return_value=False), \
                         mock.patch.object(self, 'sync_records'), mock.patch.object(self, '_record'), \
                         mock.patch.object(self, '_close_gate', return_value=False), \
                         mock.patch.object(runner.orch_handoff, 'validate', return_value=[]), \
                         mock.patch.object(runner.orch_handoff, 'read_handoff', return_value=('fixture',None)), \
                         mock.patch.object(runner.orch_handoff, 'validate_text', return_value=[]), \
                         mock.patch.object(runner.orch_handoff, 'parse_next', return_value={}):
                        self.do_handoff('fixture')
                    print(self.open_children)
                else:
                    print(self.gather_children())
                return 0
            finally:
                self._release_check_authority()
                assert self._lock_fd is None
        # The isolated fixture never starts a model, service or container. The production gate stays off.
        with mock.patch.object(runner, 'runner_refused', return_value=False), \
             mock.patch.object(runner_store, 'open_owner_store', return_value=None), \
             mock.patch.object(runner, '_owner_run_context', return_value=(policy,None,state)), \
             mock.patch.object(runner.Runner, 'run', inspect_run):
            sys.argv = ['cli.py','orch','run','--project',str(project),'--state-root',str(state),
                '--host-client','codex','--message','fixture']
            raise SystemExit(cli.main())
    ''')
    done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', script,
                           str(copy / '.codex/orchestration'), str(project), str(state), mode, callsite],
                          cwd=project, capture_output=True, text=True, timeout=45,
                          env={**{key: value for key, value in os.environ.items() if key != 'CODEX_HOME'},
                               'HOME': str(install.home), 'CODEX_THREAD_ID': THREAD})
    case.assertEqual(0, done.returncode, done.stdout + done.stderr)
    return done.stdout.strip()


@requirements('U20-E1', 'U20-E2', 'U20-E3', 'U20-E4', 'GL-STORE-13',
              why_not_scenario='Real protected admission and helper with fake owner account and disabled model loop.')
class NativeEntryTests(unittest.TestCase):
    def fixture(self):
        from tests.test_dupd1_service_launch import ServiceLaunchTests
        from tests.test_updfix import UpdateCheckTests
        from tests.test_s1_child_launch import isolated_owner_state
        # D1718: the fixtures below start processes, and the spawn guard judges every start by the owner state, which a CI
        # runner lacks: this test holds its own private one (as the S-1 tests do; the guard itself is untouched).
        owner_home = self.enterContext(tempfile.TemporaryDirectory(dir=SHORT_TMP))
        self.enterContext(isolated_owner_state(owner_home))
        owner = ServiceLaunchTests()
        owner.setUp()
        self.addCleanup(owner.doCleanups)
        project = owner.installed()
        ledger = UpdateCheckTests()
        ledger.setUp(pin_runtime=False)
        self.addCleanup(ledger.doCleanups)
        return owner, project, ledger

    def test_real_protected_entry_drained_helper_baseline(self):
        owner, project, ledger = self.fixture()
        ledger.fixture.ledger.close()
        self.assertEqual('none open', protected_runner_check(self, owner, project, ledger.fixture.state_root, callsite='handoff'))

    def test_real_protected_entry_populated_window_handoff(self):
        owner, project, ledger = self.fixture()
        ledger.claim()
        ledger.fixture.ledger.close()
        self.assertEqual('open children may be running', protected_runner_check(
            self, owner, project, ledger.fixture.state_root, callsite='window'))
    def test_real_helper_refuses_other_bindings_and_unrelated_caller(self):
        for action in ('state', 'project', 'child', 'unrelated'):
            with self.subTest(action=action):
                owner, project, ledger = self.fixture()
                ledger.fixture.ledger.close()
                self.assertEqual('refused', protected_runner_check(
                    self, owner, project, ledger.fixture.state_root, mode='refuse:' + action))

    def test_real_helper_rereads_changed_registered_session(self):
        for action in ('unsandboxed', 'writes-copy', 'writes-state', 'writes-ancestor',
                       'writes-.codex', 'writes-.agents', 'writes-.git'):
            with self.subTest(action=action):
                owner, project, ledger = self.fixture()
                ledger.fixture.ledger.close()
                self.assertEqual('refused', protected_runner_check(
                    self, owner, project, ledger.fixture.state_root, mode='refuse:' + action))

    def test_unit_read_plan_refuses_unregistered_root_with_live_hint(self):
        from codex_agents.learning_store import LearningState
        from codex_agents.takeover_preflight import read_plan
        from codex_agents.update_takeover import TakeoverError
        owner, project, ledger = self.fixture()
        ledger.fixture.ledger.close()
        with mock.patch('codex_agents.project_host_client._hinted_host', return_value=(object(), (), True)):
            with self.assertRaises(TakeoverError) as caught:
                read_plan(LearningState(ledger.fixture.state_root, create=False), project)
        self.assertEqual('predecessor_unverified', caught.exception.code)

    def released_host_package(self, owner, project, ledger):
        import ast
        import hashlib
        import io
        import subprocess
        import tarfile
        from tests.support import REPOSITORY_ROOT
        # Use the shipped catalogue and actual released bytes; never bypass _accepted.
        packed = subprocess.run(['git', '-C', str(REPOSITORY_ROOT.parents[1]), 'archive', '4e18a350',
                                 'packages/codex-agents/native-package'], capture_output=True, timeout=30)
        self.assertEqual(0, packed.returncode, packed.stderr)
        predecessor = owner.base / 'predecessor'
        predecessor.mkdir()
        prefix = 'packages/codex-agents/native-package/'
        files = {}
        with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as archive:
            for member in archive.getmembers():
                if not member.isfile() or not member.name.startswith(prefix):
                    continue
                relative = member.name.removeprefix(prefix)
                if relative in {'VERSION', '.codex/orchestration/install-manifest.json'}:
                    continue
                target = predecessor / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                raw = archive.extractfile(member).read()
                target.write_bytes(raw)
                files[relative] = hashlib.sha256(raw).hexdigest()
        orchestration = predecessor / '.codex/orchestration'
        tree = ast.parse((orchestration / 'codex_agents/runtime_files.py').read_text())
        names = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == 'RUNTIME_FILES' for target in node.targets))
        hasher = hashlib.sha256()
        for name in names:
            raw, encoded = (orchestration / name).read_bytes(), name.encode()
            hasher.update(len(encoded).to_bytes(4, 'big') + encoded)
            hasher.update(len(raw).to_bytes(8, 'big') + raw)
        digest = hasher.hexdigest()
        catalogue = Path(__file__).parents[1] / 'runtime-releases.json'
        releases = json.loads(catalogue.read_text())
        self.assertEqual(releases['0.8.59'], digest)
        (orchestration / 'install-manifest.json').write_text(json.dumps(
            dict(format=1, version='0.8.59', files=files)))
        local_catalogue = project / 'packages/codex-agents/runtime-releases.json'
        local_catalogue.parent.mkdir(parents=True)
        local_catalogue.write_bytes(catalogue.read_bytes())
        project_id = ledger.fixture.ledger.register_project(project)
        # Disposable registry fixture records the matching predecessor tree and digest.
        ledger.connection.execute('UPDATE projects SET launch_copy=?,launch_digest=? WHERE project_id=?',
                                  (str(predecessor), digest, project_id))
        return project_id, digest

    def live_host_hint_fixture(self, *, registered=False):
        import socket
        from dataclasses import asdict
        from codex_agents.collector_paths import CollectorPaths
        from codex_agents.client_runtime import runtime_hint_path, runtime_directory
        from codex_agents.control_api import ControlScope
        from codex_agents.learning_contracts import keyed_digest
        owner, project, ledger = self.fixture()
        root = ledger.fixture.state_root
        project_id, digest = (self.released_host_package(owner, project, ledger) if registered
                              else (ledger.project, 'f' * 64))
        ledger.fixture.ledger.close()
        state = CollectorPaths(root)
        directory = runtime_directory(state, project)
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
        hint = runtime_hint_path(state, project)
        hint.parent.mkdir(mode=0o700, exist_ok=True)
        scope = ControlScope(project_id, 'primary', 'supervisor', 1, digest)
        hint.write_text(json.dumps(dict(schema_version=1,
            project_root_digest=keyed_digest(state.digest_key(), str(project)), scope=asdict(scope),
            dispatch_endpoint=endpoints[0], result_endpoint=endpoints[1])))
        hint.chmod(0o600)
        return owner, project, root

    def test_real_protected_entry_reads_other_version_host_hint(self):
        owner, project, root = self.live_host_hint_fixture(registered=True)
        report = json.loads(protected_runner_check(self, owner, project, root, mode='json'))
        self.assertIs(report['unreadable'], False)
        self.assertIs(report['refused'], False, report)
        self.assertIs(report['would_replace'], True)
        self.assertEqual('0.8.59', report['takeover']['service_version'])

    def test_real_protected_entry_refuses_live_hint_without_registry_row(self):
        for mode in ('unregistered-plan', 'json'):
            with self.subTest(mode=mode):
                owner, project, root = self.live_host_hint_fixture()
                result = protected_runner_check(self, owner, project, root, mode=mode)
                if mode == 'unregistered-plan':
                    self.assertEqual('predecessor_unverified', result)
                else:
                    report = json.loads(result)
                    self.assertIs(report['unreadable'], False)
                    self.assertIs(report['refused'], True, report)
                    self.assertEqual('predecessor_unverified', report['reason'])
                    self.assertIs(report['would_replace'], True)


    def test_real_helper_refuses_unsafe_or_stale_parent_records(self):
        for kind in ('fifo', 'symlink', 'oversize', 'malformed', 'mode', 'birth', 'boot', 'lock'):
            with self.subTest(kind=kind):
                owner, project, ledger = self.fixture()
                ledger.fixture.ledger.close()
                self.assertEqual('refused', protected_runner_check(
                    self, owner, project, ledger.fixture.state_root, mode='refuse:record-' + kind))


class _Reached(BaseException):
    """A trap that stops a command at the first piece of work it would do."""


@requirements('U20-E4', why_not_scenario='Private disposable records; the CLI entry runs with every later step replaced by a trap.')
class OwnerRootEntryTests(unittest.TestCase):
    """Batch 0.8.108 fix round 1 (M3, M4): on an installed CLI a foreign --state-root is never the admission
    authority and never reaches `learning-update-check` or `git-retrust`."""

    def setUp(self):
        import cli
        self.cli = cli
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.default = self.base / 'default-state'
        self.foreign = self.base / 'foreign-state'
        self.project = self.base / 'project'
        for folder in (self.default, self.foreign, self.project):
            folder.mkdir()
        manifest = self.base / 'install-manifest.json'
        manifest.write_text('{}')
        self.entered = []
        entered = self.entered

        def authority(state_root, allow_missing=False):
            import contextlib
            entered.append(state_root)
            return contextlib.nullcontext()
        self.enterContext(mock.patch('codex_agents.git_admission.admission_authority', authority))
        self.enterContext(mock.patch.object(cli, 'INSTALL_MANIFEST', manifest))
        self.enterContext(mock.patch.object(cli, 'default_state_root', return_value=self.default))
        self.enterContext(mock.patch.object(cli, 'PROTECTED_RUNTIME', False))
        self.enterContext(mock.patch.object(cli, '_inside_container', return_value=False))
        self.enterContext(mock.patch.dict(os.environ, {}))
        os.environ.pop(cli.CHILD_SESSION_MARKER, None)

    def enter(self, *argv):
        import contextlib
        import io
        out = io.StringIO()
        with mock.patch('sys.argv', ['cli.py', *argv]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = self.cli.main()
        return rc, out.getvalue()

    def test_m3_update_check_refuses_a_foreign_state_root_before_it_is_authority(self):
        with mock.patch.object(self.cli, '_takeover_check_report', return_value={'ready': True}) as report:
            rc, text = self.enter('learning-update-check', '--project-root', str(self.project),
                                  '--state-root', str(self.foreign))
        self.assertNotEqual(0, rc, text)
        report.assert_not_called()
        self.assertNotIn(self.foreign, self.entered)
        self.assertNotIn(str(self.foreign), [str(root) for root in self.entered if root is not None])

    def test_ac_a_primary_command_with_a_foreign_root_gets_none_and_refuses_on_an_installed_cli(self):
        with mock.patch.object(self.cli, '_start_collector_quietly', side_effect=_Reached), \
                mock.patch.object(self.cli, 'status_client', side_effect=_Reached) as status:
            rc, text = self.enter('learning-status', '--project-root', str(self.project),
                                  '--state-root', str(self.foreign))
        self.assertNotEqual(0, rc, text)
        self.assertEqual([None], self.entered)
        status.assert_not_called()

    def test_ac_a_primary_command_with_the_default_root_runs_on_an_installed_cli(self):
        with mock.patch.object(self.cli, '_start_collector_quietly', side_effect=_Reached), \
                mock.patch.object(self.cli, 'BUNDLE_ROOT', self.project):
            try:
                rc, text = self.enter('learning-status', '--project-root', str(self.project),
                                      '--state-root', str(self.default))
            except _Reached:
                rc, text = 'reached', ''
        self.assertEqual('reached', rc, text)
        self.assertEqual([self.default], self.entered)

    def test_m3_update_check_keeps_the_default_state_root(self):
        with mock.patch.object(self.cli, '_takeover_check_report', return_value={'ready': True}) as report:
            rc, text = self.enter('learning-update-check', '--project-root', str(self.project),
                                  '--state-root', str(self.default))
        self.assertEqual(0, rc, text)
        report.assert_called_once()

    def test_m4_git_retrust_refuses_a_foreign_state_root_before_it_is_authority(self):
        with mock.patch('codex_agents.git_admission.retrust_workspace', return_value={'ok': True}) as retrust:
            rc, text = self.enter('git-retrust', '--workspace', str(self.project), '--workspace-base', str(self.base),
                                  '--state-root', str(self.foreign))
        self.assertNotEqual(0, rc, text)
        retrust.assert_not_called()
        self.assertNotIn(str(self.foreign), [str(root) for root in self.entered if root is not None])

    def test_m4_git_retrust_keeps_the_default_state_root(self):
        with mock.patch('codex_agents.git_admission.retrust_workspace', return_value={'ok': True}) as retrust:
            rc, text = self.enter('git-retrust', '--workspace', str(self.project), '--workspace-base', str(self.base),
                                  '--state-root', str(self.default))
        self.assertEqual(0, rc, text)
        retrust.assert_called_once()


@requirements('U20-E4', why_not_scenario='Private disposable records; the CLI entry runs with every later step replaced by a trap.')
class ProtectedOwnerRootEntryTests(unittest.TestCase):
    """Batch 0.8.108 fix round 2 (A, B): the PROTECTED copy (PROTECTED_RUNTIME true, as installed) never lets a foreign
    --state-root become the admission authority or reach `resolve_parent_runner`."""

    def setUp(self):
        import cli
        self.cli = cli
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.default = self.base / 'default-state'
        self.foreign = self.base / 'foreign-state'
        self.project = self.base / 'project'
        for folder in (self.default, self.foreign, self.project):
            folder.mkdir()
        manifest = self.base / 'install-manifest.json'
        manifest.write_text('{}')
        self.entered = []
        entered = self.entered

        def authority(state_root, allow_missing=False):
            import contextlib
            entered.append(state_root)
            return contextlib.nullcontext()
        self.enterContext(mock.patch('codex_agents.git_admission.admission_authority', authority))
        self.enterContext(mock.patch.object(cli, 'INSTALL_MANIFEST', manifest))
        self.enterContext(mock.patch.object(cli, 'default_state_root', return_value=self.default))
        self.enterContext(mock.patch.object(cli, 'PROTECTED_RUNTIME', True))
        self.enterContext(mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None))
        self.enterContext(mock.patch.object(cli, 'BUNDLE_ROOT', self.project))
        self.enterContext(mock.patch.object(cli, '_BINDING', {'clone_root': str(self.base / 'clone')}))
        self.enterContext(mock.patch.object(cli, '_inside_container', return_value=False))
        self.enterContext(mock.patch.object(cli, 'runtime_copy_problem', return_value=None))
        self.enterContext(mock.patch.dict(os.environ, {}))
        os.environ.pop(cli.CHILD_SESSION_MARKER, None)
        self.resolve = self.enterContext(mock.patch('codex_agents.runner_check_authority.resolve_parent_runner',
                                                    return_value=None))
        self.session = self.enterContext(mock.patch.object(cli, 'check_current_session'))

    def enter(self, *argv):
        import contextlib
        import io
        out = io.StringIO()
        with mock.patch('sys.argv', ['cli.py', *argv]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = self.cli.main()
        return rc, out.getvalue()

    # Acceptance correction (D1699) 2: what admission_authority receives through cli.main.
    def test_ac_a_primary_command_with_a_foreign_root_gets_none_and_refuses_on_the_protected_copy(self):
        reached = _Reached
        with mock.patch.object(self.cli, '_start_collector_quietly', side_effect=reached), \
                mock.patch.object(self.cli, 'status_client', side_effect=reached) as status:
            rc, text = self.enter('learning-status', '--project-root', str(self.project),
                                  '--state-root', str(self.foreign))
        self.assertEqual(2, rc, text)
        self.assertEqual([None], self.entered)
        status.assert_not_called()
        self.session.assert_called()  # the protected entry ran its own session check, then refused at the root check

    def test_ac_a_primary_command_with_the_default_root_runs_on_the_protected_copy(self):
        with mock.patch.object(self.cli, '_start_collector_quietly', side_effect=_Reached):
            with self.assertRaises(_Reached):
                self.enter('learning-status', '--project-root', str(self.project), '--state-root', str(self.default))
        self.assertEqual([self.default], self.entered)

    def test_ac_b_an_owner_only_command_through_main_on_the_protected_copy_refuses_before_any_work(self):
        with mock.patch.object(self.cli, '_start_collector_quietly', side_effect=_Reached), \
                mock.patch.object(self.cli, 'LearningState', side_effect=_Reached):
            rc, text = self.enter('learning-backup-project', '--project-root', str(self.project),
                                  '--state-root', str(self.foreign), '--file-id', 'x')
        self.assertNotEqual(0, rc, text)
        self.resolve.assert_not_called()
        self.session.assert_not_called()
        self.assertEqual([None], self.entered)

    def test_ac_c_learning_serve_with_a_foreign_root_gets_none_and_stops_at_the_real_collector_authorization(self):
        # The real LearningState and the real require_authorized_collector_runtime, on a disposable unauthorized root.
        from codex_agents import collector_runtime
        from codex_agents.collector_contracts import CollectorAuthorizationError
        from codex_agents.learning_store import LearningLedger, LearningState
        # A real, safe, initialized state folder that no collector runtime was authorized for, so the refusal comes
        # from the collector gate and not from the path or ledger checks.
        os.chmod(self.foreign, 0o700)
        LearningLedger(LearningState(self.foreign, create=True)).close()
        real_gate = self.cli.require_authorized_collector_runtime  # the name the serve path calls (imported into cli)
        raised = []

        def spy(state):
            try:
                return real_gate(state)
            except CollectorAuthorizationError as error:
                raised.append(error)
                raise
        self.assertTrue(hasattr(collector_runtime, 'collector_startup'))
        with mock.patch('os.execv') as execv, \
                mock.patch.object(self.cli, 'require_authorized_collector_runtime', side_effect=spy) as gate, \
                mock.patch.object(collector_runtime, 'collector_startup') as startup:
            rc, text = self.enter('learning-serve', '--state-root', str(self.foreign), '--startup-lock-fd', '9')
        self.assertEqual([None], self.entered)
        gate.assert_called_once()  # the real gate ran, once, and raised the real authorization refusal
        self.assertEqual(1, len(raised), text)
        self.assertEqual('runtime_authorization_missing', raised[0].code)
        self.assertEqual(2, rc, text)
        execv.assert_not_called()
        startup.assert_not_called()

    def test_the_protected_copy_has_its_own_install_manifest(self):
        # The manifest the foreign-root check keys on is the file beside cli.py: a protected copy only runs when that
        # file lists its tree (cli.py `_copy_holds_only_its_runtime`), so it exists on every protected copy.
        import importlib
        import inspect
        source = inspect.getsource(importlib.import_module('cli'))
        self.assertIn('INSTALL_MANIFEST = ORCHESTRATION_ROOT / "install-manifest.json"', source)
        self.assertIn('with open(INSTALL_MANIFEST, "rb") as handle:', source)

    def test_a_update_check_on_the_protected_copy_never_gives_a_foreign_root_to_the_authority(self):
        with mock.patch.object(self.cli, '_takeover_check_report', return_value={'ready': True}) as report:
            rc, text = self.enter('learning-update-check', '--project-root', str(self.project),
                                  '--state-root', str(self.foreign))
        self.assertEqual(2, rc, text)
        self.assertEqual([None], self.entered)
        self.resolve.assert_not_called()
        self.session.assert_not_called()
        report.assert_not_called()

    def test_a_update_check_on_the_protected_copy_keeps_the_default_root(self):
        with mock.patch.object(self.cli, '_takeover_check_report', return_value={'ready': True}) as report:
            rc, text = self.enter('learning-update-check', '--project-root', str(self.project),
                                  '--state-root', str(self.default))
        self.assertEqual(0, rc, text)
        self.assertEqual([self.default], self.entered)
        self.resolve.assert_called_once()
        self.assertEqual(self.default, self.resolve.call_args.args[2])
        report.assert_called_once()

    def test_a_git_retrust_on_the_protected_copy_never_gives_a_foreign_root_to_the_authority(self):
        with mock.patch('codex_agents.git_admission.retrust_workspace', return_value={'ok': True}) as retrust:
            rc, text = self.enter('git-retrust', '--workspace', str(self.project), '--workspace-base', str(self.base),
                                  '--state-root', str(self.foreign))
        self.assertEqual(2, rc, text)
        self.assertEqual([None], self.entered)
        retrust.assert_not_called()

    def test_a_git_retrust_on_the_protected_copy_is_refused_even_on_the_default_root(self):
        # git-retrust is not a command a protected copy runs at all (the owner runs it from a terminal).
        with mock.patch('codex_agents.git_admission.retrust_workspace', return_value={'ok': True}) as retrust:
            rc, text = self.enter('git-retrust', '--workspace', str(self.project), '--workspace-base', str(self.base),
                                  '--state-root', str(self.default))
        self.assertEqual(2, rc, text)
        retrust.assert_not_called()

    # B: inventory of every command that takes --state-root. The expected sets are pinned, so a new command must be
    # classified here (a refusal, a replacement, or a stated reason a foreign root is harmless) before this passes.
    # Protected copy: PROTECTED_RUNTIME_COMMANDS only. Everything else refuses in `_require_protected_runtime`.
    def state_root_commands(self):
        import argparse
        parser = self.cli.build_parser()
        subparsers = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
        return {name for name, sub in subparsers.choices.items()
                if any('--state-root' in action.option_strings for action in sub._actions)}

    def test_b_every_state_root_command_is_classified(self):
        taking = self.state_root_commands()
        primary = taking & set(self.cli.PRIMARY_HOST_COMMANDS)
        owner = taking & set(self.cli.OWNER_STATE_ROOT_COMMANDS)
        # learning-serve is the collector entry: it opens its state only after `require_authorized_collector_runtime`,
        # which refuses a state root that did not authorize this exact runtime. It is not an admission authority.
        collector = {'learning-serve'}
        self.assertEqual({'git-retrust', 'learning-update-check'}, owner)
        self.assertLessEqual(collector, taking)
        owner_only = taking - primary - owner - collector
        # Owner-only commands: a protected copy refuses them all (not in PROTECTED_RUNTIME_COMMANDS). A new command
        # taking --state-root fails this pin until it is classified (docs/requirements/108b/STATUS.md inventory).
        pinned = {
            'cleanup-leftover-folders',
            'kept-receipts',
            'learning-analyze',
            'learning-attach-grant-signature',
            'learning-backup-project',
            'learning-calibrate-grader',
            'learning-commit-upgrade-reconciliation',
            'learning-complete-canary',
            'learning-configure-owner-key',
            'learning-confirm-run-slot',
            'learning-create-evaluation-assignment',
            'learning-create-grant-request',
            'learning-delete-project',
            'learning-evaluate-candidate',
            'learning-expire',
            'learning-generate-candidate',
            'learning-ingest-app',
            'learning-migrate-project',
            'learning-mine-case',
            'learning-normalize-app',
            'learning-prepare-upgrade-reconciliation',
            'learning-promote',
            'learning-record-billing-attestation',
            'learning-record-comparison',
            'learning-record-drift',
            'learning-record-evidence-review',
            'learning-record-feedback',
            'learning-record-trial',
            'learning-record-verified-outcome',
            'learning-register',
            'learning-replace-owner-key',
            'learning-review-case',
            'learning-rollback',
            'learning-route-canary',
            'learning-run-cycle',
            'learning-start-canary',
            'learning-start-project-service',
            'learning-update-takeover',
            'learning-usage-report',
            'learning-verify-backup',
        }
        self.assertEqual(pinned, owner_only)
        self.assertEqual(set(), owner_only & set(self.cli.PROTECTED_RUNTIME_COMMANDS))

    def test_b_every_owner_only_state_root_command_refuses_on_the_protected_copy(self):
        taking = self.state_root_commands()
        owner_only = (taking - set(self.cli.PRIMARY_HOST_COMMANDS) - set(self.cli.OWNER_STATE_ROOT_COMMANDS)
                      - {'learning-serve'})
        self.assertGreater(len(owner_only), 30)
        for command in sorted(owner_only):
            with self.subTest(command=command):
                args = argparse.Namespace(command=command, project_root=self.project, state_root=self.foreign,
                                          policy=None)
                with self.assertRaises(self.cli.HostCommandError):
                    self.cli._require_protected_runtime(args)
        self.resolve.assert_not_called()
        self.session.assert_not_called()

    def test_b_learning_serve_with_a_foreign_root_stops_at_the_collector_authorization(self):
        from codex_agents.collector_runtime import CollectorAuthorizationError
        with mock.patch.object(self.cli, 'LearningState'), \
                mock.patch.object(self.cli, 'require_authorized_collector_runtime',
                                  side_effect=CollectorAuthorizationError('runtime unauthorized',
                                                                          code='runtime_unauthorized')) as gate, \
                mock.patch('os.execv') as execv:
            try:
                rc, text = self.enter('learning-serve', '--state-root', str(self.foreign), '--startup-lock-fd', '9')
            except CollectorAuthorizationError:
                rc = 'raised'
        gate.assert_called_once()
        execv.assert_not_called()
        self.assertNotEqual(0, rc)
