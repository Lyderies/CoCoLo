"""S53g ENFORCE (owner decision 1019): CoCoLo's blocking orchestration guard for primary sessions.

Read-only agent work runs only through CoCoLo. This guard runs as a synchronous PreToolUse hook in a primary Claude Code
or Codex session and refuses every call that would start agent work outside CoCoLo (EN-1, EN-2): native spawn tools
(Claude Agent/Task, Codex spawn_agent and the multi-agent tools, agent-launching MCP tools) and shell launches of
`codex exec` / `claude -p` in any syntax. It decides from the structure of the call: every simple command of every
pipeline, list, subshell, substitution, `sh -c` string, `eval`, heredoc or text piped into a shell, and a shell script run
by path, behind the usual wrappers (env, nohup, timeout, sudo, xargs, npx ...). Text that only mentions the commands
(grep, echo, docs, commit messages) is not a launch.

Exceptions (EN-5) are owner-made: `scripts/enforce.py exception-add` stores an exception in the owner's state
(`policy.json`, digest of its secret only) and prints a grant `COCOLO-GRANT:<id>.<secret>` once. A launch carrying a grant
that matches an unexpired, unrevoked exception for that kind (and folder) with uses left is allowed and the use recorded
first; a marker or a made-up grant is refused.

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
MAX_DEPTH = 8
DEADLINE_MS = 4000  # the guard's own limit, well below HOOK_TIMEOUT_SECONDS (Codex runs the call if the host times out)
HOOK_TIMEOUT_SECONDS = 10
LOG_NAME = 'log.jsonl'
OLD_LOG_NAME = 'log.1.jsonl'
LOG_ROTATE_BYTES = 1 << 20
USES_NAME = 'uses.jsonl'
POLICY_NAME = 'policy.json'
INSTALL_NAME = 'install.json'
HOSTS = ('claude', 'codex')
EVENTS = ('pre-tool-use', 'subagent-start', 'session-start')
KINDS = ('agent-tool', 'codex-launch', 'claude-launch', 'mcp-agent', 'inline-code', 'git-gate')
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
    'git_gate': ('CoCoLo refused this git command ({what}): it would skip or replace the publication gate, which only the '
                 'owner may do. Run the ordinary `git push` / `git commit` so the gate runs; an owner exception for the '
                 '`git-gate` kind comes from `scripts/enforce.py exception-add --kinds git-gate`.'),
    'marker': ('CoCoLo refused this agent launch ({what}): a COCOLO-EXCEPTION marker is text, not an exception. ' + WAY),
    'input_invalid': 'CoCoLo guard refused the call: its hook input could not be read ({what}).',
    'guard_error': 'CoCoLo guard refused the call: the guard failed ({what}), so it fails closed.',
    'protected_path': "CoCoLo guard refused the call: it touches CoCoLo's enforcement state, which only the owner changes.",
    'owner_tool': 'CoCoLo guard refused the call: exceptions are made only by the owner, in their own terminal.',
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
FILE_TOOLS = frozenset({'Write', 'Edit', 'MultiEdit', 'NotebookEdit'})
PATCH_TOOLS = frozenset({'apply_patch'})

# --- shell words ---------------------------------------------------------------------------------------------------
SHELLS = frozenset({'sh', 'bash', 'zsh', 'dash', 'ksh', 'mksh', 'yash', 'fish', 'csh', 'tcsh', 'ash', 'busybox'})
INLINE_FLAGS = {
    'python': ('-c',), 'node': ('-e', '--eval', '-p', '--print'), 'perl': ('-e', '-E'), 'ruby': ('-e',),
    'osascript': ('-e',), 'php': ('-r',), 'bun': ('-e', '--eval'), 'deno': ('eval',), 'lua': ('-e',),
}
RESERVED = frozenset({'if', 'then', 'else', 'elif', 'fi', 'do', 'done', 'while', 'until', 'for', 'in', 'case', 'esac',
                      '!', '{', '}', '((', '))', '[[', ']]', 'function', 'select', 'coproc'})
# Wrappers: name -> (options that take a value, positional words to skip before the command)
WRAPPERS = {
    'env': ({'-u', '--unset', '-C', '--chdir', '-P'}, 0), 'command': (set(), 0), 'builtin': (set(), 0),
    'exec': ({'-a'}, 0), 'nohup': (set(), 0), 'time': ({'-f', '-o'}, 0), 'noglob': (set(), 0),
    'nocorrect': (set(), 0), 'caffeinate': ({'-w', '-t'}, 0), 'stdbuf': ({'-i', '-o', '-e'}, 0),
    'nice': ({'-n', '--adjustment'}, 0), 'timeout': ({'-s', '--signal', '-k', '--kill-after'}, 1),
    'gtimeout': ({'-s', '--signal', '-k', '--kill-after'}, 1),
    'sudo': ({'-u', '-g', '-h', '-p', '-C', '-D', '-R', '-T', '-U', '--user', '--group'}, 0), 'doas': ({'-u'}, 0),
    'xargs': ({'-I', '-n', '-P', '-L', '-s', '-d', '-E', '-a', '-J', '-R', '-S'}, 0), 'chronic': (set(), 0),
    'unbuffer': (set(), 0), 'setsid': (set(), 0), 'arch': (set(), 0), 'ionice': ({'-c', '-n', '-p'}, 0),
    'taskset': (set(), 1), 'flock': ({'-w', '-E', '--timeout'}, 1), 'watch': ({'-n', '-d', '--interval'}, 0),
    'script': ({'-t', '-T', '-F'}, 1), 'firejail': (set(), 0), 'sandbox-exec': ({'-f', '-p', '-n', '-D'}, 0),
    'run-one': (set(), 0), 'systemd-run': ({'-p', '--unit', '-u'}, 0), 'parallel': (set(), 0),
}
PACKAGE_RUNNERS = frozenset({'npx', 'bunx', 'pnpx'})
CODEX_PACKAGES = re.compile(r'^@openai/codex(@[^/\s]+)?$|^codex(@[^/\s]+)?$')
CLAUDE_PACKAGES = re.compile(r'^@anthropic-ai/claude-code(@[^/\s]+)?$|^claude(-code)?(@[^/\s]+)?$')
CODEX_NAME = re.compile(r'^codex(\.js|\.exe|-(x86_64|aarch64|arm64|universal)[-a-z0-9_.]*)?$')
CLAUDE_NAME = re.compile(r'^(claude|claude-code)(\.js|\.exe)?$')
CODEX_VALUE_OPTIONS = frozenset({'-c', '--config', '-m', '--model', '-p', '--profile', '-C', '--cd', '-s', '--sandbox',
                                 '-a', '--ask-for-approval', '-i', '--image', '--enable', '--disable', '--add-dir',
                                 '--local-provider', '--oss-provider', '--remote'})
CODEX_SAFE_SUBCOMMANDS = frozenset({'login', 'logout', 'completion', 'help', 'features', 'apply', 'a', 'debug',
                                    'generate-ts', 'mcp', 'update', 'doctor'})
CLAUDE_VALUE_OPTIONS = frozenset({'--model', '--output-format', '--input-format', '--system-prompt',
                                  '--append-system-prompt', '--permission-mode', '--mcp-config', '--settings',
                                  '--setting-sources', '--session-id', '--fallback-model', '--max-turns', '--agents',
                                  '--plugin-dir', '--permission-prompt-tool', '--max-budget-usd', '--json-schema'})
CLAUDE_SAFE_SUBCOMMANDS = frozenset({'config', 'mcp', 'doctor', 'update', 'upgrade', 'install', 'migrate-installer',
                                     'setup-token', 'plugin', 'plugins', 'auth', 'login', 'logout'})
INFO_FLAGS = frozenset({'--version', '-V', '-v', '--help', '-h'})
# Inline interpreter code that names a launch (conservative text rule; only for code passed inline or piped into a shell).
TEXT_LAUNCH = re.compile(
    r"""(?<![\w.-])['"]?(?:[^\s'"]*/)?codex['"]?(?:[\s,]+['"]?-{1,2}[\w=.-]+['"]?(?:[\s,]+['"]?[^\s'",-][^\s'",]*['"]?)?)*"""
    r"""[\s,]+['"]?(?:exec|e|mcp-server|app-server|proto)['"]?(?![\w-])"""
    r"""|(?<![\w.-])['"]?(?:[^\s'"]*/)?claude['"]?(?:[\s,]+[^|;&\n]*?)?[\s,]+['"]?(?:-p|--print)['"]?(?![\w-])""")


