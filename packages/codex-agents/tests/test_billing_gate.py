"""CoCoLo 0.4.0 billing final gate: BR-16..BR-22 (owner decision 50, tests before code).

Design under test (ANALYSIS-0.4.0-billing-callbacks.md, approved as decision 50): ONE final gate is the only thing
that can build a yes. It runs after ALL caller callbacks (untrusted), compares everything the judgment used with the
current state (the judgment's own snapshot, never a baseline captured late), re-tests freshness, and nothing external
runs after it. A ready job whose inputs moved is judged again once at take and refused at publish; launch gates
again; one deny record per reason per account per window; the ledger's own reuse path goes through the same gate.
Subscription-only: paid usage is always refused.

The interface these tests assume, and nothing more:
  G1  `AccountBillingAdmission._gate` / `_gate_permit` are the gate functions (the structural check finds them by name).
  G2  `account_billing_admission.Yes` is the sealed yes the gate builds; `verify_committed` returns one for a yes.
  G3  `verify_committed` refuses (probe_conflict) a yes it has no judgment for.
  G4  `admission_metadata.reuse_gate` is the shared gate of the ledger's own reuse path.
  G5  A denial's record is stored at most once per (reason, account) per `PROBE_COOLDOWN_MS` (the window); records
      keep their ordinary retention (DEFAULT_RETENTION_MS).

Tests:  Part A (BR-16/17/18/19)  the injection matrix and its named cases (owner and service, real records)
        Part B (BR-20)           the registry and the structural check, with violators it must catch
        Part C (BR-21)           the ledger's own reuse path
        Part D (BR-22)           the deny-record bound
0.8.75 split by test class (decision 423/439 precedent, tests moved verbatim): this module keeps the Part A owner
matrix and its teeth check and Part B; the named cases BR-16..BR-19, the service matrix and Parts C and D are in
test_billing_gate_named.py, which uses the harness defined here.
"""
import ast
import inspect
import os
import textwrap
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import test_billing_rejudge as _rj

from codex_agents import account_billing_admission, account_billing_execution, account_billing_jobs, account_service
from codex_agents import learning_store
from codex_agents.account_billing_admission import ProbeAdmission
from codex_agents.admission_inputs import AdmissionInputPolicy
from codex_agents.providers import claude_rate_limit_records

PLATFORM = _rj.PLATFORM
FAVOURABLE, PAID, KEY = _rj.FAVOURABLE, _rj.PAID, _rj.KEY
YES_KINDS = frozenset({'reused', 'completed'})
# Callback invocations the matrix aims at, per path: what f0f43fbd made (the final one of the permit path and the
# second of the publication check ran after the last comparison) or what the gate design makes, whichever is more.
# A path that now makes fewer callbacks skips the rest, after its control counted them.
MAX_K = {'reply_of_a_repeat': 3, 'reply_of_a_new_request': 3, 'permit_of_a_new_probe': 4, 'permit_returned_again': 2,
         'launch_of_a_permit': 1, 'publication_check_of_a_yes': 2}
SERVICE_MAX_K = 5


def is_yes(result):
    return type(result) is ProbeAdmission or (isinstance(result, dict) and result.get('probe') in YES_KINDS) or (
        isinstance(result, dict) and result.get('probe') == 'ok')


# ======================================================================================================
# Part A: the injection matrix
# ======================================================================================================
class Tap:
    """The caller's authorization callback: counts its invocations while armed and runs `action` at the k-th."""

    def __init__(self):
        self.armed, self.n, self.fire_at, self.action, self.effect, self.fired, self.took_effect = (
            False, 0, None, None, None, False, None)

    def __call__(self):
        if self.armed:
            self.n += 1
            if self.n == self.fire_at:
                self.fired = True
                self.action()
                self.took_effect = self.effect()
        return True

    def aim(self, k, mutation):
        self.n, self.fire_at, self.action, self.effect = 0, k, mutation[0], mutation[1]
        self.fired, self.took_effect = False, None


