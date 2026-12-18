"""S53g ENFORCE (owner decision 1019): CoCoLo's blocking orchestration guard for primary sessions.

Read-only agent work runs only through CoCoLo. This guard runs as a synchronous PreToolUse hook in a primary Claude Code
or Codex session and refuses every call that would start agent work outside CoCoLo (EN-1, EN-2): native spawn tools
(Claude Agent/Task, Codex spawn_agent and the multi-agent tools, agent-launching MCP tools) and shell launches of
`codex exec` / `claude -p` in any syntax. It decides from the structure of the call: every simple command of every
pipeline, list, subshell, substitution, `sh -c` string, `eval`, heredoc or text piped into a shell, and a shell script run
by path, behind the usual wrappers (env, nohup, timeout, sudo, xargs, npx, find -exec, ssh, tmux ...). Text that only
mentions the commands (grep, echo, docs, commit messages) is not a launch.

Fail closed (S53g fix round 1): anything the guard cannot read with certainty in a call that could start an agent, skip
the publication gate or change CoCoLo's enforcement state is refused with a plain reason: unparseable shell text, a
program name, option, git configuration or code known only when it runs (unresolved variables, substitutions, aliases,
generated code), a script it cannot read, and a file it would change that it cannot resolve. Variables assigned in the
same call are followed; file targets are resolved (quotes, `~`, `$HOME`, relative paths, `cd` chains, symlinks) before
they are compared with the owner's state and the git hooks.

Exceptions (EN-5) are owner-made: `scripts/enforce.py exception-add` stores an exception in the owner's state
(`policy.json`, digest of its secret only) and prints a grant `COCOLO-GRANT:<id>.<secret>` once. A call carrying a grant
must be exactly one plain launch (no other command, pipe, loop, substitution, directory change or run-time value); it is
allowed when the grant matches an unexpired, unrevoked exception for that kind (and folder, from the resolved working
directory) with uses left, and the use is recorded first. A marker or a made-up grant is refused.

Fail closed (EN-4): bad input, an unknown payload shape, an unreadable policy, any exception, a signal and the guard's own
deadline refuse with exit 2. The hook command ends in `|| exit 2`, so a missing interpreter or guard file refuses too.
Record events (SubagentStart, SessionStart) never block; they feed the health monitor's bypass alarm (EN-7).

The installed copy lives in the owner's state folder, outside every project; this file is self-contained (standard
library only, no package import) so that copy runs alone. Nothing is read or written at import.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import sys
import time

FORMAT = 1
MAX_INPUT_BYTES = 1 << 20
MAX_POLICY_BYTES = 1 << 20
MAX_SCRIPT_BYTES = 256 * 1024
MAX_CONFIG_BYTES = 256 * 1024
MAX_DEPTH = 8
MAX_WRAPPERS = 16
MAX_CANDIDATES = 16
DEADLINE_MS = 4000  # the guard's own limit, well below HOOK_TIMEOUT_SECONDS (Codex runs the call if the host times out)
HOOK_TIMEOUT_SECONDS = 10
# D1067 (b0886r2): S53g is switched off in 0.8.86 (decision 1037 refused it). Setup installs nothing, the owner tool
# refuses to install or make exceptions, and the health check only says so. The code below stays, dormant, for the
# redesign (docs/requirements/s53g/R3-INPUT.md); its tests exercise it directly.
ENFORCEMENT_OFFERED = False
NOT_OFFERED = 'S53g enforcement is not offered in 0.8.86; see docs/security-model.md'
LOG_NAME = 'log.jsonl'
OLD_LOG_NAME = 'log.1.jsonl'
# How many lines each log file holds, kept beside the log so the health check sees a truncated or edited log.
SEQ_NAME = 'log.seq'
LOG_ROTATE_BYTES = 1 << 20
USES_NAME = 'uses.jsonl'
POLICY_NAME = 'policy.json'
INSTALL_NAME = 'install.json'
HOSTS = ('claude', 'codex')
EVENTS = ('pre-tool-use', 'subagent-start', 'session-start')
KINDS = ('agent-tool', 'codex-launch', 'claude-launch', 'mcp-agent', 'inline-code', 'git-gate')
# Refusals the guard cannot read are never grantable (not in KINDS).
UNREADABLE = 'unreadable'
# The stored log's reason codes. A reader accepts these and LEGACY_REASON_CODES (codes an earlier release wrote and this
# one no longer writes: shrinking-vocabulary rule) and counts anything else as unreadable, never as "no bypass".
REASON_CODES = frozenset({
    'launch_refused', 'grant_invalid', 'input_invalid', 'guard_error', 'protected_path', 'owner_tool',
    'exception_used', 'subagent_start', 'nested_session', 'session_start',
})
LEGACY_REASON_CODES: frozenset = frozenset()
GRANT = re.compile(r'COCOLO-GRANT:([0-9a-f]{12})\.([0-9a-f]{32})')
OLD_MARKER = 'COCOLO-EXCEPTION'
EXCEPTION_FIELDS = frozenset({'id', 'secret_sha256', 'kinds', 'reason', 'owner', 'created_at_ms', 'expires_at_ms',
                              'end_condition', 'max_uses', 'folder', 'revoked_at_ms'})

WAY = ('Read-only agent work (review, research, design, planning, audit) runs only through CoCoLo: use learning-review '
       'or dispatch. A code-writing exception needs an owner grant from `scripts/enforce.py exception-add`.')
REASONS = {
    'launch_refused': 'CoCoLo refused this agent launch ({what}). ' + WAY,
    'grant_invalid': ('CoCoLo refused this agent launch ({what}): the grant is unknown, expired, revoked, used up or not '
                      'for this kind of launch or folder. ' + WAY),
    'grant_shape': ('CoCoLo refused this granted call ({what}): a grant covers exactly one plain launch, with no other '
                    'command, pipe, loop, substitution, directory change or value known only when it runs. ' + WAY),
    'git_gate': ('CoCoLo refused this git command ({what}): it would skip or replace the publication gate, which only the '
                 'owner may do. Run the ordinary `git push` / `git commit` so the gate runs; an owner exception for the '
                 '`git-gate` kind comes from `scripts/enforce.py exception-add --kinds git-gate`.'),
    'unreadable': ('CoCoLo guard refused the call ({what}): it could start an agent, skip the publication gate or change '
                   "CoCoLo's enforcement state in a way the guard cannot read, so it fails closed. Write the program, its "
                   'options, any git configuration and any file it changes out literally (no variables, substitutions, '
                   'aliases or generated code). ' + WAY),
    'marker': ('CoCoLo refused this agent launch ({what}): a COCOLO-EXCEPTION marker is text, not an exception. ' + WAY),
    'input_invalid': 'CoCoLo guard refused the call: its hook input could not be read ({what}).',
    'guard_error': 'CoCoLo guard refused the call: the guard failed ({what}), so it fails closed.',
    'protected_path': "CoCoLo guard refused the call: it touches CoCoLo's enforcement state, which only the owner changes.",
    'protected_settings': ('CoCoLo guard refused the call: it changes, moves or removes a Claude settings file (or the '
                           '.claude folder or a folder above it), where hooks and disableAllHooks live, including the '
                           'orchestration guard. Only the owner changes these files, in their own editor.'),
    'owner_tool': ('CoCoLo guard refused the call: exceptions are made and revoked only by the owner, in their own '
                   'terminal outside any agent session.'),
}

# --- tool names ----------------------------------------------------------------------------------------------------
NATIVE_SPAWN_TOOLS = frozenset({'Agent', 'Task', 'spawn_agent', 'resume_agent', 'send_input', 'spawn_agents_on_csv',
                                'fork_agent', 'close_agent'})
SPAWN_NAME = re.compile(r'(?i)(^|[^a-z])(spawn|fork|launch|start|resume|run|create)_?(sub)?_?agents?($|[^a-z])'
                        r'|multi_?agent|collaboration')
MCP_LAUNCH_TOOLS = frozenset({'codex', 'codex-reply', 'codex_reply', 'Agent', 'Task', 'spawn_agent'})
SHELL_TOOLS = frozenset({'Bash', 'shell', 'exec_command', 'local_shell', 'shell_command', 'unified_exec',
                         'container.exec'})
STDIN_TOOLS = frozenset({'write_stdin'})
# What may be typed into a running session (R2-M1): a poll, control keys, or a short answer. No client name can be
# spelled from these letters, so pieces cannot be joined into a launch.
STDIN_ANSWER = re.compile(r'[\r\n\t\x03\x04\x1b\x08\x7f]*|(?i:y|n|yes|no|q)[\r\n]*')
FILE_TOOLS = frozenset({'Write', 'Edit', 'MultiEdit', 'NotebookEdit'})
PATCH_TOOLS = frozenset({'apply_patch'})
# Any other tool (MCP or not) whose name reads as running commands or code: its command is read, or it is refused.
EXEC_TOOL = re.compile(r'(?i)(^|[^a-z])(exec(ute)?(_?(command|cmd|code|script|shell))?|shell|bash|terminal|'
                       r'run_?(command|cmd|script|code|shell)|subprocess|(start|spawn)_?process|eval(uate)?(_?code)?)'
                       r'($|[^a-z])')
EXEC_FIELDS = ('command', 'cmd', 'commandLine', 'command_line', 'script', 'code', 'input', 'args', 'argv')

# --- shell words ---------------------------------------------------------------------------------------------------
NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
SHELLS = frozenset({'sh', 'bash', 'zsh', 'dash', 'ksh', 'mksh', 'yash', 'fish', 'csh', 'tcsh', 'ash'})
INLINE_FLAGS = {
    'python': ('-c',), 'node': ('-e', '--eval', '-p', '--print'), 'perl': ('-e', '-E'), 'ruby': ('-e',),
    'osascript': ('-e',), 'php': ('-r',), 'bun': ('-e', '--eval'), 'deno': ('eval',), 'lua': ('-e',),
}
RESERVED = frozenset({'if', 'then', 'else', 'elif', 'fi', 'do', 'done', 'while', 'until', 'for', 'in', 'case', 'esac',
                      '!', '{', '}', '((', '))', '[[', ']]', 'function', 'select', 'coproc'})
OPENERS = frozenset({'if', 'while', 'until', 'for', 'select', 'case', '{'})
CLOSERS = frozenset({'fi', 'done', 'esac', '}'})
# Positional parameters: a script's own arguments.
POSITIONAL_NAMES = frozenset('0123456789@*')
# Variables read from the hook's own environment; any other variable not assigned in the same call is unknown.
ENV_KNOWN = ('HOME', 'TMPDIR', 'TMP', 'TEMP', 'USER', 'LOGNAME', 'SHELL')
# Environment variables whose value is a command some program runs (an editor, a pager, an ssh or askpass program).
EXEC_ENV = frozenset({'GIT_SSH_COMMAND', 'GIT_SSH', 'GIT_EDITOR', 'GIT_SEQUENCE_EDITOR', 'GIT_PAGER', 'GIT_ASKPASS',
                      'SSH_ASKPASS', 'GIT_EXTERNAL_DIFF', 'GIT_PROXY_COMMAND', 'EDITOR', 'VISUAL', 'PAGER'})
# Environment variables that make git read another configuration or other programs (any git command).
GIT_CONFIG_SOURCE_ENV = frozenset({'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_NOSYSTEM', 'GIT_CONFIG',
                                   'HOME', 'XDG_CONFIG_HOME', 'GIT_EXEC_PATH', 'GIT_TEMPLATE_DIR'})

# Wrappers run the command after their options. spec: (short flags, short options taking a value, long flags, long
# options taking a value, positional words before the command). An option outside the spec is refused (fail closed).
WRAPPER_SPECS = {
    'env': ('i0v', 'uCSaPLU', {'--ignore-environment', '--null', '--debug', '--list-signal-handling'},
            {'--unset', '--chdir', '--split-string', '--argv0'}, 0),
    'command': ('pvV', '', set(), set(), 0), 'builtin': ('', '', set(), set(), 0),
    'exec': ('cl', 'a', set(), set(), 0), 'nohup': ('', '', set(), set(), 0),
    'time': ('plhvqa', 'fo', {'--portability', '--verbose', '--quiet', '--append'}, {'--format', '--output'}, 0),
    'noglob': ('', '', set(), set(), 0), 'nocorrect': ('', '', set(), set(), 0),
    'caffeinate': ('dimsu', 'wt', set(), set(), 0), 'stdbuf': ('', 'ioe', set(), {'--input', '--output', '--error'}, 0),
    'nice': ('', 'n', set(), {'--adjustment'}, 0),
    'timeout': ('fpv', 'sk', {'--foreground', '--preserve-status', '--verbose'}, {'--signal', '--kill-after'}, 1),
    'gtimeout': ('fpv', 'sk', {'--foreground', '--preserve-status', '--verbose'}, {'--signal', '--kill-after'}, 1),
    'sudo': ('AbEeHiKklnPSsVv', 'CDghpRrTtUu',
             {'--askpass', '--background', '--preserve-env', '--edit', '--set-home', '--login', '--remove-timestamp',
              '--reset-timestamp', '--list', '--non-interactive', '--preserve-groups', '--stdin', '--shell',
              '--version', '--validate'},
             {'--user', '--group', '--host', '--prompt', '--chroot', '--chdir', '--close-from', '--command-timeout',
              '--other-user', '--role', '--type'}, 0),
    'doas': ('nsL', 'uC', set(), set(), 0),
    'xargs': ('0tprxo', 'InPLsdEaJRS', {'--null', '--verbose', '--interactive', '--no-run-if-empty', '--exit',
                                         '--open-tty', '--show-limits'},
              {'--arg-file', '--delimiter', '--max-args', '--max-procs', '--max-lines', '--max-chars', '--replace',
               '--eof', '--process-slot-var'}, 0),
    'chronic': ('ev', '', set(), set(), 0), 'unbuffer': ('p', '', set(), set(), 0),
    'setsid': ('cfw', '', {'--ctty', '--fork', '--wait'}, set(), 0),
    'ionice': ('t', 'cnp', set(), set(), 0), 'taskset': ('a', '', set(), set(), 1),
    'flock': ('snuxoFv', 'wEc', {'--shared', '--nonblock', '--unlock', '--exclusive', '--close', '--no-fork',
                                  '--verbose'}, {'--timeout', '--conflict-exit-code', '--command'}, 1),
    'watch': ('dtbecgxpw', 'nq', {'--differences', '--no-title', '--beep', '--errexit', '--color', '--chgexit',
                                   '--exec', '--precise', '--no-wrap'}, {'--interval'}, 0),
    'sandbox-exec': ('', 'fpnD', set(), set(), 0), 'run-one': ('', '', set(), set(), 0),
    'chroot': ('', '', set(), {'--userspec', '--groups', '--skip-chdir'}, 1),
    'busybox': ('', '', set(), set(), 0), 'nsenter': ('', '', set(), set(), 0), 'unshare': ('', '', set(), set(), 0),
}
OPTIONAL_ATTACHED = {'xargs': 'ile'}
REPEATING = frozenset({'xargs', 'watch', 'parallel', 'find'})
PACKAGE_RUNNERS = frozenset({'npx', 'bunx', 'pnpx'})
CODEX_PACKAGES = re.compile(r'^@openai/codex(@[^/\s]+)?$|^codex(@[^/\s]+)?$')
CLAUDE_PACKAGES = re.compile(r'^@anthropic-ai/claude-code(@[^/\s]+)?$|^claude(-code)?(@[^/\s]+)?$')
CODEX_NAME = re.compile(r'^codex(\.js|\.exe|-(x86_64|aarch64|arm64|universal)[-a-z0-9_.]*)?$')
CLAUDE_NAME = re.compile(r'^(claude|claude-code)(\.js|\.exe)?$')
CODEX_VALUE_OPTIONS = frozenset({'-c', '--config', '-m', '--model', '-p', '--profile', '-C', '--cd', '-s', '--sandbox',
                                 '-a', '--ask-for-approval', '-i', '--image', '--enable', '--disable', '--add-dir',
                                 '--local-provider', '--oss-provider', '--remote'})
CODEX_DIR_OPTIONS = frozenset({'-C', '--cd', '--add-dir'})
CODEX_SAFE_SUBCOMMANDS = frozenset({'login', 'logout', 'completion', 'help', 'features', 'apply', 'a', 'debug',
                                    'generate-ts', 'mcp', 'update', 'doctor'})
CODEX_KNOWN_SUBCOMMANDS = CODEX_SAFE_SUBCOMMANDS | {'exec', 'e', 'resume', 'mcp-server', 'app-server', 'proto', 'cloud',
                                                    'sandbox', 'review'}
CLAUDE_VALUE_OPTIONS = frozenset({'--model', '--output-format', '--input-format', '--system-prompt',
                                  '--append-system-prompt', '--permission-mode', '--mcp-config', '--settings',
                                  '--setting-sources', '--session-id', '--fallback-model', '--max-turns', '--agents',
                                  '--plugin-dir', '--permission-prompt-tool', '--max-budget-usd', '--json-schema',
                                  '--add-dir'})
CLAUDE_DIR_OPTIONS = frozenset({'--add-dir'})
CLAUDE_SAFE_SUBCOMMANDS = frozenset({'config', 'mcp', 'doctor', 'update', 'upgrade', 'install', 'migrate-installer',
                                     'setup-token', 'plugin', 'plugins', 'auth', 'login', 'logout'})
INFO_FLAGS = frozenset({'--version', '-V', '-v', '--help', '-h'})
CODEX_LAUNCH_WORDS = frozenset({'exec', 'e', 'mcp-server', 'app-server', 'proto'})
CLAUDE_PRINT = frozenset({'-p', '--print'})
# Inline interpreter code that names a launch (conservative text rule; only for code passed inline or piped into a shell).
TEXT_LAUNCH = re.compile(
    r"""(?<![\w.-])['"]?(?:[^\s'"]*/)?codex['"]?(?:[\s,]+['"]?-{1,2}[\w=.-]+['"]?(?:[\s,]+['"]?[^\s'",-][^\s'",]*['"]?)?)*"""
    r"""[\s,]+['"]?(?:exec|e|mcp-server|app-server|proto)['"]?(?![\w-])"""
    r"""|(?<![\w.-])['"]?(?:[^\s'"]*/)?claude['"]?(?:[\s,]+[^|;&\n]*?)?[\s,]+['"]?(?:-p|--print)['"]?(?![\w-])""")
# Inline code that names a publication-gate channel or the git hooks and configuration.
TEXT_GATE = re.compile(r'(?i)--no-verify|hooks_?path|send-pack|commit-tree|update-ref|fast-import|\.git/hooks'
                       r'|\.git/config')
OWNER_WORDS = re.compile(r'(?i)exception-(add|revoke)')
OWNER_TOOLS = frozenset({'enforce.py', 'enforce-rollback.sh'})
# Programs that only read or print their arguments: naming a file or an owner word there changes nothing.
READERS = frozenset({'cat', 'less', 'more', 'head', 'tail', 'grep', 'egrep', 'fgrep', 'rg', 'ag', 'ack', 'wc', 'ls',
                     'stat', 'file', 'diff', 'cmp', 'shasum', 'sha256sum', 'sha1sum', 'md5', 'md5sum', 'bat', 'echo',
                     'printf', 'print', 'test', '[', 'true', 'false', 'basename', 'dirname', 'realpath', 'readlink',
                     'nl', 'od', 'hexdump', 'strings', 'sort', 'uniq', 'cut', 'tr', 'column', 'jq', 'which', 'type'})
GIT_READERS = frozenset({'log', 'show', 'diff', 'grep', 'blame', 'status', 'ls-files', 'cat-file', 'rev-parse'})
# Shell commands that change files: name -> what their operands are ('delete': the path and everything below it;
# 'write': the path itself; 'copy': sources then a destination).
DELETERS = frozenset({'rm', 'rmdir', 'unlink', 'shred', 'srm', 'trash', 'chmod', 'chown', 'chgrp', 'chflags', 'xattr',
                      'setfacl', 'chattr'})
