"""Explicit subprocess fixture: a fake-only runner and real in-process S3 authority."""
import io
from pathlib import Path
import sys

from tests.test_s32_runner_lifetime import RunnerLifetimeTests
from tests.test_project_history import PROJECT_A
from codex_agents.orchestration_api import OrchestrationLimits, OrchestrationScope
from codex_agents.runner import Runner, load_policy
from codex_agents.runner_store import open_owner_store


def main(project, fake):
    project = Path(project)
    project.mkdir(parents=True, exist_ok=True)
    case = RunnerLifetimeTests()
    case.directory = project.parent / 'history'
    case.directory.mkdir(mode=0o700, exist_ok=True)
    case.scope = OrchestrationScope(PROJECT_A, 'primary', 'a' * 64, 'supervisor', 1)
    case.now, case.limits = 1000, OrchestrationLimits(4, 64)
    case.store = case.open_history()
    case.token, case.authorizations, case.revoke = object(), 0, False
    case.service = case.make_service()
    life = case.lifetime()
    policy = load_policy()
    policy.update(command=[sys.executable, '-I', '-B', str(fake)], close_wait_s=0.2, children_check=None, owner_quiet_s=0)
    try:
        store = open_owner_store(project)
        runner = Runner(project, policy, state_dir=store.root, lifetime=life, out=io.StringIO())
        return runner.run(first_message='Continue the toy task.')
    finally:
        case.doCleanups()
        case.store.close()