class ServiceTap(_rj._Hook):
    """The service-level callback: the `allowed` flag every authorization callback reads."""

    def __init__(self):
        super().__init__()
        self.effect, self.took_effect = None, None

    def __bool__(self):
        if self.armed:
            self.calls += 1
            if self.calls == self.fire_at:
                self.fired = True
                self.action()
                self.took_effect = self.effect()
        return True

    def aim(self, k, mutation):
        self.calls, self.fire_at, self.action, self.effect = 0, k, mutation[0], mutation[1]
        self.fired, self.took_effect = False, None


MUTATIONS = ('paid usage', 'late paid usage', 'api key', 'attestation removed', 'unreviewed version', 'signer')


class MutationsOwner:
    """The mutations, as (apply, took_effect) pairs, made at a callback. Each one is undone with the test."""

    def billing_rows(self):
        return self.ledger._connection.execute(
            "SELECT COUNT(*) FROM records WHERE record_type='provider_billing'").fetchone()[0]

    def late_paid(self):
        """Paid usage stored now but stamped earlier than every record the yes cites (BR-2)."""
        records = claude_rate_limit_records(PAID, account_fingerprint=self.fingerprint_of(),
                                            observed_at_ms=self.stamp()-3500)
        if self.ledger._connection.in_transaction:
            for record in records:
                self.ledger._append_checked_locked(self.project_id_of(), record, producer='provider',
                                                   timestamp=self.stamp())
        else:
            self.ledger._store_provider_observations(self.project_id_of(), records, timestamp=self.stamp())

    def mutation(self, name):
        if name == 'paid usage':
            before = self.billing_rows()
            return (lambda: self.paid_now()), (lambda: self.billing_rows() > before)
        if name == 'late paid usage':
            before = self.billing_rows()
            return self.late_paid, (lambda: self.billing_rows() > before)
        if name == 'api key':
            patch = mock.patch.dict(os.environ, KEY)
            self.addCleanup(patch.stop)
            return patch.start, (lambda: bool(os.environ.get('ANTHROPIC_API_KEY')))
        if name == 'attestation removed':
            sql = 'SELECT COUNT(*) FROM owner_attestations'
            return ((lambda: self.ledger._connection.execute('DELETE FROM owner_attestations')),
                    (lambda: self.ledger._connection.execute(sql).fetchone()[0] == 0))
        if name == 'unreviewed version':
            patch = mock.patch.object(self.views_of(), '_claim_policy',
                                      return_value=AdmissionInputPolicy('999.0.0', '1000.0.0', None))
            self.addCleanup(patch.stop)
            return patch.start, (lambda: self.views_of()._claim_policy('claude').minimum_version == '999.0.0')
        if name == 'signer':
            patch = mock.patch.object(self.ledger, '_current_signer_bytes', return_value=b'x'*32)
            self.addCleanup(patch.stop)
            return patch.start, (lambda: self.ledger._current_signer_bytes() == b'x'*32)
        raise AssertionError(name)