COPIERS = frozenset({'cp', 'mv', 'ln', 'install', 'rsync', 'ditto', 'gcp', 'gmv', 'scp'})
CREATORS = frozenset({'touch', 'mkdir', 'mkfifo', 'mknod', 'tee', 'truncate', 'patch'})
MODE_FLAGS = frozenset({'-R', '-f', '-v', '-h', '-H', '-L', '-P', '-c', '-n', '-E', '-C', '-i', '-I', '-N',
                        '--recursive', '--verbose', '--changes', '--silent', '--quiet', '--no-dereference',
                        '--dereference', '-Rf', '-fR', '-Rv', '-vR'})
WRITE_OPS = frozenset({'>', '>>', '>|', '&>', '&>>', '<>', '>&', '>>&'})
FD_OPS = frozenset({'>&', '<&'})


class GuardError(Exception):
    """A decision the guard cannot make; it refuses."""


class Unparseable(GuardError):
    """Shell text the guard cannot read structurally."""


# --- shell structure -----------------------------------------------------------------------------------------------

class Word(str):
    """One shell word: its text with quotes removed, and the parts the shell only knows when it runs.

    parts: (kind, text, extra) with kind 'lit' (extra 'q' when quoted), 'tilde', 'var' (extra (name, quoted)),
    'dyn' (a substitution or special parameter) or 'glob' (an unquoted pattern or brace expansion)."""

    def __new__(cls, text='', parts=None):
        self = super().__new__(cls, text)
        self.parts = tuple(parts) if parts is not None else (('lit', str(text), 'q'),)
        return self

    @property
    def dynamic(self):
        return any(kind in ('var', 'dyn', 'glob') for kind, _text, _extra in self.parts)

    @property
    def glob(self):
        return any(kind == 'glob' for kind, _text, _extra in self.parts)

    def tail(self, start):
        """The word from character `start` on, its parts cut there."""
        parts, offset = [], 0
        for kind, text, extra in self.parts:
            end = offset + len(text)
            if end > start:
                if offset >= start:
                    parts.append((kind, text, extra))
                elif kind == 'lit':
                    parts.append((kind, text[start - offset:], extra))
                else:
                    parts.append(('dyn', text[start - offset:], None))
            offset = end
        return Word(self[start:], parts)

    def assignment(self):
        """(name, value word, append) when this word is NAME=value (unquoted name), else None."""
        match = re.match(r'([A-Za-z_][A-Za-z0-9_]*)(\+?)=', self)
        if not match or not self.parts:
            return None
        kind, text, extra = self.parts[0]
        if kind != 'lit' or extra == 'q' or len(text) < match.end():
            return None
        return match.group(1), self.tail(match.end()), bool(match.group(2))


def literal(text):
    return Word(text, (('lit', text, 'q'),))


class _Builder:
    def __init__(self):
        self.parts, self.used, self.unquoted = [], False, []

    def add(self, kind, text, extra=None):
        self.used = True
        if kind == 'lit' and extra is None:
            self.unquoted.append(text)
        if self.parts and kind == 'lit' and self.parts[-1][0] == 'lit' and self.parts[-1][2] == extra:
            self.parts[-1] = ('lit', self.parts[-1][1] + text, extra)
        else:
            self.parts.append((kind, text, extra))

    def text(self):
        return ''.join(text for _kind, text, _extra in self.parts)

    def word(self):
        parts = list(self.parts)
        bare = ''.join(self.unquoted)
        bracket = bare.find('[')
        if ('{' in bare and '}' in bare and (',' in bare or '..' in bare)) or (bracket >= 0 and ']' in bare[bracket:]):
            parts.append(('glob', '', None))  # brace expansion or a bracket pattern: the words are known only at run time
        return Word(self.text(), parts)


class _Command:
    __slots__ = ('words', 'stdin_bodies', 'stdin_words', 'stdin_files', 'redirects', 'subs', 'pipe_from', 'op_before',
                 'op_after', 'paren')

    def __init__(self, op_before=None, paren=0):
        self.words = []
        self.stdin_bodies = []  # (heredoc body, whether the shell expands it)
        self.stdin_words = []  # here-strings
        self.stdin_files = []  # `< file`
        self.redirects = []  # (operator, target word)
        self.subs = []  # substitution bodies that run with this command
        self.pipe_from = None  # the command whose output this one reads, in the same pipeline
        self.op_before = op_before
        self.op_after = None
        self.paren = paren

    @property
    def stdin_text(self):  # the heredoc and here-string text given to this command (kept for callers of 0.8.86)
        return [body for body, _expands in self.stdin_bodies] + [str(word) for word in self.stdin_words]


def _heredoc_start(text, i):
    """(delimiter, strip_tabs, index after) for a `<<` at i, or None for `<<<`."""
    if text.startswith('<<<', i):
        return None
    j = i + 2
    strip = j < len(text) and text[j] == '-'
    if strip:
        j += 1
    while j < len(text) and text[j] in ' \t':
        j += 1
    delimiter = []
    while j < len(text) and text[j] not in ' \t\n;&|<>()':
        ch = text[j]
        if ch in '\'"':
            end = text.find(ch, j + 1)
            if end < 0:
                raise Unparseable('unterminated quote')
            delimiter.append(text[j + 1:end])
            j = end + 1
            continue
        if ch == '\\' and j + 1 < len(text):
            delimiter.append(text[j + 1])
            j += 2
            continue
        delimiter.append(ch)
        j += 1
    if not delimiter:
        raise Unparseable('heredoc without a delimiter')
    return ''.join(delimiter), strip, j


def _skip_heredoc_bodies(text, i, pending):
    """The index after the heredoc bodies that start at i (just after a newline)."""
    n = len(text)
    for delimiter, strip in pending:
        while True:
            if i >= n:
                raise Unparseable('unterminated heredoc')
            end = text.find('\n', i)
            line = text[i:] if end < 0 else text[i:end]
            i = n if end < 0 else end + 1
            if (line.lstrip('\t') if strip else line) == delimiter:
                break
    return i


def _matching(text, start, opener, closer):
    """The index after the `closer` matching the `opener` just before `start`; quote, comment and heredoc aware."""
    depth, i, n = 1, start, len(text)
    pending = []
    while i < n:
        ch = text[i]
        if ch == '\\':
            i += 2
            continue
        if ch == "'":
            end = text.find("'", i + 1)
            if end < 0:
                raise Unparseable('unterminated quote')
            i = end + 1
            continue
        if ch == '"':
            i = _skip_double(text, i + 1)
            continue
        if ch == '`':
            end = _backtick_end(text, i + 1)
            i = end + 1
            continue
        if ch == '#' and opener == '(' and (i == start or text[i - 1] in ' \t\n;&|()'):
            end = text.find('\n', i)
            i = n if end < 0 else end
            continue
        if ch == '<' and opener == '(' and text.startswith('<<', i):
            start_doc = _heredoc_start(text, i)
            if start_doc is None:
                i += 3
                continue
            pending.append(start_doc[:2])
            i = start_doc[2]
            continue
        if ch == '\n' and pending:
            i = _skip_heredoc_bodies(text, i + 1, pending)
            pending = []
            continue
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise Unparseable('unterminated substitution')


def _skip_double(text, i):
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '\\':
            i += 2
            continue
        if ch == '"':
            return i + 1
        if ch == '$' and text.startswith('$(', i):
            i = _matching(text, i + 2, '(', ')')
            continue
        if ch == '$' and text.startswith('${', i):
            i = _matching(text, i + 2, '{', '}')
            continue
        if ch == '`':
            i = _backtick_end(text, i + 1) + 1
            continue
        i += 1
    raise Unparseable('unterminated quote')


def _backtick_end(text, i):
    n = len(text)
    while i < n:
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == '`':
            return i
        i += 1
    raise Unparseable('unterminated backtick')


