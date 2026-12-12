"""Installer-owned adapter inventory. No imports from project configuration."""
from .claude import ClaudeAdapter
from .codex import CodexAdapter


def installed_adapters():
    return {'builtin.claude': ClaudeAdapter(), 'builtin.codex': CodexAdapter()}


RUNTIME_FILES = (
    'codex_agents/adapters/__init__.py',
    'codex_agents/adapters/admission_sql.py',
    'codex_agents/adapters/app_server.py',
    'codex_agents/adapters/claude.py',
    'codex_agents/adapters/claude_activity.py',
    'codex_agents/adapters/claude_gate.py',
    'codex_agents/adapters/claude_host.py',
    'codex_agents/adapters/claude_runner.py',
    'codex_agents/adapters/codex.py',
    'codex_agents/adapters/codex_activity.py',
    'codex_agents/adapters/codex_gate.py',
    'codex_agents/adapters/codex_runner.py',
    'codex_agents/adapters/contained_transport.py',
    'codex_agents/adapters/gate_transport.py',
    'codex_agents/adapters/read_only.py',
    'codex_agents/adapters/runner_transport.py',
    'codex_agents/adapters/runner_usage.py',
    'codex_agents/adapters/session_guard.py',
)
