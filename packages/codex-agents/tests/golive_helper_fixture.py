"""Temporary owner metadata, followed by hostile working-tree planting for Z1."""
import hashlib
from pathlib import Path
import shlex
import shutil
import tempfile

from tests.merge_library_support import git, put
from codex_agents import git_admission, git_plumbing as gp, hardened_git as hg, login_store


def blob(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


class HelperFixture:
    def __init__(self, test):
        self.base = Path(test.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.state = self.base / 'workspace', self.base / 'state'
        self.root.mkdir()
        self.state.mkdir(mode=0o700)
        self.executable = gp.git_executable()
        test.assertIsNotNone(self.executable)
        git(self.root, 'init', '-q', '-b', 'main')
        self.data = b'one\ntwo\nthree\n'
        put(self.root / 'a.txt', self.data)
        git(self.root, 'add', 'a.txt')
        git(self.root, 'commit', '-qm', 'base')
        head = git(self.root, 'rev-parse', 'HEAD').strip().decode()
        tree = git(self.root, 'rev-parse', 'HEAD^{tree}').strip().decode()
        self.head, self.tree = head, tree
        self.cases = []
        # Independent fixture Git establishes exact object/layout outputs before helpers exist.
        for args in [
            ('version',), ('rev-parse', '--verify', '--quiet', '--end-of-options', 'HEAD^{commit}'),
            ('rev-parse', '--show-toplevel'), ('rev-parse', '--local-env-vars'),
            ('rev-parse', '--path-format=absolute', '--show-toplevel', '--git-dir', '--git-common-dir'),
            ('ls-tree', '-r', '-l', '-z', '--full-tree', head),
            ('ls-tree', '--name-only', 'HEAD', '--', 'a.txt'),
            ('cat-file', '-s', head + ':a.txt'), ('cat-file', '-t', head),
            ('cat-file', '-p', head + ':a.txt'), ('cat-file', 'blob', head + ':a.txt'),
            ('cat-file', 'commit', head), ('diff-tree', *hg.DIFF_TREE_OPTIONS, tree, tree),
        ]:
            self.cases.append((args, git(self.root, *args), 0))
        # Owner defines helpers before admission. Child later selects them via ordinary files.
        self.sentinels = {name: self.base / ('ran-' + name)
                          for name in ('filter', 'textconv', 'merge', 'fsmonitor', 'hook', 'submodule')}
        helpers = {}
        for name, sentinel in self.sentinels.items():
            path = self.root / ('helper-' + name)
            put(path, ('#!/bin/sh\ntouch ' + shlex.quote(str(sentinel)) + '\n' +
                       ('cat "$@"\n' if name in ('filter', 'textconv') else 'exit 0\n')).encode(), 0o755)
            helpers[name] = './' + path.name
        config = self.root / '.git/config'
        with config.open('a') as out:
            out.write('\n[filter "planted"]\nclean = ./helper-filter\nsmudge = ./helper-filter\n'
                      '[diff "planted"]\ntextconv = ./helper-textconv\n'
                      '[merge "planted"]\ndriver = ./helper-merge %O %A %B\n')
        git_admission.record_workspace(self.state, login_store.workspace_plan(
            self.root, workspace_base=self.base, state_root=self.state))
        # Test-only host fixture models the planted gitlink; no real container is enabled.
        git(self.root, 'update-index', '--add', '--cacheinfo', '160000,' + head + ',sub')
        self.cases.extend([
            (('ls-files', '--stage', '-v'), git(self.root, 'ls-files', '--stage', '-v'), 0),
            (('ls-files', '-z', '-v', '--', 'a.txt'), b'H a.txt\0', 0),
            (('config', '--get', 'core.fsmonitor'), b'false\n', 0),
            (('config', '--get-all', 'filter.planted.clean'), b'./helper-filter\n', 0),
            (('config', '--get-regexp', '^diff\\.planted\\.textconv$'), b'diff.planted.textconv ./helper-textconv\n', 0),
        ])
        put(self.root / '.gitattributes', b'a.txt filter=planted diff=planted merge=planted\n')
        put(self.root / '.gitmodules', ('[submodule "sub"]\npath = sub\nurl = nowhere\nupdate = !' +
                                      helpers['submodule'] + '\n').encode())
        nested = self.root / 'sub/.git'
        shutil.copytree(self.root / '.git', nested)
        hooks = self.root / 'sub/hooks'
        for hook in ('post-checkout', 'pre-commit', 'post-index-change'):
            put(hooks / hook, ('#!/bin/sh\ntouch ' + shlex.quote(str(self.sentinels['hook'])) + '\n').encode(), 0o755)
        with (nested / 'config').open('a') as out:
            out.write('[core]\nfsmonitor = ' + str(self.root / 'helper-fsmonitor') +
                      '\nhooksPath = ' + str(hooks) + '\n')
        self.cases.extend([
            (('check-attr', '-z', 'filter', 'diff', 'merge', '--', 'a.txt'),
             b'a.txt\0filter\0planted\0a.txt\0diff\0planted\0a.txt\0merge\0planted\0', 0),
            (('check-attr', '-z', '--source=' + tree, 'filter', '--', 'a.txt'),
             b'a.txt\0filter\0unspecified\0', 0),
        ])
        names = ['.gitattributes', '.gitmodules', 'a.txt', *['helper-' + n for n in self.sentinels], 'sub']
        self.cases.append((('ls-files', '-z', '--cached', '--others', '--exclude-per-directory=.gitignore'),
                           b''.join(n.encode() + b'\0' for n in sorted(set(names) - {'a.txt', 'sub'})) + b'a.txt\0sub\0', 0))
        merge = self.base / 'merge'
        merge.mkdir(mode=0o700)
        for name, data in [('owner', b'one\ntwo\nTHREE\n'), ('base', self.data), ('child', b'ONE\ntwo\nthree\n')]:
            put(merge / name, data)
        self.cases.append((('merge-file', '-p', *[str(merge / n) for n in ('owner', 'base', 'child')]),
                           b'ONE\ntwo\nTHREE\n', 0))
        self.refused = [
            ('status',), ('diff',), ('checkout', 'HEAD'), ('merge', 'HEAD'), ('add', '.'), ('commit',),
            ('submodule', 'update'), ('fetch',), ('cat-file', '--textconv', 'HEAD:a.txt'),
            ('cat-file', '--filters', 'HEAD:a.txt'), ('hash-object', '-w', str(self.root / 'a.txt')),
            ('read-tree', '-u', 'HEAD'), ('ls-files', '--recurse-submodules'), ('ls-tree', '--ext-diff', 'HEAD'),
        ]
        self.assert_no_helpers(test)

    def assert_no_helpers(self, test):
        for name, sentinel in self.sentinels.items():
            test.assertFalse(sentinel.exists(), name + ' helper executed')

    def private_commands(self, test):
        store = Path(test.enterContext(tempfile.TemporaryDirectory(dir=self.base))).resolve()
        (store / 'objects/info').mkdir(parents=True)
        (store / 'refs').mkdir()
        (store / 'HEAD').write_text('ref: refs/heads/main\n')
        (store / 'config').write_text('[core]\nrepositoryformatversion = 0\nbare = true\n')
        reading = hg.PrivateRepository(store, store / 'index', (self.root / '.git/objects',))
        writing = hg.PrivateRepository(store, store / 'index', ())
        def call(args, expected, private):
            result = gp.run_git(self.executable, store, *args, private=private, max_output_bytes=65536)
            test.assertEqual(0, result.returncode, args)
            test.assertEqual(expected, result.stdout, args)
            self.assert_no_helpers(test)
        call(('read-tree', self.head), b'', reading)
        call(('hash-object', '-w', '--no-filters', '--', str(self.root / 'a.txt')),
             (blob(self.data) + '\n').encode(), writing)
        patch = self.base / 'change.patch'
        patch.write_bytes(b'diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,3 +1,3 @@\n-one\n+ONE\n two\n three\n')
        call(('apply', '--cached', '--check', str(patch)), b'', writing)
        call(('apply', '--cached', '--numstat', '-z', str(patch)), b'1\t1\ta.txt\0', writing)
        call(('apply', '--cached', '--whitespace=nowarn', str(patch)), b'', writing)
        raw = b'100644 a.txt\0' + bytes.fromhex(blob(b'ONE\ntwo\nthree\n'))
        expected = hashlib.sha1(b'tree ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
        call(('write-tree', '--missing-ok'), (expected + '\n').encode(), writing)
        return {'read-tree', 'hash-object', 'apply', 'write-tree'}
