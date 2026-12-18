"""S1-H1d: one review's worker, verifier and operational QA as a COCOLO command (PLAN H1d-1 to H1d-5).

The same sequence the primary would otherwise run by hand, each step through this package's own
CLI, each reply saved in the work folder. Worker and verifier must give a verdict (H1d-2).
"""
from __future__ import annotations

from .installed_catalogue import installed_context, provider_adapter

import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import re
import sys

from .collector_paths import CollectorPaths, StateError, default_state_root
from .dispatch_api import cause_detail
from .host_paths import redact_home

_DIGEST = re.compile(r'[0-9a-f]{64}')
_CAPACITY_FIELDS = frozenset({'admission_room', 'result_blockers'})
_SPEC_KEYS = {'id', 'summary', 'packet', 'context', 'objective', 'verify_objective', 'expected_output', 'evidence',
              'task'}
_TASK_KEYS = {'type', 'risk', 'reason', 'prior_findings'}
_TASK_RISKS = ('low', 'medium', 'high')

# S46r (RT-2; owner decisions 1357, 1358, 1361): the routing facts of each review job type. The worker task takes its
# row and the spec's risk; the policy then picks the model (RESEARCH-0.4.0-model-routing-deep.md section 5).
# Columns: family, operation, complexity, ambiguity, context_breadth, acceptance_strength, deterministic_validation.
REVIEW_TYPES = {
    'lookup': ('inventory', 'exploration', 'low', 'known', 'repository', 'independent_judgment', False),
    'summary': ('inventory', 'exploration', 'low', 'known', 'narrow', 'independent_judgment', False),
    'bounded_research': ('research', 'exploration', 'medium', 'known', 'repository', 'independent_judgment', False),
    'open_research': ('research', 'exploration', 'high', 'partial', 'cross_system', 'independent_judgment', False),
    'confirmation': ('coding', 'review', 'low', 'known', 'narrow', 'independent_judgment', False),
    'code_review': ('coding', 'review', 'high', 'known', 'repository', 'independent_judgment', False),
    'design_review': ('planning', 'review', 'high', 'high', 'cross_system', 'independent_judgment', False),
    'security_review': ('security', 'review', 'medium', 'known', 'repository', 'independent_judgment', False),
    'verification': ('verification', 'review', 'medium', 'known', 'narrow', 'deterministic', True),
}
_NEEDS_REASON = {'security_review', 'design_review'}


def _task_ok(block) -> bool:
    """RT2-REVIEW-1: the spec's closed task object."""
    return (type(block) is dict and set(block) == _TASK_KEYS
            and type(block['type']) is str and block['type'] in REVIEW_TYPES
            and type(block['risk']) is str and block['risk'] in _TASK_RISKS
            and type(block['reason']) is str
            and (bool(block['reason'].strip()) or (block['type'] not in _NEEDS_REASON and block['risk'] != 'high'))
            and type(block['prior_findings']) is list
            and all(type(item) is str and item.strip() for item in block['prior_findings'])
            and (block['type'] != 'confirmation' or bool(block['prior_findings']))
            # A security review is always high risk: below it, its verifier child would fall to a weaker model.
            and (block['type'] != 'security_review' or block['risk'] == 'high'))


def _base_task(task_id, objective, owned_paths, risk):
    return {'id': task_id, 'objective': objective, 'risk': risk, 'routing_evidence_refs': [], 'meaningful': True,
            'independent_parts': 1, 'parallel_safe': False, 'failed_attempts': 0, 'failure_events': [],
            'owned_paths': list(owned_paths)}


def review_task(task_id, block, objective, owned_paths):
    """RT2-REVIEW-2: the worker task for a review job type at the spec's risk."""
    family, operation, complexity, ambiguity, breadth, acceptance, deterministic = REVIEW_TYPES[block['type']]
    return {**_base_task(task_id, objective, owned_paths, block['risk']), 'family': family, 'operation': operation,
            'complexity': complexity, 'ambiguity': ambiguity, 'context_breadth': breadth,
            'acceptance_strength': acceptance, 'deterministic_validation': deterministic}