def _ansi_c(text, i):
    """Read $'...' from the quote at i; return (value, index after)."""
    out, n = [], len(text)
    escapes = {'n': '\n', 't': '\t', 'r': '\r', '\\': '\\', "'": "'", '"': '"', 'a': '\a', 'b': '\b', 'e': '\x1b',
               'f': '\f', 'v': '\v', '0': '\0'}
    while i < n:
        ch = text[i]
        if ch == "'":
            return ''.join(out), i + 1
        if ch == '\\' and i + 1 < n:
            nxt = text[i + 1]
            if nxt == 'x':
                digits = re.match(r'[0-9a-fA-F]{1,2}', text[i + 2:])
                if digits:
                    out.append(chr(int(digits.group(), 16)))
                    i += 2 + len(digits.group())
                    continue
            out.append(escapes.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    raise Unparseable('unterminated quote')


def _dollar(text, i, quoted):
    """(parts, substitution bodies, index after) for the `$` at i, or None when it is a plain dollar sign."""
    n = len(text)
    if i + 1 >= n:
        return None
    nxt = text[i + 1]
    if nxt == '(':
        end = _matching(text, i + 2, '(', ')')
        body = text[i + 2:end - 1]
        if body.startswith('(') and body.endswith(')'):  # arithmetic $((...)): only its substitutions run
            return [('dyn', body, None)], _double_quoted_substitutions(body[1:-1]), end
        return [('dyn', body, None)], [body], end
    if nxt == '{':
        end = _matching(text, i + 2, '{', '}')
        body = text[i + 2:end - 1]
        if NAME.fullmatch(body) or body in POSITIONAL_NAMES:
            return [('var', '${' + body + '}', (body, quoted))], [], end
        return [('dyn', '${' + body + '}', None)], _double_quoted_substitutions(body), end
    match = NAME.match(text, i + 1)
    if match:
        return [('var', '$' + match.group(), (match.group(), quoted))], [], match.end()
    if nxt in POSITIONAL_NAMES:  # a script's arguments: known when the guard reads a script for a call that gives them
        return [('var', text[i:i + 2], (nxt, quoted))], [], i + 2
    if nxt in '#?$!-':
        return [('dyn', text[i:i + 2], None)], [], i + 2
    return None


def _double_parts(inner):
    """(parts, substitution bodies) of the text between double quotes."""
    parts, subs, buffer = [], [], []
    i, n = 0, len(inner)

    def flush():
        if buffer:
            parts.append(('lit', ''.join(buffer), 'q'))
            buffer.clear()

    while i < n:
        ch = inner[i]
        if ch == '\\' and i + 1 < n and inner[i + 1] in '$`"\\\n':
            if inner[i + 1] != '\n':
                buffer.append(inner[i + 1])
            i += 2
            continue
        if ch == '`':
            end = _backtick_end(inner, i + 1)
            body = inner[i + 1:end]
            flush()
            parts.append(('dyn', body, None))
            subs.append(body)
            i = end + 1
            continue
        if ch == '$':
            found = _dollar(inner, i, True)
            if found is not None:
                flush()
                parts.extend(found[0])
                subs.extend(found[1])
                i = found[2]
                continue
        buffer.append(ch)
        i += 1
    flush()
    return parts, subs


def parse_shell(text):
    """(commands, substitutions): every simple command and every substitution body, in order.

    A POSIX-shell reader good enough to find command words: quotes, escapes, comments, operators, newlines, heredocs,
    `$(...)`, backticks, `<(...)`/`>(...)`, `$'...'`, variables and patterns. Each command keeps its words (Word: text
    plus what is known only at run time), redirections, heredoc and here-string input, the substitutions that run with
    it and the command it reads a pipe from. Text it cannot read raises Unparseable.
    """
    commands, substitutions = [], []
    state = {'current': _Command(None, 0), 'builder': _Builder(), 'expect': None, 'paren': 0}
    pending_heredocs = []  # [delimiter word or None, strip_tabs, owner command]
    i, n = 0, len(text)

    def end_word():
        builder = state['builder']
        if builder.used:
            word = builder.word()
            current = state['current']
            op, state['expect'] = state['expect'], None
            if op in ('<<', '<<-'):
                pending_heredocs[-1][0] = word
            elif op == '<<<':
                current.stdin_words.append(word)
            elif op == '<':
                current.stdin_files.append(word)
                current.redirects.append((op, word))
            elif op is not None:
                current.redirects.append((op, word))
            else:
                current.words.append(word)
        state['builder'] = _Builder()

    def end_command(op):
        end_word()
        if state['expect'] is not None:
            raise Unparseable('a redirection without its target')
        current = state['current']
        if current.words or current.stdin_words or current.redirects or current.stdin_bodies or current.subs:
            current.op_after = op
            commands.append(current)
            previous = current
        else:
            previous = None
        state['current'] = _Command(op, state['paren'])
        if op in ('|', '|&') and previous is not None:
            state['current'].pipe_from = previous

    def sub(body, nested=None):
        substitutions.append(body)
        state['current'].subs.append(body)
        for inner in nested or ():
            substitutions.append(inner)
            state['current'].subs.append(inner)

    while i < n:
        ch = text[i]
        builder = state['builder']
        if ch in ' \t':
            end_word()
            i += 1
            continue
        if ch == '\n':
            end_command('\n')
            i += 1
            for item in pending_heredocs:
                delimiter, strip_tabs, owner = item
                if delimiter is None:
                    raise Unparseable('heredoc without a delimiter')
                quoted = any(kind != 'lit' or extra == 'q' for kind, _t, extra in delimiter.parts)
                body, closed = [], False
                while i < n:
                    end = text.find('\n', i)
                    line = text[i:] if end < 0 else text[i:end]
                    i = n if end < 0 else end + 1
                    if (line.lstrip('\t') if strip_tabs else line) == str(delimiter):
                        closed = True
                        break
                    body.append(line)
                if not closed:
                    raise Unparseable('unterminated heredoc')
                content = '\n'.join(body)
                owner.stdin_bodies.append((content, not quoted))
                if not quoted:
                    for inner in _double_quoted_substitutions(content):
                        substitutions.append(inner)
                        owner.subs.append(inner)
            pending_heredocs.clear()
            continue
        if ch == '#' and not builder.used:
            end = text.find('\n', i)
            i = n if end < 0 else end
            continue
        if ch == '\\':
            if i + 1 < n and text[i + 1] == '\n':
                i += 2
                continue
            if i + 1 < n:
                builder.add('lit', text[i + 1], 'q')
            else:
                builder.add('lit', '', 'q')
            i += 2
            continue
        if ch == "'":
            end = text.find("'", i + 1)
            if end < 0:
                raise Unparseable('unterminated quote')
            builder.add('lit', text[i + 1:end], 'q')
            i = end + 1
            continue
        if ch == '$' and text.startswith("$'", i):
            value, i = _ansi_c(text, i + 2)
            builder.add('lit', value, 'q')
            continue
        if ch == '"' or (ch == '$' and text.startswith('$"', i)):
            start = i + 1 if ch == '"' else i + 2
            end = _skip_double(text, start)
            parts, subs = _double_parts(text[start:end - 1])
            builder.used = True
            for kind, value, extra in parts:
                builder.add(kind, value, extra)
            for body in subs:
                sub(body)
            i = end
            continue
        if ch == '$':
            found = _dollar(text, i, False)
            if found is not None:
                for kind, value, extra in found[0]:
                    builder.add(kind, value, extra)
                for body in found[1]:
                    sub(body)
                i = found[2]
                continue
            builder.add('lit', '$')
            i += 1
            continue
        if ch == '`':
            end = _backtick_end(text, i + 1)
            body = text[i + 1:end]
            sub(body)
            builder.add('dyn', body)
            i = end + 1
            continue
        if ch in '<>' and i + 1 < n and text[i + 1] == '(':
            end = _matching(text, i + 2, '(', ')')
            body = text[i + 2:end - 1]
            sub(body)
            end_word()
            state['builder'].add('dyn', ch + '(' + body + ')')
            end_word()
            i = end
            continue
        if ch == '~' and (not builder.used or re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*\+?=', builder.text())
                          and not builder.parts[-1][2]):
            match = re.match(r'~[A-Za-z0-9_.-]*', text[i:])
            builder.add('tilde', match.group())
            i += match.end()
            continue
        if ch in ';&|()<>':
            j = i
            while j < n and text[j] in ';&|<>' and j - i < 3:
                j += 1
            op = text[i:j] if j > i else ch
            if ch in '()':
                op, j = ch, i + 1
            if op == '<<' and j < n and text[j] == '-':
                op, j = '<<-', j + 1
            if op in ('<<', '<<-'):
                end_word()
                pending_heredocs.append([None, op == '<<-', state['current']])
                state['expect'] = op
                i = j
                continue
            if op.startswith('<<<'):
                end_word()
                state['expect'] = '<<<'
                i = i + 3
                continue
            if op[0] in '<>' or op in ('&>', '&>>'):
                # a redirection: a file descriptor number just before it is not a command word
                if builder.used and builder.text().isdigit() and all(e is None for _k, _t, e in builder.parts):
                    state['builder'] = _Builder()
                end_word()
                state['expect'] = op
                i = j
                continue
            if op == '(':
                end_command('(')
                state['paren'] += 1
                state['current'].paren = state['paren']
                i = j
                continue
            if op == ')':
                end_command(')')
                state['paren'] = max(0, state['paren'] - 1)
                state['current'].paren = state['paren']
                i = j
                continue
            if op in (';', ';;', ';&', ';;&', '&', '&&', '||', '|', '|&'):
                end_command(op)
                i = j
                continue
            raise Unparseable('an operator the guard does not know: ' + op)
        if ch in '*?':
            builder.add('glob', ch)
            i += 1
            continue
        builder.add('lit', ch)
        i += 1
    end_command('\n')
    if any(item[0] is None for item in pending_heredocs):
        raise Unparseable('heredoc without a delimiter')
    if pending_heredocs:
        raise Unparseable('unterminated heredoc')
    return commands, substitutions


def _double_quoted_substitutions(inner):
    subs, i, n = [], 0, len(inner)
    while i < n:
        if inner[i] == '\\':
            i += 2
            continue
        if inner.startswith('$(', i):
            end = _matching(inner, i + 2, '(', ')')
            body = inner[i + 2:end - 1]
            if body.startswith('(') and body.endswith(')'):
                subs.extend(_double_quoted_substitutions(body[1:-1]))
            else:
                subs.append(body)
            i = end
            continue
        if inner.startswith('${', i):
            end = _matching(inner, i + 2, '{', '}')
            subs.extend(_double_quoted_substitutions(inner[i + 2:end - 1]))
            i = end
            continue
        if inner[i] == '`':
            end = _backtick_end(inner, i + 1)
            subs.append(inner[i + 1:end])
            i = end + 1
            continue
        i += 1
    return subs


# --- launch analysis -----------------------------------------------------------------------------------------------

def _base(word):
    return str(word).rstrip('/').rsplit('/', 1)[-1]


def _interpreter_family(name):
    for family in INLINE_FLAGS:
        if name == family or re.fullmatch(re.escape(family) + r'[0-9.]*', name):
            return family
    return None


def _codex_launch(args):
    positional, info = None, False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == '--':
            positional = args[i + 1] if i + 1 < len(args) else None
            break
        if arg in INFO_FLAGS:
            info = True
        elif arg.startswith('-'):
            if '=' not in arg and arg in CODEX_VALUE_OPTIONS:
                i += 1
        else:
            positional = arg
            break
        i += 1
    if positional is None:
        return not info  # bare `codex` starts an interactive agent; `codex --version` does not
    if positional in CODEX_SAFE_SUBCOMMANDS:
        return False
    return True  # exec, e, resume, mcp-server, app-server, proto, cloud, a prompt, or anything unknown


def _claude_launch(args):
    positional, info = None, False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == '--':
            if positional is None and i + 1 < len(args):
                positional = args[i + 1]
            break
        if arg in ('-p', '--print') or (re.fullmatch(r'-[a-zA-Z]+', arg) and 'p' in arg[1:] and len(arg) > 2):
            return True
        if arg.startswith('--print='):
            return True
        if arg in INFO_FLAGS:
            info = True
        elif arg.startswith('-'):
            if '=' not in arg and arg in CLAUDE_VALUE_OPTIONS:
                i += 1
        elif positional is None:
            positional = arg
            if positional == 'mcp':
                return 'serve' in args[i + 1:]
            if positional in CLAUDE_SAFE_SUBCOMMANDS:
                return False
        i += 1
    if positional is None:
        return not info
    return positional not in CLAUDE_SAFE_SUBCOMMANDS


def _skip_options(args, value_options):
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == '--':
            return i + 1
        if not arg.startswith('-') or arg == '-':
            return i
        if '=' not in arg and arg in value_options:
            i += 1
        i += 1
    return i


def _wrapper_options(name, args):
    """(index of the command, {option: value}) after a wrapper's options, or None for an option outside its spec."""
    short_flags, short_values, long_flags, long_values, _positionals = WRAPPER_SPECS[name]
    attached = OPTIONAL_ATTACHED.get(name, '')
    seen = {}
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.dynamic and arg.startswith('-'):
            return None
        text = str(arg)
        if text == '--':
            return i + 1, seen
        if name == 'env' and text == '-':
            seen['-i'] = True
            i += 1
            continue
        if not text.startswith('-') or text == '-':
            return i, seen
        if arg.dynamic:
            return None
        if text.startswith('--'):
            key, equals, value = text.partition('=')
            if key in long_values:
                if equals:
                    seen[key] = literal(value)
                else:
                    seen[key] = args[i + 1] if i + 1 < len(args) else literal('')
                    i += 1
            elif key in long_flags:
                seen[key] = True
            else:
                return None
            i += 1
            continue
        if name == 'nice' and re.fullmatch(r'-[0-9]+', text):
            i += 1
            continue
        j = 1
        while j < len(text):
            letter = text[j]
            if letter in short_values:
                value = text[j + 1:]
                if value:
                    seen['-' + letter] = arg.tail(j + 1)
                else:
                    seen['-' + letter] = args[i + 1] if i + 1 < len(args) else literal('')
                    i += 1
                break
            if letter in attached:
                seen['-' + letter] = text[j + 1:] or True
                break
            if letter in short_flags:
                seen['-' + letter] = True
                j += 1
                continue
            return None
        i += 1
    return i, seen


def _read_file(path, limit):
    """('ok', bytes) | ('missing', None) | ('special', None) | ('unreadable', None) | ('large', None)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    except (FileNotFoundError, NotADirectoryError):
        return 'missing', None
    except (OSError, ValueError):
        return 'unreadable', None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return 'special', None
        if info.st_size > limit:
            return 'large', None
        data = os.read(fd, limit + 1)
    except OSError:
        return 'unreadable', None
    finally:
        os.close(fd)
    if len(data) > limit:
        return 'large', None
    return 'ok', data


BINARY_MAGIC = (b'\x7fELF', b'\xfe\xed\xfa\xce', b'\xfe\xed\xfa\xcf', b'\xce\xfa\xed\xfe', b'\xcf\xfa\xed\xfe',
                b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca')


POSITIONAL_USE = re.compile(r'\$(\{?[0-9@*])')


def _is_native(path):
    """True for a regular file that starts with a native executable header (read before any size limit)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    except (OSError, ValueError):
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        return os.read(fd, 8).startswith(BINARY_MAGIC)
    except OSError:
        return False
    finally:
        os.close(fd)


def _names_a_client(words):
    """True when argument words name a Claude or Codex client or read as a launch."""
    for value in words:
        base = _base(value)
        if CODEX_NAME.match(base) or CLAUDE_NAME.match(base) or CODEX_PACKAGES.match(value) \
                or CLAUDE_PACKAGES.match(value):
            return True
    return bool(TEXT_LAUNCH.search(' '.join(words)))


# --- git: configuration that may be changed, hooks that may not -------------------------------------------------------
GIT_GLOBAL_VALUE_OPTIONS = frozenset({'-C', '--namespace', '--super-prefix', '--attr-source'})
GIT_ENV_GATE = re.compile(r'^(GIT_DIR|GIT_WORK_TREE|GIT_CONFIG_COUNT|GIT_CONFIG_PARAMETERS|GIT_CONFIG_KEY_[0-9]+)=(.*)$',
                          re.S)
GIT_PATH_SUBCOMMANDS = frozenset({'push', 'commit', 'merge', 'cherry-pick', 'revert', 'rebase', 'am'})
GIT_NO_VERIFY_SUBCOMMANDS = frozenset({'push', 'commit', 'merge', 'cherry-pick', 'revert', 'rebase', 'am'})
# Plumbing that writes history or pushes without the hooks a porcelain command runs.
GIT_HOOKLESS = frozenset({'send-pack', 'commit-tree', 'update-ref', 'fast-import', 'filter-branch', 'http-push'})
# Options whose value is a program git runs.
GIT_EXEC_OPTIONS = frozenset({'--upload-pack', '--receive-pack', '--exec', '-x', '--extcmd', '-O', '--open-files-in-pager'})
GIT_EXEC_OPTION_SUBCOMMANDS = {
    'push': {'--receive-pack', '--exec'}, 'fetch': {'--upload-pack'}, 'pull': {'--upload-pack'},
    'clone': {'--upload-pack', '-u'}, 'ls-remote': {'--upload-pack'}, 'archive': {'--exec'},
    'rebase': {'-x', '--exec'}, 'difftool': {'-x', '--extcmd'}, 'grep': {'-O', '--open-files-in-pager'},
}
# git's own commands (git 2.53 `--list-cmds=builtins,main`): never aliases, whatever the configuration says.
GIT_BUILTINS = frozenset('''
add am annotate apply archimport archive backfill bisect blame branch bugreport bundle cat-file check-attr
check-ignore check-mailmap check-ref-format checkout checkout--worker checkout-index cherry cherry-pick clean
clone column commit commit-graph commit-tree config count-objects credential credential-cache
credential-cache--daemon credential-netrc credential-osxkeychain credential-store cvsexportcommit cvsimport
cvsserver daemon describe diagnose diff diff-files diff-index diff-pairs diff-tree difftool difftool--helper
fast-export fast-import fetch fetch-pack filter-branch fmt-merge-msg for-each-ref for-each-repo format-patch
fsck fsck-objects fsmonitor--daemon gc get-tar-commit-id grep hash-object help hook http-backend http-fetch
http-push imap-send index-pack init init-db instaweb interpret-trailers jump last-modified log ls-files
ls-remote ls-tree mailinfo mailsplit maintenance merge merge-base merge-file merge-index merge-octopus
merge-one-file merge-ours merge-recursive merge-recursive-ours merge-recursive-theirs merge-resolve
merge-subtree merge-tree mergetool mktag mktree multi-pack-index mv name-rev notes p4 pack-objects
pack-redundant pack-refs patch-id pickaxe prune prune-packed pull push quiltimport range-diff read-tree rebase
receive-pack reflog refs remote remote-ext remote-fd remote-ftp remote-ftps remote-http remote-https repack
replace replay repo request-pull rerere reset restore rev-list rev-parse revert rm send-email send-pack
sh-i18n--envsubst shell shortlog show show-branch show-index show-ref sparse-checkout stage stash status
stripspace submodule submodule--helper subtree switch symbolic-ref tag unpack-file unpack-objects update-index
update-ref update-server-info upload-archive upload-archive--writer upload-pack var verify-commit verify-pack
verify-tag version web--browse whatchanged worktree write-tree
'''.split())
MAX_ALIAS_DEPTH = 8
HOOKS_KEY = re.compile(r'core\.hookspath', re.I)
# Configuration a call may set with `git -c`, GIT_CONFIG_* or `git config`; any other key (aliases, includes, hooks,
# pagers, editors, helpers, filters, drivers, ssh and transport commands ...) is refused: it can run a program or
# replace the gate.
CONFIG_ALLOWED = re.compile(
    r'user\.(name|email|signingkey|useconfigonly)|color\..+|column\..+|advice\..+|init\.defaultbranch'
    r'|core\.(quotepath|autocrlf|safecrlf|abbrev|filemode|ignorecase|precomposeunicode|longpaths|symlinks|eol'
    r'|whitespace|compression|logallrefupdates|checkstat|trustctime|untrackedcache|preloadindex|bigfilethreshold'
    r'|warnambiguousrefs)'
    r'|commit\.(gpgsign|verbose|cleanup|status)|tag\.(gpgsign|sort)|log\.(date|decorate|abbrevcommit|follow|showroot'
    r'|mailmap|graphcolors|excludedecoration)|format\.(pretty|date)|merge\.(ff|conflictstyle|log|stat|renames'
    r'|verbosity)|pull\.(rebase|ff)|push\.(default|autosetupremote|followtags)|fetch\.(prune|prunetags|parallel)'
    r'|status\.(short|branch|showuntrackedfiles|relativepaths|aheadbehind|renames)|branch\.(autosetupmerge'
    r'|autosetuprebase|sort)|rebase\.(autosquash|autostash|stat|abbreviatecommands|missingcommitscheck'
    r'|instructionformat|updaterefs)|safe\.directory|gc\.(auto|autodetach|autopacklimit)|maintenance\.auto'
    r'|protocol\.(version|file\.allow)|http\.(sslverify|postbuffer|version|lowspeedlimit|lowspeedtime)|i18n\..+'
    r'|diff\.(renames|algorithm|colormoved|mnemonicprefix|noprefix|relative|context|indentheuristic'
    r'|interhunkcontext|statgraphwidth|submodule|ignoresubmodules|renamelimit|suppressblankempty'
    r'|wserrorhighlight|dirstat)|submodule\.(recurse|fetchjobs)|index\.(version|threads)|pack\.(threads'
    r'|windowmemory)|grep\.(linenumber|extendedregexp|patterntype|fullname)|blame\.(date|coloring)'
    r'|(transfer|receive|fetch)\.fsckobjects|am\.(threeway|keepcr)|apply\.whitespace|credential\.usehttppath')
SAFE_SECTIONS = frozenset({'user', 'color', 'column', 'advice', 'log', 'status', 'i18n', 'init', 'format'})


def config_key_allowed(key):
    return bool(CONFIG_ALLOWED.fullmatch(str(key).strip().lower()))


def _no_verify_flag(arg):
    return len(arg) >= 6 and '--no-verify'.startswith(arg) and arg.startswith('--no-v')


def _git_gate_assignments(assigns):
    """A reason when VAR=value words replace git's directory, work tree, configuration or hooks configuration."""
    for word in assigns:
        match = GIT_ENV_GATE.match(str(word))
        if not match:
            continue
        name, value = match.groups()
        if name in ('GIT_DIR', 'GIT_WORK_TREE'):
            return 'a different git directory through ' + name
        if name.startswith('GIT_CONFIG_KEY_') and config_key_allowed(value):
            continue
        if name == 'GIT_CONFIG_COUNT':
            continue
        if name == 'GIT_CONFIG_PARAMETERS':
            keys = re.findall(r"'([^'=]+)(?:'=|=)", value)
            if keys and all(config_key_allowed(key) for key in keys):
                continue
            return 'git configuration through GIT_CONFIG_PARAMETERS'
        return 'a hooks path override through ' + name if HOOKS_KEY.search(value) else 'git configuration through ' + name
    return None


CONFIG_READS = frozenset({'--get', '--get-all', '--get-regexp', '--list', '-l', '--get-urlmatch', '--get-color',
                          '--get-colorbool'})
CONFIG_WRITES = frozenset({'--unset', '--unset-all', '--replace-all', '--add'})
CONFIG_SECTIONS = frozenset({'--remove-section', '--rename-section'})
# `git config` options that take a value (the next word, or attached with '='); every other option is a flag.
CONFIG_VALUE_OPTIONS = frozenset({'--file', '-f', '--blob', '--type', '--default', '--comment', '--value', '--url'})
CONFIG_SUBCOMMANDS = {'get': 'read', 'list': 'read', 'get-color': 'read', 'get-colorbool': 'read', 'set': 'write',
                      'unset': 'write', 'replace-all': 'write', 'add': 'write', 'rename-section': 'section',
                      'remove-section': 'section', 'edit': 'edit'}


def _git_config_decision(rest, strict):
    """(kind, what) when `git config <rest>` writes configuration that is not allowed, else None. Both forms are read:
    the options (`--unset`, `--rename-section`, `--edit` ...) and the subcommands (`set`, `unset`, `rename-section`,
    `edit` ...), wherever the scope options (`--global`, `--file x` ...) stand."""
    words = list(rest)
    operands, action, subcommand = [], None, None
    i = 0
    while i < len(words):
        word = words[i]
        text = str(word)
        if strict and isinstance(word, Word) and word.dynamic and (text.startswith('-') or subcommand is None
                                                                   and not operands):
            return UNREADABLE, 'git config with a key or option known only when it runs'
        if text == '--':
            operands += words[i + 1:]
            break
        if text.startswith('-') and text != '-':
            name = text.split('=', 1)[0]
            if name in CONFIG_READS:
                return None
            if name in ('--edit', '-e'):
                return 'git-gate', 'git config --edit (an editor on the configuration)'
            if name in CONFIG_WRITES:
                action = 'write'
            elif name in CONFIG_SECTIONS:
                action = 'section'
            elif name in CONFIG_VALUE_OPTIONS and '=' not in text:
                i += 1
            i += 1
            continue
        if subcommand is None and not operands and action is None and text in CONFIG_SUBCOMMANDS:
            subcommand = text
            action = CONFIG_SUBCOMMANDS[text]
            if action == 'read':
                return None
            if action == 'edit':
                return 'git-gate', 'git config edit (an editor on the configuration)'
            i += 1
            continue
        operands.append(word)
        i += 1
    if action == 'section':
        if strict and any(isinstance(word, Word) and word.dynamic for word in operands[:2]):
            return UNREADABLE, 'git config with a section known only when it runs'
        sections = [str(word).split('.', 1)[0].strip().lower() for word in operands[:2]] or ['']
        if all(section in SAFE_SECTIONS for section in sections):
            return None
        return 'git-gate', 'a removed or renamed git configuration section (into or out of ' + sections[-1][:30] + ')'
    if not operands or (action is None and len(operands) < 2):
        return None  # `git config key` reads
    if strict and operands[0].dynamic:
        return UNREADABLE, 'git config with a key known only when it runs'
    if not config_key_allowed(operands[0]):
        key = str(operands[0])
        return 'git-gate', ('a change of core.hooksPath with git config' if HOOKS_KEY.fullmatch(key.strip())
                            else 'a change of ' + key[:60] + ' with git config')
    return None


# git's option grammar (git 2.53 `git <sub> -h`) for the subcommands that run hooks: short letters and long names
# that take a REQUIRED value (attached, or the next word) or an OPTIONAL value (attached only: `-Skey`,
# `--gpg-sign=key`). Every other option is a flag. `-n` means --no-verify only where NO_VERIFY_SHORT says so (for push
# it is --dry-run, for merge and rebase --no-stat, for cherry-pick and revert --no-commit).
GIT_GRAMMAR = {
    'commit': ('mFcCtU', 'Su', {'file', 'author', 'date', 'message', 'reedit-message', 'reuse-message', 'fixup',
                               'squash', 'trailer', 'template', 'cleanup', 'unified', 'inter-hunk-context',
                               'pathspec-from-file'}, {'gpg-sign', 'untracked-files'}),
    'push': ('o', '', {'repo', 'receive-pack', 'exec', 'recurse-submodules', 'push-option'},
             {'force-with-lease', 'signed'}),
    'merge': ('sXmF', 'S', {'cleanup', 'strategy', 'strategy-option', 'message', 'file', 'into-name'},
              {'log', 'gpg-sign'}),
    'am': ('Cp', 'S', {'quoted-cr', 'whitespace', 'directory', 'exclude', 'include', 'patch-format', 'resolvemsg',
                       'empty'}, {'show-current-patch', 'gpg-sign'}),
    'rebase': ('CsXx', 'Sr', {'onto', 'whitespace', 'strategy', 'strategy-option', 'exec', 'empty'},
               {'gpg-sign', 'rebase-merges'}),
    'cherry-pick': ('mX', 'S', {'cleanup', 'mainline', 'strategy', 'strategy-option', 'empty'}, {'gpg-sign'}),
    'revert': ('mX', 'S', {'cleanup', 'mainline', 'strategy', 'strategy-option'}, {'gpg-sign', 'reference'}),
}
NO_VERIFY_SHORT = frozenset({'commit', 'am'})


def git_no_verify(sub, rest, strict=True):
    """(kind, what) when `git <sub> <rest>` skips its hooks with --no-verify / -n (found by git's option grammar), or
    holds a word known only at run time where an option may be; else None."""
    short_required, short_optional, long_required, _long_optional = GIT_GRAMMAR[sub]
    j = 0
    while j < len(rest):
        arg = rest[j]
        text = str(arg)
        if strict and isinstance(arg, Word) and arg.dynamic and (text.startswith('-') or not text):
            return UNREADABLE, 'git ' + sub + ' with an argument known only when it runs'
        if text == '--':
            break
        if text.startswith('--'):
            name, equals, _value = text[2:].partition('=')
            if _no_verify_flag('--' + name):
                return 'git-gate', 'git ' + sub + ' --no-verify'
            if name in long_required and not equals:
                j += 2
                continue
            j += 1
            continue
        if text.startswith('-') and len(text) > 1:
            k = 1
            while k < len(text):
                letter = text[k]
                if letter == 'n' and sub in NO_VERIFY_SHORT:
                    return 'git-gate', 'git ' + sub + ' -n (no-verify)'
                if letter in short_optional:
                    break  # the rest of the word is its value
                if letter in short_required:
                    if k == len(text) - 1:
                        j += 1  # the value is the next word
                    break
                k += 1
        elif strict and isinstance(arg, Word) and arg.dynamic:
            return UNREADABLE, 'git ' + sub + ' with an argument known only when it runs'
        j += 1
    return None


def git_decision(args, assigns=(), strict=True):
    """(kind, what) when this git command (args after `git`) skips or replaces the publication gate ('git-gate') or
    cannot be read ('unreadable'), else None."""
    args = [arg if isinstance(arg, Word) else literal(arg) for arg in args]
    found = _git_gate_assignments(assigns)
    for word in assigns:
        name = str(word).split('=', 1)[0]
        if name in GIT_CONFIG_SOURCE_ENV:
            return 'git-gate', 'another git configuration or git program through ' + name
    path_change = None
    sub = None
    sub_index = len(args)
    i = 0
    while i < len(args):
        arg = args[i]
        text = str(arg)
        if strict and arg.dynamic:
            return UNREADABLE, 'git with an option known only when it runs'
        if text in ('-c', '--config-env'):
            value = args[i + 1] if i + 1 < len(args) else literal('')
            if strict and value.dynamic:
                return UNREADABLE, 'git -c with a value known only when it runs'
            key = str(value).split('=', 1)[0].strip()
            if not config_key_allowed(key):
                return 'git-gate', ('a hooks path override with git ' + text if HOOKS_KEY.fullmatch(key)
                                    else 'git ' + text + ' ' + key[:60])
            i += 2
            continue
        if text.startswith('--config-env=') or (text.startswith('-c') and len(text) > 2 and not text.startswith('--')):
            value = text.split('=', 1)[1] if text.startswith('--') else text[2:]
            key = value.split('=', 1)[0].strip()
            if not config_key_allowed(key):
                option = text.split('=', 1)[0] if text.startswith('--') else '-c'
                return 'git-gate', ('a hooks path override with git ' + option if HOOKS_KEY.fullmatch(key)
                                    else 'git ' + option + ' ' + key[:60])
            i += 1
            continue
        if text in ('--git-dir', '--work-tree'):
            path_change = path_change or 'a different git directory through ' + text
            i += 2
            continue
        if text.startswith(('--git-dir=', '--work-tree=')):
            path_change = path_change or 'a different git directory through ' + text.split('=', 1)[0]
            i += 1
            continue
        if text.startswith('--exec-path='):
            return 'git-gate', 'other git programs through --exec-path'
        if text in GIT_GLOBAL_VALUE_OPTIONS:
            i += 2
            continue
        if text.startswith('-'):
            i += 1
            continue
        sub, sub_index = text, i
        break
    rest = args[sub_index + 1:]
    if found and (sub is None or sub in GIT_PATH_SUBCOMMANDS or sub in GIT_HOOKLESS or 'hooks path' in found
                  or 'configuration' in found):
        return 'git-gate', found
    if sub is None:
        return None
    if sub in GIT_HOOKLESS:
        return 'git-gate', 'git ' + sub + ' (it skips the hooks)'
    if path_change and sub in GIT_PATH_SUBCOMMANDS:
        return 'git-gate', path_change
    if sub == 'config':
        return _git_config_decision(rest, strict)
    if sub in GIT_NO_VERIFY_SUBCOMMANDS:
        return git_no_verify(sub, rest, strict)
    return None


def git_gate_bypass(args, assigns=()):
    """A short description when this git command (args after `git`) skips or replaces the publication gate, else None."""
    decision = git_decision(args, assigns)
    return decision[1] if decision and decision[0] == 'git-gate' else None


def _repository(start):
    """(worktree top, git dir, common dir) for the repository containing `start`, or None."""
    here = os.path.abspath(start)
    for _ in range(64):
        dotgit = os.path.join(here, '.git')
        if os.path.isdir(dotgit):
            return here, dotgit, dotgit
        status, data = _read_file(dotgit, 4096) if os.path.isfile(dotgit) else ('missing', None)
        if status == 'ok':
            match = re.match(r'gitdir:\s*(.+)', data.decode('utf-8', 'replace').strip())
            if match:
                gitdir = match.group(1).strip()
                gitdir = gitdir if os.path.isabs(gitdir) else os.path.normpath(os.path.join(here, gitdir))
                common = gitdir
                status, common_data = _read_file(os.path.join(gitdir, 'commondir'), 4096)
                if status == 'ok':
                    value = common_data.decode('utf-8', 'replace').strip()
                    common = value if os.path.isabs(value) else os.path.normpath(os.path.join(gitdir, value))
                return here, gitdir, common
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent
    return None


class ConfigUnsure(GuardError):
    """A git configuration source the guard cannot read with certainty."""


MAX_INCLUDE_DEPTH = 10
CONFIG_ESCAPES = {'\\': '\\', '"': '"', 'n': '\n', 't': '\t', 'b': '\b'}


def parse_git_config(text):
    """[(name, value)] as git reads them (name lowercased `section.key` or `section.subsection.key`; a key with no `=`
    is True). Raises ConfigUnsure on anything git would reject or the guard does not model."""
    entries, section, i, n = [], None, 0, len(text)

    def value_at(j):
        out, spaces, quote, comment = [], 0, False, False
        while j < n:
            ch = text[j]
            j += 1
            if ch == '\n':
                if quote:
                    raise ConfigUnsure('a quoted git configuration value is not closed')
                return ''.join(out), j
            if comment:
                continue
            if ch in ' \t' and not quote:
                if out:
                    spaces += 1
                continue
            if not quote and ch in '#;':
                comment = True
                continue
            out.append(' ' * spaces)
            spaces = 0
            if ch == '\\':
                if j >= n:
                    raise ConfigUnsure('a git configuration value ends in a backslash')
                nxt = text[j]
                j += 1
                if nxt == '\n':
                    continue
                if nxt not in CONFIG_ESCAPES:
                    raise ConfigUnsure('an escape git rejects in a configuration value')
                out.append(CONFIG_ESCAPES[nxt])
                continue
            if ch == '"':
                quote = not quote
                continue
            out.append(ch)
        if quote:
            raise ConfigUnsure('a quoted git configuration value is not closed')
        return ''.join(out), j

    while i < n:
        ch = text[i]
        if ch in ' \t\r\n':
            i += 1
            continue
        if ch in '#;':
            end = text.find('\n', i)
            i = n if end < 0 else end + 1
            continue
        if ch == '[':
            header = re.match(r'\[[ \t]*([A-Za-z0-9.-]+)(?:[ \t]+"((?:[^"\\\n]|\\.)*)")?[ \t]*\]', text[i:])
            if not header:
                raise ConfigUnsure('a git configuration section header the guard does not read')
            name = header.group(1).lower()
            if header.group(2) is not None:
                name += '.' + re.sub(r'\\(.)', r'\1', header.group(2))
            elif '.' in name:
                head, _dot, sub = name.partition('.')
                name = head + '.' + sub
            section = name
            i += header.end()
            continue
        key = re.match(r'([A-Za-z][A-Za-z0-9-]*)[ \t]*', text[i:])
        if not key or section is None:
            raise ConfigUnsure('a git configuration line the guard does not read')
        name = section + '.' + key.group(1).lower()
        i += key.end()
        if i >= n or text[i] in '\r\n':
            entries.append((name, True))
            continue
        if text[i] in '#;':
            entries.append((name, True))
            end = text.find('\n', i)
            i = n if end < 0 else end + 1
            continue
        if text[i] != '=':
            raise ConfigUnsure('a git configuration line the guard does not read')
        value, i = value_at(i + 1)
        entries.append((name, value))
    return entries


def _expand_config_path(value, base_dir, home):
    """A path value as git expands it (`~/` is the home folder; relative to `base_dir`), or ConfigUnsure."""
    if not isinstance(value, str) or not value:
        raise ConfigUnsure('a git configuration path the guard cannot resolve')
    if value.startswith('~'):
        if value == '~' or value.startswith('~/'):
            value = home + value[1:]
        else:
            raise ConfigUnsure('a git configuration path in another user\'s home')
    if '%(prefix)' in value or '$' in value:
        raise ConfigUnsure('a git configuration path the guard cannot resolve')
    return value if os.path.isabs(value) or base_dir is None else os.path.join(base_dir, value)


class GitConfiguration:
    """Every configuration file git reads (system, global, XDG, repository, worktree and their includes), the
    `core.hooksPath` values and aliases in them, and whether all of it was read with certainty."""

    def __init__(self, home):
        self.home = home
        self.files = []  # every source and include target (existing or not)
        self.hooks_paths = []  # (value, base folder of a relative value or None for "the repository top")
        self.aliases = {}
        self.unsure = None

    def read(self, path, *, relative_hooks_base=None, depth=0):
        path = os.path.normpath(path)
        if path in self.files:
            return
        self.files.append(path)
        if depth > MAX_INCLUDE_DEPTH:
            self.unsure = self.unsure or 'git configuration includes nested too deeply'
            return
        status, data = _read_file(path, MAX_CONFIG_BYTES)
        if status == 'missing':
            return
        if status != 'ok':
            self.unsure = self.unsure or 'a git configuration file the guard cannot read'
            return
        try:
            entries = parse_git_config(data.decode('utf-8'))
        except (ConfigUnsure, UnicodeDecodeError) as exc:
            self.unsure = self.unsure or (str(exc) if isinstance(exc, ConfigUnsure) else
                                          'a git configuration file that is not UTF-8')
            return
        for name, value in entries:
            if name == 'core.hookspath':
                self.hooks_paths.append((value, relative_hooks_base))
            elif name.startswith('alias.') and name.count('.') == 1:
                self.aliases[name.split('.', 1)[1]] = value
            elif name.endswith('.path') and (name == 'include.path' or name.startswith('includeif.')):
                try:
                    target = _expand_config_path(value, os.path.dirname(path), self.home)
                except ConfigUnsure as exc:
                    self.unsure = self.unsure or str(exc)
                    continue
                self.read(target, relative_hooks_base=relative_hooks_base, depth=depth + 1)


SYSTEM_CONFIGS = ('/etc/gitconfig', '/opt/homebrew/etc/gitconfig', '/usr/local/etc/gitconfig',
                  '/Library/Developer/CommandLineTools/usr/share/git-core/gitconfig',
                  '/Applications/Xcode.app/Contents/Developer/usr/share/git-core/gitconfig')


def git_configuration(cwds, environ=None):
    """(GitConfiguration of every source git reads in these folders, [(top, git dir, common dir)])."""
    environ = os.environ if environ is None else environ
    home = environ.get('HOME') or os.path.expanduser('~')
    config = GitConfiguration(home)
    system = [environ['GIT_CONFIG_SYSTEM']] if environ.get('GIT_CONFIG_SYSTEM') else list(SYSTEM_CONFIGS)
    xdg = os.path.join(environ.get('XDG_CONFIG_HOME') or os.path.join(home, '.config'), 'git', 'config')
    global_ = [environ['GIT_CONFIG_GLOBAL']] if environ.get('GIT_CONFIG_GLOBAL') else [xdg, os.path.join(home,
                                                                                                         '.gitconfig')]
    for path in [*system, *global_, xdg, os.path.join(home, '.gitconfig')]:
        config.read(path)
    repositories = []
    for cwd in cwds:
        if not cwd:
            continue
        repository = _repository(cwd)
        if repository is None or repository in repositories:
            continue
        repositories.append(repository)
        _top, gitdir, common = repository
        for path in (os.path.join(common, 'config'), os.path.join(gitdir, 'config.worktree'),
                     os.path.join(common, 'config.worktree')):
            config.read(path)
    return config, repositories


def git_protected_paths(cwds, environ=None):
    """([path], unsure): what the publication gate depends on (each a tree: the path and everything below it): every
    configuration source and include target, each repository's hooks folders and every configured hooks folder;
    unsure is a reason when git's configuration could not be read with certainty, else None."""
    config, repositories = git_configuration(cwds, environ)
    paths = list(config.files)
    for top, gitdir, common in repositories:
        paths += [os.path.join(gitdir, 'hooks'), os.path.join(common, 'hooks')]
    unsure = config.unsure
    for value, _base in config.hooks_paths:
        try:
            expanded = _expand_config_path(value, None, config.home)
        except ConfigUnsure as exc:
            unsure = unsure or str(exc)
            continue
        if os.path.isabs(expanded):
            paths.append(os.path.normpath(expanded))
            continue
        for top, _gitdir, _common in repositories:
            paths.append(os.path.normpath(os.path.join(top, expanded)))
    unique = []
    for path in paths:
        for form in (path, os.path.realpath(path)):
            if form not in unique:
                unique.append(form)
    return unique, unsure


def _inside(path, root):
    return path == root or path.startswith(root.rstrip('/') + '/')


def _pattern_matches(component, pattern):
    """A shell pattern against one name, with the shell's dot-file rule (`*` does not match `.git`)."""
    import fnmatch
    if component.startswith('.') and not pattern.startswith('.'):
        return False
    return fnmatch.fnmatchcase(component, pattern)


def _affects(path, root, how, pattern=None):
    """Whether changing `path` ('write': the path itself; 'delete': it and everything below it) reaches `root`.
    With a pattern, `path` is the folder the pattern's files are in."""
    if pattern is not None:
        if _inside(path, root) and path != root:
            return True
        if not _inside(root, path):
            return False
        component = root[len(path.rstrip('/')) + 1:].split('/', 1)[0] if path != root else ''
        return path == root or _pattern_matches(component, pattern)
    return _inside(path, root) or (how == 'delete' and (_inside(root, path) or path == '/'))


class _Unresolved(Exception):
    """A path the kernel's lookup cannot be modelled for (a symlink loop or a folder that cannot be searched)."""


MAX_SYMLINKS = 40


def _resolve_path(raw, budget=None):
    """(the path the kernel reaches for absolute `raw`, uncertain): each component is looked up in order and a symlink
    is followed before a later '..' applies (the kernel's order, unlike normpath). Components that do not exist are
    kept as written; uncertain is True when '..' follows one of them (the folder may be made, even as a link, before
    the change runs). Raises _Unresolved for a loop or a folder that cannot be searched."""
    budget = [MAX_SYMLINKS] if budget is None else budget
    queue = raw.split('/')
    current, missing, uncertain = '/', False, False
    while queue:
        part = queue.pop(0)
        if part in ('', '.'):
            continue
        if part == '..':
            uncertain = uncertain or missing
            current = os.path.dirname(current) if current != '/' else '/'
            continue
        candidate = os.path.join(current, part)
        if missing:
            current = candidate
            continue
        try:
            info = os.lstat(candidate)
        except (FileNotFoundError, NotADirectoryError):
            missing, current = True, candidate
            continue
        except (OSError, ValueError):
            raise _Unresolved() from None
        if stat.S_ISLNK(info.st_mode):
            budget[0] -= 1
            if budget[0] < 0:
                raise _Unresolved()
            try:
                link = os.readlink(candidate)
            except (OSError, ValueError):
                raise _Unresolved() from None
            if link.startswith('/'):
                current = '/'
            queue = link.split('/') + queue
            continue
        current = candidate
    return current, uncertain


def _path_forms(raw):
    """({lexical form, the link itself, the fully resolved path}, None) for an absolute path a call changes, or
    (None, why) when it cannot be resolved with certainty."""
    lexical = os.path.normpath(raw)
    try:
        full, uncertain = _resolve_path(raw)
        head, tail = os.path.split(raw.rstrip('/') or '/')
        if tail in ('', '.', '..'):
            itself = full
        else:
            parent, uncertain_parent = _resolve_path(head)
            itself = os.path.join(parent, tail)
            uncertain = uncertain or uncertain_parent
    except _Unresolved:
        return None, 'a file it changes cannot be resolved (a symlink loop or a folder the guard cannot search)'
    if uncertain:
        return None, "a file it changes is reached through '..' after a folder that does not exist yet"
    return {lexical, os.path.normpath(full), os.path.normpath(itself)}, None


def _git_component(path):
    """True when a path is a repository's hooks folder (or below it) or its configuration file."""
    parts = path.split('/')
    for index, part in enumerate(parts):
        if part != '.git':
            continue
        after = parts[index + 1:]
        if after[:1] == ['hooks'] or after in (['config'], ['config.worktree']):
            return True
        if after[:1] == ['worktrees'] and len(after) >= 3 and (after[2] == 'hooks' or after[2:] == ['config.worktree']):
            return True
    return False


SETTINGS_NAMES = ('settings.json', 'settings.local.json')


def _claude_settings(path):
    parts = path.rstrip('/').split('/')
    return len(parts) >= 2 and parts[-2] == '.claude' and parts[-1] in SETTINGS_NAMES


MAX_HOOK_RECORDS = 64
INSTALLED_MARKER = 'enforce.installed'


def recorded_projects(state_dir):
    """The project folders the installer recorded guard hooks for (`<state>/hooks-*.json`), at most MAX_HOOK_RECORDS."""
    projects = []
    try:
        names = sorted(name for name in os.listdir(state_dir) if name.startswith('hooks-') and name.endswith('.json'))
    except (OSError, ValueError, TypeError):
        return projects
    for name in names[:MAX_HOOK_RECORDS]:
        status, data = _read_file(os.path.join(state_dir, name), 65536)
        if status != 'ok':
            continue
        try:
            record = json.loads(data)
        except (ValueError, RecursionError, UnicodeDecodeError):
            continue
        project = record.get('project') if isinstance(record, dict) else None
        if isinstance(project, str) and os.path.isabs(project):
            projects.append(os.path.normpath(project))
    return projects


# What `find ... -delete` predicates the guard models: tests that only narrow by name or path (with their value), and
# tests and actions that never widen what is deleted. Anything else (-o, !, parentheses, -regex, -exec ...) is not
# modelled, and the whole start folder counts as deleted.
FIND_NAME_TESTS = {'-name': False, '-iname': True, '-path': False, '-ipath': True, '-wholename': False,
                   '-iwholename': True}
FIND_VALUE_TESTS = frozenset({'-type', '-maxdepth', '-mindepth', '-mtime', '-mmin', '-atime', '-amin', '-ctime',
                              '-cmin', '-newer', '-size', '-user', '-group', '-perm', '-links', '-uid', '-gid',
                              '-xtype', '-fstype', '-inum'})
FIND_FLAG_TESTS = frozenset({'-empty', '-print', '-print0', '-delete', '-depth', '-xdev', '-mount', '-a', '-and',
                             '-true', '-readable', '-writable', '-executable', '-nouser', '-nogroup', '-follow',
                             '-ls', '-quit'})
MAX_FIND_ENTRIES = 512


def find_predicates(texts):
    """[(kind, pattern, ignore case)] when a find expression is a plain conjunction with at least one name or path
    test the guard models, else None."""
    predicates, k = [], 0
    while k < len(texts):
        token = texts[k]
        if token in FIND_NAME_TESTS:
            if k + 1 >= len(texts):
                return None
            predicates.append((token.lstrip('-').lstrip('i'), texts[k + 1], FIND_NAME_TESTS[token]))
            k += 2
        elif token in FIND_VALUE_TESTS:
            k += 2
        elif token in FIND_FLAG_TESTS:
            k += 1
        else:
            return None
    return predicates or None


def _find_match(candidate, start_text, start, predicates):
    import fnmatch
    shown = start_text.rstrip('/') + candidate[len(start.rstrip('/')):] if candidate != start else start_text
    for kind, pattern, fold in predicates:
        subject = os.path.basename(candidate.rstrip('/')) if kind == 'name' else shown
        if fold:
            subject, pattern = subject.lower(), pattern.lower()
        if not fnmatch.fnmatchcase(subject, pattern):
            return False
    return True


def _find_can_delete(root, start, start_text, predicates):
    """Whether `find <start> <predicates> -delete` can delete `root` or a file below it."""
    if not (_inside(root, start) or _inside(start, root)):
        return False
    candidates = [root] if _inside(root, start) else [start]
    base = root if _inside(root, start) else start
    if os.path.isdir(base) and not os.path.islink(base):
        count = 0
        for folder, dirs, files in os.walk(base):
            for name in dirs + files:
                count += 1
                if count > MAX_FIND_ENTRIES:
                    return True  # too many to check: counted as deletable (fail closed)
                candidates.append(os.path.join(folder, name))
    return any(_find_match(candidate, start_text, start, predicates) for candidate in candidates)


class Decision:
    """What one tool call would do that the guard decides on."""

    def __init__(self, cwd):
        self.cwd = cwd
        self.found = []  # (kind, what)
        self.protected = None  # 'protected_path' | 'owner_tool'
        self.reason_key = None  # which REASONS text explains `protected`
        self.scripts = 0  # scripts read (or not readable) for this call: a launch through one is never granted
        self.leaves = 0
        self.substitutions = 0
        self.pipes = 0
        self.dir_changes = 0
        self.repeating = 0
        self.dynamic_launch = 0
        self.missing = []
        self.write_redirects = 0

    def grant_problem(self):
        """Why this call cannot be one granted launch, or None."""
        if len(self.found) != 1 or self.found[0][0] == UNREADABLE:
            return 'more than one launch, or one the guard cannot read'
        if self.scripts:
            return 'a launch reached through a script'
        if self.leaves > 1 or self.pipes or self.substitutions:
            return 'other commands, a pipe or a substitution in the same call'
        if self.repeating:
            return 'a command that repeats (xargs, find, watch, parallel or a loop)'
        if self.dir_changes:
            return 'a change of directory'
        if self.dynamic_launch:
            return 'a value known only when it runs'
        return None


class _Analysis:
    def __init__(self, cwd, depth, root_text='', *, state_roots=(), decision=None):
        self.decision = decision or Decision(cwd)
        self.cwds = [cwd]
        self.depth = depth
        self.root_text = root_text
        self.state_roots = tuple(state_roots)
        self.scope = {}
        self.aliases = {}
        self.assigned = []  # every NAME=value word of the call (the environment a later git command may see)
        self.contexts = [root_text]
        self.positional = None  # a script's arguments ($1.., $@) when it is read for a call that gives them, else unknown
        self._git_paths = None
        self._git_config = None
        self._settings = None

    @property
    def found(self):
        return self.decision.found

    # --- refusals ---------------------------------------------------------------------------------------------------
    def unreadable(self, what):
        self.decision.found.append((UNREADABLE, what))

    def protect(self, code, reason_key=None):
        if self.decision.protected is None or code == 'owner_tool':
            self.decision.protected = code
        key = reason_key or code
        if self.decision.reason_key in (None, 'protected_settings') or code == 'owner_tool':
            self.decision.reason_key = key

    # --- values -----------------------------------------------------------------------------------------------------
    def lookup(self, name):
        if name in POSITIONAL_NAMES:
            if self.positional is None:
                return None
            if name in ('@', '*'):
                return [' '.join(self.positional)]
            index = int(name)
            if index == 0:
                return None
            return [self.positional[index - 1] if index <= len(self.positional) else '']
        if name in self.scope:
            return self.scope[name]
        if name == 'PWD':
            return None if None in self.cwds else list(self.cwds)
        if name in ENV_KNOWN and name in os.environ:
            return [os.environ[name]]
        return None

    def resolve(self, word):
        """Every text the word can have when it runs, or None when that is unknown."""
        if not isinstance(word, Word):
            return [str(word)]
        results = ['']
        for kind, text, extra in word.parts:
            if kind == 'lit':
                values = [text]
            elif kind == 'tilde':
                expanded = os.path.expanduser(text)
                if expanded == text:
                    return None
                values = [expanded]
            elif kind == 'var':
                name, quoted = extra
                values = self.lookup(name)
                if values is None:
                    return None
                if not quoted and any(re.search(r'[\s*?\[]', value) for value in values):
                    return None  # split or expanded again by the shell
            else:
                return None
            results = [head + value for head in results for value in values]
            if len(results) > MAX_CANDIDATES:
                return None
        return results

    def expand_arguments(self, words):
        """Words with a whole-word "$@" (or $@ / $*) replaced by the script's own arguments when they are known."""
        if self.positional is None:
            return list(words)
        expanded = []
        for word in words:
            parts = getattr(word, 'parts', ())
            if len(parts) == 1 and parts[0][0] == 'var' and parts[0][2][0] in ('@', '*') and (
                    parts[0][2][1] or parts[0][2][0] == '@'):
                expanded.extend(literal(value) for value in self.positional)
                continue
            expanded.append(word)
        return expanded

    def assign(self, word, definite):
        name, value, append = word.assignment()
        values = self.resolve(value)
        if append:
            prior = self.lookup(name)
            values = None if prior is None or values is None else [p + v for p in prior for v in values]
        if definite and not append:
            self.scope[name] = values
            return
        prior = self.lookup(name)
        if prior is None or values is None:
            self.scope[name] = None
        else:
            merged = list(dict.fromkeys(prior + values))
            self.scope[name] = merged if len(merged) <= MAX_CANDIDATES else None

    def forget(self, name):
        if isinstance(name, str) and NAME.fullmatch(name):
            self.scope[name] = None

    # --- paths ------------------------------------------------------------------------------------------------------
    def paths(self, word, raw=False):
        """(absolute paths the word can name, is a pattern), or (None, False) when it cannot be resolved. raw keeps
        '..' as written (a change resolves it after symlinks, see _path_forms); otherwise the lexical form."""
        is_glob = isinstance(word, Word) and word.glob
        if is_glob:
            prefix_parts = []
            for kind, text, extra in word.parts:
                if kind == 'glob':
                    break
                prefix_parts.append((kind, text, extra))
            prefix = Word(''.join(text for _k, text, _e in prefix_parts), prefix_parts)
            values = self.resolve(prefix)
            values = None if values is None else [value.rsplit('/', 1)[0] if '/' in value else '' for value in values]
        else:
            values = self.resolve(word)
        if values is None:
            return None, False
        form = (lambda path: path) if raw else os.path.normpath
        result = []
        for value in values:
            if os.path.isabs(value):
                result.append(form(value))
                continue
            for cwd in self.cwds:
                if cwd is None:
                    return None, False
                result.append(form(os.path.join(cwd, value) if value else cwd))
        return result, is_glob

    def git_paths(self):
        if self._git_paths is None:
            self._git_paths = git_protected_paths([cwd for cwd in self.cwds if cwd])
        return self._git_paths[0]

    def git_unsure(self):
        self.git_paths()
        return self._git_paths[1]

    def git_config(self):
        if self._git_config is None:
            self._git_config = git_configuration([cwd for cwd in self.cwds if cwd])[0]
        return self._git_config

    def settings_paths(self):
        """The Claude settings files whose hooks the guard lives in: this call's project (repository top or folder),
        every project the installer recorded, and the user's own settings."""
        if self._settings is None:
            tops = []
            for cwd in self.cwds:
                if cwd:
                    repository = _repository(cwd)
                    tops.append(repository[0] if repository else cwd)
            for root in self.state_roots[:1]:
                tops += recorded_projects(root)
            home = os.environ.get('HOME')
            paths = [os.path.join(home, '.claude', 'settings.json')] if home else []
            for top in dict.fromkeys(tops):
                paths += [os.path.join(top, '.claude', name) for name in SETTINGS_NAMES]
            unique = []
            for path in paths:
                for form in (os.path.normpath(path), os.path.realpath(path)):
                    if form not in unique:
                        unique.append(form)
            self._settings = unique
        return self._settings

    def protected_roots(self):
        """[(path, what)] every protected file or folder: the owner state ('state'), the Claude settings
        ('settings') and what the publication gate depends on ('gate')."""
        return ([(root, 'state') for root in self.state_roots] + [(path, 'settings') for path in self.settings_paths()]
                + [(path, 'gate') for path in self.git_paths()])

    def mention(self, word):
        """The call names a path inside the enforcement state (any use, even a read)."""
        if not self.state_roots:
            return
        text = str(word)
        for root in self.state_roots:
            if root in text:
                self.protect('protected_path')
                return
        candidates = [word]
        if text.startswith('-') and '=' in text and isinstance(word, Word):
            candidates.append(word.tail(text.index('=') + 1))
        for candidate in candidates:
            paths, _glob = self.paths(candidate)
            for path in paths or ():
                if any(_inside(path, root) for root in self.state_roots):
                    self.protect('protected_path')
                    return

    def hit(self, what):
        if what == 'state':
            self.protect('protected_path')
        elif what == 'settings':
            self.protect('protected_path', 'protected_settings')
        else:
            self.found.append(('git-gate', 'a change to the git hooks or configuration'))

    def target(self, word, how, strict, *, skip_git=False):
        """A file the call changes: 'delete' (it and everything below it) or 'write' (the path itself)."""
        paths, is_glob = self.paths(word, raw=True)
        if paths is None:
            if strict:
                self.unreadable('a file it changes is known only when it runs')
            return
        pattern = None
        if is_glob:
            how = 'delete'
            text = str(word)
            cut = text.rfind('/', 0, next((k for k, ch in enumerate(text) if ch in '*?[{'), len(text))) + 1
            pattern = text[cut:].split('/', 1)[0] or '*'
        if not skip_git and self.git_unsure():
            self.unreadable('it changes files while git configuration cannot be read with certainty ('
                            + self.git_unsure() + ')')
        for raw in paths:
            forms, problem = _path_forms(raw)
            if forms is None:
                self.unreadable(problem)
                continue
            hits = set()
            for form in forms:
                for root, what in self.protected_roots():
                    if what == 'gate' and skip_git:
                        continue
                    if _affects(form, root, how, pattern):
                        hits.add(what)
                if pattern is None and (_claude_settings(form) or (how == 'delete' and _base(form) == '.claude')):
                    hits.add('settings')
                if pattern is None and not skip_git and _git_component(form):
                    hits.add('gate')
            for what in sorted(hits):
                self.hit(what)
            if 'gate' in hits:
                return

    def link_targets(self, sources, destination, strict, symbolic):
        """A link made (or a symlink moved into place) that points at a protected path or a folder above one."""
        for source in sources:
            values = self.resolve(source)
            if values is None:
                if strict:
                    self.unreadable('a link target known only when it runs')
                continue
            bases = list(self.cwds)
            if symbolic and destination is not None:
                destination_paths, _glob = self.paths(destination)
                bases += [os.path.dirname(path) for path in destination_paths or ()]
            for value in values:
                raws = [value] if os.path.isabs(value) else [os.path.join(folder, value) for folder in bases if folder]
                for raw in raws:
                    try:
                        pointed, _uncertain = _resolve_path(raw)
                    except _Unresolved:
                        self.unreadable('a link target the guard cannot resolve')
                        continue
                    for form in {os.path.normpath(raw), os.path.normpath(pointed)}:
                        for root, what in self.protected_roots():
                            if _inside(form, root) or _inside(root, form):
                                self.hit(what)
                                break

    def copy_targets(self, operands, strict, moves=False):
        if not operands:
            return
        destination = operands[-1]
        sources = operands[:-1]
        if moves:
            for source in sources:
                self.target(source, 'delete', strict)
                for path in self.paths(source, raw=True)[0] or ():
                    if os.path.islink(path):
                        self.link_targets([literal(os.readlink(path))], literal(path), strict, True)
        self.target(destination, 'write', strict)
        destination_values = self.resolve(destination)
        for source in sources:
            source_values = self.resolve(source)
            if source_values is None or destination_values is None:
                continue
            for src in source_values:
                for dst in destination_values:
                    name = src.rstrip('/').rsplit('/', 1)[-1] if not src.endswith('/') and src not in ('.', '..') else ''
                    joined = literal(dst.rstrip('/') + '/' + name if name else dst)
                    self.target(joined, 'delete', strict)

    # --- shell text -------------------------------------------------------------------------------------------------
    def text(self, text, depth=None, strict=True, subshell=False):
        depth = self.depth if depth is None else depth
        if depth > MAX_DEPTH:
            raise Unparseable('nested too deeply')
        commands, substitutions = parse_shell(text)
        if strict:
            self.decision.substitutions += len(substitutions)
        self.contexts.append(text)
        try:
            self._commands(commands, depth, strict, subshell)
        finally:
            self.contexts.pop()

    def _commands(self, commands, depth, strict, subshell):
        keywords = 0
        case_stack = []  # per open `case`: whether a pattern is expected next
        for command in commands:
            first = str(command.words[0]) if command.words else ''
            if case_stack and case_stack[-1] and first != 'esac':
                case_stack[-1] = command.op_after not in (')',)
                if command.op_after in ('|', ')'):
                    continue
            for body in command.subs:
                self.text(body, depth + 1, strict, subshell=True)
            if first in CLOSERS:
                keywords = max(0, keywords - 1)
                if first == 'esac' and case_stack:
                    case_stack.pop()
            definite = (not subshell and keywords == 0 and command.paren == 0
                        and command.op_before in (None, ';', '\n') and command.op_after in (None, ';', '\n'))
            if strict and command.pipe_from is not None:
                self.decision.pipes += 1
            self.command(command.words, depth, command=command, strict=strict, definite=definite)
            if first in OPENERS:
                keywords += 1
                if first in ('for', 'while', 'until', 'select'):
                    self.decision.repeating += 1 if strict else 0
                if first == 'case':
                    words = [str(word) for word in command.words]
                    after = words[words.index('in') + 1:] if 'in' in words else []
                    case_stack.append(not after or command.op_after != ')')
            if command.op_after in (';;', ';&', ';;&') and case_stack:
                case_stack[-1] = True

    def _redirects(self, command, strict):
        for op, word in command.redirects:
            self.mention(word)
            if op in FD_OPS and re.fullmatch(r'[0-9]+-?|-', str(word)):
                continue
            if op in WRITE_OPS:
                if strict:
                    self.decision.write_redirects += 1
                self.target(word, 'write', strict)

    def command(self, words, depth, command=None, strict=True, definite=False):
        words = self.expand_arguments(words)
        if command is not None:
            self._redirects(command, strict)
        for word in words:
            self.mention(word)
        if not words:
            return
        first = str(words[0])
        if first in ('[[', 'case'):
            return
        if first in ('for', 'select') and len(words) > 1:
            self.forget(str(words[1]))
            return
        env = []
        while words and (words[0].assignment() is not None or str(words[0]) in RESERVED):
            if str(words[0]) not in RESERVED:
                env.append(words[0])
            words.pop(0)
        self.assigned.extend(env)
        if not words:
            for word in env:
                self.assign(word, definite)
            return
        for word in env:
            name, value, _append = word.assignment()
            if name in EXEC_ENV:
                self.code(value, depth, strict, 'a command in ' + name + ' known only when it runs')
        if strict:
            self.decision.leaves += 1
        args = words[1:]
        expanded = set()
        for _round in range(MAX_WRAPPERS):
            first = words[0]
            if first.dynamic:
                values = self.resolve(first)
                if values is None:
                    if strict:
                        self.unreadable('a program name known only when it runs')
                        return
                    if any(kind == 'var' and extra[0] in POSITIONAL_NAMES for kind, _text, extra in first.parts):
                        self.unreadable('a script runs a program named by arguments known only when it runs')
                        return
                    name = str(first)
                    context = self.contexts[-1] if self.contexts else ''
                    if re.search(r'(?<![\w-])codex(?![\w-])', name + ' ' + context) and _codex_launch(args) \
                            and any(arg in CODEX_LAUNCH_WORDS for arg in args):
                        self.found.append(('codex-launch', 'codex through a dynamic command'))
                    elif re.search(r'(?<![\w-])claude(?![\w-])', name + ' ' + context) and any(
                            arg in CLAUDE_PRINT for arg in args):
                        self.found.append(('claude-launch', 'claude through a dynamic command'))
                    elif TEXT_LAUNCH.search(context):
                        self.found.append(('inline-code', 'a run-time command in text that starts an agent'))
                    return
                if len(values) > 1:
                    for value in values:
                        self.command([literal(value), *args], depth, strict=strict)
                    if strict:
                        self.decision.leaves -= 1
                    return
                words = [literal(values[0]), *args]
            word0 = str(words[0])
            if word0.startswith('=') and len(word0) > 1:  # zsh `=name` is the program's path
                words = [literal(word0[1:]), *words[1:]]
                word0 = word0[1:]
            if word0 in self.aliases and word0 not in expanded:
                expanded.add(word0)
                value = self.aliases[word0]
                if value is None:
                    if strict:
                        self.unreadable('an alias known only when it runs')
                    return
                alias_commands, _subs = parse_shell(value)
                alias_words = alias_commands[0].words if alias_commands else []
                words = [*alias_words, *words[1:]]
                if not words:
                    return
                continue
            name = _base(word0) if not re.search(r'\s', word0) else word0
            args = words[1:]
            if name in WRAPPER_SPECS or name in ('script', 'su', 'runuser', 'parallel'):
                next_words = self.wrapper(name, args, depth, command, strict)
                if next_words is None:
                    return
                words = next_words
                if not words:
                    return
                continue
            if name in PACKAGE_RUNNERS or (name in ('pnpm', 'yarn') and args[:1] == ['dlx']) or (
                    name == 'npm' and args[:1] in (['exec'], ['x'])):
                if name in ('pnpm', 'yarn', 'npm'):
                    args = args[1:]
                package = None
                j = 0
                while j < len(args):
                    arg = args[j]
                    if arg in ('-p', '--package') and j + 1 < len(args):
                        package = str(args[j + 1])
                        j += 2
                        continue
                    if arg.startswith('--package='):
                        package = arg.split('=', 1)[1]
                        j += 1
                        continue
                    if arg == '--':
                        j += 1
                        break
                    if arg.startswith('-'):
                        j += 1
                        continue
                    break
                rest = args[j:]
                spec = package or (str(rest[0]) if rest else '')
                if strict and any(isinstance(arg, Word) and arg.dynamic for arg in args[:j + 1]):
                    self.unreadable('a package runner with a package known only when it runs')
                    return
                if package is None:
                    rest = rest[1:]
                elif rest:
                    rest = rest[1:] if _base(rest[0]) in ('codex', 'claude') else rest
                if CODEX_PACKAGES.match(spec):
                    if _codex_launch(rest):
                        self.found.append(('codex-launch', 'codex through ' + name))
                    return
                if CLAUDE_PACKAGES.match(spec):
                    if _claude_launch(rest):
                        self.found.append(('claude-launch', 'claude through ' + name))
                    return
                if spec:
                    words = [literal(spec), *rest]
                    continue
                return
            if name in ('node', 'bun', 'deno', 'nodejs') or re.fullmatch(r'node[0-9]*', name):
                inline = INLINE_FLAGS['node'] if name != 'deno' else INLINE_FLAGS['deno']
                start = _skip_options(args, {'-r', '--require', '--import', '--loader', '-C', *inline})
                for k, arg in enumerate(args[:start]):
                    if arg in inline and k + 1 < len(args):
                        self.inline(args[k + 1], name, strict)
                        return
                if start < len(args):
                    script = str(args[start])
                    if 'claude-code' in script or _base(script) in ('claude', 'claude.js'):
                        if _claude_launch(args[start + 1:]):
                            self.found.append(('claude-launch', 'claude through ' + name))
                        return
                    if '@openai/codex' in script or _base(script) in ('codex', 'codex.js'):
                        if _codex_launch(args[start + 1:]):
                            self.found.append(('codex-launch', 'codex through ' + name))
                        return
                    self.owner_words(name, words, strict)
                    return
                if command is not None:
                    self.fed(command, name, depth, strict)
                return
            if name in SHELLS:
                self.shell(args, depth, command, strict)
                return
            if name == 'git':
                self.git(args, env, depth, strict)
                return
            if name in ('export', 'declare', 'typeset', 'readonly', 'local'):
                for arg in args:
                    if arg.assignment() is not None:
                        self.assigned.append(arg)
                        self.assign(arg, definite)
                what = _git_gate_assignments([str(arg) for arg in args if not str(arg).startswith('-')])
                if what:
                    self.found.append(('git-gate', what))
                return
            if name in ('unset',):
                for arg in args:
                    self.forget(str(arg))
                return
            if name == 'shift':
                count = str(args[0]) if args else '1'
                if self.positional is not None:
                    self.positional = self.positional[int(count):] if count.isdigit() else None
                return
            if name == 'set' and args and (str(args[0]) == '--' or not str(args[0]).startswith(('-', '+'))):
                self.positional = None
                return
            if name in ('read', 'mapfile', 'readarray', 'getopts'):
                for arg in args:
                    self.forget(str(arg))
                return
            if name == 'printf' and '-v' in args:
                index = args.index('-v')
                if index + 1 < len(args):
                    self.forget(str(args[index + 1]))
                return
            if name in ('cd', 'pushd', 'popd', 'chdir'):
                self.change_directory(name, args, strict)
                return
            if name == 'alias':
                for arg in args:
                    text = str(arg)
                    if '=' in text and not text.startswith('-'):
                        alias, _eq, _value = text.partition('=')
                        values = self.resolve(arg.tail(len(alias) + 1))
                        self.aliases[alias] = values[0] if values and len(values) == 1 else None
                        self.code(arg.tail(len(alias) + 1), depth, strict, 'an alias known only when it runs')
                return
            if name == 'trap':
                if args and not str(args[0]).startswith('-'):
                    self.code(args[0], depth, strict, 'a trap command known only when it runs')
                return
            if name == 'eval':
                if not args:
                    return
                if strict:
                    self.decision.leaves -= 1
                values = [self.resolve(arg) for arg in args]
                if any(value is None for value in values):
                    if strict:
                        self.unreadable('code run by eval known only when it runs')
                        return
                    self.text(' '.join(str(arg) for arg in args), depth + 1, strict)
                    return
                texts = ['']
                for value in values:
                    texts = [(head + ' ' + item).strip() for head in texts for item in value][:MAX_CANDIDATES]
                for text in texts:
                    self.text(text, depth + 1, strict)
                return
            if name in ('source', '.'):
                if args:
                    self.script(args[0], depth, strict=strict, command=command, args=args[1:])
                return
            if name == 'find':
                self.find(args, depth, strict)
                return
            if name == 'ssh':
                self.ssh(args, depth, strict)
                return
            if name in ('tmux', 'screen'):
                self.multiplexer(name, args, depth, strict)
                return
            if name in ('at', 'batch'):
                file_index = next((k for k, arg in enumerate(args) if arg == '-f'), None)
                if file_index is not None and file_index + 1 < len(args):
                    self.script(args[file_index + 1], depth, strict=strict)
                elif command is not None:
                    self.fed(command, 'a shell', depth, strict)
                return
            family = _interpreter_family(name)
            if family is not None:
                flags = INLINE_FLAGS[family]
                for k, arg in enumerate(args):
                    if arg in flags and k + 1 < len(args):
                        self.inline(args[k + 1], name, strict)
                        self.perl_targets(family, args, k, strict)
                        return
                    if family == 'python' and arg.startswith('-') and not arg.startswith('--') and arg.endswith('c') \
                            and k + 1 < len(args):
                        self.inline(args[k + 1], name, strict)
                        return
                operands = [arg for arg in args if not arg.startswith('-')]
                if operands:
                    self.owner_words(name, words, strict)
                elif command is not None:
                    self.fed(command, name, depth, strict)
                return
            if CODEX_NAME.match(name):
                self.provider('codex', args, strict)
                return
            if CLAUDE_NAME.match(name):
                self.provider('claude', args, strict)
                return
            self.writes(name, args, strict)
            self.owner_words(name, words, strict)
            if '/' in word0:
                self.script(words[0], depth, strict=strict, direct=True, command=command, args=args)
            return
        raise Unparseable('too many wrappers or aliases')

    def provider(self, which, args, strict):
        """A codex or claude command: a launch unless it only prints information or manages login and settings."""
        resolved = []
        for arg in args:
            values = self.resolve(arg) if isinstance(arg, Word) and arg.dynamic else [str(arg)]
            if values is None or len(values) != 1:
                self.decision.dynamic_launch += 1
                self.found.append((which + '-launch', which + ' with an argument known only when it runs'))
                return
            resolved.append(values[0])
        directories = CODEX_DIR_OPTIONS if which == 'codex' else CLAUDE_DIR_OPTIONS
        if any(arg.split('=', 1)[0] in directories for arg in resolved):
            self.decision.dir_changes += 1
        if which == 'codex':
            if _codex_launch(resolved):
                first = next((arg for arg in resolved if not arg.startswith('-')), None)
                label = first if first in CODEX_KNOWN_SUBCOMMANDS else ('with a prompt' if first else '(interactive)')
                self.found.append(('codex-launch', which + ' ' + label))
            return
        if _claude_launch(resolved):
            label = 'in print mode' if any(a in CLAUDE_PRINT for a in resolved) else (
                'with a prompt' if any(not a.startswith('-') for a in resolved) else '(interactive)')
            self.found.append(('claude-launch', which + ' ' + label))

    def code(self, word, depth, strict, what):
        """Shell text a command runs (a -c string, an alias, a trap, an editor setting): read it in turn."""
        values = self.resolve(word) if isinstance(word, Word) else [str(word)]
        if values is None:
            if strict:
                self.unreadable(what)
                return
            values = [str(word)]
        for value in values:
            self.text(value, depth + 1, strict)

    def wrapper(self, name, args, depth, command, strict):
        """The words a wrapper runs after its options, or None when it runs nothing more (or text read here)."""
        if name in ('script', 'su', 'runuser', 'parallel'):
            return self.special_wrapper(name, args, depth, strict)
        if name in REPEATING and strict:
            self.decision.repeating += 1
        parsed = _wrapper_options(name, args)
        if parsed is None:
            if strict:
                self.unreadable(name + ' with an option the guard does not know')
                return None
            return args[_skip_options(args, set()):]
        start, seen = parsed
        positionals = WRAPPER_SPECS[name][4]
        if name == 'taskset' and '-c' in seen:
            positionals = 0
        if name == 'command' and (seen.get('-v') or seen.get('-V')):
            return None
        if name == 'sudo' and any(seen.get(flag) for flag in ('-e', '-l', '-v', '-V', '-k', '-K', '--edit', '--list',
                                                              '--validate', '--version')):
            return None
        for key in ('-C', '--chdir', '-D'):
            if key in seen and name in ('env', 'sudo'):
                self.decision.dir_changes += 1
                value = seen[key]
                paths, _glob = self.paths(value) if isinstance(value, Word) else (None, False)
                self.cwds = list(dict.fromkeys(self.cwds + (paths if paths else [None])))
        if name == 'env':
            split = seen.get('-S', seen.get('--split-string'))
            if split is not None:
                values = self.resolve(split) if isinstance(split, Word) else [str(split)]
                if values is None:
                    if strict:
                        self.unreadable('env -S text known only when it runs')
                        return None
                    values = [str(split)]
                rest = ' '.join(str(arg) for arg in args[start:])
                if strict:
                    self.decision.leaves -= 1
                for value in values:
                    self.text((value + ' ' + rest).strip(), depth + 1, strict)
                return None
            rest = list(args[start:])
            while rest and rest[0].assignment() is not None:
                self.assigned.append(rest.pop(0))
            return rest
        if name == 'flock' and ('-c' in seen or '--command' in seen):
            if strict:
                self.decision.leaves -= 1
            self.code(seen.get('-c', seen.get('--command')), depth, strict, 'flock -c text known only when it runs')
            return None
        if name == 'watch':
            if strict:
                self.decision.leaves -= 1
            rest = args[start:]
            if seen.get('-x') or seen.get('--exec'):
                return list(rest)
            values = [self.resolve(arg) for arg in rest]
            if any(value is None for value in values):
                if strict:
                    self.unreadable('watch text known only when it runs')
                    return None
            self.text(' '.join(str(arg) for arg in rest), depth + 1, strict)
            return None
        rest = list(args[start + positionals:])
        if name == 'xargs':
            replace = seen.get('-I', seen.get('--replace'))
            if seen.get('-i') is not None:
                replace = '{}' if seen.get('-i') is True else seen.get('-i')
            placeholder = Word('{}', (('dyn', '{}', None),))
            if not rest:
                rest = [literal('echo')]  # xargs with no command runs echo
            if replace is not None:
                marker = str(replace)
                rest = [placeholder if marker and marker in str(arg) else arg for arg in rest]
            else:
                rest = rest + [placeholder]
        return rest

    def special_wrapper(self, name, args, depth, strict):
        texts = [str(arg) for arg in args]
        if name in ('su', 'runuser'):
            for key in ('-c', '--command', '--session-command'):
                if key in texts and texts.index(key) + 1 < len(args):
                    if strict:
                        self.decision.leaves -= 1
                    self.code(args[texts.index(key) + 1], depth, strict, name + ' -c text known only when it runs')
                    return None
            return None  # an interactive login shell
        if name == 'script':
            for key in ('-c', '--command'):
                if key in texts and texts.index(key) + 1 < len(args):
                    if strict:
                        self.decision.leaves -= 1
                    self.code(args[texts.index(key) + 1], depth, strict, 'script -c text known only when it runs')
                    return None
            i = 0
            while i < len(args) and texts[i].startswith('-') and texts[i] != '--':
                i += 2 if texts[i] in ('-t', '-T', '-F', '-I', '-O', '-B', '-E', '-o') else 1
            if i < len(args) and texts[i] == '--':
                i += 1
            rest = list(args[i + 1:])  # macOS: script [options] file command ...
            return rest or None
        if name == 'parallel':
            if strict:
                self.decision.repeating += 1
            if ':::' in texts:
                index = texts.index(':::')
                template = [arg for arg in args[:index] if not str(arg).startswith('-')]
                if template:
                    return [*template, Word('{}', (('dyn', '{}', None),))]
                if strict:
                    self.decision.leaves -= 1
                for arg in args[index + 1:]:
                    if str(arg) in (':::', '::::', ':::+'):
                        continue
                    self.code(arg, depth, strict, 'parallel commands known only when they run')
                return None
            if strict:
                self.unreadable('parallel commands read from its input')
            return None
        return None

    def change_directory(self, name, args, strict):
        if strict:
            self.decision.dir_changes += 1
        operands = [arg for arg in args if not str(arg).startswith('-') or str(arg) == '-']
        if name == 'popd' or (operands and str(operands[0]) == '-'):
            self.cwds = list(dict.fromkeys(self.cwds + [None]))
            return
        if not operands:
            home = os.environ.get('HOME')
            self.cwds = list(dict.fromkeys(self.cwds + [home if home else None]))
            return
        paths, is_glob = self.paths(operands[0])
        if paths is None or is_glob:
            self.cwds = list(dict.fromkeys(self.cwds + [None]))
            return
        self.cwds = list(dict.fromkeys(self.cwds + paths))
        self._git_paths = None

    def writes(self, name, args, strict):
        """Files a known file-changing command changes."""
        operands = []
        i = 0
        while i < len(args):
            text = str(args[i])
            if text == '--':
                operands.extend(args[i + 1:])
                break
            if text.startswith('-') and text != '-':
                if name in ('cp', 'mv', 'ln', 'install', 'gcp', 'gmv') and text in ('-t', '--target-directory'):
                    if i + 1 < len(args):
                        operands.append(args[i + 1])
                        i += 2
                        continue
                if name == 'install' and text in ('-m', '-o', '-g', '--mode', '--owner', '--group'):
                    i += 2
                    continue
                if name == 'truncate' and text in ('-s', '--size', '-r', '--reference'):
                    i += 2
                    continue
                i += 1
                continue
            operands.append(args[i])
            i += 1
        if name in DELETERS:
            if name in ('chmod', 'chown', 'chgrp', 'chflags', 'setfacl', 'chattr'):
                # the first word that is not one of the command's own flags is the mode or owner (`-x` is a mode)
                words = [arg for arg in args if str(arg) not in MODE_FLAGS]
                operands = [arg for arg in words[1:] if str(arg) != '--']
            for operand in operands:
                self.target(operand, 'delete', strict)
        elif name in COPIERS:
            if name == 'ln' and operands:
                symbolic = any(str(arg) == '--symbolic' or re.fullmatch(r'-[a-zA-Z]*s[a-zA-Z]*', str(arg))
                               for arg in args)
                self.link_targets(operands[:-1] if len(operands) > 1 else operands,
                                  operands[-1] if len(operands) > 1 else None, strict, symbolic)
            self.copy_targets(operands, strict, moves=name in ('mv', 'gmv'))
            if name == 'rsync' and any(str(arg).startswith('--delete') for arg in args) and operands:
                self.target(operands[-1], 'delete', strict)
        elif name in CREATORS:
            for operand in operands:
                self.target(operand, 'write', strict)
        elif name == 'dd':
            for arg in args:
                if str(arg).startswith('of='):
                    self.target(arg.tail(3), 'write', strict)
        elif name in ('sed', 'gsed'):
            texts = [str(arg) for arg in args]
            in_place = any(t == '--in-place' or t.startswith('--in-place=') or re.fullmatch(r'-[a-zA-Z]*[iI].*', t)
                           for t in texts if t.startswith('-'))
            if in_place:
                has_script_option = any(t in ('-e', '-f', '--expression', '--file') or t.startswith(('--expression=',
                                                                                                        '--file='))
                                        for t in texts)
                files = operands[0 if has_script_option else 1:]
                for operand in files:
                    if str(operand) in ('', '.bak', '.orig'):
                        continue  # BSD sed -i '' / -i .bak: the backup suffix
                    self.target(operand, 'write', strict)
        elif name == 'curl':
            for k, arg in enumerate(args):
                if str(arg) in ('-o', '--output') and k + 1 < len(args):
                    self.target(args[k + 1], 'write', strict)
                elif str(arg).startswith('--output='):
                    self.target(arg.tail(9), 'write', strict)
        elif name == 'wget':
            for k, arg in enumerate(args):
                if str(arg) in ('-O', '--output-document', '-P', '--directory-prefix') and k + 1 < len(args):
                    self.target(args[k + 1], 'write' if str(arg) in ('-O', '--output-document') else 'delete', strict)
        elif name in ('tar', 'gtar', 'bsdtar'):
            texts = [str(arg) for arg in args]
            if any(t in ('-x', '--extract', '--get') or (re.fullmatch(r'-?[a-zA-Z]+', t) and 'x' in t and k == 0)
                   for k, t in enumerate(texts)):
                directories = [args[k + 1] for k, t in enumerate(texts) if t in ('-C', '--directory') and k + 1 < len(args)]
                for directory in directories or [literal('.')]:
                    self.target(directory, 'delete', strict)
        elif name == 'unzip':
            texts = [str(arg) for arg in args]
            directories = [args[k + 1] for k, t in enumerate(texts) if t == '-d' and k + 1 < len(args)]
            for directory in directories or [literal('.')]:
                self.target(directory, 'delete', strict)

    def perl_targets(self, family, args, code_index, strict):
        if family != 'perl':
            return
        texts = [str(arg) for arg in args]
        if not any(re.fullmatch(r'-[a-zA-Z]*i.*', t) for t in texts[:code_index + 1] if t.startswith('-')):
            return
        for arg in args[code_index + 2:]:
            if not str(arg).startswith('-'):
                self.target(arg, 'write', strict)

    def owner_words(self, name, words, strict):
        """The owner's tools run by an agent: enforce.py with an operation that changes exceptions (status and help
        only read), enforce-rollback.sh, a copy of either, or an `exception-add` / `exception-revoke` argument word
        given to any program but a reader or git (a renamed copy). Reading, linting or committing the tools passes."""
        if name in READERS or name == 'git':
            return
        args = list(words[1:])
        program, rest = None, []
        if _base(name) in OWNER_TOOLS:
            program, rest = _base(name), args
        elif name in SHELLS or _interpreter_family(name) is not None:
            k = 0
            while k < len(args):
                text = str(args[k])
                if text in ('-m', '-c') or not text.startswith('-') or text == '-':
                    break
                k += 2 if text in ('-X', '-W', '-o', '+o', '-O', '+O', '--rcfile', '--init-file') else 1
            if k < len(args) and not str(args[k]).startswith('-'):
                values = self.resolve(args[k])
                if values is None:
                    values = [str(args[k])]
                if any(_base(value) in OWNER_TOOLS for value in values):
                    program, rest = _base(next(v for v in values if _base(v) in OWNER_TOOLS)), args[k + 1:]
        if program == 'enforce-rollback.sh':
            self.protect('owner_tool')
            return
        if program == 'enforce.py':
            resolved = [self.resolve(arg) for arg in rest]
            if any(value is None or len(value) != 1 for value in resolved):
                self.protect('owner_tool')
                return
            texts = [value[0] for value in resolved]
            operation = next((text for text in texts if not text.startswith('-')), None)
            if operation not in (None, 'status') or any(text not in ('-h', '--help') for text in texts
                                                        if text.startswith('-')):
                self.protect('owner_tool')
                return
        if name in COPIERS:
            for arg in args:
                values = self.resolve(arg) or [str(arg)]
                if any(_base(value) in OWNER_TOOLS for value in values):
                    self.protect('owner_tool')
                    return
        for arg in args:
            values = self.resolve(arg) or [str(arg)]
            if any(value in ('exception-add', 'exception-revoke') for value in values):
                self.protect('owner_tool')
                return

    def git(self, args, env, depth, strict, aliases=0):
        assigns = [str(word) for word in env + self.assigned]
        decision = git_decision(args, assigns, strict)
        if decision is not None:
            self.found.append(decision)
            return
        texts = [str(arg) for arg in args]
        sub_index = next((k for k, t in enumerate(texts) if not t.startswith('-') and (
            k == 0 or texts[k - 1] not in GIT_GLOBAL_VALUE_OPTIONS | {'-c', '--config-env', '--git-dir',
                                                                       '--work-tree'})), None)
        if sub_index is None:
            return
        sub, rest = texts[sub_index], args[sub_index + 1:]
        rest_texts = texts[sub_index + 1:]
        if sub not in GIT_BUILTINS:
            self.git_alias(args, sub_index, env, depth, strict, aliases)
            return
        for option in GIT_EXEC_OPTION_SUBCOMMANDS.get(sub, ()):
            for k, text in enumerate(rest_texts):
                if text == option and k + 1 < len(rest):
                    self.code(rest[k + 1], depth, strict, 'a program git runs, known only when it runs')
                elif text.startswith(option + '=') and option.startswith('--'):
                    self.code(rest[k].tail(len(option) + 1), depth, strict,
                              'a program git runs, known only when it runs')
        if sub == 'submodule' and rest_texts[:1] == ['foreach']:
            body = [arg for arg in rest[1:] if not str(arg).startswith('--')]
            if body:
                self.code(body[0] if len(body) == 1 else literal(' '.join(str(b) for b in body)), depth, strict,
                          'git submodule foreach text known only when it runs')
        if sub == 'bisect' and rest_texts[:1] == ['run'] and len(rest) > 1:
            self.command(rest[1:], depth, strict=strict)
        if sub in ('rm', 'mv') and not (sub == 'rm' and '--cached' in rest_texts):
            operands = [arg for arg in rest if not str(arg).startswith('-')]
            for operand in operands:
                self.target(operand, 'delete', strict, skip_git=True)  # git rm / mv never touch .git
        if sub in ('checkout', 'restore'):
            after = rest[rest_texts.index('--') + 1:] if '--' in rest_texts else (
                [arg for arg in rest if not str(arg).startswith('-')] if sub == 'restore' else [])
            for operand in after:
                self.target(operand, 'write', strict)

    def git_alias(self, args, sub_index, env, depth, strict, aliases):
        """`git <name>` for a name that is not a git command: a configured alias is expanded and decided again (a `!`
        alias is shell text given the arguments); one whose definition cannot be read refuses."""
        import shlex
        sub = str(args[sub_index])
        config = self.git_config()
        if config.unsure:
            self.unreadable('a git alias whose definition cannot be read with certainty (' + config.unsure + ')')
            return
        alias = config.aliases.get(sub.lower())
        if alias is None:
            return  # not an alias: an external git-<name> program (its own effects are the EN-2 residual)
        if not isinstance(alias, str) or not alias.strip() or aliases >= MAX_ALIAS_DEPTH:
            self.unreadable('a git alias the guard cannot read')
            return
        rest = args[sub_index + 1:]
        if alias.startswith('!'):
            values = [self.resolve(arg) for arg in rest]
            if any(value is None or len(value) != 1 for value in values):
                self.unreadable('a git alias given arguments known only when it runs')
                return
            self.code(literal(alias[1:] + ''.join(' ' + shlex.quote(value[0]) for value in values)), depth, strict,
                      'a git alias known only when it runs')
            return
        commands, _subs = parse_shell(alias)
        if len(commands) != 1:
            self.unreadable('a git alias the guard cannot read')
            return
        self.git([*args[:sub_index], *commands[0].words, *rest], env, depth, strict, aliases + 1)

    def find(self, args, depth, strict):
        """find: its start folders, and the commands -exec / -execdir / -ok run for each file found."""
        if strict:
            self.decision.repeating += 1
        texts = [str(arg) for arg in args]
        starts = []
        i = 0
        while i < len(args) and (texts[i] in ('-H', '-L', '-P', '-E', '-X', '-d', '-s', '-x') or texts[i].startswith('-O')):
            i += 1
        while i < len(args) and not texts[i].startswith(('-', '(', '!')):
            starts.append(args[i])
            i += 1
        start_values = []
        for start in starts or [literal('.')]:
            values = self.resolve(start)
            start_values.extend(values if values is not None else [None])
        if '-delete' in texts:
            predicates = find_predicates(texts[i:])
            for start in starts or [literal('.')]:
                if predicates is None:
                    self.target(start, 'delete', strict)
                    continue
                self.find_delete(start, predicates, strict)
        for k, text in enumerate(texts):
            if text in ('-fprint', '-fprint0', '-fls', '-fprintf') and k + 1 < len(args):
                self.target(args[k + 1], 'write', strict)
        k = i
        while k < len(args):
            if texts[k] in ('-exec', '-execdir', '-ok', '-okdir'):
                end = k + 1
                while end < len(args) and texts[end] not in (';', '+'):
                    end += 1
                found_words = []
                for word in args[k + 1:end]:
                    if '{}' in str(word):
                        if None in start_values or not start_values:
                            found_words.append(Word('{}', (('dyn', '{}', None),)))
                        else:
                            base = start_values[0].rstrip('/') or '/'
                            found_words.append(Word(base + '/*', (('lit', base + '/', 'q'), ('glob', '*', None))))
                    else:
                        found_words.append(word)
                if found_words:
                    self.command(found_words, depth + 1, strict=strict)
                k = end + 1
                continue
            k += 1

    def find_delete(self, start, predicates, strict):
        """`find <start> <name/path tests> -delete`: refused only when a protected path (or a file in a protected
        folder) can match every test."""
        paths, is_glob = self.paths(start, raw=True)
        if paths is None or is_glob:
            self.target(start, 'delete', strict)
            return
        if self.git_unsure():
            self.unreadable('it changes files while git configuration cannot be read with certainty ('
                            + self.git_unsure() + ')')
        for raw in paths:
            forms, problem = _path_forms(raw)
            if forms is None:
                self.unreadable(problem)
                continue
            for form in forms:
                for root, what in self.protected_roots():
                    if _find_can_delete(root, form, str(start), predicates):
                        self.hit(what)

    def ssh(self, args, depth, strict):
        """ssh host command...: the command is shell text run on that host (which may be this one)."""
        values = set('BbcDEeFIiJLlmOoPpQRSWw')
        i = 0
        texts = [str(arg) for arg in args]
        while i < len(args):
            text = texts[i]
            if text == '--':
                i += 1
                break
            if not text.startswith('-') or text == '-':
                break
            if args[i].dynamic and strict:
                self.unreadable('ssh with an option known only when it runs')
                return
            letters = text[1:]
            for position, letter in enumerate(letters):
                if letter in values:
                    if position == len(letters) - 1:
                        i += 1
                    break
            i += 1
        rest = args[i + 1:]
        if not rest:
            return
        if strict:
            self.decision.leaves -= 1
        resolved = [self.resolve(arg) for arg in rest]
        if any(value is None or len(value) != 1 for value in resolved):
            if strict:
                self.unreadable('a remote command known only when it runs')
                return
            self.text(' '.join(str(arg) for arg in rest), depth + 1, strict)
            return
        self.text(' '.join(value[0] for value in resolved), depth + 1, strict)

    def multiplexer(self, name, args, depth, strict):
        """tmux / screen: commands they start, keys they type into a pane, and shell commands they run."""
        texts = [str(arg) for arg in args]
        if name == 'screen':
            if '-X' in texts:
                rest = args[texts.index('-X') + 1:]
            else:
                i = 0
                while i < len(args) and texts[i].startswith('-'):
                    i += 2 if texts[i] in ('-S', '-c', '-e', '-h', '-p', '-T', '-t', '-s', '-x', '-r', '-R', '-D',
                                          '-d', '-Logfile') else 1
                rest = args[i:]
                if rest:
                    self.command(rest, depth + 1, strict=strict)
                return
        else:
            rest = args
        for arg in rest:
            if str(arg).startswith('-') or str(arg) in (';', '\\;'):
                continue
            self.code(arg, depth, strict, name + ' text known only when it runs')

    def shell(self, args, depth, command, strict):
        j = 0
        reads_stdin = False
        while j < len(args):
            arg = args[j]
            text = str(arg)
            if strict and isinstance(arg, Word) and arg.dynamic and text.startswith('-'):
                self.unreadable('a shell with an option known only when it runs')
                return
            if text == '--' or text == '-':
                j += 1
                break
            if text == '-c' or (re.fullmatch(r'-[a-zA-Z]+', text) and 'c' in text[1:]):
                if j + 1 < len(args):
                    if strict:
                        self.decision.leaves -= 1
                    self.code(args[j + 1], depth, strict, 'shell text known only when it runs')
                return
            if re.fullmatch(r'-[a-zA-Z]+', text) and 's' in text[1:]:
                reads_stdin = True
            if text in ('-o', '+o', '-O', '+O', '--rcfile', '--init-file'):
                j += 2
                continue
            if text.startswith('-') or text.startswith('+'):
                j += 1
                continue
            break
        if j < len(args) and not reads_stdin:
            self.owner_words('sh', [literal('sh'), *args[j:]], strict)
            if strict:
                self.decision.leaves -= 1
            self.script(args[j], depth, strict=strict, command=command, args=args[j + 1:])
            return
        if command is not None:
            if strict and (command.pipe_from is not None or command.stdin_bodies or command.stdin_words
                           or command.stdin_files):
                self.decision.leaves -= 1
            self.fed(command, 'a shell', depth, strict)

    def fed(self, command, name, depth, strict):
        """A shell or interpreter reading its input: whatever feeds it is code."""
        for body, expands in command.stdin_bodies:
            if name != 'a shell' and expands and re.search(r'\$|`', body) and strict:
                self.unreadable('code fed with text known only when it runs')
                continue
            self.text_or_inline(body, depth, name, strict)
        for word in command.stdin_words:
            values = self.resolve(word)
            if values is None:
                if strict:
                    self.unreadable('code fed with text known only when it runs')
                continue
            for value in values:
                self.text_or_inline(value, depth, name, strict)
        for word in command.stdin_files:
            self.script(word, depth, name, strict=strict)
        source = command.pipe_from
        if source is None:
            return
        words = list(source.words)
        while words and words[0].assignment() is not None:
            words.pop(0)
        producer = _base(words[0]) if words else ''
        args = words[1:]
        if producer == 'cat':
            files = [arg for arg in args if not str(arg).startswith('-') or str(arg) == '-']
            if not files or files == [literal('-')]:
                self.fed(source, name, depth, strict)
                return
            for path in files:
                self.script(path, depth, name, strict=strict)
            return
        if producer in ('echo', 'print'):
            values = []
            flags = set()
            while args and re.fullmatch(r'-[neE]+', str(args[0])):
                flags.update(str(args.pop(0))[1:])
            for arg in args:
                resolved = self.resolve(arg)
                if resolved is None or len(resolved) != 1 or '\\' in resolved[0]:
                    values = None
                    break
                values.append(resolved[0])
            if values is None:
                if strict:
                    self.unreadable('code piped into ' + name + ' that the guard cannot read')
                return
            self.text_or_inline(' '.join(values), depth, name, strict)
            return
        if producer == 'printf' and args:
            resolved = self.resolve(args[0])
            if resolved is None or len(resolved) != 1 or '%' in resolved[0]:
                if strict:
                    self.unreadable('code piped into ' + name + ' that the guard cannot read')
                return
            text = resolved[0]
            for escape, value in (('\\n', '\n'), ('\\t', '\t'), ('\\\\', '\\')):
                text = text.replace(escape, value)
            if '\\' in text:
                if strict:
                    self.unreadable('code piped into ' + name + ' that the guard cannot read')
                return
            self.text_or_inline(text, depth, name, strict)
            return
        if not words and (source.stdin_bodies or source.stdin_words):
            self.fed(source, name, depth, strict)
            return
        if strict:
            self.unreadable('code piped into ' + name + ' from a program the guard cannot read')

    def text_or_inline(self, text, depth, name, strict=True):
        if name == 'a shell':
            self.text(text, depth + 1, strict)
            return
        self.inline_text(text, name)

    def inline(self, code, name, strict=True):
        values = self.resolve(code) if isinstance(code, Word) else [str(code)]
        if values is None:
            if strict:
                self.unreadable('inline ' + _base(name) + ' code known only when it runs')
                return
            values = [str(code)]
        for value in values:
            self.inline_text(value, name)

    def inline_text(self, code, name):
        if TEXT_LAUNCH.search(code):
            self.found.append(('inline-code', 'inline ' + _base(name) + ' code that starts an agent'))
        if TEXT_GATE.search(code):
            self.found.append(('git-gate', 'inline ' + _base(name) + ' code that names a publication-gate channel'))
        if OWNER_WORDS.search(code):
            self.protect('owner_tool')
        if any(root in code for root in self.state_roots):
            self.protect('protected_path')

    def script(self, word, depth, name='a shell', *, strict=True, direct=False, command=None, args=None):
        """A script run by a shell or by path: read it, with the call's own arguments as its positional parameters.
        One it cannot read refuses (a missing one only when the same call could have made it). Any script counts
        for the grant rule: a launch reached through a script is never granted (R2-H3)."""
        if not isinstance(word, Word):
            word = literal(str(word))
        text = str(word)
        if not text or (text.startswith('-') and text != '-'):
            return
        if text in ('-', '/dev/stdin', '/dev/fd/0'):
            if command is not None:
                self.fed(command, name, depth, strict)
            return
        self.decision.scripts += 1
        paths, is_glob = self.paths(word)
        if paths is None or is_glob:
            if strict:
                self.unreadable('a script known only when it runs')
            return
        arguments = [self.resolve(arg) for arg in args or ()]  # a script fed on stdin has no arguments
        positional = None if any(value is None or len(value) != 1 for value in arguments) \
            else [value[0] for value in arguments]
        for full in paths:
            if direct and _is_native(full):
                continue  # a program, not a script: its own effects are the documented residual (EN-2)
            status, data = _read_file(full, MAX_SCRIPT_BYTES)
            if status == 'missing':
                if strict:
                    self.decision.missing.append(full)
                continue
            if status != 'ok':
                if strict:
                    self.unreadable('a script the guard cannot read fully')
                continue
            try:
                content = data.decode('utf-8')
            except UnicodeDecodeError:
                if direct and b'\0' in data[:4096]:
                    continue
                if strict:
                    self.unreadable('a script the guard cannot read fully')
                continue
            interpreter = 'a shell'
            if direct and content.startswith('#!'):
                line = content.split('\n', 1)[0][2:].split()
                program = _base(line[0]) if line else ''
                if program == 'env':
                    rest = [item for item in line[1:] if not item.startswith('-')]
                    program = _base(rest[0]) if rest else ''
                if program not in SHELLS:
                    interpreter = program or 'a script'
            if interpreter == 'a shell' and name == 'a shell':
                if positional is None and POSITIONAL_USE.search(content):
                    self.unreadable('a script given arguments known only when it runs')
                    continue
                # Read strictly (anything unreadable refuses) when the call's own arguments name a client.
                launching = strict and positional is not None and _names_a_client(positional)
                saved = self.positional
                self.positional = positional
                try:
                    self.text(content, depth + 1, strict=launching)
                finally:
                    self.positional = saved
            else:
                self.inline_text(content, interpreter if interpreter != 'a shell' else name)
                if positional:
                    self.inline_text(' '.join(positional), interpreter if interpreter != 'a shell' else name)


def shell_launches(text, cwd=None):
    """[(kind, what)] for every agent launch in shell `text`; raises Unparseable."""
    analysis = _Analysis(cwd, 0, text)
    analysis.text(text)
    return analysis.found


def _working_directory(cwd, tool_input):
    workdir = tool_input.get('workdir', tool_input.get('cwd')) if isinstance(tool_input, dict) else None
    if isinstance(workdir, str) and workdir:
        if os.path.isabs(workdir):
            return os.path.normpath(workdir)
        return os.path.normpath(os.path.join(cwd, workdir)) if cwd else None
    return os.path.normpath(cwd) if isinstance(cwd, str) and cwd and os.path.isabs(cwd) else None


def _state_roots(state_dir):
    if not state_dir:
        return ()
    roots = [os.path.normpath(state_dir)]
    try:
        real = os.path.realpath(state_dir)
        if real not in roots:
            roots.append(real)
    except (OSError, ValueError):
        pass
    # The marker beside the folder that tells the health check setup installed the guard here (R2-M2).
    return tuple(roots + [os.path.join(os.path.dirname(root), INSTALLED_MARKER) for root in roots])


def analyse(tool_name, tool_input, cwd=None, state_dir=None):
    """The Decision for one tool call: launches, publication-gate changes, protected state and what a grant needs.
    Raises GuardError on a shape it cannot read and Unparseable on shell text it cannot read."""
    if not isinstance(tool_name, str) or not tool_name or len(tool_name) > 256:
        raise GuardError('no tool name')
    if not isinstance(tool_input, dict):
        raise GuardError('tool input is not an object')
    here = _working_directory(cwd, tool_input)
    analysis = _Analysis(here, 0, '', state_roots=_state_roots(state_dir))
    decision = analysis.decision
    if tool_name in NATIVE_SPAWN_TOOLS:
        decision.found.append(('agent-tool', tool_name + ' tool'))
        return decision
    if tool_name.startswith('mcp__'):
        parts = tool_name.split('__')
        server, tool = (parts[1] if len(parts) > 1 else ''), '__'.join(parts[2:])
        if (tool in MCP_LAUNCH_TOOLS or SPAWN_NAME.search(tool)
                or ('codex' in server.lower() and tool.lower().startswith('codex'))):
            decision.found.append(('mcp-agent', 'MCP tool ' + tool_name))
            return decision
        if EXEC_TOOL.search(tool):
            _exec_tool(analysis, tool, tool_input)
        return decision
    if SPAWN_NAME.search(tool_name):
        decision.found.append(('agent-tool', tool_name + ' tool'))
        return decision
    if tool_name in FILE_TOOLS:
        for key in ('file_path', 'notebook_path', 'path'):
            value = tool_input.get(key)
            if isinstance(value, str) and value:
                analysis.mention(literal(value))
                analysis.target(literal(value), 'write', True)
        _drop_unreadable(decision)
        return decision
    if tool_name in PATCH_TOOLS:
        patch = tool_input.get('command', tool_input.get('patch', tool_input.get('input')))
        text = json.dumps(patch) if not isinstance(patch, str) else patch
        for match in re.finditer(r'\*\*\* (?:Add|Update|Delete) File: (.+)|\*\*\* Move to: (.+)', text):
            value = (match.group(1) or match.group(2)).strip()
            analysis.mention(literal(value))
            analysis.target(literal(value), 'delete' if 'Delete File' in match.group(0) else 'write', True)
        if here is None and re.search(r'\*\*\* (Add|Update|Delete) File: (?!/)', text):
            decision.found.append((UNREADABLE, 'a patch for files in a folder the guard cannot resolve'))
        _drop_unreadable(decision, keep_folder=True)
        return decision
    if tool_name in STDIN_TOOLS:
        chars = tool_input.get('chars', tool_input.get('input'))
        if chars is None:
            return decision
        if not isinstance(chars, str):
            raise GuardError('typed text is not text')
        if not STDIN_ANSWER.fullmatch(chars):
            decision.found.append((UNREADABLE, 'text typed into a running session (each piece is read alone, so a '
                                               'command split across pieces cannot be seen); run commands with '
                                               'exec_command, and type only y/n/yes/no/q or control keys'))
        return decision
    if tool_name in SHELL_TOOLS:
        command = tool_input.get('command', tool_input.get('cmd'))
        _shell_input(analysis, command)
        return decision
    if EXEC_TOOL.search(tool_name):
        _exec_tool(analysis, tool_name, tool_input)
    return decision


def _drop_unreadable(decision, keep_folder=False):
    """File tools name their file literally: a run-time value cannot occur, so only a target that cannot be resolved
    (R2-H1), uncertain git configuration and, for patches, a relative path without a known folder stay unreadable."""
    decision.found[:] = [item for item in decision.found if item[0] != UNREADABLE or (
        keep_folder and 'folder' in item[1]) or 'resolved' in item[1] or "'..'" in item[1]
        or 'git configuration' in item[1]]


def _shell_input(analysis, command, stdin=False):
    decision = analysis.decision
    if isinstance(command, list):
        if not all(isinstance(part, str) for part in command):
            raise GuardError('command list is not text')
        if not command:
            return
        joined = ' '.join(command)
        if len(joined) > MAX_INPUT_BYTES:
            raise GuardError('command too long')
        analysis.root_text = joined
        analysis.contexts = [joined]
        analysis.command([literal(part) for part in command], 0)
        _raw_owner(analysis, joined)
    elif isinstance(command, str):
        if len(command) > MAX_INPUT_BYTES:
            raise GuardError('command too long')
        analysis.root_text = command
        analysis.contexts = [command]
        analysis.text(command)
        if stdin:
            analysis.inline_text(command, 'write_stdin')
        _raw_owner(analysis, command)
    else:
        raise GuardError('command is not text')
    if decision.missing and (decision.leaves > 1 or decision.substitutions or decision.write_redirects):
        decision.found.append((UNREADABLE, 'a script that does not exist yet, in a call that could make it'))


def _raw_owner(analysis, text):
    """A call that names the enforcement state anywhere in its text (the owner tool itself is decided structurally,
    in owner_words, so reading or committing its source passes)."""
    if any(root in text for root in analysis.state_roots):
        analysis.protect('protected_path')


def _exec_tool(analysis, tool, tool_input):
    """A tool that runs commands or code: its command is read, or the call is refused."""
    for key in EXEC_FIELDS:
        value = tool_input.get(key)
        if value is None:
            continue
        if isinstance(value, str) and re.search(r'(?i)code|eval', tool + ' ' + key):
            analysis.inline_text(value, tool)
            return
        if isinstance(value, (str, list)):
            _shell_input(analysis, value)
            return
    analysis.unreadable('an execution tool whose command the guard cannot read')


def tool_launch(tool_name, tool_input, cwd=None):
    """(kind, what) when this tool call starts agent work, skips the publication gate or cannot be read, else None.
    Raises GuardError on a shape it cannot read."""
    decision = analyse(tool_name, tool_input, cwd)
    return decision.found[0] if decision.found else None


def protected(tool_name, tool_input, state_dir):
    """A reason code when the call touches the enforcement state or makes an exception, else None."""
    if not state_dir:
        return None
    try:
        return analyse(tool_name, tool_input if isinstance(tool_input, dict) else {}, None, state_dir).protected
    except GuardError:
        return None


# --- owner policy, uses and log ------------------------------------------------------------------------------------

def _read_private(path, limit):
    """Bytes of an owner-private regular file, None when absent; GuardError when unsafe."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GuardError('policy unreadable') from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
            raise GuardError('policy file is not owner-private')
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            raise GuardError('policy too large')
        return data
    finally:
        os.close(fd)


def parse_policy(raw):
    """The exceptions of a policy file; GuardError for any other shape (nothing is honoured then)."""
    try:
        policy = json.loads(raw)
    except (ValueError, RecursionError, UnicodeDecodeError) as exc:
        raise GuardError('policy is not JSON') from exc
    if not isinstance(policy, dict) or set(policy) != {'format', 'exceptions'} or policy['format'] != FORMAT \
            or not isinstance(policy['exceptions'], list):
        raise GuardError('policy has an unknown shape')
    for item in policy['exceptions']:
        if not isinstance(item, dict) or set(item) != EXCEPTION_FIELDS:
            raise GuardError('exception has an unknown shape')
        if (not re.fullmatch(r'[0-9a-f]{12}', str(item['id'])) or not re.fullmatch(r'[0-9a-f]{64}',
                                                                                     str(item['secret_sha256']))
                or not isinstance(item['kinds'], list) or not item['kinds']
                or any(kind not in KINDS for kind in item['kinds'])
                or any(type(item[key]) is not int for key in ('created_at_ms', 'expires_at_ms', 'max_uses'))
                or item['max_uses'] < 1
                or any(not isinstance(item[key], str) or not item[key] for key in ('reason', 'owner', 'end_condition'))
                or not (item['folder'] is None or (isinstance(item['folder'], str) and os.path.isabs(item['folder'])))
                or not (item['revoked_at_ms'] is None or type(item['revoked_at_ms']) is int)):
            raise GuardError('exception has an unknown shape')
    return policy['exceptions']


def _session_digest(value):
    return hashlib.sha256(str(value or '').encode('utf-8', 'surrogateescape')).hexdigest()[:16]


def _lock(fd):
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX)


def _open_append(path):
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0), 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        os.close(fd)
        raise GuardError('log is not owner-private')
    return fd


def use_exception(state_dir, grants, kind, cwd, *, now_ms, session):
    """The exception id a grant in `grants` lets this launch use (its use recorded first), else None."""
    raw = _read_private(os.path.join(state_dir, POLICY_NAME), MAX_POLICY_BYTES)
    if raw is None:
        return None
    exceptions = {item['id']: item for item in parse_policy(raw)}
    for grant_id, secret in grants:
        item = exceptions.get(grant_id)
        if item is None or hashlib.sha256(secret.encode()).hexdigest() != item['secret_sha256']:
            continue
        if item['revoked_at_ms'] is not None or now_ms >= item['expires_at_ms'] or kind not in item['kinds']:
            continue
        folder = item['folder']
        if folder is not None:
            here = os.path.realpath(cwd) if isinstance(cwd, str) and cwd else ''
            if not (here == folder or here.startswith(folder.rstrip('/') + '/')):
                continue
        fd = _open_append(os.path.join(state_dir, USES_NAME))
        try:
            _lock(fd)
            os.lseek(fd, 0, os.SEEK_SET)
            data = b''
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                data += chunk
            used = 0
            for line in data.splitlines():
                try:
                    if json.loads(line).get('exception') == grant_id:
                        used += 1
                except (ValueError, AttributeError, RecursionError):
                    raise GuardError('uses record unreadable') from None
            if used >= item['max_uses']:
                continue
            record = {'v': FORMAT, 'at_ms': now_ms, 'exception': grant_id, 'kind': kind, 'session': session}
            os.write(fd, (json.dumps(record, sort_keys=True) + '\n').encode())
            return grant_id
        finally:
            os.close(fd)
    return None


SEQ_FIELDS = frozenset({'log', 'old', 'head', 'old_head', 'rebuilt'})


def chain(head, line):
    """The log's hash chain (R2-M2): the head after one more line (bytes, without its newline)."""
    return hashlib.sha256(head.encode('ascii') + line).hexdigest()


def chain_of(data):
    """(lines, head) of a log file's bytes: its complete lines chained from the empty head."""
    head, count = '', 0
    for line in data.split(b'\n')[:-1]:
        head = chain(head, line)
        count += 1
    return count, head


def empty_seq():
    return {'log': 0, 'old': 0, 'head': '', 'old_head': '', 'rebuilt': False}


def read_seq(state_dir):
    """The log's record as last written: {'log', 'old' (lines in each file), 'head', 'old_head' (their hash chains),
    'rebuilt' (the record was missing and was rebuilt from the files)}; None when there is no record, {} when it is
    not one this release writes."""
    try:
        status, data = _read_file(os.path.join(state_dir, SEQ_NAME), 4096)
    except OSError:
        return None
    if status != 'ok':
        return None
    try:
        record = json.loads(data)
    except (ValueError, RecursionError, UnicodeDecodeError):
        return {}
    if (not isinstance(record, dict) or set(record) != SEQ_FIELDS
            or any(type(record.get(key)) is not int for key in ('log', 'old'))
            or any(not isinstance(record.get(key), str) for key in ('head', 'old_head'))
            or type(record.get('rebuilt')) is not bool):
        return {}
    return record


def write_seq(state_dir, record):
    path = os.path.join(state_dir, SEQ_NAME)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0), 0o600)
    try:
        data = (json.dumps(record, sort_keys=True) + '\n').encode()
        os.ftruncate(fd, 0)
        os.write(fd, data)
    finally:
        os.close(fd)