@PLATFORM
class OwnerMatrixBase(_rj.RejudgeOwnerBase, MutationsOwner):
    """Paths through the real owner. Every path is run once clean (the control: a yes, its callbacks counted),
    then once per mutation and callback index k in a fresh world, with the k-th callback making the mutation."""
    counted = {}  # path -> callback invocations, from the control

    def fingerprint_of(self):
        return self.identity['account_fingerprint']

    def project_id_of(self):
        return self.fixture.project_id

    def views_of(self):
        return self.views

    def stamp(self):
        return self.clock

    def paid_now(self):
        self.append_any(PAID)

    # ---- the paths ---------------------------------------------------------------------------------
    def admit_armed(self, original, tap):
        tap.armed = True
        try:
            return self.owner.admit(original)
        except Exception as error:  # any refusal or failure is no yes
            return {'probe': 'error', 'reason_code': getattr(error, 'reason_code', type(error).__name__)}
        finally:
            tap.armed = False

    def path_reply_of_a_repeat(self, tap):
        self.saved_reused()
        self.clock += 1000
        original = self.reserve('saved', before_commit=tap)
        self.observe_identity()
        self.prepared(original)
        return self.admit_armed(original, tap)

    def path_reply_of_a_new_request(self, tap):
        self.store_probe_only(FAVOURABLE)
        original = self.reserve('fresh', before_commit=tap)
        self.prepared(original)
        return self.admit_armed(original, tap)

    def path_permit_of_a_new_probe(self, tap):
        original = self.reserve('permit', before_commit=tap)
        self.prepared(original)
        return self.admit_armed(original, tap)

    def path_permit_returned_again(self, tap):
        original = self.reserve('permit', before_commit=tap)
        self.prepared(original)
        self.assertIs(ProbeAdmission, type(self.owner.admit(original)))
        return self.admit_armed(original, tap)

    def path_launch_of_a_permit(self, tap):
        original = self.reserve('permit', before_commit=tap)
        self.prepared(original)
        permit = self.owner.admit(original)
        tap.armed = True
        try:
            self.owner._execution(permit, launching=True)
            return {'probe': 'ok'}
        except Exception as error:
            return {'probe': 'error', 'reason_code': getattr(error, 'reason_code', type(error).__name__)}
        finally:
            tap.armed = False

    def path_publication_check_of_a_yes(self, tap):
        self.saved_reused()
        self.clock += 1000
        original = self.reserve('saved')
        self.observe_identity()
        self.prepared(original)
        reply = self.owner.admit(original)
        self.assertEqual('reused', reply['probe'], reply)
        judgment = self.owner.judgment_of(original)
        tap.armed = True
        try:
            self.owner.verify_committed(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                        before_commit=tap, reply=reply, history=original.history, judgment=judgment)
            return {'probe': 'ok'}
        except Exception as error:
            return {'probe': 'error', 'reason_code': getattr(error, 'reason_code', type(error).__name__)}
        finally:
            tap.armed = False

    PATHS = ('reply_of_a_repeat', 'reply_of_a_new_request', 'permit_of_a_new_probe', 'permit_returned_again',
             'launch_of_a_permit', 'publication_check_of_a_yes')

    # ---- the matrix --------------------------------------------------------------------------------
    def control(self, path):
        """The clean run: a yes, and how many callbacks it made. A fresh world follows it."""
        if path not in OwnerMatrixBase.counted:
            tap = Tap()
            result = getattr(self, 'path_'+path)(tap)
            self.assertTrue(is_yes(result), f'{path}: the clean control is not a yes: {result}')
            self.assertGreaterEqual(tap.n, 1, f'{path}: the path made no authorization callback')
            OwnerMatrixBase.counted[path] = tap.n
            self.setUp()  # the control used up this world
        return OwnerMatrixBase.counted[path]

    def injected(self, path, name, k):
        count = self.control(path)
        if k > count:
            self.skipTest(f'{path} makes only {count} authorization callbacks')
        tap = Tap()
        tap.aim(k, self.mutation(name))
        result = getattr(self, 'path_'+path)(tap)
        self.assertTrue(tap.fired, f'{path}: callback {k} of {count} was never reached')
        self.assertTrue(tap.took_effect, f'{path}: the mutation "{name}" did not take effect')
        self.assertFalse(is_yes(result), f'{path}: "{name}" made by callback {k} of {count} still gave a yes: {result}')


def add_matrix(cls, paths, prefix='test_matrix'):
    for path in paths:
        for name in MUTATIONS:
            for k in range(1, MAX_K[path]+1):
                def test(self, path=path, name=name, k=k):
                    self.injected(path, name, k)
                test.__name__ = f'{prefix}_{path}_{name.replace(" ", "_")}_k{k}'
                setattr(cls, test.__name__, test)
    return cls


@PLATFORM
class OwnerMatrix(OwnerMatrixBase):
    def test_control_every_path_gives_a_yes_when_nothing_is_changed(self):
        for path in self.PATHS:
            with self.subTest(path=path):
                self.control(path)


add_matrix(OwnerMatrix, OwnerMatrixBase.PATHS)


@PLATFORM
class OwnerMatrixHasTeeth(OwnerMatrixBase):
    """The harness is not vacuous: with the gate taken away, an injection at the last callback is a yes."""

    def test_without_the_gate_the_last_callback_of_a_new_probe_can_still_add_paid_usage(self):
        count = self.control('permit_of_a_new_probe')
        tap = Tap()
        tap.aim(count, self.mutation('paid usage'))
        stub = mock.MagicMock(name='gate removed')
        with mock.patch.object(account_billing_admission.AccountBillingAdmission, '_gate', stub, create=True), \
                mock.patch.object(account_billing_admission.AccountBillingAdmission, '_gate_permit', stub, create=True):
            result = self.path_permit_of_a_new_probe(tap)
        self.assertTrue(tap.fired and tap.took_effect)
        self.assertTrue(is_yes(result), 'with no gate the injected paid usage must show up as a yes (the harness sees it)')


