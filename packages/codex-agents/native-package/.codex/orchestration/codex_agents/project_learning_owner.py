"""The owner's own changes to a project's learning corpus, on the project store.

Feedback (the owner rejects or corrects a run) and case review (a development
case enters a controlled corpus) were ledger commands. For a project whose
learning lives in its own store they are these two writes, made by the
project's persistence owner. Feedback is authorised by the owner's detached
signature, verified by the service adapter before this is called and kept
beside the record; a review is checked with the ledger's own corpus rules
(`learning_eligibility.check_evaluation_case`).

The corpus is the project's live records and its activated legacy import, as
for the learning cycle. Nothing here launches, admits or releases anything.
"""

from __future__ import annotations

import hashlib
import json

from .contracts import ContractError
from .history_contracts import HistoryError, _DIGEST, _ID, matches, valid_integer
from .learning_contracts import MAX_RECORD_BYTES, canonical_json, parse_bounded_json, validate_learning_record
from .learning_eligibility import EligibilityError, check_evaluation_case
from .learning_cycle_core import LEARNING_RETENTION_MS
from .learning_engine import review_evaluation_case
from .project_learning_activation import activation
from .project_learning_corpus import MAX_SIGNATURE_BYTES

MAX_CASES = 20_000
MAX_FEEDBACK = 20_000
# The retention of learning (O0c P7): a case or candidate older than this, that is not promoted and that no
# live record names, is outside the cycle and the case review and is removed by the project service's cleanup.
# A case is promoted once it is reviewed into a controlled corpus; a candidate once it left `proposed`.
PROMOTED_SQL = (
    "(record_type='evaluation_case' AND json_extract(CAST(content AS TEXT),'$.corpus_state')!='development') "
    "OR (record_type='candidate' AND json_extract(CAST(content AS TEXT),'$.status')!='proposed')")
# Removed per cleanup pass, and rows examined per record removed (as the other purges).
LEARNING_PURGE_BATCH = 100
LEARNING_PURGE_SCAN_FACTOR = 16
OWNER_REASONS = frozenset({
    "feedback_run_unknown", "case_unknown", "case_review_refused", "owner_record_conflict",
})


class OwnerRecordRefused(HistoryError):
    """A well-formed owner request the corpus rules refuse; `detail` is a fixed rule text."""

    def __init__(self, reason, detail=None):
        super().__init__("history_conflict")
        self.owner_reason, self.detail = reason, detail


def _import_id(history):
    cutover = activation(history)
    return None if cutover is None else cutover["import_id"]


def _parsed(history, content):
    return parse_bounded_json(history._stored_blob(content, maximum=MAX_RECORD_BYTES))


def corpus_record(history, record_id, kind):
    """One record of this kind by identity: a live one, else one of the activated import."""
    row = history._connection.execute(
        "SELECT content FROM records WHERE project_id=? AND record_id=? AND record_type=?",
        (history.project_id, record_id, kind)).fetchone()
    imported = _import_id(history)
    if row is None and imported is not None:
        row = history._connection.execute(
            "SELECT content FROM project_learning_records WHERE project_id=? AND import_id=? "
            "AND record_id=? AND record_type=?", (history.project_id, imported, record_id, kind)).fetchone()
    return None if row is None else _parsed(history, row[0])


def corpus_records(history, kind, limit, *, since_ms=None):
    """Every record of this kind, imported ones first; refuses rather than truncates.

    With `since_ms`, cases are the window: those stored after it and every promoted one. Case review
    needs no more (it compares with controlled cases), so a store whose old development cases were
    removed or never will be is read the same way (O0c P7).
    """
    window, extra = "", ()
    if since_ms is not None and kind == "evaluation_case":
        window, extra = f" AND (ingested_at_ms>? OR {PROMOTED_SQL})", (since_ms,)
    rows, imported = [], _import_id(history)
    if imported is not None:
        rows = history._connection.execute(
            "SELECT content FROM project_learning_records WHERE project_id=? AND import_id=? "
            "AND record_type=?" + window + " ORDER BY source_sequence LIMIT ?",
            (history.project_id, imported, kind, *extra, limit + 1)).fetchall()
    rows = [*rows, *history._connection.execute(
        "SELECT content FROM records WHERE project_id=? AND record_type=?" + window
        + " ORDER BY source_sequence LIMIT ?",
        (history.project_id, kind, *extra, limit + 1 - len(rows) if len(rows) <= limit else 1))]
    if len(rows) > limit:
        raise HistoryError("history_learning_capacity")
    seen, records = set(), []
    for (content,) in rows:
        record = _parsed(history, content)
        if record["record_id"] not in seen:
            seen.add(record["record_id"])
            records.append(record)
    return records