def _file_chain(path):
    status, data = _read_file(path, 4 * LOG_ROTATE_BYTES)
    return chain_of(data) if status == 'ok' else (0, '')


def append_log(state_dir, record):
    """One log line (digests and codes only); rotated at LOG_ROTATE_BYTES. Failures are the caller's.

    Beside the log, log.seq counts the lines each file holds and their hash chains (written after the line), so the
    health check sees a log that was truncated or edited. A missing log.seq (setup writes one) is rebuilt from the files
    and marked `rebuilt`, which the health check reports until setup runs again: deleting it does not hide an edit."""
    path = os.path.join(state_dir, LOG_NAME)
    fd = _open_append(path)
    try:
        _lock(fd)
        seq = read_seq(state_dir)
        if not seq:
            lines, head = _file_chain(path)
            old_lines, old_head = _file_chain(os.path.join(state_dir, OLD_LOG_NAME))
            seq = {'log': lines, 'old': old_lines, 'head': head, 'old_head': old_head, 'rebuilt': True}
        if os.fstat(fd).st_size > LOG_ROTATE_BYTES:
            os.replace(path, os.path.join(state_dir, OLD_LOG_NAME))
            locked = fd
            fd = _open_append(path)
            _lock(fd)
            os.close(locked)
            seq = {**seq, 'log': 0, 'old': seq['log'], 'head': '', 'old_head': seq['head']}
        line = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
        os.write(fd, line + b'\n')
        write_seq(state_dir, {**seq, 'log': seq['log'] + 1, 'head': chain(seq['head'], line)})
    finally:
        os.close(fd)


