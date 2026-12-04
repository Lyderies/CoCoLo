"""Original project-owned QA dependencies before running fixed operational checks.

Only the persistence owner reads the two private bodies. This lookup creates no
check receipt, accepted outcome, account admission or release authority. Native
input custody, enrollment and protected publication remain activation gates.
"""

from .installed_catalogue import provider_adapter, verifier_role
from .history_contracts import AttemptBinding, HistoryError
from .host_result_contracts import OperationalQAContext
from .learning_contracts import parse_bounded_json
from .orchestration_api import SCOPE_FIELDS
from .project_worker_result import current_host_reference, current_input_reference
from .result_contracts import MAX_RESULT_BODY_BYTES, checked_result_body


def current_qa_scope(history, context, host_outcome_digest, verifier_host_outcome_digest, *, live=True):
    """Check both original metadata chains against independently held inputs."""
    if type(context) is not OperationalQAContext:
        raise HistoryError('history_invalid_input')
    _, captured = context.snapshot()
    context = OperationalQAContext.from_snapshot(captured)
    bindings = {name: AttemptBinding(**captured[name]['binding']) for name in ('worker', 'verifier')}
    worker, verifier = bindings['worker'], bindings['verifier']
    if (any(getattr(worker, name) != getattr(verifier, name) for name in (*SCOPE_FIELDS, 'orchestration_handle'))
            or worker.claim_id == verifier.claim_id or worker.run_handle == verifier.run_handle
            or worker.run_id == verifier.run_id or host_outcome_digest == verifier_host_outcome_digest):
        raise HistoryError('history_conflict')
    results = {}
    for name, digest in (('worker', host_outcome_digest), ('verifier', verifier_host_outcome_digest)):
        reference, _, facts, _, _ = current_input_reference(history, getattr(context, name), digest, live=live)
        results[name] = (reference, facts)
    worker_reference, worker_facts = results['worker']
    verifier_reference, verifier_facts = results['verifier']
    worker_input, verifier_input = captured['worker'], captured['verifier']
    task = verifier_input['task']
    if (worker_facts['task_family'] == 'verification' or worker_facts['worker_outcome_digest'] is not None
            or verifier_facts['task_family'] != 'verification'
            or verifier_facts['worker_outcome_digest'] != host_outcome_digest
            or task.get('verification_for_outcome') != host_outcome_digest
            or task.get('verification_for_family') != worker_facts['task_family']
            or task.get('verification_for_provider') != worker_facts['provider']
            or verifier_input['assignment']['role'] != verifier_role(verifier_facts['provider'])
            or (worker_facts['provider'] == verifier_facts['provider'] and not provider_adapter(worker_facts['provider']).same_provider_qa)
            or worker_input['assignment']['assignment_id'] == verifier_input['assignment']['assignment_id']
            or verifier_input['assignment']['context'] != [host_outcome_digest]
            or verifier_input['assignment']['required_evidence'] != worker_input['assignment']['required_evidence']
            or worker_input['assignment']['verification_required'] is not True
            or verifier_input['assignment']['verification_required'] is not False):
        raise HistoryError('history_conflict')
    return {'worker': worker_reference, 'verifier': verifier_reference}


def operational_qa_inputs(history, context, host_outcome_digest, verifier_host_outcome_digest, *, before_reply):
    if type(context) is not OperationalQAContext or not callable(before_reply):
        raise HistoryError('history_invalid_input')
    # A private immutable copy survives mutable server adapters and body I/O.
    _, captured = context.snapshot()
    context = OperationalQAContext.from_snapshot(captured)
    reference = current_qa_scope(history, context, host_outcome_digest, verifier_host_outcome_digest)
    results = {}
    for name in ('worker', 'verifier'):
        binding = AttemptBinding(**reference[name]['binding'])
        body = history.read_result(binding)
        terminal = history.record(reference[name]['terminal_record_id'])
        checked_result_body(body, captured[name]['assignment'], parse_bounded_json(terminal.content),
                            stored=True)  # retained bytes (decision 739)
        results[name] = parse_bounded_json(body, max_bytes=MAX_RESULT_BODY_BYTES)
    before_reply()  # Fresh native permission after both artifact reads, outside SQL.
    current = current_qa_scope(history, context, host_outcome_digest, verifier_host_outcome_digest)
    if current != reference:
        raise HistoryError('history_conflict')
    outcomes = {name: current_host_reference(history, AttemptBinding(**reference[name]['binding']), digest)[4]
        for name, digest in (('worker', host_outcome_digest), ('verifier', verifier_host_outcome_digest))}
    return reference, captured, results, outcomes


def operational_qa_scope(history, context, host_outcome_digest, verifier_host_outcome_digest, *, before_reply):
    return operational_qa_inputs(history, context, host_outcome_digest, verifier_host_outcome_digest,
                                 before_reply=before_reply)[0]
