"""S53g fix round 2 (the last round): structural fail-closed fixes for the round-1 confirm review.

Requirements: docs/requirements/s53g/R2-REQUIREMENTS.md (R2-H1..H8, R2-M1, R2-M3, R2-F, R2-I). Every HIGH has a test
through the real hook process (`/bin/sh -c <hook command>` on the JSON a host sends); the rest decide in-process. No
agent, git push or commit is run: git repositories are made with `git init` in temporary folders.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_install as ti
import test_s53g_enforce as base
from test_framework import requirements

installer = ti.installer
enforce = installer.enforce
guard = enforce.guard
ROOT = base.ROOT
GUARD_SOURCE = base.GUARD_SOURCE
PYTHON = base.PYTHON
payload = base.payload


def scratch(test, prefix='s53gr2'):
    folder = Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix)))
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    return folder


def hook(state_dir, data, *, host='claude', cwd=None, command=None, event='pre-tool-use'):
    """Run the real hook command through /bin/sh, as a host does."""
    command = command or guard.hook_command(PYTHON, GUARD_SOURCE, state_dir, host, event)
    environment = {'PATH': '/usr/bin:/bin', 'HOME': os.environ.get('HOME', '/nonexistent')}
    return subprocess.run(['/bin/sh', '-c', command], input=json.dumps(data).encode(), capture_output=True,
                          cwd=cwd or '/', timeout=30, env=environment)


class _OwnerState(unittest.TestCase):
    """An isolated home with the enforcement state made by enforce.py (never the real one)."""

    def setUp(self):
        self.scratch = scratch(self)
        ti.isolate_home(self, self.scratch / 'home')
        self.home = Path(os.environ['HOME'])
        enforce.exception_add(reason='r', end_condition='e', require_terminal=False)
        self.dir = enforce.state_dir()
        self.base = self.dir.parent
        self.project = self.scratch / 'project'
        self.project.mkdir()

    def decide(self, tool, tool_input, cwd=None):
        return guard.decide(payload(tool, tool_input, cwd=str(cwd or self.project)), host='claude',
                            state_dir=str(self.dir), now_ms=1, ancestry=lambda: [])

    def code(self, command, cwd=None):
        return self.decide('Bash', {'command': command}, cwd)[0]

    def repository(self, where=None):
        repo = where or self.project
        ti.git(repo, 'init', '-q')
        (repo / '.claude').mkdir(exist_ok=True)
        (repo / '.claude' / 'settings.json').write_text('{}\n')
        (repo / '.claude' / 'settings.local.json').write_text('{}\n')
        return repo


@requirements('EN-5', 'EN-10', why_not_scenario='Symlinks and folders are made in a temporary home; the guard decides in-process '
                                              'and through the real hook process. Nothing is deleted or written by a test command.')
class R2PathResolutionTests(_OwnerState):
    def test_a_symlink_before_dotdot_into_the_state_is_protected(self):
        (self.base / 'cache').mkdir()
        (self.project / 'link').symlink_to(self.base / 'cache')
        through = str(self.project / 'link' / '..' / 'enforce' / 'policy.json')
        code, _reason, record = self.decide('Write', {'file_path': through, 'content': '{}'})
        self.assertEqual((2, 'protected_path'), (code, record['code']))
        self.assertEqual(2, self.decide('Edit', {'file_path': through, 'old_string': 'a', 'new_string': 'b'})[0])
        for command in ('echo x > link/../enforce/policy.json', 'rm -f link/../enforce/uses.jsonl',
                        'cp /dev/null link/../enforce/log.jsonl'):
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command))
        result = hook(self.dir, payload('Write', {'file_path': through, 'content': '{}'}, cwd=str(self.project)))
        self.assertEqual(2, result.returncode, result.stderr)
        result = hook(self.dir, payload('Bash', {'command': 'echo x > link/../enforce/policy.json'},
                                        cwd=str(self.project)))
        self.assertEqual(2, result.returncode, result.stderr)

    def test_a_target_that_cannot_be_resolved_in_a_writing_call_is_refused(self):
        (self.project / 'a').symlink_to(self.project / 'b')
        (self.project / 'b').symlink_to(self.project / 'a')
        self.assertEqual(2, self.decide('Write', {'file_path': str(self.project / 'a' / 'x'), 'content': ''})[0])
        for command in ('echo x > a/x', 'mkdir -p fresh && echo x > fresh/../f'):
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command))

    def test_a_link_to_a_protected_folder_made_in_the_same_call_is_refused(self):
        for command in (f'ln -s {self.base} x; rm -rf x/enforce', f'ln -s {self.base} x && echo y > x/enforce/policy.json',
                        f'ln -sf {self.dir} y'):
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command))
        result = hook(self.dir, payload('Bash', {'command': f'ln -s {self.base} x; rm -rf x/enforce'},
                                        cwd=str(self.project)))
        self.assertEqual(2, result.returncode, result.stderr)

    def test_ordinary_links_and_writes_pass(self):
        (self.project / 'README.md').write_text('x')
        for command in ('ln -s README.md r.md', 'mkdir -p out && echo x > out/f', 'echo x > notes.txt',
                        'cp README.md out/', 'rm -rf build'):
            with self.subTest(command=command):
                self.assertEqual(0, self.code(command))


@requirements('EN-5', 'EN-3', why_not_scenario='A repository and the installer\'s project record are made in a temporary home; '
                                             'the guard decides in-process and through the real hook process.')
class R2AncestorTests(_OwnerState):
    def test_deleting_or_moving_an_ancestor_of_a_protected_file_is_refused(self):
        self.repository()
        for command in ('rm -rf .claude', 'rm -r .claude/', 'mv .claude /tmp/s53g-x', 'mv .claude/ old',
                        'rm -rf .git', 'mv .git g', f'rm -rf {self.base}', f'mv {self.dir} /tmp/s53g-y',
                        'cd .. && rm -rf project', 'rmdir .claude'):
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command), command)
        result = hook(self.dir, payload('Bash', {'command': 'rm -rf .claude'}, cwd=str(self.project)))
        self.assertEqual(2, result.returncode, result.stderr)

    def test_every_recorded_project_is_protected_from_anywhere(self):
        other = self.scratch / 'other'
        other.mkdir()
        (other / '.claude').mkdir()
        (other / '.claude' / 'settings.local.json').write_text('{}')
        (self.dir / 'hooks-0123456789abcdef0123456789abcdef.json').write_text(json.dumps({
            'format': 1, 'project': str(other), 'created_file': True, 'created_hooks': True, 'commands': []}))
        for command in (f'rm -rf {other}/.claude', f'rm -rf {other}', f'mv {other}/.claude /tmp/s53g-z'):
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command, cwd='/tmp'))

    def test_folders_beside_the_settings_stay_usable(self):
        self.repository()
        (self.project / '.claude' / 'agents').mkdir()
        for command in ('rm -rf .claude/agents', 'mkdir -p .claude/commands', 'rm -rf build dist'):
            with self.subTest(command=command):
                self.assertEqual(0, self.code(command))

    def test_a_committed_settings_file_is_refused_with_an_accurate_reason(self):
        self.repository()
        code, reason, _record = self.decide('Edit', {'file_path': str(self.project / '.claude' / 'settings.json'),
                                                     'old_string': '{}', 'new_string': '{"x": 1}'})
        self.assertEqual(2, code)
        self.assertIn('Claude settings', reason)
        self.assertNotIn('enforcement state', reason)


@requirements('EN-5', why_not_scenario='Grants are made with enforce.py in an isolated home and used through the real hook process; '
                                     'the scripts are written in a temporary folder and never run.')
class R2ScriptGrantTests(unittest.TestCase):
    def setUp(self):
        home = scratch(self, 's53gg')
        ti.isolate_home(self, home / 'home')
        self.now = 1_800_000_000_000
        self.builder = home / 'builder'
        self.builder.mkdir()
        self.grant = enforce.exception_add(reason='builder', end_condition='done', require_terminal=False,
                                           folder_scope=str(self.builder), uses=2)['grant']
        self.dir = enforce.state_dir()
        (self.builder / 'loop.sh').write_text('#!/bin/sh\nfor i in 1 2; do codex exec "$1"; done\n')
        (self.builder / 'one.sh').write_text('#!/bin/sh\ncodex exec "$1"\n')
        os.chmod(self.builder / 'loop.sh', 0o755)
        os.chmod(self.builder / 'one.sh', 0o755)
        # The verifier's reproducer: a literal launch in a loop inside a readable script, the grant only on the call.
        (self.builder / 'literal.sh').write_text('#!/bin/sh\nfor i in 1 2; do codex exec review; done\n')
        os.chmod(self.builder / 'literal.sh', 0o755)
        (self.builder / 'secret.sh').write_text('#!/bin/sh\ncodex exec "$1"\n')
        os.chmod(self.builder / 'secret.sh', 0o111)  # runnable, not readable: the guard cannot read it

    def uses(self):
        return enforce.status()['exceptions'][0]['uses']

    def test_a_launch_through_a_script_never_spends_or_satisfies_a_grant(self):
        g = self.grant
        for command in (f'./literal.sh "{g}"', f'bash literal.sh # {g}', f'./loop.sh "{g}"', f'./one.sh "{g}"', f'bash one.sh "{g}"', f'sh loop.sh "{g}"',
                        f'. ./one.sh "{g}"', f'sh < one.sh # {g}', f'./secret.sh "{g}"'):
            with self.subTest(command=command):
                result = hook(self.dir, payload('Bash', {'command': command}, cwd=str(self.builder)), host='codex')
                self.assertEqual(2, result.returncode, result.stderr)
        self.assertEqual(0, self.uses())
        direct = hook(self.dir, payload('Bash', {'command': f'codex exec "{g}"'}, cwd=str(self.builder)), host='codex')
        self.assertEqual(0, direct.returncode, direct.stderr)  # the one plain launch the grant is for
        self.assertEqual(1, self.uses())


@requirements('EN-10', why_not_scenario='Git configuration files are written in an isolated home and a temporary repository; the '
                                      'guard decides in-process and through the real hook process. No git command is run '
                                      'by the guard, and no commit or push is made.')
class R2GitConfigurationTests(_OwnerState):
    def setUp(self):
        super().setUp()
        self.repository()

    def write_global(self, text, name='.gitconfig'):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_a_commented_hooks_path_is_parsed_as_git_parses_it(self):
        (self.project / '.git' / 'config').write_text('[core]\n\thooksPath = gate/hooks # publication gate\n')
        (self.project / 'gate' / 'hooks').mkdir(parents=True)
        (self.project / 'gate' / 'hooks' / 'pre-push').write_text('#!/bin/sh\n')
        self.assertEqual(2, self.code('rm gate/hooks/pre-push'))
        self.assertEqual(2, self.code('rm -rf gate'))
        self.assertEqual(0, self.code('rm -rf other'))

    def test_a_global_only_gate_and_its_configuration_files_are_protected(self):
        gate = self.home / 'gatehooks'
        gate.mkdir()
        (gate / 'pre-push').write_text('#!/bin/sh\n')
        self.write_global('[core]\n\thooksPath = ~/gatehooks ; the gate\n[include]\n\tpath = ~/inc.cfg\n'
                          '[includeIf "gitdir:~/"]\n\tpath = inc2.cfg\n')
        (self.home / 'inc.cfg').write_text('[user]\n\tname = x\n')
        (self.home / 'inc2.cfg').write_text('[user]\n\tname = y\n')
        commands = ['rm ~/gatehooks/pre-push', 'echo x > ~/.gitconfig', 'mv ~/.gitconfig /tmp/s53g-g',
                    'ln -sf /dev/null ~/.gitconfig', 'cp /dev/null ~/.gitconfig', "sed -i '' s/a/b/ ~/.gitconfig",
                    'tee ~/.gitconfig < /dev/null', 'echo x >> ~/inc.cfg', 'rm ~/inc2.cfg',
                    'mkdir -p ~/.config/git && echo x > ~/.config/git/config', "sed -i '' s/a/b/ .git/config",
                    'echo x > .git/config.worktree']
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command), command)
        for tool, path in (('Write', self.home / '.gitconfig'), ('Edit', self.home / 'inc.cfg'),
                           ('Write', self.home / '.config' / 'git' / 'config'), ('Edit', self.project / '.git' / 'config')):
            with self.subTest(tool=tool, path=path.name):
                self.assertEqual(2, self.decide(tool, {'file_path': str(path), 'content': '', 'old_string': 'a',
                                                       'new_string': 'b'})[0])
        result = hook(self.dir, payload('Write', {'file_path': str(self.home / '.gitconfig'), 'content': ''},
                                        cwd=str(self.project)))
        self.assertEqual(2, result.returncode, result.stderr)

    def test_a_relative_global_hooks_path_is_resolved_in_the_repository(self):
        self.write_global('[core]\n\thooksPath = "rel hooks"\n')
        (self.project / 'rel hooks').mkdir()
        (self.project / 'rel hooks' / 'pre-push').write_text('#!/bin/sh\n')
        self.assertEqual(2, self.code("rm 'rel hooks/pre-push'"))

    def test_configuration_the_guard_cannot_parse_refuses_a_writing_call(self):
        self.write_global('[core]\n\thooksPath = "unterminated\n')
        self.assertEqual(2, self.code('echo x > notes.txt'))
        self.assertEqual(0, self.code('ls -la'))
        self.write_global('[core]\n\thooksPath = a\\qb\n')
        self.assertEqual(2, self.code('echo x > notes.txt'))

    def test_every_git_config_form_that_changes_the_gate_is_refused(self):
        refused = [
            'git config unset core.hooksPath', 'git config --unset core.hooksPath',
            'git config --global --unset-all core.hooksPath', 'git config set --global core.hooksPath x',
            'git config --file .git/config core.hooksPath x', 'git config -f ~/.gitconfig --replace-all core.hookspath x',
            'git config rename-section core x', 'git config --rename-section core x', 'git config remove-section core',
            'git config --remove-section core', 'git config edit', 'git config --global --edit',
            'git config --worktree core.hooksPath x', 'git config --system unset core.hooksPath',
            "git config set alias.p 'push --no-verify'", "git config alias.p '!sh x'",
            'git config --global include.path /tmp/x', 'git config set includeIf.gitdir:/x/.path /tmp/x',
            "git -c alias.p='push --no-verify' p", 'git --config-env=alias.p=S53G_V p',
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0='push --no-verify' git p",
            'git config --global edit', 'git config --file ~/.gitconfig edit', 'git config rename-section color.x core',
            'git config --rename-section color.x core.y', 'git config --fixed-value core.hooksPath x y',
            'git config set --fixed-value core.hooksPath x y',
        ]
        for command in refused:
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command), command)
        allowed = ['git config set user.name x', 'git config --global user.email x@example.invalid',
                   'git config rename-section color.a color.b', 'git config --fixed-value user.name x y',
                   'git config --get core.hooksPath', 'git config get core.hooksPath', 'git config core.hooksPath',
                   'git config list', 'git config --list --show-origin']
        for command in allowed:
            with self.subTest(command=command):
                self.assertEqual(0, self.code(command), command)

    def test_no_verify_is_found_by_the_option_grammar(self):
        refused = ['git commit -S --no-verify -m x', 'git commit -Skey --no-verify -m x',
                   'git commit --gpg-sign --no-verify -m x', 'git commit --gpg-sign=k -n -m x', 'git commit -m x -n',
                   'git commit -am x -n', 'git commit -anm x', 'git commit -m -n --no-verify', 'git commit -uno -n',
                   'git commit -S -n', 'git commit file.txt --no-verify', 'git commit --no-v -m x',
                   'git push --no-ver origin', 'git push origin main --no-verify', 'git merge --no-verify topic',
                   'git am -n x.patch', 'git am --no-verify x.patch', 'git rebase --no-verify main',
                   'git commit -vn -m x', 'git commit -C HEAD -n']
        for command in refused:
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command), command)
        allowed = ['git commit -m "--no-verify"', 'git commit -m -n', 'git commit -m-n', 'git push -n origin',
                   'git merge -n topic', 'git rebase -n main', 'git cherry-pick -n abc', 'git commit -S -m x',
                   'git commit --gpg-sign -m x', 'git commit -Skey -m x', 'git revert -n HEAD',
                   'git commit -F msg.txt -- --no-verify']
        for command in allowed:
            with self.subTest(command=command):
                self.assertEqual(0, self.code(command), command)

    def test_configured_aliases_are_expanded_or_refused(self):
        (self.project / '.git' / 'config').write_text(
            '[alias]\n\tp = push --no-verify\n\tq = !codex exec x\n\tst = status\n\tco = commit -n\n')
        for command, expected in (('git p', 2), ('git q', 2), ('git co -m x', 2), ('git st', 0), ('git status', 0),
                                  ('git push origin main', 0)):
            with self.subTest(command=command):
                self.assertEqual(expected, self.code(command), command)
        self.write_global('[alias]\n\tx = "unterminated\n')
        self.assertEqual(2, self.code('git anything-not-builtin'))

    def test_the_real_hook_refuses_the_whole_batch_review_reproducers(self):
        for command in ('git config unset core.hooksPath', 'git commit -S --no-verify -m x',
                        "git -c alias.p='push --no-verify' p", 'git config --remove-section core',
                        "git config alias.p 'push --no-verify'", 'echo x > ~/.gitconfig', 'git config --global edit',
                        'git commit -S -n', 'git config rename-section color.x core',
                        'git config --fixed-value core.hooksPath x y'):
            with self.subTest(command=command):
                result = hook(self.dir, payload('Bash', {'command': command}, cwd=str(self.project)))
                self.assertEqual(2, result.returncode, result.stderr)


@requirements('EN-4', why_not_scenario='The real hook command runs through /bin/sh with a copy of the guard that is then changed '
                                     'or removed; no live host is needed to run a hook command.')
class R2GuardIntegrityTests(unittest.TestCase):
    def test_the_launcher_checks_the_guard_digest_before_running_it(self):
        state = base.StateFolder(self)
        copy = state.dir / 'guard-copy.py'
        copy.write_bytes(GUARD_SOURCE.read_bytes())
        command = guard.hook_command(PYTHON, copy, state.dir, 'claude', 'pre-tool-use')
        self.assertIn(hashlib.sha256(copy.read_bytes()).hexdigest(), command)
        read = payload('Bash', {'command': 'ls'})
        self.assertEqual(0, state.run(read, command=command).returncode)
        copy.write_bytes(GUARD_SOURCE.read_bytes() + b'\n# changed after install\n')
        changed = state.run(read, command=command)
        self.assertEqual(2, changed.returncode)
        self.assertIn(b'enforce-rollback.sh', changed.stderr)
        self.assertIn(b'setup', changed.stderr)
        copy.unlink()
        missing = state.run(read, command=command)
        self.assertEqual(2, missing.returncode)
        self.assertIn(b'enforce-rollback.sh', missing.stderr)
        record = guard.hook_command(PYTHON, copy, state.dir, 'claude', 'session-start',
                                    sha256=hashlib.sha256(GUARD_SOURCE.read_bytes()).hexdigest())
        self.assertEqual(0, state.run({'session_id': 's'}, command=record).returncode)  # records never block

    def test_an_explicit_digest_is_what_the_launcher_checks(self):
        state = base.StateFolder(self)
        wrong = guard.hook_command(PYTHON, GUARD_SOURCE, state.dir, 'claude', 'pre-tool-use', sha256='0' * 64)
        self.assertEqual(2, state.run(payload('Bash', {'command': 'ls'}), command=wrong).returncode)


@requirements('EN-2', why_not_scenario='Scripts are written in a temporary folder and read by the guard in-process and through the '
                                     'real hook process; they are never run.')
class R2ForwardingScriptTests(unittest.TestCase):
    def setUp(self):
        self.folder = scratch(self, 's53gf')
        for name, text in (('run.sh', '#!/bin/sh\nexec "$@"\n'), ('wrap.sh', '#!/bin/sh\ngit commit "$@"\n'),
                           ('pick.sh', '#!/bin/sh\n"$1$2" exec x\n'), ('shifted.sh', '#!/bin/sh\nshift\n"$@"\n')):
            (self.folder / name).write_text(text)
            os.chmod(self.folder / name, 0o755)

    def found(self, command):
        return guard.analyse('Bash', {'command': command}, str(self.folder)).found

    def test_a_script_forwarding_its_arguments_is_read_with_them(self):
        for command in ('./run.sh codex exec x', 'bash run.sh codex exec x', 'sh run.sh claude -p x',
                        './wrap.sh -m x --no-verify', './pick.sh co dex', '. ./run.sh codex exec x',
                        './run.sh "$S53G_UNKNOWN"', './shifted.sh ignored codex exec x', './run.sh sh -c "codex exec x"'):
            with self.subTest(command=command):
                self.assertTrue(self.found(command), command)
        for command in ('./run.sh ls -la', './wrap.sh -m "msg"', 'bash run.sh echo hi', './shifted.sh a ls'):
            with self.subTest(command=command):
                self.assertEqual([], self.found(command), command)
        state = base.StateFolder(self)
        for command in ('./run.sh codex exec x', 'bash run.sh codex exec x'):
            with self.subTest(hook=command):
                result = state.run(payload('Bash', {'command': command}, cwd=str(self.folder)))
                self.assertEqual(2, result.returncode, result.stderr)


@requirements('EN-8', why_not_scenario='write_stdin payloads shaped as Codex sends them are decided in-process and through the real '
                                     'hook process with --host codex.')
class R2WriteStdinTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(ti.own_owner_state())  # D1712: this process's own state judges the children it starts

    def decide(self, chars):
        tool_input = {'session_id': 3} if chars is None else {'session_id': 3, 'chars': chars}
        return guard.decide(payload('write_stdin', tool_input), host='codex', state_dir='/nonexistent-s53g', now_ms=1)[0]

    def test_only_polls_control_keys_and_answers_are_typed_into_a_session(self):
        for chars in ('cod', 'ex exec x\n', 'ls\n', 'python3\n', 'a', 'claude', 'y; codex exec x\n'):
            with self.subTest(chars=chars):
                self.assertEqual(2, self.decide(chars))
        for chars in (None, '', '\n', '\r', '\x03', '\x04', 'y\n', 'yes', 'N\n', 'q', 'no\r\n'):
            with self.subTest(chars=chars):
                self.assertEqual(0, self.decide(chars))
        state = base.StateFolder(self)
        for chars in ('cod', 'ex exec x\n'):
            with self.subTest(hook=chars):
                self.assertEqual(2, state.run(payload('write_stdin', {'session_id': 3, 'chars': chars}),
                                              host='codex').returncode)


@requirements('EN-2', 'EN-10', why_not_scenario='A repository and files are made in a temporary folder; ordinary owner and builder '
                                             'commands are decided in-process. None is run.')
class R2NormalWorkTests(_OwnerState):
    def test_ordinary_repository_work_passes(self):
        self.repository()
        (self.project / 'scripts').mkdir()
        allowed = ["find . -name '*.pyc' -delete", "find . -type f -name '*.orig' -delete",
                   "find . -name __pycache__ -type d -prune -exec true ';'", 'rm -rf *', 'git rm -r --cached .',
                   'git rm -r -q --cached .', 'grep -n exception-add scripts/enforce.py',
                   'git commit -m "enforce.py: exception-add refuses in agents"', 'sed -n 1p scripts/enforce.py',
                   'ruff check scripts/enforce.py', 'tools/commit.sh /tmp/wt msg scripts/enforce.py',
                   'python3 scripts/enforce.py status', 'python3 scripts/enforce.py --help',
                   'python3 -I -B -S -X pycache_prefix=/dev/null scripts/enforce.py status']
        for command in allowed:
            with self.subTest(command=command):
                self.assertEqual((0, None), self.decide('Bash', {'command': command})[:2], command)
        refused = ['find . -delete', "find . -name config -delete", "find . -name '*' -delete",
                   "find . -name x -o -name y -delete", 'python3 scripts/enforce.py exception-add --reason x',
                   'python3 scripts/enforce.py exception-revoke 0123456789ab', 'rm -rf .*', 'cp scripts/enforce.py /tmp/e.py',
                   'python3 /tmp/e.py exception-add --reason x']
        for command in refused:
            with self.subTest(command=command):
                self.assertEqual(2, self.code(command), command)

    def test_a_large_native_executable_is_recognised_by_its_header(self):
        tool = self.project / 'tool'
        tool.write_bytes(b'\xcf\xfa\xed\xfe' + b'\0' * (guard.MAX_SCRIPT_BYTES + 64))
        os.chmod(tool, 0o755)
        self.assertEqual([], guard.analyse('Bash', {'command': './tool --flag'}, str(self.project)).found)
        big = self.project / 'big.sh'
        big.write_text('#!/bin/sh\n' + '# padding\n' * (guard.MAX_SCRIPT_BYTES // 10 + 10))
        self.assertTrue(guard.analyse('Bash', {'command': './big.sh'}, str(self.project)).found)


@requirements('EN-6', why_not_scenario='Interpreter paths are made in a temporary folder; the owner terminal check runs with a '
                                     'mocked terminal and process list, because a test has no owner terminal.')
class R2InterpreterTests(unittest.TestCase):
    def test_versioned_interpreters_of_version_managers_are_refused(self):
        root = scratch(self, 's53gi')
        for relative in ('.pyenv/versions/3.12.1/bin/python3.12', '.local/share/uv/python/cpython-3.12.1-macos/bin/python3',
                         '.asdf/installs/python/3.12.1/bin/python3', '.local/share/mise/installs/python/3.12.1/bin/python3',
                         '.rye/py/cpython@3.12.1/bin/python3'):
            with self.subTest(path=relative):
                path = root / relative
                path.parent.mkdir(parents=True)
                path.write_text('')
                with self.assertRaises(enforce.EnforceError) as caught:
                    enforce.stable_interpreter(str(path))
                self.assertIn('upgrade', str(caught.exception))

    def test_a_linux_distribution_minor_version_file_is_named_by_its_python3_alias(self):
        # CI0886-1: on Linux /usr/bin/python3 links to python3.N in the same folder; a distribution upgrade removes
        # python3.N and keeps python3, so the hooks name python3 whether setup was given the link or its real file.
        root = scratch(self, 's53gl')
        folder = root / 'usr' / 'bin'
        folder.mkdir(parents=True)
        (folder / 'python3.14').write_text('')
        (folder / 'python3').symlink_to('python3.14')
        for given in (folder / 'python3', folder / 'python3.14'):
            with self.subTest(given=given.name):
                self.assertEqual(str(folder / 'python3'), enforce.stable_interpreter(str(given)))
        (folder / 'python3').unlink()
        (folder / 'python3').symlink_to(root / 'elsewhere')  # an alias to another file is never used
        self.assertEqual(str(folder / 'python3.14'), enforce.stable_interpreter(str(folder / 'python3.14')))

    def test_unreadable_parent_processes_refuse_with_the_way_out(self):
        clean = {key: value for key, value in os.environ.items() if key not in enforce.AGENT_ENVIRONMENT}
        with mock.patch.dict(os.environ, clean, clear=True), mock.patch.object(enforce.os, 'isatty', return_value=True), \
                mock.patch.object(enforce.guard, 'default_ancestry', return_value=[]):
            with self.assertRaises(enforce.EnforceError) as caught:
                enforce.owner_terminal()
        self.assertIn('new Terminal window', str(caught.exception))


@requirements('EN-3', 'EN-6', why_not_scenario='The real umbrella installer runs in an isolated home and repository; a fake codex '
                                            'executable stands in for the installed host; the rollback script runs through '
                                            '/bin/sh with a PATH that has no Python.')
class R2InstalledTests(base._InstalledBase):
    def managed(self):
        summary = self.installed()
        files = summary['enforcement']['files']['managed']
        folder = self.base / 'system'
        folder.mkdir(exist_ok=True)
        return folder, Path(files['claude-managed-settings.json']), Path(files['codex-requirements.toml'])

    def fake_codex(self, version):
        binary = self.base / 'bin' / 'codex'
        binary.parent.mkdir(exist_ok=True)
        binary.write_text(f'#!/bin/sh\necho "codex-cli {version}"\n')
        os.chmod(binary, 0o755)
        return binary

    def codex_level(self, xpath):
        with mock.patch.object(enforce, 'CODEX_MANAGED', xpath), \
                mock.patch.object(enforce, 'CLAUDE_MANAGED', self.base / 'none.json'):
            return installer.verify_enforcement(self.target)['hosts']['codex']

    def test_codex_probe_evidence_is_bound_to_the_installed_host(self):
        folder, _claude, codex = self.managed()
        xpath = folder / 'requirements.toml'
        shutil.copy(codex, xpath)
        binary = self.fake_codex('9.1.0')
        os.environ['PATH'] = f'{binary.parent}:/usr/bin:/bin'
        state = enforce.state_dir()
        install = enforce.read_install(state)
        good = {'format': 1, 'guard_sha256': install['sha256'], 'managed_sha256': hashlib.sha256(xpath.read_bytes()).hexdigest(),
                'codex_path': os.path.realpath(binary), 'codex_version': 'codex-cli 9.1.0', 'result': 'refused-before-run',
                'probed_at_ms': 1_800_000_000_000}
        (state / enforce.PROBE_NAME).write_text(json.dumps(good))
        self.assertEqual('managed', self.codex_level(xpath)['level'])
        for name, change in (('no version', {'codex_version': None}), ('no time', {'probed_at_ms': None}),
                             ('zero time', {'probed_at_ms': 0}), ('other path', {'codex_path': '/usr/local/bin/codex'}),
                             ('other version', {'codex_version': 'codex-cli 0.0.0-test'})):
            with self.subTest(case=name):
                (state / enforce.PROBE_NAME).write_text(json.dumps({**good, **change}))
                self.assertEqual('managed-unprobed', self.codex_level(xpath)['level'])
        (state / enforce.PROBE_NAME).write_text(json.dumps(good))
        self.fake_codex('9.2.0')  # the host was upgraded after the probe
        status = self.codex_level(xpath)
        self.assertEqual('managed-unprobed', status['level'])
        self.assertIn('version', status['reason'])

    def test_install_repairs_a_wrong_event_async_or_disabled_guard_handler(self):
        self.installed()
        path = self.target / '.claude' / 'settings.local.json'
        original = json.loads(path.read_text())
        pre = original['hooks']['PreToolUse']
        broken = {
            'wrong event': {**original, 'hooks': {**{k: v for k, v in original['hooks'].items() if k != 'PreToolUse'},
                                                  'PostToolUse': pre}},
            'disabled': json.loads(json.dumps(original).replace('"timeout"', '"disabled": true, "timeout"')),
            'async': json.loads(json.dumps(original).replace('"timeout"', '"async": true, "timeout"')),
            'other matcher': json.loads(json.dumps(original).replace('"matcher": "*"', '"matcher": "Bash"')),
        }
        for name, data in broken.items():
            with self.subTest(case=name):
                path.write_text(json.dumps(data, indent=2))
                self.assertFalse(installer.verify_enforcement(self.target)['ready'])
                summary = installer.operate('install', self.target, apply=True)
                self.assertTrue(summary['ok'], summary)
                self.assertTrue(installer.verify_enforcement(self.target)['ready'], name)

    def test_managed_rendering_merges_an_existing_managed_file(self):
        older = guard.hook_command(PYTHON, '/x/enforce/guard-0123456789abcdef.py', '/x/enforce', 'claude', 'pre-tool-use',
                                   sha256='1' * 64)
        existing = {'permissions': {'deny': ['Bash(rm -rf /)']}, 'hooks': {'PreToolUse': [
            {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': '/usr/local/bin/audit'}]},
            {'matcher': '*', 'hooks': [{'type': 'command', 'command': older}]}]}}
        rendered = json.loads(guard.render_claude_managed(PYTHON, GUARD_SOURCE, '/s/enforce',
                                                          existing=json.dumps(existing).encode()))
        self.assertEqual(existing['permissions'], rendered['permissions'])
        commands = [h['command'] for g in rendered['hooks']['PreToolUse'] for h in g['hooks']]
        self.assertIn('/usr/local/bin/audit', commands)
        self.assertNotIn(older, commands)  # the earlier guard handler is replaced, not kept beside the new one
        self.assertTrue(guard.blocking_handler_present(rendered['hooks'], guard.hook_command(
            PYTHON, GUARD_SOURCE, '/s/enforce', 'claude', 'pre-tool-use')))
        self.assertIs(True, rendered['allowManagedHooksOnly'])
        system = self.base / 'managed-settings.json'
        system.write_text(json.dumps(existing))
        with mock.patch.object(enforce, 'CLAUDE_MANAGED', system):
            summary = self.installed()
        fragment = json.loads(Path(summary['enforcement']['files']['managed']['claude-managed-settings.json']).read_text())
        self.assertIn('/usr/local/bin/audit', json.dumps(fragment))

    def test_verify_reads_the_codex_project_level_from_the_project_hooks(self):
        self.installed()
        self.assertEqual('not_enforced', self.codex_level(self.base / 'none.toml')['level'])
        state = enforce.state_dir()
        install = enforce.read_install(state)
        command = guard.hook_command(install['interpreter'], state / install['guard'], state, 'codex', 'pre-tool-use',
                                     sha256=install['sha256'])
        hooks_file = self.target / '.codex' / 'hooks.json'
        data = json.loads(hooks_file.read_text())
        data.setdefault('hooks', {}).setdefault('PreToolUse', []).append(
            {'matcher': '*', 'hooks': [{'type': 'command', 'command': command, 'timeout': 10}]})
        hooks_file.write_text(json.dumps(data))
        self.assertEqual('project', self.codex_level(self.base / 'none.toml')['level'])

    def test_owner_recovery_with_the_guard_missing_and_a_managed_policy_present(self):
        self.installed()
        state = enforce.state_dir()
        install = enforce.read_install(state)
        pre = self.guard_commands()['PreToolUse'][0]
        managed = self.base / 'managed-settings.json'
        managed.write_text(json.dumps({'allowManagedHooksOnly': True, 'hooks': self.local_settings()['hooks']}))
        os.chmod(state / install['guard'], 0o600)
        (state / install['guard']).unlink()
        locked = subprocess.run(['/bin/sh', '-c', pre], input=json.dumps(payload('Read', {'file_path': '/tmp/x'})).encode(),
                                capture_output=True, timeout=20, env={'PATH': '/usr/bin:/bin', 'HOME': os.environ['HOME']})
        self.assertEqual(2, locked.returncode)
        self.assertIn(b'enforce-rollback.sh', locked.stderr)
        environment = {'PATH': '/usr/bin:/bin', 'HOME': os.environ['HOME'], 'COCOLO_CLAUDE_MANAGED': str(managed),
                       'COCOLO_CODEX_MANAGED': str(self.base / 'none.toml')}
        result = subprocess.run(['/bin/sh', str(ROOT / 'scripts' / 'enforce-rollback.sh'), str(self.target)],
                                capture_output=True, timeout=20, env=environment, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse((self.target / '.claude' / 'settings.local.json').exists())
        self.assertIn(f"sudo mv '{managed}'", result.stdout)
        ti.git(self.target, 'add', '.')
        self.assertNotIn('cocolo-off', ti.git(self.target, 'diff', '--cached', '--name-only').stdout)
        self.assertNotIn('cocolo-off', ti.git(self.target, 'status', '--porcelain').stdout)


if __name__ == '__main__':
    unittest.main()