def purge_old_learning(history, now_ms, limit=LEARNING_PURGE_BATCH):
    """Remove up to `limit` cases and candidates past the retention (O0c P7); returns how many went.

    Run by the project service's cleanup pass, never by a request. A record goes only when it is
    older than `LEARNING_RETENTION_MS`, is not promoted (a case in a controlled corpus, a candidate
    past `proposed`), is not named by a live record (a case another case supersedes, a case or
    candidate an outcome of the window names by digest) and carries no owner attestation. Rows are
    examined in sequence order from a cursor, at most `LEARNING_PURGE_SCAN_FACTOR` per record that
    may go, so a pass is bounded and records kept for a reason never stop the ones behind them. A
    purged case is not mined again: its outcome is as old as it is, and outside every cycle.
    """
    cutoff = now_ms - LEARNING_RETENTION_MS
    connection, project = history._connection, history.project_id
    scan = limit * LEARNING_PURGE_SCAN_FACTOR
    rows = connection.execute(
        "SELECT record_id,record_type,source_sequence,content_digest,content FROM records "
        "WHERE project_id=? AND record_type IN ('evaluation_case','candidate') AND source_sequence>? "
        "AND ingested_at_ms<=? AND NOT (" + PROMOTED_SQL + ") ORDER BY source_sequence LIMIT ?",
        (project, history._learning_purge_cursor, cutoff, scan)).fetchall()
    history._learning_purge_cursor = 0 if len(rows) < scan else rows[-1][2]
    if not rows:
        return 0
    # (identity, sequence, how an outcome names it: its case digest or its candidate digest)
    entries, case_digests, candidate_digests = [], {}, {}
    for identifier, kind, sequence, digest, content in rows:
        if kind == "evaluation_case":
            case_digests[digest] = identifier
        else:
            digest = parse_bounded_json(history._stored_blob(content, maximum=MAX_RECORD_BYTES))["candidate_digest"]
            candidate_digests[digest] = identifier
        entries.append((identifier, sequence))
    named = {row[0] for row in connection.execute(
        "SELECT json_extract(CAST(content AS TEXT),'$.supersedes_case_id') FROM records "
        "WHERE project_id=? AND record_type='evaluation_case' "
        "AND json_extract(CAST(content AS TEXT),'$.supersedes_case_id') IN (SELECT value FROM json_each(?))",
        (project, json.dumps([identifier for identifier, _ in entries])))}
    named.update(row[0] for row in connection.execute(
        "SELECT subject_record_id FROM project_owner_attestations WHERE project_id=? "
        "AND subject_record_id IN (SELECT value FROM json_each(?))",
        (project, json.dumps([identifier for identifier, _ in entries]))))
    # An outcome of the window that names a case or a candidate (an evaluation run) keeps it.
    for case, candidate in connection.execute(
            "SELECT json_extract(CAST(content AS TEXT),'$.evaluation_case_digest'),"
            "json_extract(CAST(content AS TEXT),'$.evaluation_candidate_digest') "
            "FROM records INDEXED BY records_learning_outcomes WHERE project_id=? AND record_type='outcome' "
            "AND ingested_at_ms>? AND (json_extract(CAST(content AS TEXT),'$.evaluation_case_digest') "
            "IN (SELECT value FROM json_each(?)) OR json_extract(CAST(content AS TEXT),'$.evaluation_candidate_digest') "
            "IN (SELECT value FROM json_each(?)))",
            (project, cutoff, json.dumps(list(case_digests)), json.dumps(list(candidate_digests)))):
        named.update(filter(None, (case_digests.get(case), candidate_digests.get(candidate))))
    removable = [entry for entry in entries if entry[0] not in named][:limit]
    if removable and len(removable) == limit:
        history._learning_purge_cursor = removable[-1][1]  # Rows past it are examined by the next pass.
    if not removable:
        return 0
    with history._transaction():
        for identifier, _ in removable:
            connection.execute("DELETE FROM records WHERE project_id=? AND record_id=?", (project, identifier))
    return len(removable)


