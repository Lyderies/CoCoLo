"""S36a pending registry checks, called explicitly by the test/audit (no import I/O)."""
import ast
import hashlib
import importlib
import json
import unittest

MODULES = ('tests.test_orch_16_goal', 'tests.test_core_api_goal', 'tests.test_goal_ledger')


def cases():
    def walk(suite):
        for case in suite:
            if isinstance(case, unittest.TestSuite):
                yield from walk(case)
            else:
                yield case
    return list(walk(unittest.defaultTestLoader.loadTestsFromNames(MODULES)))


def assertion_fingerprint(function):
    class Normalize(ast.NodeTransformer):
        def visit_Name(self, node):
            # Lint-only alpha rename of the old single-letter comprehension variable.
            return ast.copy_location(ast.Name(id='row', ctx=node.ctx), node) if node.id == 'l' else node
    calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute)
             and ((isinstance(node.func.value, ast.Name) and node.func.value.id == 'self'
                   and (node.func.attr.startswith('assert') or node.func.attr in ('fail', 'refused')))
                  or (isinstance(node.func.value, ast.Name) and node.func.value.id == 'core_contract'
                      and node.func.attr == 'check'))]
    normalized = [ast.dump(Normalize().visit(node), include_attributes=False) for node in calls]
    return len(calls), hashlib.sha256('\n'.join(normalized).encode()).hexdigest()


def read_registry(root):
    return json.loads((root / 'tests/requirements/s36a.json').read_text())


def validate_registry(root, registry):
    rows = registry['pending_tests']
    by_id = {row['test']: row for row in rows}
    errors = []
    if len(by_id) != len(rows):
        errors.append('duplicate pending test')
    discovered = cases()
    pending = {case.id() for case in discovered
               if getattr(getattr(type(case), case._testMethodName), '__unittest_expecting_failure__', False)}
    if pending != set(by_id):
        errors.append('marker/registry mismatch: ' + repr(sorted(pending ^ set(by_id))))
    registered_ids = {row['id'] for row in registry['requirements']}
    for case in discovered:
        if case.id() not in by_id:
            method = getattr(type(case), case._testMethodName)
            ids = getattr(method, '__requirements__', getattr(type(case), '__requirements__', ()))
            if not any(key.startswith('GL-') and key in registered_ids for key in ids):
                errors.append('graduated G0 test needs normal GL requirement metadata: ' + case.id())
    functions = {}
    for module_name in MODULES:
        module = importlib.import_module(module_name)  # A test import error is never an expected goal-loop failure.
        tree = ast.parse((root / 'packages/codex-agents/tests' / (module_name.split('.')[-1] + '.py')).read_text())
        for cls in tree.body:
            if isinstance(cls, ast.ClassDef):
                for fn in cls.body:
                    if isinstance(fn, ast.FunctionDef):
                        functions[f'{module_name}.{cls.name}.{fn.name}'] = fn
        if not module.__file__.startswith(str(root / 'packages/codex-agents/tests')):
            errors.append('test resolved outside this worktree: ' + module_name)
    for key, row in by_id.items():
        if not row['gl_ids'] or not set(row['gl_ids']) <= registered_ids:
            errors.append('missing/unknown GL requirement: ' + key)
        if row['owner_step'] not in {'S36b', 'S36c', 'S36d', 'S36e', 'S36f'}:
            errors.append('unknown owning step: ' + key)
        if key not in functions:
            errors.append('missing pending method: ' + key)
        elif assertion_fingerprint(functions[key]) != (row['assertion_calls'], row['assertions_sha256']):
            errors.append('source assertions changed; update assertions.md and registry deliberately: ' + key)
    return errors