def verifier_task(task_id, block, objective, owned_paths, worker_provider, worker_digest):
    """RT2-REVIEW-3: the verifier task names the worker's family and keeps the spec's risk."""
    return {**_base_task(task_id, objective, owned_paths, block['risk']), 'family': 'verification',
            'operation': 'review', 'complexity': 'medium', 'ambiguity': 'known', 'context_breadth': 'narrow',
            'acceptance_strength': 'independent_judgment', 'deterministic_validation': False,
            'verification_for_family': REVIEW_TYPES[block['type']][0],
            'verification_for_shape': {
                'confirmation': 'exploratory', 'code_review': 'judgment',
                'design_review': 'synthesis', 'security_review': 'default',
            }.get(block['type']),
            'verification_for_provider': worker_provider, 'verification_for_outcome': worker_digest}


class ReviewError(RuntimeError):
    def __init__(self, reason_code: str, detail: str = '', *, cause=None) -> None:
        self.reason_code, self.detail = reason_code, detail
        # Fixed diagnostic fields for the outer learning-review reply.
        self.cause = cause
        super().__init__('The selected CoCoLo login is busy; retry later.'
                         if reason_code == 'cocolo_login_busy' else reason_code)


def check_spec(spec, project_root: Path) -> None:
    """H1d-3: a closed spec whose packet lies inside the project."""
    try:
        ok = (type(spec) is dict and set(spec) == _SPEC_KEYS
              and all(type(spec[k]) is str and spec[k] for k in ('id', 'summary', 'packet', 'objective',
                                                                   'verify_objective', 'expected_output'))
              and type(spec['context']) is list and all(type(item) is str for item in spec['context'])
              and type(spec['evidence']) is list and spec['evidence']
              and all(type(item) is dict and set(item) == {'id', 'description'}
                      and type(item['id']) is str and item['id'] and type(item['description']) is str
                      and item['description'] for item in spec['evidence'])  # F5
              and _task_ok(spec['task']))
        if ok:
            root = Path(project_root).resolve()
            packet = (root / spec['packet']).resolve()
            ok = packet != root and root in packet.parents and packet.is_dir()
    except (OSError, ValueError, TypeError):
        ok = False
    if not ok:
        raise ReviewError('review_invalid_spec')


class _RefusalRuleError(ValueError):
    """A refusal rejected by a named RU-1 rule."""


def _unique_reply(pairs):
    reply = dict(pairs)
    if len(reply) != len(pairs):
        raise _RefusalRuleError('duplicate_key')
    return reply