def parse_log_line(line):
    """A log record, or None when the line is not one this or an earlier release wrote."""
    try:
        record = json.loads(line)
    except (ValueError, RecursionError, UnicodeDecodeError):
        return None
    if (not isinstance(record, dict) or record.get('v') != FORMAT or type(record.get('at_ms')) is not int
            or record.get('host') not in HOSTS or record.get('event') not in EVENTS
            or record.get('code') not in REASON_CODES | LEGACY_REASON_CODES
            or not isinstance(record.get('session'), str)):
        return None
    return record


# --- the hook ------------------------------------------------------------------------------------------------------

def decide(payload, *, host, state_dir, now_ms, ancestry=None):
    """(exit code, reason or None, log record or None) for one PreToolUse payload. Never raises GuardError."""
    session = 'unknown'
    try:
        if not isinstance(payload, dict):
            raise GuardError('hook input is not an object')
        session = _session_digest(payload.get('session_id'))
        if payload.get('hook_event_name', 'PreToolUse') != 'PreToolUse':
            raise GuardError('not a PreToolUse event')
        tool_name, tool_input = payload.get('tool_name'), payload.get('tool_input')
        if tool_input is None and isinstance(tool_name, str) and tool_name and 'tool_input' not in payload:
            raise GuardError('no tool input')
        cwd = payload.get('cwd') if isinstance(payload.get('cwd'), str) else None
        decision = analyse(tool_name, tool_input, cwd, state_dir)
        guarded = decision.protected
        launch = decision.found[0] if decision.found else None
        if guarded and not launch:
            return 2, REASONS[decision.reason_key or guarded], _record(host, 'pre-tool-use', guarded, session, now_ms,
                                                                       None, tool_name)
        if launch is None:
            return 0, None, None
        kind, what = launch
        text = json.dumps(tool_input, ensure_ascii=False)
        grants = GRANT.findall(text)
        if grants and not guarded:
            problem = decision.grant_problem()
            if problem is not None:
                return 2, REASONS['grant_shape'].format(what=problem), _record(
                    host, 'pre-tool-use', 'grant_invalid', session, now_ms, kind, tool_name)
            used = use_exception(state_dir, grants, kind, decision.cwd, now_ms=now_ms, session=session)
            if used is not None:
                parent = agent_digest((ancestry or default_ancestry)(), 1)
                return 0, None, _record(host, 'pre-tool-use', 'exception_used', session, now_ms, kind, tool_name, used,
                                        parent)
            return 2, REASONS['grant_invalid'].format(what=what), _record(
                host, 'pre-tool-use', 'grant_invalid', session, now_ms, kind, tool_name)
        reason = REASONS['git_gate' if kind == 'git-gate' else 'unreadable' if kind == UNREADABLE
                         else 'marker' if OLD_MARKER in text else 'launch_refused'].format(what=what)
        return 2, reason, _record(host, 'pre-tool-use', guarded or 'launch_refused', session, now_ms, kind, tool_name)
    except Unparseable as exc:
        return 2, REASONS['input_invalid'].format(what='shell text: ' + str(exc)), _record(
            host, 'pre-tool-use', 'input_invalid', session, now_ms, None, None)
    except GuardError as exc:
        return 2, REASONS['input_invalid'].format(what=str(exc)), _record(
            host, 'pre-tool-use', 'input_invalid', session, now_ms, None, None)
    except Exception as exc:  # any other failure refuses
        return 2, REASONS['guard_error'].format(what=type(exc).__name__), _record(
            host, 'pre-tool-use', 'guard_error', session, now_ms, None, None)


