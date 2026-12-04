#!/usr/bin/env python3
"""Run S36a's pending tests WITHOUT expectedFailure; reject unrelated failures/passes.

Run only these named modules. The CLI defaults to stdout; --output writes durable
per-test raw-red evidence. check_pending is also used by the registry gate. No import-time I/O.
"""
import argparse
import json
from pathlib import Path
import sys
import time
import unittest


def reason_matches(row, error):
    reason = row['red_reason']
    if reason == 'pending_goal_integration':
        # Once G2 exists, downstream tests must fail at their observed missing
        # behavior, not at the obsolete import. Pin type AND full message per
        # test; assertion AST fingerprints remain independently enforced.
        expected = row['red_observation']
        return type(error).__name__ == expected['exception'] and str(error) == expected['message']
    if reason == 'missing_packaged_goal_module':
        missing = error.__context__
        return (isinstance(error, AssertionError) and
                str(error).startswith('missing behaviour (goal loop G1/G2 not built):') and
                isinstance(missing, ModuleNotFoundError) and missing.name in {
                    'codex_agents.orch_goal', 'codex_agents.orch_goal_engine'})
    if reason == 'missing_goal_api_method':
        from codex_agents.core_api import ApiError
        return ((isinstance(error, ApiError) and error.code == 'method_not_found') or
                (isinstance(error, AssertionError) and "'method_not_found'" in str(error)))
    if reason == 'missing_goal_event_kinds':
        from codex_agents.core_api import EVENT_KINDS
        return (isinstance(error, AssertionError) and 'goal.' in str(error) and
                not any(kind.startswith('goal.') for kind in EVENT_KINDS) and
                ('unknown' in str(error) or 'not found' in str(error)))
    if reason == 'missing_goal_stop_method':
        from codex_agents.core_api import SCOPE_METHODS
        return (isinstance(error, AssertionError) and str(error).startswith("'goal.stop' not found") and
                'goal.stop' not in SCOPE_METHODS['owner'])
    if reason == 'unsupported_goal_record_type':
        from codex_agents.learning_contracts import ContractError, RECORD_TYPES
        from codex_agents.learning_store import LedgerError
        if any(kind in RECORD_TYPES for kind in ('goal', 'goal_evidence', 'goal_decision')):
            return False
        return ((isinstance(error, ContractError) and str(error) == 'unsupported learning record type') or
                (isinstance(error, LedgerError) and isinstance(error.__cause__, ContractError) and
                 str(error.__cause__) == 'unsupported learning record type') or
                (isinstance(error, AssertionError) and str(error).startswith("'goal' not found")))
    return False


class RedResult(unittest.TestResult):
    def __init__(self, pending, root):
        super().__init__()
        self.pending, self.root = pending, root
        self.rows, self.module_seconds = [], {}

    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        module = type(test).__module__
        self.module_seconds[module] = self.module_seconds.get(module, 0) + time.monotonic() - self.started
        super().stopTest(test)

    def record(self, test, err, outcome):
        kind, error, tb = err
        frames = []
        while tb:
            frames.append((Path(tb.tb_frame.f_code.co_filename), tb.tb_frame.f_code.co_name, tb.tb_lineno))
            tb = tb.tb_next
        row = self.pending[test.id()]
        # setUp/tearDown/cleanup failures cannot qualify as a red behavior proof.
        in_body = any(name == test._testMethodName for _, name, _ in frames)
        # Assertion helpers in unittest are shared by many unrelated failures.
        # Pin the nearest worktree source frame, not unittest's generic leaf.
        leaf, function, line = next((frame for frame in reversed(frames) if frame[0].is_relative_to(self.root)), frames[-1])
        failure_site = f'{leaf.relative_to(self.root)}:{line}' if leaf.is_relative_to(self.root) else leaf.name
        expected = row.get('red_observation', {})
        site_matches = expected.get('failure_site') == failure_site
        row = {'test': test.id(), 'raw_outcome': outcome, 'exception': kind.__name__,
                          'message': str(error),
                          'reason': row['red_reason'], 'verified': in_body and site_matches and reason_matches(row, error),
                          'api_code': getattr(error, 'code', None), 'missing_module': getattr(error, 'name', None) or getattr(error.__context__, 'name', None),
                          'failure_site': failure_site,
                          'failure_function': function}
        # A table can fail in multiple subtests; any wrong reason rejects its parent.
        previous = next((item for item in self.rows if item['test'] == test.id()), None)
        if previous is None:
            self.rows.append(row)
        elif not row['verified']:
            previous.update(row)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            outcome = 'failure' if issubclass(err[0], test.failureException) else 'error'
            self.record(test, err, outcome)
        super().addSubTest(test, subtest, err)

    def addError(self, test, err):
        self.record(test, err, 'error')
        super().addError(test, err)

    def addFailure(self, test, err):
        self.record(test, err, 'failure')
        super().addFailure(test, err)

    def addSuccess(self, test):
        self.rows.append({'test': test.id(), 'raw_outcome': 'unexpected_pass', 'verified': False})
        super().addSuccess(test)

    def addSkip(self, test, reason):
        self.rows.append({'test': test.id(), 'raw_outcome': 'skip', 'verified': False})
        super().addSkip(test, reason)


def check_pending(root, registry):
    from tests.goal_pending_support import cases
    pending = {row['test']: row for row in registry['pending_tests']}
    selected = [case for case in cases() if case.id() in pending]
    marked = [getattr(type(case), case._testMethodName) for case in selected]
    for method in marked:
        method.__unittest_expecting_failure__ = False
    result = RedResult(pending, root)
    start = time.monotonic()
    try:
        unittest.TestSuite(selected).run(result)
    finally:
        for method in marked:
            method.__unittest_expecting_failure__ = True
    verified = (len(result.rows) == len(pending) == result.testsRun and
                {row['test'] for row in result.rows} == set(pending) and
                all(row['verified'] for row in result.rows))
    return {'base': 'a6d5a41a', 'tests': result.testsRun, 'all_genuinely_red': verified,
            'fixture_decisions_pending': [{'test': row['test'], 'reason': row['fixture_decision_pending']}
                                          for row in pending.values() if row.get('fixture_decision_pending')],
            'seconds': round(time.monotonic() - start, 3),
            'module_seconds': {key: round(value, 3) for key, value in result.module_seconds.items()},
            'results': result.rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'packages/codex-agents'))
    from tests.goal_pending_support import read_registry, validate_registry
    registry = read_registry(root)
    errors = validate_registry(root, registry)
    if errors:
        raise SystemExit('\n'.join(errors))
    report = check_pending(root, registry)
    encoded = json.dumps(report, indent=1) + '\n'
    if args.output:
        args.output.write_text(encoded)
        print(json.dumps({key: value for key, value in report.items() if key != 'results'}))
    else:
        print(encoded, end='')
    return 0 if report['all_genuinely_red'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