def _refused_step(name, reply, returncode):
    from .capacity_diagnostics_contracts import checked_capacity_diagnostics
    from .client_runtime import RECHECK_REASONS, START_REASONS
    from .contracts import RESULT_VALIDATION_REASON_CODES
    from .dispatch_api import DISPATCH_CAUSES, DISPATCH_REASONS
    from .history_contracts import HISTORY_REASON_CODES, HistoryError
    from .refusal_steps import EXACT, next_step

    required = {'ready', 'reason_code', 'error', 'next_step'}
    allowed = required | {'cause', 'detail'}
    if type(reply) is not dict:
        raise _RefusalRuleError('invalid_envelope')
    has_capacity = reply.get('reason_code') == 'result_capacity_busy' and _CAPACITY_FIELDS <= reply.keys()
    if has_capacity:
        allowed |= _CAPACITY_FIELDS
    if (not required <= reply.keys() <= allowed
            or reply['ready'] is not False
            or any(type(reply[key]) is not str for key in ('reason_code', 'error', 'next_step'))
            or (reply.get('detail') is not None and type(reply['detail']) is not str)):
        raise _RefusalRuleError('invalid_envelope')
    if has_capacity:
        try:
            checked_capacity_diagnostics({key: reply[key] for key in _CAPACITY_FIELDS} | {'recovery_runs': []})
        except HistoryError:
            raise _RefusalRuleError('invalid_envelope') from None
    cause = reply.get('cause')
    if 'cause' in reply and (type(cause) is not str or cause not in DISPATCH_CAUSES):
        raise _RefusalRuleError('unknown_cause')
    code = reply['reason_code']
    if code == 'cocolo_login_busy':
        if name == 'learning-open-host-run' and returncode == 2 and reply.keys() == required:
            return {'ready': False, 'reason_code': code}
        raise _RefusalRuleError('unexpected_login_retry')

    # The service contracts and explicit CLI refusals define the vocabulary.
    # A family prefix in the guidance table does not establish a known code.
    cli_codes = {'collector_code_stale', 'host_client_mismatch', 'observation_unavailable', 'open_failed',
                 'orchestration_client_unavailable', 'probe_unavailable', 'project_service_other_version',
                 'result_client_unavailable'}
    if not any(code in codes for codes in (START_REASONS, DISPATCH_REASONS, HISTORY_REASON_CODES, RECHECK_REASONS,
                                          RESULT_VALIDATION_REASON_CODES, EXACT, cli_codes)):
        raise _RefusalRuleError('unknown_reason_code')
    refusal = {'ready': False, 'reason_code': code, 'next_step': next_step(code), 'step': name}
    if cause is not None:
        refusal['cause'] = cause
    if has_capacity:
        refusal.update({key: reply[key] for key in _CAPACITY_FIELDS})
    return refusal


def _claude_primary_caller() -> bool:
    """109v CRV-1..4: whether this review runs for a Claude primary and may run the project's installed CLI.

    Only the existing host detection decides (CRV-3): it must name the Claude provider's host client. An unknown,
    ambiguous or Codex host, a CoCoLo child session (CRV-4) and a runner inside a protected runtime copy (CRV-2)
    keep the protected copy, whose own gates decide as in 0.8.108."""
    from .child_launch import CHILD_SESSION_MARKER
    from .hosts import HostClientUnknown, detect_host_client
    from . import installed_helpers
    from .host_commands import HostCommandError, bound_project_root
    if CHILD_SESSION_MARKER in os.environ:
        return False
    try:
        if bound_project_root(installed_helpers.RUNTIME_ROOT) is not None:
            return False
    except HostCommandError:
        return False
    try:
        host = detect_host_client(os.environ)
    except HostClientUnknown:
        return False
    registry, _ = installed_context()
    claude = registry.providers.get('claude')
    return claude is not None and host in claude['host_clients']


# 110L: one table of time limits and reply caps for the steps `project_cli` runs. Every limit derives from the real
# constants of the job it covers (the 15 s that every step once had cut a real dispatch, billing probe and operational
# check; D1819). Imports are inside the functions: this module is imported without the client runtime.
REVIEW_CHILD_BOUNDS = {'max_attempts': 2, 'max_steers_per_attempt': 1, 'max_no_progress_events': 2,
                       'wait_seconds': 60, 'timeout_seconds': 1800, 'max_tool_calls': 30}
STEP_MARGIN_SECONDS = 60          # slack over a job's own budget (process start, JSON, a slow disk)
OPEN_STEP_SECONDS = 60            # open, record, close, route and the validation steps: local socket calls
OPERATIONAL_CHECK_START_SECONDS = 30   # per check: snapshot, sandbox set-up and clean-up around its own timeout
OPERATIONAL_CHECKS_MAX_SECONDS = 14_400  # the bound: a manifest asking for more is still stopped here
STEP_REPLY_CAP = 2 << 20          # every review step's reply: headroom over its largest legitimate reply
DISPATCH_REPLY_CAP = 3 << 20      # a dispatch reply carries a result of up to MAX_RESULT_BODY_BYTES (1 MiB) in a wrapper
OTHER_STEP_LIMITS = (15, 1 << 20)  # a command that is not a review step (update check, inventory): unchanged
REVIEW_STEPS = ('learning-open-orchestration', 'learning-route', 'validate-assignment', 'result-preflight',
                'provider-observe', 'learning-open-host-run', 'dispatch', 'learning-record-host-result',
                'learning-run-operational-checks', 'learning-record-operational-qa', 'learning-close-orchestration')