class GuardError(Exception):
    """A decision the guard cannot make; it refuses."""


class Unparseable(GuardError):
    """Shell text the guard cannot read structurally."""


# --- shell structure -----------------------------------------------------------------------------------------------

class _Command:
    __slots__ = ('words', 'stdin_text', 'pipe_from')

    def __init__(self):
        self.words = []
        self.stdin_text = []  # heredoc bodies and here-strings given to this command
        self.pipe_from = None  # the command whose output this one reads, in the same pipeline


def _matching(text, start, opener, closer):
    """The index after the `closer` matching the `opener` just before `start`, quote-aware."""
    depth, i, n = 1, start, len(text)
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


def parse_shell(text):
    """(commands, substitutions): every simple command's words and every substitution body, in order.

    A POSIX-shell reader good enough to find command words: quotes, escapes, comments, operators, newlines,
    heredocs, `$(...)`, backticks, `<(...)`/`>(...)` and `$'...'`. Substitution bodies are returned for the caller to
    read in turn; their place in a word becomes the text of the body, so a command word built by substitution is seen.
    """
    commands, substitutions = [], []
    current = _Command()
    word, in_word = [], False
    pending_heredocs = []  # (delimiter, strip_tabs, command)
    pipe_next = False
    expect_target = False
    i, n = 0, len(text)

    def end_word():
        nonlocal word, in_word, expect_target
        if in_word:
            value = ''.join(word)
            if expect_target:
                expect_target = False
                if pending_heredocs and pending_heredocs[-1][0] is None:
                    pending_heredocs[-1] = (value, pending_heredocs[-1][1], pending_heredocs[-1][2])
            else:
                current.words.append(value)
        word, in_word = [], False

    def end_command(op):
        nonlocal current, pipe_next
        end_word()
        if current.words or current.stdin_text:
            commands.append(current)
            previous = current
        else:
            previous = None
        current = _Command()
        if op == '|' and previous is not None:
            current.pipe_from = previous
        pipe_next = op == '|'

    while i < n:
        ch = text[i]
        if ch in ' \t':
            end_word()
            i += 1
            continue
        if ch == '\n':
            end_command(';')
            i += 1
            for delimiter, strip_tabs, owner in pending_heredocs:
                if delimiter is None:
                    raise Unparseable('heredoc without a delimiter')
                body = []
                while i <= n:
                    end = text.find('\n', i)
                    line = text[i:] if end < 0 else text[i:end]
                    i = n if end < 0 else end + 1
                    if (line.lstrip('\t') if strip_tabs else line) == delimiter:
                        break
                    body.append(line)
                    if end < 0:
                        break
                owner.stdin_text.append('\n'.join(body))
            pending_heredocs.clear()
            continue
        if ch == '#' and not in_word:
            end = text.find('\n', i)
            i = n if end < 0 else end
            continue
        if ch == '\\':
            if i + 1 < n and text[i + 1] == '\n':
                i += 2
                continue
            if i + 1 < n:
                word.append(text[i + 1])
            in_word = True
            i += 2
            continue
        if ch == "'":
            end = text.find("'", i + 1)
            if end < 0:
                raise Unparseable('unterminated quote')
            word.append(text[i + 1:end])
            in_word = True
            i = end + 1
            continue
        if ch == '$' and text.startswith("$'", i):
            value, i = _ansi_c(text, i + 2)
            word.append(value)
            in_word = True
            continue
        if ch == '"':
            end = _skip_double(text, i + 1)
            inner = text[i + 1:end - 1]
            # Substitutions inside double quotes still run.
            substitutions.extend(_double_quoted_substitutions(inner))
            word.append(re.sub(r'\\([\\$`"\n])', r'\1', inner))
            in_word = True
            i = end
            continue
        if ch == '$' and text.startswith('$(', i):
            end = _matching(text, i + 2, '(', ')')
            body = text[i + 2:end - 1]
            if body.startswith('(') and body.endswith(')'):
                body = body[1:-1]  # arithmetic $((...)): read its text the same way
            substitutions.append(body)
            word.append(body)
            in_word = True
            i = end
            continue
        if ch == '`':
            end = _backtick_end(text, i + 1)
            body = text[i + 1:end]
            substitutions.append(body)
            word.append(body)
            in_word = True
            i = end + 1
            continue
        if ch in '<>' and i + 1 < n and text[i + 1] == '(':
            end = _matching(text, i + 2, '(', ')')
            substitutions.append(text[i + 2:end - 1])
            end_word()
            i = end
            continue
        if ch in ';&|()<>':
            j = i
            while j < n and text[j] in ';&|<>' and j - i < 3:
                j += 1
            op = text[i:j] if j > i else ch
            if ch in '()':
                op, j = ch, i + 1
            if op in ('<<', '<<-'):
                end_word()
                pending_heredocs.append((None, op == '<<-', current))
                expect_target = True
                i = j
                continue
            if op == '<<<':
                end_word()
                # a here-string: the next word is the command's input
                rest = text[j:].lstrip(' \t')
                consumed = len(text[j:]) - len(rest)
                value, used = parse_shell_words_only(rest)
                if used:
                    current.stdin_text.append(value)
                i = j + consumed + used
                continue
            if op[0] in '<>' or op in ('&>', '&>>', '>&', '<&'):
                # a redirection: if the word before is a file descriptor number, it is not a command word
                if in_word and ''.join(word).isdigit():
                    word, in_word = [], False
                end_word()
                expect_target = True
                i = j
                continue
            if op in (';', ';;', '&', '&&', '||', '|', '|&', '(', ')'):
                end_command('|' if op in ('|', '|&') else ';')
                i = j
                continue
            end_command(';')
            i = j
            continue
        word.append(ch)
        in_word = True
        i += 1
    end_command(';')
    if any(delimiter is None for delimiter, _, _ in pending_heredocs):
        raise Unparseable('heredoc without a delimiter')
    for delimiter, _, owner in pending_heredocs:
        owner.stdin_text.append('')  # a heredoc with no body
    return commands, substitutions