def _record(host, event, code, session, now_ms, kind, tool_name, exception=None, parent=None):
    return {'v': FORMAT, 'at_ms': now_ms, 'host': host, 'event': event, 'code': code, 'session': session,
            'kind': kind, 'tool': _session_digest(tool_name) if tool_name else None, 'exception': exception,
            'parent': parent}


def default_ancestry(start_pid=None):
    """[(pid, command line)] from the hook's parent upwards (at most 16), through ps; never raises."""
    import subprocess
    chain, pid = [], start_pid or os.getppid()
    for _ in range(16):
        if pid <= 1:
            break
        try:
            result = subprocess.run([os.path.realpath('/bin/ps'), '-o', 'ppid=', '-o', 'args=', '-p', str(pid)], capture_output=True,
                                    timeout=1, text=True, stdin=subprocess.DEVNULL, env={'PATH': os.defpath, 'LC_ALL': 'C'})
        except (OSError, subprocess.SubprocessError, ValueError):
            break
        line = result.stdout.strip()
        if result.returncode != 0 or not line:
            break
        parent, _, args = line.partition(' ')
        chain.append((pid, args.strip()))
        try:
            pid = int(parent)
        except ValueError:
            break
    return chain


AGENT_PROCESS = re.compile(r'(^|/)(claude|codex)(\s|$)|claude-code/cli\.js|@openai/codex'
                           r'|/codex-(x86_64|aarch64|arm64)[^\s/]*(\s|$)')