def _dispatch_seconds() -> int:
    from .client_runtime import DISPATCH_STOP_WAIT_SECONDS
    from .contracts import effective_dispatch_limits
    from .preparation_reasons import PREPARE_WAIT_SECONDS
    bounds = {'bounds': dict(REVIEW_CHILD_BOUNDS)}
    seconds, _ = effective_dispatch_limits(bounds, bounds)
    # the prepare wait, then the child's own wait (seconds + 60, client_runtime._dispatch_enrolled), then the stop wait
    return int(PREPARE_WAIT_SECONDS + seconds + 60 + DISPATCH_STOP_WAIT_SECONDS + 2 * STEP_MARGIN_SECONDS)


def _operational_checks_seconds(project_root) -> int:
    try:
        raw = json.loads((Path(project_root) / '.codex/orchestration/operational-checks.json').read_text())
        checks = [check for group in ('deterministic_checks', 'security_checks') for check in raw[group]]
        total = sum(int(check['timeout_seconds']) + OPERATIONAL_CHECK_START_SECONDS for check in checks)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return OPEN_STEP_SECONDS + STEP_MARGIN_SECONDS  # the CLI itself refuses an unreadable manifest at once
    return min(OPERATIONAL_CHECKS_MAX_SECONDS, total + STEP_MARGIN_SECONDS)


def step_limits(name, args, project_root):
    """(time limit in seconds, reply cap in bytes) for one step `project_cli` runs, from the job's real budget (110L-1,
    110L-2). Commands that are not review steps keep the old 15 s and 1 MiB."""
    if name == 'dispatch':
        return _dispatch_seconds(), DISPATCH_REPLY_CAP
    if name == 'provider-observe':
        from .bridge import PROBE_DEADLINE_SECONDS
        # a plain observation waits on the account socket up to 60 s; a billing probe on the probe's own deadline
        return (PROBE_DEADLINE_SECONDS if '--billing-probe' in args else 60) + STEP_MARGIN_SECONDS, STEP_REPLY_CAP
    if name == 'learning-run-operational-checks':
        return _operational_checks_seconds(project_root), STEP_REPLY_CAP
    if name in REVIEW_STEPS:
        return OPEN_STEP_SECONDS, STEP_REPLY_CAP
    return OTHER_STEP_LIMITS


def project_cli(project_root: Path, *, diagnose_refusals=False):
    """The default caller: this project's installed CLI, isolated, one JSON reply per call.

    A Codex primary (and any host that is not plainly Claude) runs the verified protected copy's CLI, whose session
    guard decides. A Claude primary (109v CRV-1) runs the project's installed CLI after the protected copy has been
    byte-checked once against the project's installed files; the copy is pinned, the project files are not locked, so
    a check-to-exec window remains (no wider than the Claude primary's own direct, unchecked CLI calls).

    The review stage enables diagnostics for its saved and outer command replies.
    """
    def unreadable(name, rule):
        refusal = {'ready': False, 'reason_code': 'review_step_unreadable'}
        if diagnose_refusals:
            refusal.update(step=name, rejection_rule=rule)
        return refusal

    def call(name, *args):
        from .installed_helpers import protected_helper
        from .immutable_import import parse_json
        from . import runner_proc
        with protected_helper('cli.py', project_root) as helper:
            if _claude_primary_caller():
                target, cwd = Path(project_root) / '.codex/orchestration/cli.py', Path(project_root)
            else:
                target, cwd = helper, helper.parent
            timeout, cap = step_limits(name, args, project_root)
            done = runner_proc.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                                    str(target), name, *args],
                                   cwd=cwd, timeout=timeout, limit=cap)
        if done.timed_out:
            return unreadable(name, 'step_timeout')
        if done.cut:
            return unreadable(name, 'output_cut')
        if done.returncode is None or done.returncode < 0:
            return unreadable(name, 'unconfirmed_exit')
        try:
            if done.returncode == 0:
                reply = parse_json(done.stdout)
                if type(reply) is not dict or reply.get('ready') is not False:
                    return reply
            # Refusals require unique fields even when the child exits successfully.
            reply = parse_json(done.stdout, object_pairs_hook=_unique_reply)
        except _RefusalRuleError as error:
            return unreadable(name, str(error))
        except (ValueError, RecursionError):
            return unreadable(name, 'invalid_json')
        try:
            return _refused_step(name, reply, done.returncode)
        except _RefusalRuleError as error:
            return unreadable(name, str(error))
        except Exception:
            # The refusal vocabulary imports and fixed guidance lookup can fail independently of JSON parsing.
            return unreadable(name, 'refusal_guidance_unavailable')
    return call