# ======================================================================================================
# Part B: BR-20, the registry and the structural check
# ======================================================================================================
CALLBACK_NAMES = frozenset({'callback', 'before_commit', 'before_publish', 'authorize'})

# Every function that runs, or hands on, a caller's callback (found by name); a new one must be added here,
# on purpose, or the check fails. The gate functions are never among them.
CALLBACK_POINTS = {
    'account_billing_admission': {
        'AccountBillingAdmission._authorize', 'AccountBillingAdmission.reserve',
        'AccountBillingAdmission._refuse_unusable', 'AccountBillingAdmission._refuse_repeat_key',
        'AccountBillingAdmission._reserve_repeat', 'AccountBillingAdmission._original',
        'AccountBillingAdmission._admit', 'AccountBillingAdmission.known_reply',
        'AccountBillingAdmission.verify_committed'},
    'account_billing_jobs': {
        'AccountBillingJobs._authorize', 'AccountBillingJobs.submit', 'AccountBillingJobs._begin_judgment',
        'AccountBillingJobs._rejudge', 'AccountBillingJobs._step', 'AccountBillingJobs.take'},
    'account_billing_execution': {'AccountBillingExecutions._commit'},
    'account_service': {'AccountService._billing_reply', 'AccountService._take_claim_reply'},
}
# The functions that can hand out a yes, and the gate each must call after its callbacks. After the last gate call
# of a path nothing may run caller code, and nothing listed in `AFTER` may be read.
POSITIVE_SITES = {
    'account_billing_admission': {
        'AccountBillingAdmission._admit': {'gates': {'_gate', '_gate_permit'}, 'after': set()},
        'AccountBillingAdmission.verify_committed': {'gates': {'_gate'}, 'after': set()},
        'AccountBillingAdmission._execution': {'gates': {'_gate_permit'}, 'after': set()},
    },
    'account_service': {
        'AccountService._billing_reply': {'gates': {'verify_committed'},
                                          'after': {'billing_waivers', '_provenance_live'}},
    },
    'learning_store': {
        'LearningLedger.observe_claude_billing': {'gates': {'reuse_gate'}, 'after': set()},
    },
}
SEAL_BUILDERS = {'account_billing_admission': ('Yes', {'AccountBillingAdmission._seal_yes'})}


def functions(tree):
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f'{node.name}.{member.name}', member
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node


def callback_refs(function):
    """Every mention (call, alias, argument, attribute) of a callback name in a function."""
    found = []
    for node in ast.walk(function):
        if isinstance(node, ast.Name) and node.id in CALLBACK_NAMES:
            found.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute) and node.attr in CALLBACK_NAMES:
            found.append((node.lineno, node.attr))
    return found


def called_names(node):
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            target = call.func
            if isinstance(target, ast.Attribute):
                yield target.attr, call
            elif isinstance(target, ast.Name):
                yield target.id, call


def block_path(block, target):
    """[(block, index), ...] from the function body down to the statement holding `target`."""
    for index, statement in enumerate(block):
        if not any(node is target for node in ast.walk(statement)):
            continue
        children = [getattr(statement, name) for name in ('body', 'orelse', 'finalbody') if getattr(statement, name, None)]
        children += [handler.body for handler in getattr(statement, 'handlers', [])]
        for child in children:
            inner = block_path(child, target)
            if inner:
                return [(block, index)] + inner
        return [(block, index)]
    return []


def after_gate(function, gate_call):
    """The statements that can still run after this gate call on its path (a block that returns or raises ends it)."""
    path = block_path(function.body, gate_call)
    tail = []
    for block, index in reversed(path):
        rest = block[index+1:]
        tail.extend(rest)
        if any(isinstance(statement, (ast.Return, ast.Raise)) for statement in rest):
            break
    return tail