def rejected_run_ids(history):
    """Runs the owner rejected or corrected."""
    return frozenset(record["run_id"] for record in corpus_records(history, "feedback", MAX_FEEDBACK)
                     if record["label"] in {"rejected", "corrected"})


def _run_known(history, run_id):
    statement = ("SELECT 1 FROM {table} WHERE project_id=? {scope}AND record_type='outcome' "
                 "AND json_extract(CAST(content AS TEXT),'$.run_id')=? LIMIT 1")
    if history._connection.execute(statement.format(table="records", scope=""),
                                   (history.project_id, run_id)).fetchone() is not None:
        return True
    imported = _import_id(history)
    return imported is not None and history._connection.execute(
        statement.format(table="project_learning_records", scope="AND import_id=? "),
        (history.project_id, imported, run_id)).fetchone() is not None


def _append(history, checked, content, source, now_ms):
    """Idempotent append of a learning record no client may write; True when it was new."""
    existing = history._connection.execute(
        "SELECT content,source FROM records WHERE project_id=? AND record_id=?",
        (history.project_id, checked["record_id"])).fetchone()
    if existing is not None:
        if existing[0] != content or existing[1] != source:
            raise OwnerRecordRefused("owner_record_conflict")
        return False
    stamped = {**checked, "observed_at_ms": checked.get("observed_at_ms", now_ms)}
    history._append_locked(stamped, content, source, now_ms)
    return True


def record_feedback(history, record, signature, *, now_ms):
    """Store the owner's signed feedback. The caller has verified the signature."""
    history._require_owner()
    if (type(signature) is not bytes or not 0 < len(signature) <= MAX_SIGNATURE_BYTES
            or not valid_integer(now_ms)):
        raise HistoryError("history_invalid_input")
    try:
        checked = validate_learning_record(record)
        content = canonical_json(checked)
    except (ContractError, TypeError, ValueError, RecursionError):
        raise HistoryError("history_invalid_input") from None
    if checked["record_type"] != "feedback" or len(content) > MAX_RECORD_BYTES:
        raise HistoryError("history_invalid_input")
    digest = hashlib.sha256(signature).hexdigest()
    with history._transaction():
        if not _run_known(history, checked["run_id"]):
            raise OwnerRecordRefused("feedback_run_unknown")
        created = _append(history, checked, content, "owner", now_ms)
        kept = history._connection.execute(
            "SELECT signature_digest FROM project_owner_attestations WHERE project_id=? AND subject_record_id=?",
            (history.project_id, checked["record_id"])).fetchone()
        if kept is None:
            history._connection.execute("INSERT INTO project_owner_attestations VALUES(?,?,?,?,?)", (
                history.project_id, checked["record_id"], signature, digest, now_ms))
        elif kept[0] != digest:
            raise OwnerRecordRefused("owner_record_conflict")
    return {"stored": created, "record_id": checked["record_id"],
            "content_digest": hashlib.sha256(content).hexdigest()}


def review_case(history, case_id, *, review_digest, similarity_group_digest, destination, freeze, now_ms):
    """Move one development case into a controlled corpus, by the ledger's rules."""
    from .project_learning_identity import _key

    key = _key(history)
    if (not matches(case_id, _ID) or not matches(review_digest, _DIGEST)
            or not matches(similarity_group_digest, _DIGEST) or type(destination) is not str
            or type(freeze) is not bool or not valid_integer(now_ms)):
        raise HistoryError("history_invalid_input")
    with history._transaction():
        source_case = corpus_record(history, case_id, "evaluation_case")
        if source_case is None:
            raise OwnerRecordRefused("case_unknown")
        try:
            reviewed = review_evaluation_case(
                source_case, digest_key=key, review_digest=review_digest,
                similarity_group_digest=similarity_group_digest, destination=destination, freeze=freeze)
            content = canonical_json(reviewed)
        except ContractError as error:
            raise OwnerRecordRefused("case_review_refused", str(error)) from None
        related = [case for case in corpus_records(history, "evaluation_case", MAX_CASES,
                                                   since_ms=now_ms - LEARNING_RETENTION_MS)
                   if case["record_id"] != case_id]
        try:
            check_evaluation_case(
                reviewed, source_outcome=corpus_record(history, reviewed["source_outcome_id"], "outcome"),
                previous_case=source_case, related_cases=related, invalidated_run_ids=rejected_run_ids(history))
        except EligibilityError as error:
            raise OwnerRecordRefused("case_review_refused", str(error)) from None
        created = _append(history, reviewed, content, "evaluator", now_ms)
    return {"stored": created, "record": reviewed}