def record_round(project_root, review_id, results, *, now_ms=None):
    """S35 HM-S1 (decision 641 HIGH-3): a review round with both results is a durable review record in the
    project's runner records: its id, the primary's declared step, the time and the highest severity the results
    state (a level only, never their text). Only a project the runner manages (.orch exists) gets one; a record
    that cannot be written never stops the review. A4D-4: written by `finish`, after both stage bindings verified."""
    import time
    from . import spiral_records
    from .health_spiral_drift import InputInvalid
    directory = Path(project_root) / '.orch' / 'records'
    if not (Path(project_root) / '.orch').is_dir():
        return False
    try:
        state = spiral_records.read_runner_state(directory)
        spiral_records.write_review(directory, review_id=review_id, step_id=state[1] if state else None,
                                    ended_ms=int(time.time() * 1000) if now_ms is None else now_ms,
                                    severity=spiral_records.result_severity(*results))
    except (OSError, ValueError, InputInvalid):
        return False
    return True


def run(step, spec, work_dir, project_root, *, cli=None, status='completed', state_root=None):
    """Run one stage (`worker`, `verify` or `finish`); returns its summary, or raises ReviewError."""
    try:
        return _run(step, spec, work_dir, project_root, cli=cli, status=status, state_root=state_root)
    except ReviewError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        # A child reply (or a saved marker) without what the next step needs stops the review plainly.
        raise ReviewError('review_step_unreadable') from None