def closure_of(tree):
    """Functions that run a callback, directly or through another function of the module (by name)."""
    table = dict(functions(tree))
    direct = {q for q, f in table.items() if callback_refs(f)}
    closure = {q.split('.')[-1] for q in direct}
    changed = True
    while changed:
        changed = False
        for q, f in table.items():
            name = q.split('.')[-1]
            if name not in closure and any(n in closure for n, _ in called_names(f)):
                closure.add(name)
                changed = True
    return closure


def check_source(source, *, registry, positive, seal=None):
    """The structural check. Returns the list of violations (empty = fine)."""
    tree = ast.parse(source)
    table = dict(functions(tree))
    problems = []
    direct = {q for q, f in table.items() if callback_refs(f)}
    for q in sorted(direct - registry):
        problems.append(f'unregistered callback point: {q}')
    for q in sorted(registry - direct):
        problems.append(f'stale registry entry (no callback there): {q}')
    closure = closure_of(tree)
    for q, rule in positive.items():
        if q not in table:
            problems.append(f'positive site is missing: {q}')
            continue
        function = table[q]
        gates = [call for name, call in called_names(function) if name in rule['gates']]
        if not gates:
            problems.append(f'no gate in positive site: {q}')
            continue
        for gate in gates:
            for statement in after_gate(function, gate):
                for line, name in callback_refs(statement):
                    problems.append(f'{q}: callback "{name}" mentioned after the gate (line {line})')
                for node in ast.walk(statement):
                    name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
                    if name in closure and name not in rule['gates']:
                        problems.append(f'{q}: "{name}" (it can run caller code) used after the gate (line {node.lineno})')
                    if name in rule['after']:
                        problems.append(f'{q}: "{name}" used after the gate (line {node.lineno})')
    if seal is not None:
        kind, builders = seal
        for q, function in table.items():
            for name, call in called_names(function):
                if name == kind and q not in builders:
                    problems.append(f'{q}: a {kind} is built outside the gate (line {call.lineno})')
    return problems


def module_source(module):
    return inspect.getsource(module)