# P2 uses reference-only requests. Canary means replay of already stored evidence;
# this module has no provider, admission, routing or launch adapter.
LIFECYCLE_ARGUMENTS = {
    'start_canary': {'candidate_digest', 'comparison_digest', 'case_digests', 'grant'},
    'complete_canary': {'candidate_digest', 'comparison_digest', 'independent_review_digest',
                        'case_results', 'observed_at_ms'},
    'promote': {'candidate_digest', 'canary_report_digest', 'grant'},
    'rollback': {'candidate_digest', 'evidence_digest', 'observed_at_ms'},
    'drift': {'candidate_digest', 'comparison_digest', 'observed_at_ms'},
}


def validate_project_lifecycle(action, arguments):
    """Closed requests, bounded before any evidence lookup."""
    from .learning_contracts import validate_owner_grant

    if type(arguments) is not dict or set(arguments) != LIFECYCLE_ARGUMENTS[action]:
        raise HistoryError('history_invalid_request')
    for name, value in arguments.items():
        if name == 'grant':
            try:
                validate_owner_grant(value)
            except (ContractError, TypeError, ValueError):
                raise HistoryError('history_invalid_request') from None
        elif name == 'observed_at_ms':
            if not valid_integer(value):
                raise HistoryError('history_invalid_request')
        elif name in {'case_digests', 'case_results'}:
            if type(value) is not list or not 0 < len(value) <= MAX_CASES:
                raise HistoryError('history_invalid_request')
            digests = []
            for item in value:
                if name == 'case_results':
                    if (type(item) is not dict or set(item) != {
                            'case_digest', 'champion_outcome_digest', 'candidate_outcome_digest'}
                            or not all(matches(v, _DIGEST) for v in item.values())):
                        raise HistoryError('history_invalid_request')
                    digests.append(item['case_digest'])
                else:
                    if not matches(item, _DIGEST):
                        raise HistoryError('history_invalid_request')
                    digests.append(item)
            if len(set(digests)) != len(digests):
                raise HistoryError('history_invalid_request')
        elif not matches(value, _DIGEST):
            raise HistoryError('history_invalid_request')


class AuthorizedLearningGrant:
    """Exact grant proof supplied only by the authenticated service adapter.

    The account owner verified its detached signature with the current owner key.
    The project owner still checks scope, time, prerequisites and single use.
    """
    def __init__(self, digest):
        self.digest = digest

    def verify(self, grant):
        from .learning_contracts import content_digest
        return self.digest is not None and self.digest == content_digest(grant)