COCOLO_RUNTIME = re.compile(r'\.codex/orchestration/|codex_agents\.|project_host\.py|collector_host\.py')
# Which exception kinds may excuse a session started inside another agent session, per host of the new session.
NESTED_KINDS = {'codex': frozenset({'codex-launch', 'mcp-agent', 'inline-code'}),
                'claude': frozenset({'claude-launch', 'inline-code'})}
SUBAGENT_KINDS = frozenset({'agent-tool', 'mcp-agent'})


def agent_digest(ancestry, nth):
    """A digest of the nth agent process (1 = nearest) in an ancestry, or None."""
    agents = 0
    for pid, args in ancestry:
        if AGENT_PROCESS.search(args.split(' --', 1)[0]):
            agents += 1
            if agents == nth:
                return _session_digest('pid:%d' % pid)
    return None


def nested_session(ancestry):
    """'nested_session' when this session runs inside another agent session not started by CoCoLo, else 'session_start'."""
    agents = 0
    for _pid, args in ancestry:
        if COCOLO_RUNTIME.search(args) and agents >= 1:
            return 'session_start'  # CoCoLo's own runtime started this agent
        if AGENT_PROCESS.search(args.split(' --', 1)[0]):
            agents += 1
            if agents >= 2:
                return 'nested_session'
    return 'session_start'