def parse_shell_words_only(text):
    """(first word, characters it used) of text, honouring quotes; ('', 0) when none."""
    word, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ' \t\n;&|<>()':
            break
        if ch == "'":
            end = text.find("'", i + 1)
            if end < 0:
                raise Unparseable('unterminated quote')
            word.append(text[i + 1:end])
            i = end + 1
            continue
        if ch == '"':
            end = _skip_double(text, i + 1)
            word.append(text[i + 1:end - 1])
            i = end
            continue
        if ch == '\\' and i + 1 < n:
            word.append(text[i + 1])
            i += 2
            continue
        word.append(ch)
        i += 1
    return (''.join(word), i) if word else ('', 0)


def _double_quoted_substitutions(inner):
    subs, i, n = [], 0, len(inner)
    while i < n:
        if inner[i] == '\\':
            i += 2
            continue
        if inner.startswith('$(', i):
            end = _matching(inner, i + 2, '(', ')')
            subs.append(inner[i + 2:end - 1])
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
    return word.rstrip('/').rsplit('/', 1)[-1]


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


# --- publication gate (EN-10) --------------------------------------------------------------------------------------
GIT_GLOBAL_VALUE_OPTIONS = frozenset({'-C', '--namespace', '--exec-path', '--super-prefix', '--attr-source'})
GIT_ENV_GATE = re.compile(r'^(GIT_DIR|GIT_WORK_TREE|GIT_CONFIG_COUNT|GIT_CONFIG_PARAMETERS|GIT_CONFIG_KEY_[0-9]+)=(.*)$',
                          re.S)