class BR20StructuralCheck(unittest.TestCase):
    MODULES = {'account_billing_admission': account_billing_admission, 'account_billing_jobs': account_billing_jobs,
               'account_billing_execution': account_billing_execution, 'account_service': account_service,
               'learning_store': learning_store}

    def test_BR20_the_registry_of_callback_points_matches_the_code(self):
        for name, registry in CALLBACK_POINTS.items():
            with self.subTest(module=name):
                self.assertEqual([], check_source(module_source(self.MODULES[name]), registry=registry, positive={}))

    def test_BR20_every_positive_site_gates_after_its_callbacks_and_nothing_runs_after_the_gate(self):
        for name, positive in POSITIVE_SITES.items():
            with self.subTest(module=name):
                registry = CALLBACK_POINTS.get(name)
                source = module_source(self.MODULES[name])
                problems = check_source(source, registry=registry if registry is not None else set(), positive=positive,
                                        seal=SEAL_BUILDERS.get(name))
                problems = [p for p in problems if 'callback point' not in p and 'registry entry' not in p
                            ] if registry is None else problems
                self.assertEqual([], problems)

    def test_BR20_a_sealed_yes_is_built_only_by_the_gate(self):
        source = module_source(account_billing_admission)
        tree = ast.parse(source)
        table = dict(functions(tree))
        self.assertIn('AccountBillingAdmission._seal_yes', table, 'the one place a yes is built')
        builders = {q for q, f in table.items() for name, _ in called_names(f) if name == '_seal_yes'}
        self.assertEqual({'AccountBillingAdmission._gate', 'AccountBillingAdmission._gate_permit'}, builders)
        for gate in ('AccountBillingAdmission._gate', 'AccountBillingAdmission._gate_permit'):
            self.assertIn(gate, table)
            self.assertFalse({n for n, _ in called_names(table[gate])} & {'_authorize', '_original', 'reserve'},
                             f'{gate} must not run caller code')
            self.assertEqual([], callback_refs(table[gate]), f'{gate} must not mention a callback')

    def test_BR20_no_judgment_current_and_no_baseline_capture_are_left(self):
        source = module_source(account_billing_admission)
        self.assertNotIn('def judgment_current', source, 'the take check is the gate now')
        verify = dict(functions(ast.parse(source)))['AccountBillingAdmission.verify_committed']
        captures = [name for name, _ in called_names(verify) if name == '_capture']
        self.assertEqual([], captures, 'the publication check compares with the judgment, not a capture of its own')

    # ---- the check itself, against violators it must catch -------------------------------------------
    POSITIVE = {'C.make': {'gates': {'gate'}, 'after': {'read_waiver'}}}
    REGISTRY = {'C.authorize_it', 'C.make'}

    def violations(self, body):
        source = textwrap.dedent('''
            class C:
                def authorize_it(self, callback):
                    return callback()
                def make(self, before_commit):
                    self.authorize_it(before_commit)
        ''') + textwrap.indent(textwrap.dedent(body), '        ')
        return check_source(source, registry=self.REGISTRY, positive=self.POSITIVE)

    def test_BR20_the_checker_accepts_a_correct_site(self):
        self.assertEqual([], self.violations('''
            self.gate()
            return 1
        '''))

    def test_BR20_the_checker_catches_a_missing_gate(self):
        self.assertTrue(any('no gate' in p for p in self.violations('return 1\n')))

    def test_BR20_the_checker_catches_a_callback_called_after_the_gate(self):
        self.assertTrue(any('after the gate' in p for p in self.violations('''
            self.gate()
            self.authorize_it(before_commit)
        ''')))

    def test_BR20_the_checker_catches_an_aliased_callback_after_the_gate(self):
        for body in ('''
            self.gate()
            alias = before_commit
            alias()
        ''', '''
            self.gate()
            run = self.authorize_it
            run(None)
        ''', '''
            self.gate()
            callbacks = [before_commit]
            callbacks[0]()
        '''):
            with self.subTest(body=body):
                self.assertTrue(any('after the gate' in p for p in self.violations(body)), body)

    def test_BR20_the_checker_catches_a_callback_after_the_commit_that_follows_a_gate_inside_a_with_block(self):
        self.assertTrue(any('after the gate' in p for p in self.violations('''
            with self.transaction():
                self.gate()
            self.authorize_it(before_commit)
            return 1
        ''')))

    def test_BR20_a_branch_that_returns_right_after_its_gate_does_not_hide_a_later_path(self):
        self.assertTrue(any('after the gate' in p for p in self.violations('''
            if self.early:
                self.gate()
                return 1
            self.gate()
            self.authorize_it(before_commit)
        ''')))

    def test_BR20_a_branch_that_returns_right_after_its_gate_is_not_blamed_for_the_other_path(self):
        self.assertEqual([], self.violations('''
            if self.early:
                self.gate()
                return 1
            self.authorize_it(before_commit)
            self.gate()
            return 2
        '''))

    def test_BR20_the_checker_catches_a_read_that_must_come_before_the_gate(self):
        self.assertTrue(any('read_waiver' in p for p in self.violations('''
            self.gate()
            self.read_waiver()
        ''')))

    def test_BR20_the_checker_catches_an_unregistered_callback_point(self):
        source = textwrap.dedent('''
            class C:
                def authorize_it(self, callback):
                    return callback()
                def make(self, before_commit):
                    self.gate()
                def sneaky(self, before_publish):
                    before_publish()
        ''')
        problems = check_source(source, registry=self.REGISTRY, positive=self.POSITIVE)
        self.assertTrue(any('unregistered callback point: C.sneaky' in p for p in problems), problems)

    def test_BR20_the_checker_catches_a_yes_built_outside_the_gate(self):
        source = textwrap.dedent('''
            class C:
                def _seal(self):
                    return Yes()
                def other(self):
                    return Yes()
        ''')
        problems = check_source(source, registry=set(), positive={}, seal=('Yes', {'C._seal'}))
        self.assertEqual(1, len(problems), problems)
        self.assertIn('C.other', problems[0])

    def test_BR20_a_gate_that_is_removed_from_the_real_code_is_caught(self):
        source = module_source(account_billing_admission)
        stripped = source.replace('self._gate(', 'self._removed(').replace('self._gate_permit(', 'self._removed(')
        problems = check_source(stripped, registry=CALLBACK_POINTS['account_billing_admission'],
                                positive=POSITIVE_SITES['account_billing_admission'])
        self.assertTrue(any('no gate in positive site' in p for p in problems), problems)


if __name__ == '__main__':
    unittest.main()
