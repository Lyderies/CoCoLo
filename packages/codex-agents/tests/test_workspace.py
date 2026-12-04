"""S21 workspace preparation; real disposable Git repositories, no write-child launches."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import TEMP_ROOT
from tests.test_hardened_git import REAL_GIT, fixture_git, folder_map as tree_map


PROJECT = 'prj_' + 'a' * 32
INSTANCE = 'b' * 32


def workspace():
    from codex_agents import workspace as module
    return module


class WorkspaceTests(unittest.TestCase):
    __why_not_scenario__ = ('Preparation is exercised through real disposable Git repositories and filesystem '
                            'effects; the full boxed write-run chain belongs to S28 and is not enabled here.')

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(os.path.realpath(temp.name))
        self.project = self.root / 'project'
        self.project.mkdir()
        fixture_git(self.project, 'init', '-q')
        (self.project / '.gitignore').write_text('ignored.txt\n')
        (self.project / 'ignored.txt').write_bytes(b'raw\r\n\x00data\n')
        (self.project / 'run.sh').write_bytes(b'#!/bin/sh\nexit 0\n')
        (self.project / 'run.sh').chmod(0o755)
        fixture_git(self.project, 'add', '-f', '.gitignore', 'ignored.txt', 'run.sh')
        # Preserve a raw CRLF blob, then add attributes that would convert it if export used Git add.
        (self.project / '.gitattributes').write_text('*.txt filter=trap text eol=crlf\n')
        fixture_git(self.project, 'add', '.gitattributes')
        fixture_git(self.project, 'commit', '-qm', 'PRIVATE OWNER HISTORY')
        self.base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.state = self.root / 'state'
        locks = self.state / 'projects' / PROJECT / 'launches'
        locks.mkdir(parents=True, mode=0o700)
        (locks / (INSTANCE + '.lock')).touch(mode=0o600)
        # Designated staging exists before owner metadata is sampled.
        (self.project / '.cocolo' / 'staging').mkdir(parents=True, mode=0o700)
        self.options = dict(project_root=self.project, base_commit=self.base, child_id='child-1',
                            state_root=self.state, project_id=PROJECT, instance=INSTANCE,
                            executable=REAL_GIT)

    def prepare(self, **options):
        return workspace().prepare_workspace(**(self.options | options))

    def good(self, result):
        self.assertTrue(result.ok, getattr(result, 'message', repr(result)))
        return result

    def owner_map(self):
        return {key: value for key, value in tree_map(self.project).items()
                if key != '.cocolo/staging' and not key.startswith('.cocolo/staging/')}

    @requirements('S23-4b')
    def test_shared_extraction_file_cap_refuses_before_blob_read(self):
        m = workspace()
        from codex_agents import patch_out
        self.assertEqual(patch_out.MAX_FILE_BYTES, m.MAX_FILE_BYTES)
        target = self.project / 'large.bin'
        target.write_bytes(b'x' * (m.MAX_FILE_BYTES + 1))
        fixture_git(self.project, 'add', 'large.bin')
        fixture_git(self.project, 'commit', '-qm', 'oversize fixture')
        base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        calls = []
        original = m.hg.run_hardened_git
        def observed(*args, **kwargs):
            calls.append(args)
            return original(*args, **kwargs)
        with mock.patch.object(m.hg, 'run_hardened_git', side_effect=observed):
            result = self.prepare(base_commit=base)
        self.assertFalse(result.ok)
        self.assertEqual('workspace_too_large', result.reason)
        oid = fixture_git(self.project, 'rev-parse', 'HEAD:large.bin').stdout.decode().strip()
        self.assertFalse(any('blob' in args and oid in args for args in calls))
        target.write_bytes(b'x' * m.MAX_FILE_BYTES)
        fixture_git(self.project, 'commit', '-qam', 'exact cap fixture')
        base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.good(self.prepare(base_commit=base))

    @requirements('S21-6a')
    def test_S21_6a_held_driver_lock_removal(self):
        from codex_agents.launch_journal import LaunchJournal, instance_stopped
        module = workspace()
        journal = LaunchJournal(self.state / 'projects' / PROJECT / 'launches')
        self.addCleanup(journal.release)
        result = self.good(self.prepare(instance=journal.instance))
        self.assertFalse(instance_stopped(journal.directory, journal.instance))  # REALLY held
        self.assertFalse(module.remove_workspace(result, stopped=False).ok)
        self.assertFalse(module.remove_workspace(result, stopped=True).ok)  # no driver's proof
        with mock.patch('codex_agents.launch_journal.instance_stopped',
                        side_effect=AssertionError('second flock must not establish in-process proof')):
            removed = module.remove_workspace(result, stopped=True, owner_journal=journal)
        self.assertTrue(removed.ok, getattr(removed, 'message', ''))
        self.assertFalse(result.path.exists())
        self.assertFalse(instance_stopped(journal.directory, journal.instance))  # still held

    @requirements('S21-5a')
    def test_S21_5a_staging_count_and_bytes_recover_past_limit(self):
        module = workspace()
        with mock.patch.object(module, 'MAX_STAGING_WORKSPACES', 2, create=True):
            first = self.good(self.prepare(child_id='one'))
            self.good(self.prepare(child_id='two'))  # exact count edge
            over = self.prepare(child_id='three')
            self.assertFalse(over.ok)
            self.assertEqual('workspace_staging_full', over.reason)
            self.assertFalse((first.path.parent / 'three').exists())
            self.assertTrue(module.remove_workspace(first, stopped=True).ok)
            self.good(self.prepare(child_id='three'))  # past lifetime count after reclaim
        with mock.patch.object(module, 'MAX_STAGING_BYTES', 1, create=True):
            over = self.prepare(child_id='byte-over')
            self.assertFalse(over.ok)
            self.assertEqual('workspace_staging_full', over.reason)
            self.assertFalse((first.path.parent / 'byte-over').exists())
        self.good(self.prepare(child_id='bytes-recovered'))

    @requirements('S21-5a')
    def test_S21_5a_pre_build_reservation_alone_refuses_before_writing(self):
        """S21-5a: the declared-size reservation, not the post-build check, refuses; nothing is written."""
        module = workspace()
        # The same build fits under this cap (proved below), but its reservation (3x sizes + overhead) does not.
        with mock.patch.object(module, 'MAX_STAGING_BYTES', 70_000, create=True):
            with mock.patch.object(module, '_materialize',
                                   side_effect=AssertionError('nothing may be built')) as build:
                over = self.prepare(child_id='reserve-only')
            self.assertFalse(over.ok)
            self.assertEqual('workspace_staging_full', over.reason)
            build.assert_not_called()
            staging = self.project / '.cocolo' / 'staging'
            self.assertFalse((staging / 'reserve-only').exists())
            self.assertEqual([], [p.name for p in staging.iterdir() if p.name != '.gitignore'])
            admit = module._staging_admission
            with mock.patch.object(module, '_staging_admission',
                                   lambda parent, reserve, deadline, additional=1: admit(parent, 0, deadline, additional)):
                self.good(self.prepare(child_id='reserve-fits'))  # without the reservation the build fits

    @requirements('S21-5a')
    def test_S21_5a_retained_bytes_and_unproven_wrappers_consume_capacity(self):
        module = workspace()
        with mock.patch.object(module, 'MAX_STAGING_BYTES', 110_000, create=True):
            result = self.good(self.prepare())
            payload = result.path / 'retained-data'
            payload.write_bytes(b'x' * 110_000)
            reply = self.prepare(child_id='over-retained-bytes')
            self.assertFalse(reply.ok)
            self.assertEqual('workspace_staging_full', reply.reason)
            self.assertFalse((result.path.parent / 'over-retained-bytes').exists())
            payload.unlink()
            self.good(self.prepare(child_id='recovered-bytes'))
        unknown = result.path.parent / 'unproven'
        unknown.mkdir(mode=0o700)
        with mock.patch.object(module, 'MAX_STAGING_WORKSPACES', 3, create=True):
            self.assertEqual('workspace_staging_full', self.prepare(child_id='over-unknown').reason)
        import fcntl
        lock = os.open(result.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertFalse(self.prepare(child_id='concurrent').ok)
        finally:
            os.close(lock)
        self.assertFalse((result.path.parent / 'concurrent').exists())

    @requirements('S21-5a')
    def test_S21_5a_completed_build_cannot_exceed_project_bytes(self):
        module = workspace()
        materialize = module._materialize

        def oversized(folder, blobs, deadline):
            materialize(folder, blobs, deadline)
            module._file(folder, 'additional-output', b'x' * 110_001)

        with mock.patch.object(module, 'MAX_STAGING_BYTES', 110_000, create=True), \
                mock.patch.object(module, '_materialize', side_effect=oversized):
            reply = self.prepare()
        self.assertFalse(reply.ok)
        self.assertEqual('workspace_staging_full', reply.reason)
        self.assertFalse((self.project / '.cocolo/staging/child-1').exists())
        self.good(self.prepare())

    @requirements('S21-5a')
    def test_S21_5a_directory_sizes_of_the_filesystem_never_count_as_bytes(self):
        """S21-5a: aggregate LOGICAL bytes are regular-file bytes; a filesystem that reports 4096 bytes per directory (Linux
        ext4, overlay) must admit what a filesystem reporting tiny directories (APFS) admits."""
        module = workspace()
        real_stat = os.stat

        def linux_stat(*args, **kwargs):
            info = real_stat(*args, **kwargs)
            if not stat.S_ISDIR(info.st_mode):
                return info
            values = list(info)
            values[6] = 4096
            return os.stat_result(values)

        with mock.patch.object(module, 'MAX_STAGING_BYTES', 110_000, create=True), \
                mock.patch.object(module.os, 'stat', linux_stat):
            self.good(self.prepare(child_id='one'))
            self.good(self.prepare(child_id='two'))

    @requirements('S21-6a')
    def test_S21_6a_lock_proof_rejects_wrong_released_forked_and_changed_markers(self):
        from dataclasses import replace
        from codex_agents.launch_journal import LaunchJournal
        module = workspace()
        directory = self.state / 'projects' / PROJECT / 'launches'
        journal, other = LaunchJournal(directory), LaunchJournal(directory)
        self.addCleanup(journal.release)
        self.addCleanup(other.release)
        result = self.good(self.prepare(instance=journal.instance))
        self.assertFalse(module.remove_workspace(result, stopped=True, owner_journal=other).ok)
        self.assertFalse(module.remove_workspace(replace(result, _issuer=(object(), os.getpid())),
                                                stopped=True, owner_journal=journal).ok)
        with mock.patch.object(os, 'getpid', return_value=os.getpid() + 1):
            self.assertFalse(journal.owns_instance_lock(directory, journal.instance))
            self.assertFalse(module.remove_workspace(result, stopped=True, owner_journal=journal).ok)
        marker = result.path / 'cocolo-owner.json'
        raw = marker.read_bytes()
        marker.write_bytes(raw + b' ')
        self.assertFalse(module.remove_workspace(result, stopped=True, owner_journal=journal).ok)
        marker.write_bytes(raw)
        # Release normally unlinks its lock. An old proof must never authorize removal.
        journal.release()
        self.assertFalse(journal.owns_instance_lock(directory, journal.instance))
        self.assertFalse(module.remove_workspace(result, stopped=True, owner_journal=journal).ok)
        self.assertTrue(marker.exists())

    @requirements('S21-6c')
    def test_S21_6c_mid_build_deadline_and_partial_marker_are_retryable(self):
        module = workspace()
        real_file = module._file
        path = self.project / '.cocolo/staging/child-1'

        def partial_marker(parent, name, *args, **kwargs):
            if name == 'cocolo-owner.json':
                real_file(parent, name, b'{partial')
                raise OSError('write interrupted')
            return real_file(parent, name, *args, **kwargs)

        with mock.patch.object(module, '_file', side_effect=partial_marker):
            self.assertFalse(self.prepare().ok)
        self.assertFalse(path.exists())

        def expire(folder, blobs, deadline):
            real_file(folder, 'partial', b'partial materialization')
            module._deadline(time.monotonic() - 1)

        with mock.patch.object(module, '_materialize', side_effect=expire):
            reply = self.prepare()
        self.assertEqual('workspace_deadline', reply.reason)
        self.assertFalse(path.exists())
        self.good(self.prepare())

    @requirements('S21-6b')
    def test_S21_6b_parent_identity_swap_refused(self):
        result = self.good(self.prepare())
        staging = result.path.parent
        moved = staging.with_name('moved-staging')
        real_open = os.open
        swapped = False

        def swapped_open(path, flags, *args, **kwargs):
            nonlocal swapped
            fd = real_open(path, flags, *args, **kwargs)
            if Path(path) == staging and not swapped:
                swapped = True
                staging.rename(moved)
                staging.mkdir(mode=0o700)
            return fd

        with mock.patch.object(os, 'open', side_effect=swapped_open):
            reply = workspace().remove_workspace(result, stopped=True)
        self.assertTrue(swapped)
        self.assertFalse(reply.ok)
        self.assertTrue((moved / result.path.name / 'cocolo-owner.json').exists())

    @requirements('S21-5b')
    def test_S21_5b_owner_add_ignores_staging_and_marker_hides_root(self):
        result = self.good(self.prepare())
        marker = (result.path / 'cocolo-owner.json').read_bytes()
        self.assertNotIn(str(self.state).encode(), marker)
        self.assertEqual(b'*\n', (result.path.parent / '.gitignore').read_bytes())
        fixture_git(self.project, 'add', '-A')
        staged = fixture_git(self.project, 'diff', '--cached', '--name-only', '-z').stdout
        self.assertEqual([], [p for p in staged.split(b'\0') if p.startswith(b'.cocolo/staging/')])
        from codex_agents import health_workspaces as hw
        from codex_agents.health_monitor import CheckContext
        old = time.time() - 2 * hw.MIN_ORPHAN_AGE_SECONDS
        os.utime(result.path / hw.MARKER, (old, old))
        check = hw.WriteWorkspaceCheck(container=result.path.parent, state_root=self.state,
                                       live=lambda: set(), pending=lambda: set())
        found = check.run(CheckContext(time.monotonic() + 5, int(time.time() * 1000), None))
        self.assertIn('orphan_removed', [f.reason_code for f in found])
        self.assertFalse(result.path.exists())

    @requirements('S21-6c')
    def test_S21_6c_marker_failure_and_deadline_retry(self):
        module = workspace()
        real_file = module._file

        def fail_marker(parent, name, *args, **kwargs):
            if name == 'cocolo-owner.json':
                raise OSError('marker write failed')
            return real_file(parent, name, *args, **kwargs)

        with mock.patch.object(module, '_file', side_effect=fail_marker):
            self.assertFalse(self.prepare().ok)
        path = self.project / '.cocolo/staging/child-1'
        self.assertFalse(path.exists())
        first = self.good(self.prepare())
        self.assertTrue(module.remove_workspace(first, stopped=True).ok)

        def expire(folder, blobs, deadline):
            real_file(folder, 'partial', b'partial build')
            module._deadline(time.monotonic() - 1)

        with mock.patch.object(module, '_materialize', side_effect=expire):
            reply = self.prepare()
        self.assertEqual('workspace_deadline', reply.reason)
        self.assertFalse(path.exists())
        self.good(self.prepare())

    @requirements('S21-5b')
    def test_S21_5b_git_add_never_stages_staging(self):
        result = self.good(self.prepare())
        fixture_git(self.project, 'add', '-A')
        staged = fixture_git(self.project, 'diff', '--cached', '--name-only', '-z').stdout
        self.assertEqual([], [p for p in staged.split(b'\0') if p.startswith(b'.cocolo/staging/')])
        self.assertEqual(b'*\n', (result.path.parent / '.gitignore').read_bytes())

    @requirements('S21-6c')
    def test_S21_6c_retry_finishes_deferred_failed_build_cleanup(self):
        from codex_agents import health_workspaces as hw
        module = workspace()

        def expire(folder, blobs, deadline):
            module._file(folder, 'partial', b'partial bytes')
            module._deadline(time.monotonic() - 1)

        with mock.patch.object(module, '_materialize', side_effect=expire), \
                mock.patch.object(hw, '_remove_tree', return_value=False):
            self.assertEqual('workspace_deadline', self.prepare().reason)
        path = self.project / '.cocolo/staging/child-1'
        self.assertTrue((path / 'cocolo-owner.json').is_file())
        result = self.good(self.prepare())
        self.assertEqual(path, result.path)
        self.assertFalse((path / 'partial').exists())
        self.assertFalse((path / '.building').exists())

    @requirements('S21-6c')
    def test_S21_6c_deadline_retry_alone(self):
        module = workspace()
        real_materialize = module._materialize

        def expire(folder, blobs, deadline):
            real_materialize(folder, blobs, deadline)
            module._deadline(time.monotonic() - 1)

        with mock.patch.object(module, '_materialize', side_effect=expire):
            self.assertEqual('workspace_deadline', self.prepare().reason)
        self.assertFalse((self.project / '.cocolo/staging/child-1').exists())
        self.good(self.prepare())

    @requirements('S21-8a')
    def test_S21_8a_serialization_stops_at_first_over_limit_chunk(self):
        module = workspace()
        rows = [{'subject': 'x' * 100}]
        edge = len(json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
        encode = json.JSONEncoder.iterencode

        def chunks(encoder, value, *args, **kwargs):
            yield from encode(encoder, value, *args, **kwargs)
            raise AssertionError('serialization continued beyond the input byte limit')

        with mock.patch.object(json.JSONEncoder, 'iterencode', new=chunks):
            reply = module.history_context(rows, approved=True, record=lambda _: self.fail('recorded excess'),
                                           max_input_bytes=edge - 1)
        self.assertEqual('history_too_large', reply.reason)

    @requirements('S21-8a')
    def test_S21_8a_bounded_history_serialization_and_full_commit_ids(self):
        module = workspace()
        # iterencode alone still yields an entire string token: measure input traversal as well.
        class WatchedString(str):
            def __iter__(self):
                raise AssertionError('oversize string traversed')
        rows = [{'subject': WatchedString('x' * 200_000)}]
        with mock.patch.object(module.json, 'dumps', side_effect=AssertionError('unbounded dumps')):
            reply = module.history_context(rows, approved=True, record=lambda _: self.fail('recorded oversize'))
        self.assertEqual('history_too_large', reply.reason)
        for bad in (self.base[:39], self.base[:7], 'a' * 41, 'a' * 63, 'a' * 65):
            with self.subTest(base=bad):
                self.assertEqual('workspace_arguments', self.prepare(base_commit=bad).reason)
        text = self.good(module.history_context([{'subject': 'Alice fixed abcdef1 and ' + 'a' * 40}],
                                               approved=True, record=lambda _: True)).text
        self.assertIn(b'Alice fixed abcdef1', text)
        self.assertNotIn(b'a' * 40, text)

    @requirements('S21-1')
    def test_S21_1_committed_bytes_modes_and_manifest(self):
        expected = {name: (self.project / name).read_bytes()
                    for name in ('.gitignore', '.gitattributes', 'ignored.txt', 'run.sh')}
        (self.project / 'run.sh').write_text('owner dirty\n')
        (self.project / 'untracked').write_text('not exported')
        fixture_git(self.project, 'add', 'run.sh')
        result = self.good(self.prepare())
        self.assertEqual(set(expected), {entry.path for entry in result.manifest})
        for entry in result.manifest:
            raw = expected[entry.path]
            self.assertEqual(raw, (result.repo / entry.path).read_bytes())
            self.assertEqual((len(raw), hashlib.sha256(raw).hexdigest()), (entry.size, entry.sha256))
            mode = '100755' if entry.path == 'run.sh' else '100644'
            self.assertEqual(mode, entry.mode)
            self.assertEqual(0o755 if entry.path == 'run.sh' else 0o644,
                             stat.S_IMODE((result.repo / entry.path).stat().st_mode))
            self.assertEqual(raw, fixture_git(result.repo, 'show', 'HEAD:' + entry.path).stdout)
        self.assertEqual(b'', fixture_git(result.repo, 'status', '--porcelain').stdout)

    @requirements('S21-1')
    def test_S21_1_nested_git_and_metadata_sentinels_never_cross(self):
        # A forged ls-tree response represents names Git itself refuses to create.
        from codex_agents import hardened_git as hg
        real = hg.run_hardened_git
        blob = fixture_git(self.project, 'rev-parse', 'HEAD:run.sh').stdout.strip()
        evil = [b'.git/config', b'nested/.GiT/hooks/post-checkout', b'.GIT',
                b'.cocolo/staging/other/secret', b'a/.COCOLO/Staging/x']

        def read(executable, cwd, *args, **kwargs):
            result = real(executable, cwd, *args, **kwargs)
            if args[0] == 'ls-tree':
                result.stdout += b''.join(b'100644 blob ' + blob + b'\t' + name + b'\0' for name in evil)
            return result

        sentinel = b'OWNER METADATA SENTINEL'
        (self.project / '.git' / 'private-sentinel').write_bytes(sentinel)
        with mock.patch.object(hg, 'run_hardened_git', side_effect=read):
            result = self.good(self.prepare())
        self.assertFalse(any(part.casefold() == '.git' for e in result.manifest for part in Path(e.path).parts))
        self.assertEqual(4, len(result.manifest))
        self.assertFalse(any(sentinel in p.read_bytes() for p in result.path.rglob('*') if p.is_file()))

    @requirements('S21-1')
    def test_S21_1_unsafe_tree_entries_refused(self):
        from codex_agents import hardened_git as hg
        real = hg.run_hardened_git
        blob = fixture_git(self.project, 'rev-parse', 'HEAD:run.sh').stdout.strip()
        for number, (mode, name) in enumerate([(b'120000', b'link'), (b'160000', b'sub'),
                                               (b'100644', b'../escape'), (b'100644', b'RUN.sh')]):
            def read(executable, cwd, *args, **kwargs):
                result = real(executable, cwd, *args, **kwargs)
                if args[0] == 'ls-tree':
                    result.stdout += mode + b' blob ' + blob + b'\t' + name + b'\0'
                return result
            with self.subTest(name=name), mock.patch.object(hg, 'run_hardened_git', side_effect=read):
                result = self.prepare(child_id='unsafe-' + str(number))
                self.assertFalse(result.ok)
                self.assertEqual('workspace_tree_unsafe', result.reason)
                self.assertFalse((self.project / '.cocolo/staging' / ('unsafe-' + str(number))).exists())

    @requirements('S21-2')
    def test_S21_2_owner_unchanged_and_hardened_reads(self):
        from codex_agents import hardened_git as hg
        trap = self.root / 'trap'
        helper = self.root / 'helper'
        helper.write_text('#!/bin/sh\ntouch ' + str(trap) + '\nexit 1\n')
        helper.chmod(0o755)
        for key in ('core.fsmonitor', 'core.hooksPath', 'filter.trap.clean', 'filter.trap.smudge', 'diff.external'):
            fixture_git(self.project, 'config', key, str(helper))
        before = self.owner_map()
        with mock.patch.dict(os.environ, {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.fsmonitor',
                                         'GIT_CONFIG_VALUE_0': str(helper), 'GIT_DIR': '/no-such-repo'}), \
                mock.patch.object(hg, 'run_hardened_git', wraps=hg.run_hardened_git) as calls:
            result = self.good(self.prepare())
        for call in calls.call_args_list:
            self.assertNotIn(result.path, Path(call.args[1]).parents)
            self.assertIn(call.args[2], hg.READ_SUBCOMMANDS)
        (result.repo / 'run.sh').write_text('child edits')
        self.assertFalse(self.prepare(child_id='too-big', max_bytes=1).ok)
        self.assertTrue(workspace().remove_workspace(result, stopped=True).ok)
        self.assertEqual(before, self.owner_map())
        self.assertFalse(trap.exists())

    @requirements('S21-3')
    def test_S21_3_one_parentless_commit_without_owner_metadata(self):
        result = self.good(self.prepare())
        self.assertEqual(b'1\n', fixture_git(result.repo, 'rev-list', '--count', 'HEAD').stdout)
        commit = fixture_git(result.repo, 'cat-file', '-p', 'HEAD').stdout
        self.assertNotIn(b'parent ', commit)
        self.assertNotIn(b'PRIVATE OWNER HISTORY', commit)
        self.assertNotIn(self.base.encode(), commit)
        self.assertEqual(b'', fixture_git(result.repo, 'remote', '-v').stdout)
        self.assertFalse((result.repo / '.git/objects/info/alternates').exists())
        self.assertFalse((result.repo / '.git/hooks').exists())
        self.assertNotEqual(0, fixture_git(result.repo, 'cat-file', '-e', self.base, check=False).returncode)

    @requirements('S21-4')
    def test_S21_4_real_local_git_operations(self):
        repo = self.good(self.prepare()).repo
        path = repo / 'run.sh'
        original = path.read_bytes()
        path.write_text('first edit\n')
        self.assertIn(b' M run.sh', fixture_git(repo, 'status', '--porcelain').stdout)
        self.assertIn(b'+first edit', fixture_git(repo, 'diff', '--', 'run.sh').stdout)
        fixture_git(repo, 'restore', 'run.sh')
        self.assertEqual(original, path.read_bytes())
        path.write_text('stashed\n')
        fixture_git(repo, 'stash', 'push', '-qm', 'saved')
        self.assertEqual(original, path.read_bytes())
        self.assertIn(b'saved', fixture_git(repo, 'stash', 'list').stdout)
        fixture_git(repo, 'stash', 'pop', '-q')
        self.assertEqual('stashed\n', path.read_text())
        fixture_git(repo, 'branch', 'local-work')
        self.assertIn(b'local-work', fixture_git(repo, 'branch', '--list').stdout)
        fixture_git(repo, 'add', 'run.sh')
        self.assertIn(b'M  run.sh', fixture_git(repo, 'status', '--porcelain').stdout)
        fixture_git(repo, 'commit', '-qm', 'child change')
        self.assertEqual(b'child change\n', fixture_git(repo, 'log', '-1', '--format=%s').stdout)
        self.assertEqual(b'2\n', fixture_git(repo, 'rev-list', '--count', 'HEAD').stdout)
        self.assertEqual(b'', fixture_git(repo, 'status', '--porcelain').stdout)

    @requirements('S21-5')
    def test_S21_5_byte_file_listing_and_deadline_edges(self):
        total = sum((self.project / name).stat().st_size for name in
                    ('.gitignore', '.gitattributes', 'ignored.txt', 'run.sh'))
        self.good(self.prepare(max_bytes=total, max_files=4, child_id='edge'))
        for child, options, reason in [('bytes', {'max_bytes': total - 1}, 'workspace_too_large'),
                                       ('files', {'max_files': 3}, 'workspace_too_large'),
                                       ('listing', {'max_listing_bytes': 10}, 'workspace_too_large'),
                                       ('time', {'deadline': time.monotonic() - 1}, 'workspace_deadline')]:
            with self.subTest(child=child):
                result = self.prepare(child_id=child, **options)
                self.assertFalse(result.ok)
                self.assertEqual(reason, result.reason)
                self.assertTrue(result.message.endswith('.'))
                self.assertFalse((self.project / '.cocolo/staging' / child).exists())
        # Exercise the actual memory-fit admission site, not the argument validator.
        (self.project / 'large.bin').write_bytes(b'x' * 400_000)
        fixture_git(self.project, 'add', 'large.bin')
        fixture_git(self.project, 'commit', '-qm', 'larger snapshot')
        base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        result = self.prepare(base_commit=base, child_id='memory', memory_bytes=1_048_576)
        self.assertEqual('workspace_too_large', result.reason)
        self.assertIn('memory folder', result.message)
        self.assertFalse((self.project / '.cocolo/staging/memory').exists())

    @requirements('S21-5')
    def test_S21_5_staging_and_memory_spec(self):
        result = self.good(self.prepare(memory_bytes=8 * 1024 * 1024))
        self.assertEqual(self.project / '.cocolo/staging/child-1', result.path)
        self.assertEqual(result.path / 'repo', result.repo)
        self.assertEqual('/workspace:rw,size=8388608,mode=0700', result.memory_tmpfs)
        self.assertEqual('cocolo_write_workspace', json.loads((result.path / 'cocolo-owner.json').read_bytes())['kind'])
        self.assertEqual(0o700, stat.S_IMODE(result.path.stat().st_mode))
        self.assertEqual({'.gitignore', '.gitattributes', 'ignored.txt', 'run.sh'},
                         {e.path for e in result.manifest})

    @requirements('S21-5')
    def test_S21_5_unsafe_staging_refused(self):
        self.assertFalse(self.prepare(child_id='../escape').ok)
        result = self.good(self.prepare())
        before = tree_map(result.path)
        self.assertFalse(self.prepare().ok)
        self.assertEqual(before, tree_map(result.path))
        staging = self.project / '.cocolo/staging'
        staging.rename(self.project / '.cocolo/old-staging')
        staging.symlink_to(self.root, target_is_directory=True)
        self.assertFalse(self.prepare(child_id='symlink').ok)
        self.assertFalse((self.root / 'symlink').exists())

    @requirements('S21-6')
    def test_S21_6_checked_removal_and_retry(self):
        from codex_agents import health_workspaces as hw
        result = self.good(self.prepare())
        self.assertFalse(workspace().remove_workspace(result, stopped=False).ok)
        with mock.patch.object(hw, '_remove_tree', return_value=True):
            failed = workspace().remove_workspace(result, stopped=True)
        self.assertFalse(failed.ok)
        self.assertEqual('workspace_removal_failed', failed.reason)
        self.assertTrue((result.path / 'cocolo-owner.json').is_file())
        self.assertTrue(workspace().remove_workspace(result, stopped=True).ok)
        self.assertFalse(os.path.lexists(result.path))

    @requirements('S21-6')
    def test_S21_6_crash_retains_owner_proof(self):
        module = workspace()
        with mock.patch.object(module, '_materialize', side_effect=RuntimeError('simulated crash')):
            with self.assertRaises(RuntimeError):
                self.prepare()
        path = self.project / '.cocolo/staging/child-1'
        self.assertEqual('cocolo_write_workspace', json.loads((path / 'cocolo-owner.json').read_bytes())['kind'])

    @requirements('S21-7')
    def test_S21_7_history_requires_approval_and_record(self):
        module = workspace()
        result = self.good(self.prepare())
        self.assertFalse((result.path / 'history.txt').exists())
        rows = [{'subject': 'Selected change', 'body': 'Useful detail'}]
        for options, reason in [({}, 'history_approval_required'),
                                 ({'approved': True}, 'history_record_required'),
                                 ({'approved': True, 'record': lambda _: False}, 'history_record_required')]:
            reply = module.history_context(rows, **options)
            self.assertFalse(reply.ok)
            self.assertEqual(reason, reply.reason)
        records = []
        context = self.good(module.history_context(rows, approved=True, record=lambda r: records.append(r) or True))
        self.assertEqual([{'sha256': hashlib.sha256(context.text).hexdigest(), 'bytes': len(context.text)}], records)
        prepared = self.good(self.prepare(child_id='with-history', history=context))
        self.assertEqual(context.text, (prepared.path / 'history.txt').read_bytes())
        self.assertFalse((prepared.repo / 'history.txt').exists())

    @requirements('S21-8')
    def test_S21_8_history_sanitized_and_byte_edges(self):
        module = workspace()
        rows = [{'subject': 'Selected change', 'body': 'Author: Secret <x@y.test>\nUseful café\ncommit ' + 'c' * 40,
                 'author': 'SECRET', 'email': 'x@y.test', 'oid': self.base, 'remote': '/owner/private'}]
        context = self.good(module.history_context(rows, approved=True, record=lambda _: True))
        for private in (b'Secret', b'x@y.test', b'cccccccc', b'/owner/private', self.base.encode()):
            self.assertNotIn(private, context.text)
        self.assertIn('Useful café'.encode(), context.text)
        exact = len(context.text)
        raw_size = len(json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
        self.good(module.history_context(rows, approved=True, record=lambda _: True, max_bytes=exact,
                                         max_input_bytes=raw_size))
        for options in ({'max_bytes': exact - 1}, {'max_input_bytes': raw_size - 1}):
            reply = module.history_context(rows, approved=True, record=lambda _: self.fail('recorded oversize'), **options)
            self.assertEqual('history_too_large', reply.reason)
        reply = module.history_context([{'subject': 'bad\x00text'}], approved=True, record=lambda _: True)
        self.assertEqual('history_unsafe', reply.reason)


class AuditA1Tests(unittest.TestCase):
    """Audit A1 (docs/requirements/audit-a1/REQUIREMENTS.md): preparation and cleanup never touch user files
    outside CoCoLo's own staging records. Races are simulated deterministically through test seams."""

    __why_not_scenario__ = ('Each finding is one filesystem race or record forgery reproduced at one seam of real '
                            'preparation over a real disposable Git repository; no write child is enabled yet.')

    setUp = WorkspaceTests.setUp
    prepare = WorkspaceTests.prepare
    good = WorkspaceTests.good

    @property
    def staging(self):
        return self.options['project_root'] / '.cocolo' / 'staging'

    def crashed_build(self, child_id='child-1'):
        """A build that stopped before its cleanup finished: wrapper, marker and .building stay."""
        from codex_agents import health_workspaces as hw
        module = workspace()

        def expire(folder, blobs, deadline):
            module._file(folder, 'partial', b'partial bytes')
            module._deadline(time.monotonic() - 1)

        with mock.patch.object(module, '_materialize', side_effect=expire), \
                mock.patch.object(hw, '_remove_tree', return_value=False):
            self.assertEqual('workspace_deadline', self.prepare(child_id=child_id).reason)
        path = self.staging / child_id
        self.assertTrue((path / '.building').is_file())
        return path

    @requirements('AUDA1-R4')
    def test_AUDA1_R4_existing_ignore_rules_are_kept(self):
        ignore = self.staging / '.gitignore'
        mine = b'# my own rules\nbuild/\n'
        ignore.write_bytes(mine)
        reply = self.prepare()
        self.assertFalse(reply.ok)
        self.assertEqual('workspace_ignore_conflict', reply.reason)
        self.assertIn('.gitignore', reply.message)
        self.assertEqual(mine, ignore.read_bytes())
        self.assertEqual(['.gitignore'], sorted(p.name for p in self.staging.iterdir()))
        # A refused preparation for another reason leaves it alone too.
        with mock.patch.object(workspace(), 'MAX_STAGING_WORKSPACES', 0, create=True):
            self.assertFalse(self.prepare().ok)
        self.assertEqual(mine, ignore.read_bytes())
        # A link standing at the name is never followed or replaced.
        target = self.root / 'target-rules'
        target.write_bytes(b'kept\n')
        ignore.unlink()
        ignore.symlink_to(target)
        self.assertEqual('workspace_ignore_conflict', self.prepare().reason)
        self.assertTrue(ignore.is_symlink())
        self.assertEqual(b'kept\n', target.read_bytes())
        # Exactly CoCoLo's own rule is used as it is; an absent file is created.
        ignore.unlink()
        ignore.write_bytes(b'*\n')
        before = ignore.stat().st_ino
        self.good(self.prepare(child_id='kept-rule'))
        self.assertEqual((b'*\n', before), (ignore.read_bytes(), ignore.stat().st_ino))
        ignore.unlink()
        self.good(self.prepare(child_id='new-rule'))
        self.assertEqual(b'*\n', ignore.read_bytes())

    @requirements('AUDA1-R1')
    def test_AUDA1_R1_ancestor_swapped_for_a_link_writes_nothing_elsewhere(self):
        module = workspace()
        outer = self.root / 'outer'
        outer.mkdir()
        os.rename(self.project, outer / 'project')
        project = outer / 'project'
        decoy = self.root / 'decoy'
        shutil.copytree(project, decoy / 'project', symlinks=True, ignore=shutil.ignore_patterns('.cocolo'))
        real_snapshot = module._snapshot

        def snapshot_then_swap(*args, **kwargs):
            blobs = real_snapshot(*args, **kwargs)
            os.rename(outer, self.root / 'outer-real')
            outer.symlink_to(decoy, target_is_directory=True)
            return blobs

        with mock.patch.object(module, '_snapshot', side_effect=snapshot_then_swap):
            reply = self.prepare(project_root=project)
        self.assertFalse(reply.ok)
        self.assertEqual('workspace_moved', reply.reason)
        self.assertFalse((decoy / 'project' / '.cocolo').exists())
        real_staging = self.root / 'outer-real' / 'project' / '.cocolo' / 'staging'
        self.assertEqual([], [p.name for p in real_staging.iterdir() if p.name != '.gitignore'])

    def substitute_reservation(self, make):
        """os.mkdir that, right after creating the reservation, moves it away and lets `make` put another folder
        at its name (a same-user process racing the mkdir/open pair)."""
        real_mkdir = os.mkdir
        swapped = []

        def mkdir(path, *args, **kwargs):
            real_mkdir(path, *args, **kwargs)
            if path == 'child-1' and not swapped:
                swapped.append(True)
                os.rename(self.staging / 'child-1', self.root / 'taken-away')
                make(self.staging / 'child-1')

        return mock.patch.object(os, 'mkdir', side_effect=mkdir), swapped

    @requirements('AUDA1-R1b')
    def test_AUDA1_R1b_substituted_reservation_is_never_written_or_deleted(self):
        module = workspace()

        def users_folder(path):
            path.mkdir(mode=0o700)
            (path / 'keep.txt').write_text('user data')

        patched, swapped = self.substitute_reservation(users_folder)
        with patched, mock.patch.object(module, '_materialize', side_effect=OSError('build failed')):
            reply = self.prepare()
        self.assertTrue(swapped)
        self.assertFalse(reply.ok)
        substitute = self.staging / 'child-1'
        self.assertEqual('user data', (substitute / 'keep.txt').read_text())
        self.assertEqual(['keep.txt'], sorted(p.name for p in substitute.iterdir()))

    @requirements('AUDA1-R1b')
    def test_AUDA1_R1b_failed_open_never_removes_a_replacement(self):
        def unsafe_folder(path):
            path.mkdir()
            path.chmod(0o777)

        patched, swapped = self.substitute_reservation(unsafe_folder)
        with patched:
            reply = self.prepare()
        self.assertTrue(swapped)
        self.assertEqual('workspace_unavailable', reply.reason)
        self.assertTrue((self.staging / 'child-1').is_dir())

    @requirements('AUDA1-R3')
    def test_AUDA1_R3_copied_wrapper_is_never_reclaimed_by_retry(self):
        crashed = self.crashed_build()
        copy = self.staging / 'child-2'
        shutil.copytree(crashed, copy, symlinks=True)
        (copy / 'notes.txt').write_text('my backup notes')
        reply = self.prepare(child_id='child-2')
        self.assertFalse(reply.ok)
        self.assertEqual('my backup notes', (copy / 'notes.txt').read_text())
        self.assertTrue((copy / 'partial').is_file())
        # The genuine crashed build is still reclaimed by its own retry.
        self.good(self.prepare())

    @requirements('AUDA1-R3')
    def test_AUDA1_R3_copied_or_moved_wrapper_is_never_removed_by_hm2b(self):
        from codex_agents import health_workspaces as hw
        from codex_agents.health_monitor import CheckContext
        first = self.good(self.prepare())
        copy = self.staging / 'child-copy'
        shutil.copytree(first.path, copy, symlinks=True)
        other = self.root / 'other-project' / '.cocolo' / 'staging'
        other.mkdir(parents=True, mode=0o700)
        second = self.good(self.prepare(child_id='child-2'))
        moved = other / 'child-2'
        os.rename(second.path, moved)
        old = time.time() - 2 * hw.MIN_ORPHAN_AGE_SECONDS
        for path in (first.path, copy, moved):
            os.utime(path / hw.MARKER, (old, old))
        now = CheckContext(time.monotonic() + 5, int(time.time() * 1000), None)
        check = hw.WriteWorkspaceCheck(container=self.staging, state_root=self.state,
                                       live=lambda: {str(first.path)}, pending=lambda: set())
        found = check.run(now)
        self.assertNotIn('orphan_removed', [f.reason_code for f in found])
        self.assertTrue((copy / 'manifest.json').is_file())
        check = hw.WriteWorkspaceCheck(container=other, state_root=self.state,
                                       live=lambda: set(), pending=lambda: set())
        found = check.run(now)
        self.assertNotIn('orphan_removed', [f.reason_code for f in found])
        self.assertTrue((moved / 'manifest.json').is_file())
        # The genuine wrapper, once not live, is still removed.
        check = hw.WriteWorkspaceCheck(container=self.staging, state_root=self.state,
                                       live=lambda: set(), pending=lambda: set())
        self.assertIn('orphan_removed', [f.reason_code for f in check.run(now)])
        self.assertFalse(first.path.exists())
        self.assertTrue(copy.exists())