GIT_PATH_SUBCOMMANDS = frozenset({'push', 'commit', 'merge', 'cherry-pick', 'revert', 'rebase', 'am'})
GIT_NO_VERIFY_SUBCOMMANDS = frozenset({'push', 'commit', 'merge', 'cherry-pick', 'revert', 'rebase', 'am'})
GIT_COMMIT_VALUE_LETTERS = frozenset('mFCctS')
HOOKS_KEY = re.compile(r'core\.hookspath', re.I)


def _no_verify_flag(arg):
    return len(arg) >= 6 and '--no-verify'.startswith(arg) and arg.startswith('--no-v')


def _git_gate_assignments(assigns):
    """A reason when leading VAR=value words replace git's directory, work tree or hooks configuration."""
    for word in assigns:
        match = GIT_ENV_GATE.match(word)
        if not match:
            continue
        name, value = match.groups()
        if name in ('GIT_DIR', 'GIT_WORK_TREE'):
            return 'a different git directory through ' + name
        if name.startswith('GIT_CONFIG_KEY_') and not HOOKS_KEY.fullmatch(value.strip()):
            continue
        if name == 'GIT_CONFIG_COUNT':
            continue
        if name == 'GIT_CONFIG_PARAMETERS' and not HOOKS_KEY.search(value):
            continue
        return 'a hooks path override through ' + name
    return None