def _canary_billing_route(history, outcome):
    """Resolve the subscription-only admission of this exact recorded run.

    The account's original-run attestation is issued only for a passing
    subscription admission (account_run_provenance._snapshot). Recheck its MAC,
    consumed grant and original host open through the existing reader. A
    public outcome, cost estimate or client route alone supplies no proof.
    Expired/missing companions fail closed; nothing is reconstructed.
    """
    from .account_claim_contracts import ClaimError
    from .execution_grant import MAX_EXECUTION_GRANT_BYTES, verify_execution_grant
    from .evaluation import _checked_evaluation_qa, _project_evaluation_rows
    from .history_contracts import AttemptBinding
    from .learning_contracts import content_digest, keyed_digest, parse_bounded_json

    qa = history._connection.execute(
        'SELECT worker_outcome_digest,verifier_outcome_digest FROM project_operational_qa '
        'WHERE project_id=? AND outcome_record_id=?', (history.project_id, outcome['record_id'])).fetchone()
    if qa is not None:
        if not _checked_evaluation_qa(history, outcome):
            return None
        # Operational QA derives a new outcome; its sealed row binds both
        # original host runs. Both must have known subscription admissions.
        digests = (qa['worker_outcome_digest'], qa['verifier_outcome_digest'])
    else:
        digests = (content_digest(outcome),)
    try:
        for digest in digests:
            hosts = _project_evaluation_rows(history, references=[('outcome', 'content_digest', digest)], follow=False)
            if len(hosts) != 1:
                return None
            host, _, source, _ = next(iter(hosts.values()))
            if source != 'host' or (digest == digests[0] and (
                    host['run_id'] != outcome['run_id'] or host['assignment_id'] != outcome['assignment_id'])):
                return None
            proofs = _project_evaluation_rows(history,
                references=[('execution_provenance', 'run', host['run_id'])], follow=False)
            if len(proofs) != 1:
                return None
            proof, _, source, _ = next(iter(proofs.values()))
            validate_learning_record(proof)
            facts = proof['provenance']['provenance']
            binding = AttemptBinding(**facts['binding'])
            if (source != 'host' or binding.project_id != history.project_id
                    or binding.run_id != host['run_id'] or facts['assignment_id'] != host['assignment_id']):
                return None
            consumed = history._connection.execute(
                'SELECT grant FROM project_execution_consumptions WHERE project_id=? AND claim_id=?',
                (history.project_id, binding.claim_id)).fetchone()
            if consumed is None:
                return None
            grant = verify_execution_grant(history._result_key, binding,
                history._stored_blob(consumed['grant'], maximum=MAX_EXECUTION_GRANT_BYTES))
            original = history._execution_provenance(grant)
            if original != proof['provenance']:
                return None
            identity = 'host_result_admission:' + keyed_digest(history._result_key,
                b'project-host-result-v1\0' + canonical_json(binding.as_data()))
            receipt = history.record(identity)
            admitted = validate_learning_record(parse_bounded_json(receipt.content))
            if (receipt.source != 'host' or admitted['record_type'] != 'host_result_admission'
                    or admitted['run_id'] != host['run_id'] or admitted['host_outcome_digest'] != digest
                    or admitted['registration_digest'] != grant.registration_digest):
                return None
        return 'subscription'
    except (HistoryError, ClaimError, ContractError, KeyError, TypeError, ValueError):
        return None


