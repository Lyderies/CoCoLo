"""Disposable owner registration; runner authority is acquired only by Runner.run."""
from codex_agents import runner_store
from codex_agents.learning_store import LearningLedger, LearningState
from codex_agents.runner import Runner


def registered_store(project, state):
    ledger = LearningLedger(LearningState(state))
    try:
        ledger.register_project(project.resolve(), now_ms=1)
    finally:
        ledger.close()
    return runner_store.open_store(project.resolve(), state)


def owner_runner(project, policy, state, **kwargs):
    store = registered_store(project, state)
    return Runner(project, policy, state_dir=store.root, settings_root=state, **kwargs)


def exercise_owner_run(runner, exercise):
    """Exercise session policy after real run admission, before its automatic start.

    The callback runs on the run thread with the registered store and real flock.
    Unwinding through run's finally releases authority even if an assertion fails.
    No construction/authority check or lock operation is replaced.
    """
    class Finished(Exception):
        pass

    load = runner.load_state

    def loaded():
        load()
        exercise()
        raise Finished()

    runner.load_state = loaded
    try:
        try:
            runner.run(first_message='fixture')
        except Finished:
            return
        raise AssertionError('owner fixture did not reach admitted Runner.run')
    finally:
        runner.load_state = load