def git_gate_bypass(args, assigns=()):
    """A short description when this git command (args after `git`) skips or replaces the publication gate, else None."""
    found = _git_gate_assignments(assigns)
    path_change = None
    sub = None
    sub_index = len(args)
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ('-c', '--config-env'):
            value = args[i + 1] if i + 1 < len(args) else ''
            if HOOKS_KEY.fullmatch(value.split('=', 1)[0].strip()):
                return 'a hooks path override with git ' + arg
            i += 2
            continue
        if arg.startswith('--config-env=') or (arg.startswith('-c') and len(arg) > 2 and not arg.startswith('--')):
            value = arg.split('=', 1)[1] if arg.startswith('--') else arg[2:]
            if HOOKS_KEY.fullmatch(value.split('=', 1)[0].strip()):
                return 'a hooks path override with git ' + arg.split('=', 1)[0]
            i += 1
            continue
        if arg in ('--git-dir', '--work-tree'):
            path_change = path_change or 'a different git directory through ' + arg
            i += 2
            continue
        if arg.startswith(('--git-dir=', '--work-tree=')):
            path_change = path_change or 'a different git directory through ' + arg.split('=', 1)[0]
            i += 1
            continue
        if arg in GIT_GLOBAL_VALUE_OPTIONS:
            i += 2
            continue
        if arg.startswith('-'):
            i += 1
            continue
        sub, sub_index = arg, i
        break
    rest = args[sub_index + 1:]
    if found and (sub is None or sub in GIT_PATH_SUBCOMMANDS or 'hooks path' in found):
        return found
    if sub is None:
        return None
    if path_change and sub in GIT_PATH_SUBCOMMANDS:
        return path_change
    if sub == 'config':
        words = [word for word in rest if word != '--']
        keys = [word for word in words if HOOKS_KEY.fullmatch(word.strip())]
        readonly = any(word in ('--get', '--get-all', '--get-regexp', '--list', '-l', '--get-urlmatch', '--show-origin',
                                '--show-scope') for word in words)
        if keys and not readonly:
            index = words.index(keys[0])
            after = [w for w in words[index + 1:] if not w.startswith('-')]
            unsetting = any(w in ('--unset', '--unset-all', '--replace-all', '--add') for w in words)
            if after or unsetting:
                return 'a change of core.hooksPath with git config'
        return None
    if sub in GIT_NO_VERIFY_SUBCOMMANDS:
        j = 0
        while j < len(rest):
            arg = rest[j]
            if arg == '--':
                break
            if sub == 'commit' and arg in ('-m', '-F', '-C', '-c', '-t', '-S', '--message', '--file', '--author', '--date',
                                           '--reuse-message', '--reedit-message', '--template', '--cleanup', '--fixup',
                                           '--squash', '--pathspec-from-file'):
                j += 2
                continue
            if arg.startswith('--'):
                if _no_verify_flag(arg.split('=', 1)[0]):
                    return 'git ' + sub + ' --no-verify'
            elif sub == 'commit' and arg.startswith('-') and len(arg) > 1:
                for letter in arg[1:]:
                    if letter == 'n':
                        return 'git commit -n (no-verify)'
                    if letter in GIT_COMMIT_VALUE_LETTERS:
                        break
            j += 1
    return None