def project_lifecycle(history, action, arguments, *, now_ms, authority=None):
    """Derive P2 transitions from bounded project evidence, then atomically append.

    Immutable promotion records are the state: reverting resolves to the exact
    base digest (which may itself be the previously promoted configuration).
    A grant and its transition share a transaction; the grant record's primary
    key plus the candidate's durable transition log provide single use.
    """
    from .evaluation import _project_evaluation_rows, _checked_evaluation_qa
    from .learning_contracts import content_digest
    from .learning_engine import (CandidateLifecycle, build_canary_report, candidate_matches_outcome,
                                  require_free_canary_outcome)

    history._require_owner()
    if action not in LIFECYCLE_ARGUMENTS or not valid_integer(now_ms):
        raise HistoryError('history_invalid_request')
    validate_project_lifecycle(action, arguments)
    refs = [('candidate', 'reference', arguments['candidate_digest']),
            ('promotion', 'reference', arguments['candidate_digest'])]
    for field, kind in (('comparison_digest', 'comparison'), ('canary_report_digest', 'canary_report'),
                        ('independent_review_digest', 'evidence_review')):
        if field in arguments:
            refs.append((kind, 'content_digest', arguments[field]))
    refs.extend(('evaluation_case', 'content_digest', d) for d in arguments.get('case_digests', []))
    for pair in arguments.get('case_results', []):
        refs.append(('evaluation_case', 'content_digest', pair['case_digest']))
        refs.extend(('outcome', 'content_digest', pair[k])
                    for k in ('champion_outcome_digest', 'candidate_outcome_digest'))
    # Review traversal also reads only QA digests linked to the selected outcomes.
    rows = _project_evaluation_rows(history, action='review', references=refs)

    def refuse():
        raise HistoryError('history_conflict')

    def one(kind, digest):
        found = [e for e in rows.values() if e[0]['record_type'] == kind and e[1] == digest]
        if len(found) != 1:
            refuse()
        return found[0]

    candidates = [e for e in rows.values() if e[0]['record_type'] == 'candidate'
                  and e[0]['candidate_digest'] == arguments['candidate_digest']]
    if len(candidates) != 1:
        refuse()
    candidate = validate_learning_record(candidates[0][0])
    invalidated = {e[0]['run_id'] for e in rows.values() if e[0]['record_type'] == 'feedback'
                   and e[0]['label'] in {'rejected', 'corrected'}}
    if action not in {'rollback', 'drift'} and any(
            e[0]['run_id'] in invalidated for e in rows.values() if e[0]['record_type'] == 'outcome'):
        refuse()
    transitions = [e[0] for e in sorted(rows.values(), key=lambda e: e[3])
                   if e[0]['record_type'] == 'promotion']
    authority = authority or AuthorizedLearningGrant(None)

    def evidence(kind, field):
        record, _, source, sequence = one(kind, arguments[field])
        record = validate_learning_record(record)
        if (source != 'evaluator' or record['candidate_digest'] != candidate['candidate_digest']
                or record['champion_digest'] != candidate['base_digest']):
            refuse()
        return record, sequence

    def checked_qa(outcome):
        attested = 0
        for entry in rows.values():
            qa, digest, _, _ = entry
            if qa['record_type'] != 'qa_evidence' or digest not in outcome['evidence_digests']:
                continue
            linked = history._connection.execute(
                'SELECT 1 FROM project_owner_attestations WHERE project_id=? AND subject_record_id=?',
                (history.project_id, qa['record_id'])).fetchone()
            imported = _import_id(history)
            if linked is None and imported is not None:
                linked = history._connection.execute(
                    'SELECT 1 FROM project_learning_attestations WHERE project_id=? AND import_id=? '
                    'AND subject_record_id=?', (history.project_id, imported, qa['record_id'])).fetchone()
            attested += int(linked is not None)
        if attested + int(_checked_evaluation_qa(history, outcome)) != 1:
            refuse()

    try:
        lifecycle = CandidateLifecycle.restore(candidate=candidate, champion_digest=candidate['base_digest'],
            project_id=history.project_id, authority=authority, digest_key=history._result_key, promotions=transitions)
        extra = []
        if action in {'start_canary', 'promote'}:
            grant = arguments['grant']
            if not authority.verify(grant):
                raise HistoryError('history_not_authorized')
            kind = 'comparison' if action == 'start_canary' else 'canary_report'
            field = 'comparison_digest' if action == 'start_canary' else 'canary_report_digest'
            proof, sequence = evidence(kind, field)
            # Import/live tuple order and evidence timestamp both bind the grant.
            stored = history._connection.execute(
                'SELECT ingested_at_ms FROM records WHERE project_id=? AND record_id=?',
                (history.project_id, proof['record_id'])).fetchone()
            if stored is None:
                stored = history._connection.execute(
                    'SELECT ingested_at_ms FROM project_learning_records WHERE project_id=? AND import_id=? '
                    'AND record_id=?', (history.project_id, _import_id(history), proof['record_id'])).fetchone()
            if stored is None:
                refuse()
            proof_time = max(stored[0], proof.get('observed_at_ms', 0))
            if grant['issued_at_ms'] < proof_time:
                refuse()
            if action == 'start_canary':
                if proof['decision'] != 'promote' or not any(t['action'] == 'evaluated'
                        and t['evidence_digest'] == arguments[field] for t in transitions):
                    refuse()
                for digest in arguments['case_digests']:
                    case = one('evaluation_case', digest)[0]
                    if (case['corpus_state'] != 'canary' or not case['frozen'] or not case['reviewed']
                            or case['task_slice'] != candidate['task_slice']):
                        refuse()
            elif proof['passed'] is not True or not any(t['action'] == 'canary_passed'
                    and t['evidence_digest'] == arguments[field] for t in transitions):
                refuse()
            if action == 'promote':
                for pair in proof['case_outcomes']:
                    for field_name in ('champion_outcome_digest', 'candidate_outcome_digest'):
                        outcome = one('outcome', pair[field_name])[0]
                        checked_qa(outcome)
                        try:
                            require_free_canary_outcome(outcome, billing_route=_canary_billing_route(history, outcome))
                        except ContractError as error:
                            raise HistoryError('history_canary_paid_usage', message=str(error)) from None
            previous = [t for t in transitions if t['grant_id'] == grant['record_id']]
            if previous:
                if (len(previous) != 1 or previous[0]['evidence_digest'] != arguments[field]
                        or (action == 'start_canary' and previous[0]['canary_case_digests']
                            != sorted(arguments['case_digests']))):
                    refuse()
                return {'stored': False, 'record': previous[0]}
            # A grant present without its transition is inconsistent, never reusable.
            if corpus_record(history, grant['record_id'], 'owner_grant') is not None:
                refuse()

            def commit(signed, transition):
                extra.append((signed, 'owner'))

            if action == 'start_canary':
                record = lifecycle.start_canary(grant=grant, case_digests=arguments['case_digests'],
                    evidence_digest=arguments[field], now_ms=now_ms, commit=commit)
            else:
                record = lifecycle.promote(grant=grant, evidence_digest=arguments[field], now_ms=now_ms, commit=commit)
        elif action == 'complete_canary':
            comparison, _ = evidence('comparison', 'comparison_digest')
            started = [e for e in rows.values() if e[0]['record_type'] == 'promotion'
                       and e[0]['action'] == 'canary_started']
            if (len(started) != 1 or started[0][0]['evidence_digest'] != arguments['comparison_digest']
                    or comparison['decision'] != 'promote'
                    or sorted(p['case_digest'] for p in arguments['case_results']) != lifecycle.canary_cases):
                refuse()
            review, _, source, review_sequence = one('evidence_review', arguments['independent_review_digest'])
            started_sequence = started[0][3]
            evaluation_outcomes = {e[0]['outcome_digest'] for e in rows.values()
                if e[0]['record_type'] == 'evaluation_trial'
                and e[0]['evaluation_assignment_digest'] == comparison['evaluation_assignment_digest']}
            digests, pairs = [], []
            for pair in arguments['case_results']:
                case = one('evaluation_case', pair['case_digest'])[0]
                results = {}
                for cohort in ('champion', 'candidate'):
                    outcome, digest, provenance, sequence = one('outcome', pair[cohort+'_outcome_digest'])
                    if (provenance not in {'evaluator', 'verifier'} or sequence >= review_sequence
                            or (cohort == 'candidate' and sequence <= started_sequence)
                            or (cohort == 'champion' and sequence >= started_sequence)
                            or digest in evaluation_outcomes
                            or outcome['task_slice'] != case['task_slice']
                            or outcome['fixture_digest'] != case['fixture_digest']
                            or not candidate_matches_outcome(candidate, cohort, outcome)):
                        refuse()
                    # Only the original subscription admission proves the billing route.
                    try:
                        require_free_canary_outcome(outcome, billing_route=_canary_billing_route(history, outcome))
                    except ContractError as error:
                        raise HistoryError('history_canary_paid_usage', message=str(error)) from None
                    checked_qa(outcome)
                    digests.append(digest)
                    results[cohort+'_outcome'] = outcome
                pairs.append({'case_digest': pair['case_digest'], **results})
            if source != 'verifier' or review['accepted'] is not True or review['subject_digests'] != sorted(digests):
                refuse()
            report = build_canary_report(candidate_digest=candidate['candidate_digest'],
                champion_digest=candidate['base_digest'], case_results=pairs,
                comparison_digest=arguments['comparison_digest'],
                independent_review_digest=arguments['independent_review_digest'],
                observed_at_ms=arguments['observed_at_ms'])
            repeated = [t for t in transitions if t['action'] in {'canary_passed', 'canary_failed'}
                        and t['evidence_digest'] == content_digest(report)]
            if repeated:
                return {'stored': False, 'record': repeated[0], 'canary_report': report}
            record = lifecycle.complete_canary(report=report, now_ms=arguments['observed_at_ms'])
            extra.append((report, 'evaluator'))
        elif action == 'drift':
            comparison, sequence = evidence('comparison', 'comparison_digest')
            promoted = [e for e in rows.values() if e[0]['record_type'] == 'promotion'
                        and e[0]['action'] == 'promoted']
            if len(promoted) != 1 or sequence <= promoted[0][3]:
                refuse()
            record = lifecycle.record_drift(comparison=comparison, evidence_digest=arguments['comparison_digest'],
                                            now_ms=arguments['observed_at_ms'])
        else:
            record = lifecycle.rollback(active_digest=candidate['candidate_digest'],
                evidence_digest=arguments['evidence_digest'], now_ms=arguments['observed_at_ms'])
        with history._transaction():
            for value, source in [*extra, (record, 'lifecycle')]:
                checked = validate_learning_record(value)
                _append(history, checked, canonical_json(checked), source, now_ms)
        return {'stored': True, 'record': record,
                **({'canary_report': report} if action == 'complete_canary' else {})}
    except (ContractError, KeyError, TypeError, ValueError):
        raise HistoryError('history_conflict') from None