def _run(step, spec, work_dir, project_root, *, cli, status, state_root):
    project_root = Path(project_root).resolve()  # F3: absolute before any step
    check_spec(spec, project_root)
    cli = cli or project_cli(project_root, diagnose_refusals=True)
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    if not work.is_dir():
        raise ReviewError('review_unsafe_work_dir')
    grant = {'tools': ['shell'], 'filesystem': [f"{spec['packet']}:read"], 'network': False, 'mcps': [],
             'external_effects': False}

    def entry(name):
        """F1: a work-folder entry that is missing or a regular file; anything else is refused."""
        path = work / name
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return path, False
        if not stat.S_ISREG(info.st_mode):
            raise ReviewError('review_unsafe_work_dir', name)
        return path, True

    def save(name, data):
        path, _ = entry(name)
        temporary = work / f'.{name}.{secrets.token_hex(8)}'
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            with os.fdopen(descriptor, 'w') as handle:
                handle.write(json.dumps(data, indent=1))
            os.replace(temporary, path)  # replaces the entry itself, never a file it might point to
        finally:
            if temporary.exists():
                temporary.unlink()
        return str(path)

    def load(name):
        path, present = entry(name)
        if not present:
            raise ReviewError('review_stage_not_ready', name)  # F2: the stage before has not finished
        info = os.lstat(path)
        if stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
            raise ReviewError('review_stage_not_runner_written', name)  # not a file save() wrote
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(descriptor) as handle:
            return json.loads(handle.read())

    def facts(prefix):
        """What a stage's marker must say, taken from the stage's own saved route, assignment and result: the
        provider its route names, the verdict and summary its result states, and one digest that binds those to
        the recorded outcome, this project and this review."""
        route, assigned, answer = (load(prefix + name) for name in ('route.json', 'assignment.json', 'result.json'))
        provider = route.get('provider') or installed_context()[1].provider_for_role(route['agent_type'])
        verdict, summary = answer.get('semantic_verdict'), answer.get('summary')

        def bound(digest):
            return hmac.new(binding_key, json.dumps(
                {'digest': digest, 'provider': provider, 'verdict': verdict, 'summary': summary,
                 'review': spec['id'], 'project': str(project_root), 'stage': prefix or 'worker',
                 'route': route, 'assignment': assigned, 'result': answer},
                sort_keys=True, separators=(',', ':')).encode(), hashlib.sha256).hexdigest()
        return provider, verdict, summary, bound

    def load_stage(name, prefix):
        """A finished stage's marker, only as the runner wrote it: its mode, its exact shape, a digest equal to
        the one the stage's own recorded reply holds, and a provider, verdict and summary equal to what the
        stage's saved route and result say, under a keyed digest (HMAC) that binds them to this review and
        project (so a changed provider or verdict, or a replaced route, assignment or result, is refused).

        Whoever can write the work folder but cannot read the host's private state cannot make a binding. A
        process running as the host's own user can read that key: it is outside this check, and the project
        host is not (see `finish`). The host's records were not used instead because no command reads them
        without running a step (open and the checks do, right after this); a lookup would be a new host call."""
        stage = load(name)
        recorded = load(prefix + 'record.json')
        provider, verdict, summary, bound = facts(prefix)
        ok = (type(stage) is dict and set(stage) == {'digest', 'provider', 'verdict', 'summary', 'binding'}
              and type(stage['digest']) is str and _DIGEST.fullmatch(stage['digest']) is not None
              and type(verdict) is str and verdict
              and stage['provider'] == provider and stage['verdict'] == verdict and stage['summary'] == summary
              and type(stage['binding']) is str and hmac.compare_digest(stage['binding'], bound(stage['digest']))
              and type(recorded) is dict and recorded.get('host_outcome_digest') == stage['digest'])
        if not ok:
            raise ReviewError('review_stage_not_runner_written', name)
        return stage

    def stage_files(prefix):
        return tuple(prefix + name + '.json' for name in CHILD_FILES)

    CHILD_FILES = ('task', 'route', 'assignment', 'validate', 'preflight', 'observe', 'open', 'dispatch', 'result',
                   'observation', 'record')

    def forget(*names):
        """F2: a stage starting again first removes its own and later stages' markers."""
        for name in names:
            path, present = entry(name)
            if present:
                path.unlink()

    def call(out, name, *args):
        # R0886-P1: nothing saved here holds an absolute home path. The host already shows the home as `~` in a
        # dispatched result before digesting it, so this changes no digested body; if it ever did, the record
        # step refuses the mismatch (the review stops; the path never sits in a passing review).
        reply = redact_home(cli(name, *args))
        if type(reply) is dict and reply.get('ready') is False and ('cause' in reply or 'detail' in reply):
            # D-CAP-1 round 3 (DCAP1-15): a refused step's cause fields are saved only as approved codes.
            reply = {**reply, **{name: cause_detail(reply[name]) for name in ('cause', 'detail') if name in reply}}
        save(out, reply)
        if type(reply) is not dict or reply.get('ready') is False or reply.get('valid') is False:
            code = reply.get('reason_code') if type(reply) is dict else None
            cause = None
            if type(reply) is dict:
                if cause_detail(reply.get('cause')) is not None:
                    cause = {'cause': reply['cause']}
                    if 'detail' in reply:
                        cause['detail'] = cause_detail(reply['detail'])
                if code == 'review_step_unreadable' and reply.get('ready') is False and 'rejection_rule' in reply:
                    cause = {'rejection_rule': reply['rejection_rule']}
                if code == 'result_capacity_busy' and _CAPACITY_FIELDS <= reply.keys():
                    cause = {**(cause or {}), **{key: reply[key] for key in _CAPACITY_FIELDS}}
            raise ReviewError(code if type(code) is str else 'review_step_refused', name, cause=cause)
        return reply

    def assignment(task_id, route, objective, context):
        return {'assignment_id': task_id + '-a1', 'task_id': task_id, 'objective': objective,
                'role': route['agent_type'], 'model': route['execution_configuration']['model'],
                'effort': route['effort'], 'attempt': 1, 'meaningful': True, 'owned_paths': [spec['packet']],
                'context': context, 'permissions': grant, 'expected_output': spec['expected_output'],
                'required_evidence': spec['evidence'], 'verification_required': route['verification_required'],
                'bounds': dict(REVIEW_CHILD_BOUNDS),
                'stopping_conditions': ['Every requirement is assessed from the packet with line references.'],
                'prohibited_actions': ['Changing any file.']}

    def child(prefix, t, objective, context, orchestration):
        task_file = save(prefix + 'task.json', t)
        route = call(prefix + 'route.json', 'learning-route', '--task', task_file, *root)
        assignment_file = save(prefix + 'assignment.json', assignment(t['id'], route, objective, context))
        grant_file = save('grant.json', grant)
        common = ['--task', task_file, '--assignment', assignment_file, '--parent-grant', grant_file, *root]
        call(prefix + 'validate.json', 'validate-assignment', *common)
        call(prefix + 'preflight.json', 'result-preflight', *common)
        provider = route.get('provider') or installed_context()[1].provider_for_role(route['agent_type'])
        call(prefix + 'observe.json', 'provider-observe', '--provider', provider,
             *(['--billing-probe'] if provider_adapter(provider).needs_billing_probe else []), *root)
        route_file = str(work / (prefix + 'route.json'))
        opened = call(prefix + 'open.json', 'learning-open-host-run', '--task', task_file, '--route', route_file,
                      '--assignment', assignment_file, '--parent-grant', grant_file,
                      '--orchestration-handle', orchestration, *root)
        dispatched = call(prefix + 'dispatch.json', 'dispatch', '--task', task_file, '--route', route_file,
                          '--assignment', assignment_file, '--parent-grant', grant_file,
                          '--run-handle', opened['run_handle'], *root)
        result_file = save(prefix + 'result.json', dispatched['result'])
        observation = {'run_handle': opened['run_handle'],
                       'result_attempts': [{'status': 'accepted', 'reason_code': None, 'receipt_id': None}]}
        terminal = (dispatched.get('bridge_report') or {}).get('terminal_state')
        if terminal:
            observation['terminal_state'] = terminal
        observation_file = save(prefix + 'observation.json', observation)
        verdict = dispatched['result'].get('semantic_verdict')
        if type(verdict) is not str or not verdict:  # H1d-2: an empty verdict is none; nothing is recorded
            raise ReviewError('review_no_verdict', 'verifier' if prefix else 'worker')
        recorded = call(prefix + 'record.json', 'learning-record-host-result', '--task', task_file,
                        '--assignment', assignment_file, '--parent-grant', grant_file, '--result', result_file,
                        '--observation', observation_file, *root)
        digest = recorded['host_outcome_digest']
        return {'digest': digest, 'provider': provider, 'verdict': verdict,
                'summary': dispatched['result'].get('summary'), 'binding': facts(prefix)[3](digest)}

    # A stage starting again first removes the markers and files of its own and later stages, whatever
    # follows: a rerun that stops at the state check below leaves no earlier marker for `finish` to accept.
    if step == 'worker':
        forget('worker.json', 'verifier.json', *stage_files(''), *stage_files('v'))
    elif step == 'verify':
        forget('verifier.json', *stage_files('v'))
    # The state is chosen once, here: the same folder holds the key the stage bindings are made with and is
    # the one every host command below is told to use, so they cannot differ (an installed CLI pins the
    # state to its default and accepts only that one). The key is read before any child starts. The state
    # folder, the work folder, the packet and the project must not lie inside one another (compared by
    # identity of the folders, so letter case and links cannot hide it).
    def inside(inner, outer):
        try:
            return any(os.path.samestat(os.stat(place), os.stat(outer)) for place in (inner, *inner.parents))
        except OSError:
            return True  # a folder that cannot be inspected is not shown to be apart

    try:
        places = (work, (project_root / spec['packet']).resolve(), project_root)
        if state_root is None:
            candidate = default_state_root()
            if not os.path.lexists(candidate):
                # Check the nearest existing ancestor by identity before creating state, including
                # on case-insensitive volumes. A missing folder cannot contain an existing place.
                ancestor = next(parent for parent in candidate.parents if parent.exists())
                if any(inside(ancestor, place) for place in places):
                    raise StateError('the default state overlaps the work folder, packet or project')
                # Bootstrap only a fresh default with the host's normal private-state checks.
                # Existing state (including a missing or unsafe key) must still fail closed.
                from .learning_store import LearningState
                LearningState()
        state = CollectorPaths(None if state_root is None else Path(state_root))
        if any(inside(state.root, place) or inside(place, state.root) for place in places):
            raise StateError('the state, work folder, packet and project overlap')
        secret = state.digest_key()
    except (StateError, OSError, ValueError):
        raise ReviewError('review_state_unavailable') from None
    binding_key = hmac.new(secret, b'review-stage-binding-v1\0' + str(project_root).encode(), hashlib.sha256).digest()
    root = ['--project-root', str(project_root), '--state-root', str(state.root)]

    if step == 'worker':
        orchestration = call('orchestration.json', 'learning-open-orchestration', *root)['orchestration_handle']
        worker = child('', review_task(spec['id'], spec['task'], spec['summary'], [spec['packet']]),
                       spec['objective'], spec['context'], orchestration)
        save('worker.json', worker)
        return worker
    if step == 'verify':
        orchestration, worker = load('orchestration.json')['orchestration_handle'], load_stage('worker.json', '')
        # RT2-REVIEW-3 (review round 1, gap a): the verifier is routed from the job type and risk recorded at the
        # worker step; a spec whose task now builds another worker task is refused before any verifier is routed.
        if load('task.json') != review_task(spec['id'], spec['task'], spec['summary'], [spec['packet']]):
            raise ReviewError('review_task_changed', 'task.json')
        verifier = child('v', verifier_task(spec['id'] + '-verify', spec['task'],
                                            'Independently check the recorded review: ' + spec['summary'],
                                            [spec['packet']], worker['provider'], worker['digest']),
                         spec['verify_objective'], [worker['digest']], orchestration)
        save('verifier.json', verifier)
        return verifier
    if step == 'finish':
        # Both stages are checked against the files they were made from (so the assignment and result paths
        # QA receives are the ones the markers bind), and the project host checks the same again: it looks
        # both digests up in its own records and compares each assignment and result body with the original
        # it holds before it commits anything.
        digests = ['--host-outcome-digest', load_stage('worker.json', '')['digest'],
                   '--verifier-host-outcome-digest', load_stage('verifier.json', 'v')['digest']]
        checks = call('checks.json', 'learning-run-operational-checks', *root, *digests)
        qa = call('qa.json', 'learning-record-operational-qa', *root, *digests, '--check-receipt',
                  checks['check_receipt'], '--evaluator-assignment', str(work / 'assignment.json'),
                  '--evaluator-result', str(work / 'result.json'), '--verifier-assignment',
                  str(work / 'vassignment.json'), '--verifier-result', str(work / 'vresult.json'))
        # A4D-4: the durable review record holds a severity read from the two results; it is written only now,
        # after both stage bindings (which cover each result body) verified and the host recorded QA over them.
        record_round(project_root, spec['id'], (load('result.json'), load('vresult.json')))
        call('close.json', 'learning-close-orchestration', *root, '--orchestration-handle',
             load('orchestration.json')['orchestration_handle'], '--status', status)  # F4
        return {'checks_passed': checks.get('checks_passed'), 'accepted': qa.get('accepted')}
    raise ReviewError('review_invalid_step')