class _Analysis:
    def __init__(self, cwd, depth, root_text=''):
        self.cwd = cwd
        self.depth = depth
        self.root_text = root_text
        self.found = []  # (kind, what)

    def text(self, text, depth=None):
        depth = self.depth if depth is None else depth
        if depth > MAX_DEPTH:
            raise Unparseable('nested too deeply')
        commands, substitutions = parse_shell(text)
        for body in substitutions:
            self.text(body, depth + 1)
        for command in commands:
            self.command(command.words, depth, command=command)

    def command(self, words, depth, command=None):
        words = list(words)
        assigns = []
        while words and (re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*\+?=.*', words[0], re.S) or words[0] in RESERVED):
            if words[0] not in RESERVED:
                assigns.append(words[0])
            words.pop(0)
        if not words:
            return
        guard = 0
        while words and guard < 16:
            guard += 1
            name = _base(words[0]) if not re.search(r'\s', words[0]) else words[0]
            args = words[1:]
            if '$' in name or re.search(r'\s', name):
                # A command word only known at run time ($VAR, or a substitution such as $(which codex)).
                if re.search(r'(?<![\w-])codex(?![\w-])', name + ' ' + self.root_text) and _codex_launch(args) \
                        and any(arg in ('exec', 'e', 'mcp-server', 'app-server', 'proto') for arg in args):
                    self.found.append(('codex-launch', 'codex through a dynamic command'))
                elif re.search(r'(?<![\w-])claude(?![\w-])', name + ' ' + self.root_text) and any(
                        arg in ('-p', '--print') for arg in args):
                    self.found.append(('claude-launch', 'claude through a dynamic command'))
                elif TEXT_LAUNCH.search(self.root_text):
                    # e.g. x=$'codex exec y'; eval "$x": the launch is text that a run-time word executes.
                    self.found.append(('inline-code', 'a run-time command in text that starts an agent'))
                return
            if name in WRAPPERS:
                values, positionals = WRAPPERS[name]
                if name == 'env':
                    rest = []
                    j = 0
                    while j < len(args):
                        arg = args[j]
                        if arg in ('-S', '--split-string') and j + 1 < len(args):
                            self.text(' '.join(args[j + 1:]), depth + 1)
                            return
                        if arg.startswith('-S') and len(arg) > 2:
                            self.text(arg[2:] + ' ' + ' '.join(args[j + 1:]), depth + 1)
                            return
                        if arg.startswith('-'):
                            if arg in values:
                                j += 1
                            j += 1
                            continue
                        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', arg, re.S):
                            assigns.append(arg)
                            j += 1
                            continue
                        rest = args[j:]
                        break
                    words = rest
                    continue
                if name in ('script', 'flock') and '-c' in args:
                    index = args.index('-c')
                    if index + 1 < len(args):
                        self.text(args[index + 1], depth + 1)
                    return
                if name == 'watch':
                    start = _skip_options(args, values)
                    self.text(' '.join(args[start:]), depth + 1)
                    return
                start = _skip_options(args, values) + positionals
                words = args[start:]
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
                        package = args[j + 1]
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
                spec = package or (rest[0] if rest else '')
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
                    words = [spec, *rest]
                    continue
                return
            if name in ('node', 'bun', 'deno', 'nodejs') or re.fullmatch(r'node[0-9]*', name):
                inline = INLINE_FLAGS['node'] if name != 'deno' else INLINE_FLAGS['deno']
                start = _skip_options(args, {'-r', '--require', '--import', '--loader', '-C', *inline})
                for k, arg in enumerate(args[:start]):
                    if arg in inline and k + 1 < len(args):
                        self.inline(args[k + 1], name)
                        return
                if start < len(args):
                    script = args[start]
                    if 'claude-code' in script or _base(script) in ('claude', 'claude.js'):
                        if _claude_launch(args[start + 1:]):
                            self.found.append(('claude-launch', 'claude through ' + name))
                        return
                    if '@openai/codex' in script or _base(script) in ('codex', 'codex.js'):
                        if _codex_launch(args[start + 1:]):
                            self.found.append(('codex-launch', 'codex through ' + name))
                        return
                return
            if name in SHELLS:
                self.shell(args, depth, command)
                return
            if name == 'git':
                what = git_gate_bypass(args, assigns)
                if what:
                    self.found.append(('git-gate', what))
                return
            if name in ('export', 'declare', 'typeset', 'readonly'):
                what = _git_gate_assignments([arg for arg in args if not arg.startswith('-')])
                if what:
                    self.found.append(('git-gate', what))
                return
            if name == 'eval':
                self.text(' '.join(args), depth + 1)
                return
            if name in ('source', '.'):
                if args:
                    self.script(args[0], depth)
                return
            family = _interpreter_family(name)
            if family is not None:
                flags = INLINE_FLAGS[family]
                for k, arg in enumerate(args):
                    if arg in flags and k + 1 < len(args):
                        self.inline(args[k + 1], name)
                        return
                    if family == 'python' and arg.startswith('-') and not arg.startswith('--') and arg.endswith('c') \
                            and k + 1 < len(args):
                        self.inline(args[k + 1], name)
                        return
                if not [arg for arg in args if not arg.startswith('-')] and command is not None:
                    self.fed(command, name, depth)
                return
            if CODEX_NAME.match(name):
                if _codex_launch(args):
                    self.found.append(('codex-launch', 'codex ' + (args[0] if args else '(interactive)')))
                return
            if CLAUDE_NAME.match(name):
                if _claude_launch(args):
                    self.found.append(('claude-launch', 'claude ' + ('-p' if any(
                        a in ('-p', '--print') for a in args) else (args[0] if args else '(interactive)'))))
                return
            return

    def shell(self, args, depth, command):
        j = 0
        while j < len(args):
            arg = args[j]
            if arg == '--':
                j += 1
                break
            if arg in ('-c',) or (re.fullmatch(r'-[a-zA-Z]+', arg) and 'c' in arg[1:]):
                if j + 1 < len(args):
                    self.text(args[j + 1], depth + 1)
                return
            if arg in ('-o', '+o', '-O', '+O', '--rcfile', '--init-file'):
                j += 2
                continue
            if arg.startswith('-') or arg.startswith('+'):
                j += 1
                continue
            break
        if j < len(args):
            self.script(args[j], depth)
            return
        if command is not None:
            self.fed(command, 'a shell', depth)

    def fed(self, command, name, depth):
        """A shell or interpreter reading its input: whatever feeds it is code."""
        for body in command.stdin_text:
            self.text_or_inline(body, depth, name)
        source = command.pipe_from
        if source is not None and source.words:
            first = _base(source.words[0])
            if first == 'cat' and len(source.words) > 1:
                for path in source.words[1:]:
                    self.script(path, depth, name)
            elif first in ('echo', 'printf', 'print'):
                self.text_or_inline(' '.join(source.words[1:]), depth, name)
            for body in source.stdin_text:
                self.text_or_inline(body, depth, name)

    def text_or_inline(self, text, depth, name):
        if name == 'a shell':
            try:
                self.text(text, depth + 1)
            except Unparseable:
                if re.search(r'(?<![\w-])(codex|claude)(?![\w-])', text):
                    raise
            return
        self.inline(text, name)

    def inline(self, code, name):
        if TEXT_LAUNCH.search(code):
            self.found.append(('inline-code', 'inline ' + _base(name) + ' code that starts an agent'))

    def script(self, path, depth, name='a shell'):
        if not path or path.startswith('-'):
            return
        full = path if os.path.isabs(path) else os.path.join(self.cwd or '/nonexistent', path)
        try:
            fd = os.open(full, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
        except (OSError, ValueError):
            return  # not readable here: its effects are the documented residual (EN-2)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SCRIPT_BYTES:
                return
            data = os.read(fd, MAX_SCRIPT_BYTES + 1)
        finally:
            os.close(fd)
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            return
        self.text_or_inline(text, depth, name)


def shell_launches(text, cwd=None):
    """[(kind, what)] for every agent launch in shell `text`; raises Unparseable."""
    analysis = _Analysis(cwd, 0, text)
    analysis.text(text)
    return analysis.found


def tool_launch(tool_name, tool_input, cwd=None):
    """(kind, what) when this tool call starts agent work, else None. Raises GuardError on a shape it cannot read."""
    if not isinstance(tool_name, str) or not tool_name or len(tool_name) > 256:
        raise GuardError('no tool name')
    if not isinstance(tool_input, dict):
        raise GuardError('tool input is not an object')
    if tool_name in NATIVE_SPAWN_TOOLS:
        return 'agent-tool', tool_name + ' tool'
    if tool_name.startswith('mcp__'):
        parts = tool_name.split('__')
        server, tool = (parts[1] if len(parts) > 1 else ''), '__'.join(parts[2:])
        if (tool in MCP_LAUNCH_TOOLS or SPAWN_NAME.search(tool)
                or ('codex' in server.lower() and tool.lower().startswith('codex'))):
            return 'mcp-agent', 'MCP tool ' + tool_name
        return None
    if SPAWN_NAME.search(tool_name):
        return 'agent-tool', tool_name + ' tool'
    if tool_name in SHELL_TOOLS or tool_name in STDIN_TOOLS:
        command = tool_input.get('command', tool_input.get('cmd', tool_input.get('chars')))
        if isinstance(command, list):
            if not all(isinstance(part, str) for part in command):
                raise GuardError('command list is not text')
            if not command:
                return None
            analysis = _Analysis(cwd, 0, ' '.join(command))
            analysis.command(command, 0)
            found = analysis.found
        elif isinstance(command, str):
            if len(command) > MAX_INPUT_BYTES:
                raise GuardError('command too long')
            try:
                found = shell_launches(command, cwd)
            except Unparseable:
                if re.search(r'(?<![\w-])(codex|claude)(?![\w-])', command):
                    raise
                return None
        elif command is None and tool_name in STDIN_TOOLS:
            return None
        else:
            raise GuardError('command is not text')
        return found[0] if found else None
    return None


def protected(tool_name, tool_input, state_dir):
    """A reason code when the call touches the enforcement state or makes an exception, else None."""
    if not state_dir:
        return None
    roots = {os.path.normpath(state_dir)}
    try:
        roots.add(os.path.realpath(state_dir))
    except (OSError, ValueError):
        pass

    def inside(path):
        if not isinstance(path, str) or not path:
            return False
        normal = os.path.normpath(path)
        return any(normal == root or normal.startswith(root + os.sep) for root in roots)

    if tool_name in FILE_TOOLS:
        for key in ('file_path', 'notebook_path', 'path'):
            if inside(tool_input.get(key)):
                return 'protected_path'
    if tool_name in PATCH_TOOLS:
        patch = tool_input.get('command', tool_input.get('patch', tool_input.get('input')))
        text = json.dumps(patch) if not isinstance(patch, str) else patch
        for match in re.finditer(r'\*\*\* (?:Add|Update|Delete) File: (.+)|\*\*\* Move to: (.+)', text):
            if inside((match.group(1) or match.group(2)).strip()):
                return 'protected_path'
    if tool_name in SHELL_TOOLS or tool_name in STDIN_TOOLS:
        command = tool_input.get('command', tool_input.get('cmd', tool_input.get('chars')))
        text = ' '.join(command) if isinstance(command, list) else command if isinstance(command, str) else ''
        if any(root in text for root in roots):
            return 'protected_path'
        if re.search(r'enforce\.py', text) and re.search(r'exception-add', text):
            return 'owner_tool'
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


def append_log(state_dir, record):
    """One log line (digests and codes only); rotated at LOG_ROTATE_BYTES. Failures are the caller's."""
    path = os.path.join(state_dir, LOG_NAME)
    fd = _open_append(path)
    try:
        _lock(fd)
        if os.fstat(fd).st_size > LOG_ROTATE_BYTES:
            os.replace(path, os.path.join(state_dir, OLD_LOG_NAME))
            os.close(fd)
            fd = _open_append(path)
            _lock(fd)
        os.write(fd, (json.dumps(record, sort_keys=True, separators=(',', ':')) + '\n').encode())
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

def decide(payload, *, host, state_dir, now_ms):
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
        guarded = protected(tool_name, tool_input if isinstance(tool_input, dict) else {}, state_dir)
        launch = tool_launch(tool_name, tool_input, cwd)
        if guarded and not launch:
            return 2, REASONS[guarded], _record(host, 'pre-tool-use', guarded, session, now_ms, None, tool_name)
        if launch is None:
            return 0, None, None
        kind, what = launch
        text = json.dumps(tool_input, ensure_ascii=False)
        grants = GRANT.findall(text)
        if grants and not guarded:
            used = use_exception(state_dir, grants, kind, cwd, now_ms=now_ms, session=session)
            if used is not None:
                return 0, None, _record(host, 'pre-tool-use', 'exception_used', session, now_ms, kind, tool_name, used)
            return 2, REASONS['grant_invalid'].format(what=what), _record(
                host, 'pre-tool-use', 'grant_invalid', session, now_ms, kind, tool_name)
        reason = REASONS['git_gate' if kind == 'git-gate' else 'marker' if OLD_MARKER in text
                         else 'launch_refused'].format(what=what)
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


def _record(host, event, code, session, now_ms, kind, tool_name, exception=None):
    return {'v': FORMAT, 'at_ms': now_ms, 'host': host, 'event': event, 'code': code, 'session': session,
            'kind': kind, 'tool': _session_digest(tool_name) if tool_name else None, 'exception': exception}


def default_ancestry(start_pid=None):
    """[(pid, command line)] from the hook's parent upwards (at most 16), through ps; never raises."""
    import subprocess
    chain, pid = [], start_pid or os.getppid()
    for _ in range(16):
        if pid <= 1:
            break
        try:
            result = subprocess.run(['/bin/ps', '-o', 'ppid=', '-o', 'args=', '-p', str(pid)], capture_output=True,
                                    timeout=1, text=True, stdin=subprocess.DEVNULL)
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
    return _record(host, event, nested_session(ancestry()), session, now_ms, None, None)


def _deny_exit(reason):
    try:
        sys.stderr.write(reason + '\n')
        sys.stderr.flush()
    except BaseException:
        pass
    return 2


def _expired(signum, frame):
    raise SystemExit(_deny_exit(REASONS['guard_error'].format(what='deadline or signal')))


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
        code, reason, record = decide(payload, host=host, state_dir=state_dir, now_ms=now)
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


def hook_command(interpreter, guard, state_dir, host, event):
    """The shell text a host runs; a blocking event refuses (exit 2) on any non-zero exit, even a missing interpreter."""
    if host not in HOSTS or event not in EVENTS:
        raise ValueError('unknown host or event')
    command = ' '.join([_quoted(interpreter), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', _quoted(guard),
                        '--host', host, '--event', event, '--state', _quoted(state_dir)])
    return command + (' || exit 2' if event == 'pre-tool-use' else ' || true')


HOST_EVENTS = (('PreToolUse', 'pre-tool-use'), ('SubagentStart', 'subagent-start'), ('SessionStart', 'session-start'))


def hook_groups(interpreter, guard, state_dir, host):
    """{event: [group]} for one host: the guard on every tool, records on SubagentStart and SessionStart."""
    groups = {}
    for name, event in HOST_EVENTS:
        handler = {'type': 'command', 'command': hook_command(interpreter, guard, state_dir, host, event),
                   'timeout': HOOK_TIMEOUT_SECONDS}
        groups[name] = [{'matcher': '*', 'hooks': [handler]}] if event == 'pre-tool-use' else [{'hooks': [handler]}]
    return groups


def render_claude_managed(interpreter, guard, state_dir):
    """Claude Code managed settings (installed by the owner with admin rights): only managed hooks run."""
    data = {'allowManagedHooksOnly': True, 'hooks': hook_groups(interpreter, guard, state_dir, 'claude')}
    return (json.dumps(data, indent=2, sort_keys=True) + '\n').encode()


def render_codex_requirements(interpreter, guard, state_dir):
    """Codex managed requirements (installed by the owner with admin rights) declaring the guard as a managed hook.

    ASSUMPTION TO VERIFY (live probe before claiming Codex enforcement): the key names follow the Codex hook config
    shape proven by `-c hooks.PreToolUse=[...]` (RESEARCH 2026-11-21) and the managed `allow_managed_hooks_only` switch.
    """
    lines = ['# CoCoLo orchestration guard (S53g, owner decision 1019). Generated by setup; do not edit.',
             '# Install as the system Codex requirements file with admin rights (see `scripts/enforce.py status`).',
             'allow_managed_hooks_only = true', '', '[features]', 'hooks = true', '']
    for name, event in HOST_EVENTS:
        command = hook_command(interpreter, guard, state_dir, 'codex', event)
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