def record_event(payload, *, host, event, state_dir, now_ms, ancestry=default_ancestry):
    """The log record for a SubagentStart or SessionStart event (never blocks)."""
    session = _session_digest(payload.get('session_id') if isinstance(payload, dict) else None)
    if event == 'subagent-start':
        return _record(host, event, 'subagent_start', session, now_ms, 'agent-tool', None)
    chain = ancestry()
    code = nested_session(chain)
    return _record(host, event, code, session, now_ms, None, None, None,
                   agent_digest(chain, 2) if code == 'nested_session' else None)


def _deny_exit(reason):
    try:
        sys.stderr.write(reason + '\n')
        sys.stderr.flush()
    except BaseException:
        pass
    return 2


def _expired(signum, frame):
    raise SystemExit(_deny_exit(REASONS['guard_error'].format(
        what='deadline' if signum == getattr(signal, 'SIGALRM', None) else 'signal')))


def main(argv=None, *, stdin=None, now_ms=None, ancestry=default_ancestry):
    blocking = True
    previous = {}
    try:
        args = list(sys.argv[1:] if argv is None else argv)
        options = {}
        while args:
            key = args.pop(0)
            if key not in ('--host', '--event', '--state', '--deadline-ms') or not args:
                raise GuardError('usage')
            options[key] = args.pop(0)
        host, event, state_dir = options.get('--host'), options.get('--event'), options.get('--state')
        blocking = event == 'pre-tool-use'
        if host not in HOSTS or event not in EVENTS or not state_dir or not os.path.isabs(state_dir):
            raise GuardError('usage')
        deadline = int(options.get('--deadline-ms', DEADLINE_MS))
        if not 50 <= deadline <= DEADLINE_MS:
            raise GuardError('usage')
        if blocking:
            for name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT', 'SIGALRM'):
                if hasattr(signal, name):
                    previous[name] = signal.signal(getattr(signal, name), _expired)
            signal.setitimer(signal.ITIMER_REAL, deadline / 1000)
        stream = stdin if stdin is not None else sys.stdin.buffer
        raw = stream.read(MAX_INPUT_BYTES + 1)
        now = int(time.time() * 1000) if now_ms is None else now_ms
        if len(raw) > MAX_INPUT_BYTES:
            raise GuardError('hook input too large')
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError, UnicodeDecodeError):
            raise GuardError('hook input is not JSON') from None
        if not blocking:
            try:
                append_log(state_dir, record_event(payload, host=host, event=event, state_dir=state_dir, now_ms=now,
                                                   ancestry=ancestry))
            except Exception:
                pass
            return 0
        code, reason, record = decide(payload, host=host, state_dir=state_dir, now_ms=now, ancestry=ancestry)
        if record is not None:
            try:
                append_log(state_dir, record)
            except Exception:
                if code == 0 and record.get('code') == 'exception_used':
                    pass  # the use itself is already in uses.jsonl
        if code != 0:
            return _deny_exit(reason)
        return 0
    except SystemExit:
        raise
    except BaseException as exc:
        if not blocking:
            return 0
        return _deny_exit(REASONS['input_invalid' if isinstance(exc, GuardError) else 'guard_error'].format(
            what=str(exc) if isinstance(exc, GuardError) else type(exc).__name__))
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
            for name, handler in previous.items():
                signal.signal(getattr(signal, name), handler)
        except Exception:
            pass


# --- rendering (shared by setup and the owner tool) ----------------------------------------------------------------

def _quoted(value):
    value = str(value)
    if (not value.startswith('/') or "'" in value or '\\' in value
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError('a path in the guard command must be absolute and quotable')
    return "'" + value + "'"


# The hook runs this launcher (R2-H5): it reads the guard file, compares its sha256 with the digest recorded at install
# and only then runs exactly those bytes. A missing or changed guard refuses (exit 1, turned into 2 by `|| exit 2`).
# It is one line of Python with no single quote, so it fits the single-quoted shell word.
LAUNCHER_REFUSAL = ('CoCoLo guard refused the call: the orchestration guard file is missing or is not the one setup '
                    'installed, so it fails closed. The owner runs setup again (Update the install), or rolls the '
                    'guard back from a plain terminal outside any agent session: sh scripts/enforce-rollback.sh '
                    '<project> (docs/troubleshooting.md).')
LAUNCHER = ('import hashlib,os,sys;p,d=sys.argv[1:3];'
            'b=open(p,"rb").read() if os.path.isfile(p) and os.access(p,os.R_OK) else b"";'
            'sys.exit(%s) if hashlib.sha256(b).hexdigest()!=d else None;'
            'sys.argv=[p]+sys.argv[3:];'
            'exec(compile(b,p,"exec"),{"__name__":"__main__","__file__":p,"__builtins__":__builtins__})'
            % json.dumps(LAUNCHER_REFUSAL))
GUARD_HANDLER = re.compile(r"--host (claude|codex) --event (pre-tool-use|subagent-start|session-start) --state '")


def guard_digest(guard):
    """The sha256 of a guard file as it is now ('0' * 64, which never matches, when it cannot be read)."""
    status, data = _read_file(str(guard), 4 << 20)
    return hashlib.sha256(data).hexdigest() if status == 'ok' else '0' * 64


def hook_command(interpreter, guard, state_dir, host, event, sha256=None):
    """The shell text a host runs; a blocking event refuses (exit 2) on any non-zero exit, even a missing interpreter.
    The launcher checks the guard against `sha256` (by default the guard file's digest now) before running it."""
    if host not in HOSTS or event not in EVENTS:
        raise ValueError('unknown host or event')
    digest = guard_digest(guard) if sha256 is None else str(sha256)
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('a guard digest is 64 hex characters')
    if "'" in LAUNCHER:
        raise ValueError('the launcher cannot be quoted')
    command = ' '.join([_quoted(interpreter), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', '-c',
                        "'" + LAUNCHER + "'", _quoted(guard), digest, '--host', host, '--event', event, '--state',
                        _quoted(state_dir)])
    return command + (' || exit 2' if event == 'pre-tool-use' else ' || true')


HOST_EVENTS = (('PreToolUse', 'pre-tool-use'), ('SubagentStart', 'subagent-start'), ('SessionStart', 'session-start'))


def hook_groups(interpreter, guard, state_dir, host, sha256=None):
    """{event: [group]} for one host: the guard on every tool, records on SubagentStart and SessionStart."""
    groups = {}
    for name, event in HOST_EVENTS:
        handler = {'type': 'command', 'command': hook_command(interpreter, guard, state_dir, host, event, sha256),
                   'timeout': HOOK_TIMEOUT_SECONDS}
        groups[name] = [{'matcher': '*', 'hooks': [handler]}] if event == 'pre-tool-use' else [{'hooks': [handler]}]
    return groups


def blocking_handler_present(hooks, command):
    """True when a hooks value holds `command` as a synchronous command handler under PreToolUse with matcher '*'."""
    if not isinstance(hooks, dict) or not isinstance(hooks.get('PreToolUse'), list):
        return False
    for group in hooks['PreToolUse']:
        if not isinstance(group, dict) or group.get('matcher') != '*' or not isinstance(group.get('hooks'), list):
            continue
        for handler in group['hooks']:
            if (isinstance(handler, dict) and handler.get('type') == 'command' and handler.get('command') == command
                    and not handler.get('async') and not handler.get('disabled')):
                return True
    return False


def render_claude_managed(interpreter, guard, state_dir, sha256=None, existing=None):
    """Claude Code managed settings (installed by the owner with admin rights): only managed hooks run.

    With `existing` (the managed settings file there now), it is merged structurally (R2-M3): every key and every
    hook handler is kept, except an earlier guard handler, which this guard replaces; so turning managed-only hooks on
    does not drop the managed hooks already there. Managed-only still turns project and user hooks off (status says
    so). An existing file that is not a JSON object of hooks lists is refused (ValueError)."""
    data = {}
    if existing is not None:
        try:
            data = json.loads(existing)
        except (ValueError, RecursionError, UnicodeDecodeError) as exc:
            raise ValueError('the existing managed settings are not JSON') from exc
        if not isinstance(data, dict) or not isinstance(data.get('hooks', {}), dict) or not all(
                isinstance(groups, list) for groups in data.get('hooks', {}).values()):
            raise ValueError('the existing managed settings have an unknown shape')
    hooks = {}
    for event, groups in data.get('hooks', {}).items():
        kept = []
        for group in groups:
            if isinstance(group, dict) and isinstance(group.get('hooks'), list):
                handlers = [handler for handler in group['hooks'] if not (
                    isinstance(handler, dict) and isinstance(handler.get('command'), str)
                    and GUARD_HANDLER.search(handler['command']))]
                if not handlers:
                    continue
                group = {**group, 'hooks': handlers}
            kept.append(group)
        if kept:
            hooks[event] = kept
    for event, groups in hook_groups(interpreter, guard, state_dir, 'claude', sha256).items():
        hooks.setdefault(event, []).extend(groups)
    data = {**data, 'allowManagedHooksOnly': True, 'hooks': hooks}
    return (json.dumps(data, indent=2, sort_keys=True) + '\n').encode()


def render_codex_requirements(interpreter, guard, state_dir, sha256=None):
    """Codex managed requirements (installed by the owner with admin rights) declaring the guard as a managed hook.

    ASSUMPTION TO VERIFY (live probe before claiming Codex enforcement): the key names follow the Codex hook config
    shape proven by `-c hooks.PreToolUse=[...]` (RESEARCH 2026-11-21) and the managed `allow_managed_hooks_only` switch.
    """
    lines = ['# CoCoLo orchestration guard (S53g, owner decision 1019). Generated by setup; do not edit.',
             '# Install as the system Codex requirements file with admin rights (see `scripts/enforce.py status`).',
             'allow_managed_hooks_only = true', '', '[features]', 'hooks = true', '']
    for name, event in HOST_EVENTS:
        command = hook_command(interpreter, guard, state_dir, 'codex', event, sha256)
        lines += [f'[[hooks.{name}]]'] + (['matcher = "*"'] if event == 'pre-tool-use' else []) + [
            f'hooks = [{{ type = "command", command = {json.dumps(command)}, timeout = {HOOK_TIMEOUT_SECONDS} }}]', '']
    return ('\n'.join(lines)).encode()


if __name__ == '__main__':
    try:
        _code = main()
    except SystemExit as _exit:
        _code = _exit.code if isinstance(_exit.code, int) else 2
    except BaseException:
        _code = 2
    raise SystemExit(_code)
