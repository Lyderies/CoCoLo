"""Quality-first aggregation for recorded model and effort trials."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any, Iterable

from .contracts import ContractError, validate_evaluation_record


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, raw in enumerate(path.read_text().splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ContractError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
        try:
            records.append(validate_evaluation_record(data))
        except ContractError as exc:
            raise ContractError(f"{path}:{line_number}: {exc}") from exc
    if not records:
        raise ContractError("evaluation record file is empty")
    return records


def _usage_sum(records: Iterable[dict[str, Any]], field: str) -> int | None:
    values = [record.get(field) for record in records]
    if any(value is None for value in values):
        return None
    return sum(values)


def _stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "trials": len(records),
        "task_ids": sorted({record["task_id"] for record in records}),
        "pass_rate": sum(record["passed"] for record in records) / len(records),
        "quality_score": mean(record["quality_score"] for record in records),
        "repair_rate": sum(record["repairs"] > 0 for record in records) / len(records),
        "repairs": sum(record["repairs"] for record in records),
        "latency_ms": sum(record["latency_ms"] for record in records),
        "tool_calls": sum(record["tool_calls"] for record in records),
        "input_tokens": _usage_sum(records, "input_tokens"),
        "cached_tokens": _usage_sum(records, "cached_tokens"),
        "output_tokens": _usage_sum(records, "output_tokens"),
        "reasoning_tokens": _usage_sum(records, "reasoning_tokens"),
        "cost": None
        if any(record.get("cost") is None for record in records)
        else sum(record["cost"] for record in records),
    }


def evaluate(records: list[dict[str, Any]], policy: dict[str, Any]) -> dict[str, Any]:
    thresholds = policy["quality_thresholds"]
    by_family: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_family[record["family"]].append(record)

    required_families = set(thresholds.get("required_families", []))
    families: dict[str, Any] = {}
    ready = True
    for missing_family in sorted(required_families - set(by_family)):
        ready = False
        families[missing_family] = {"ready": False, "errors": ["required family is missing"]}
    for family, family_records in sorted(by_family.items()):
        baselines = [record for record in family_records if record["baseline"]]
        candidates = [record for record in family_records if not record["baseline"]]
        baseline_by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in baselines:
            baseline_by_task[record["task_id"]].append(record)
        duplicate_baselines = sorted(
            task_id for task_id, items in baseline_by_task.items() if len(items) != 1
        )
        if not baselines or duplicate_baselines:
            ready = False
            families[family] = {
                "ready": False,
                "errors": [
                    "one baseline is required for each evaluated task"
                    if not duplicate_baselines
                    else f"duplicate baselines: {', '.join(duplicate_baselines)}"
                ],
            }
            continue
        baseline_stats = _stats(baselines)
        baseline_ready = (
            baseline_stats["quality_score"] >= thresholds["minimum_score"]
            and baseline_stats["pass_rate"] == 1.0
        )
        grouped_candidates: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for record in candidates:
            grouped_candidates[(record["model"], record["effort"])].append(record)
        candidate_results: list[dict[str, Any]] = []
        baseline_tasks = set(baseline_by_task)
        for (model, effort), candidate_records in sorted(grouped_candidates.items()):
            stats = _stats(candidate_records)
            covered_tasks = set(stats["task_ids"])
            accepted = (
                baseline_ready
                and len(candidate_records) >= thresholds["minimum_trials_per_family"]
                and covered_tasks == baseline_tasks
                and stats["pass_rate"] >= baseline_stats["pass_rate"]
                and stats["quality_score"] >= thresholds["minimum_score"]
                and stats["quality_score"] >= baseline_stats["quality_score"]
                and stats["repair_rate"] <= thresholds["maximum_repair_rate"]
            )
            candidate_results.append(
                {"model": model, "effort": effort, "accepted": accepted, **stats}
            )
        family_ready = baseline_ready and any(item["accepted"] for item in candidate_results)
        ready = ready and family_ready
        families[family] = {
            "ready": family_ready,
            "baseline_ready": baseline_ready,
            "baseline": baseline_stats,
            "candidates": candidate_results,
        }
    return {"ready": ready, "families": families, "record_count": len(records)}


# P1 owner operations. These are called only by the project's persistence owner;
# no client-supplied record is admitted and no provider is launched here.
EVALUATION_ARGUMENTS = {
    'calibrate': {'record', 'signature_b64'},
    'evaluate': {'candidate_digest', 'comparison_digest', 'observed_at_ms'},
    'assignment': {'candidate_digest', 'case_ids', 'client_version', 'observed_at_ms'},
    'trial': {'evaluation_assignment_digest', 'trial_id', 'outcome_digest'},
    'review': {'subject_digests'},
    'comparison': {'evaluation_assignment_digest', 'independent_review_digest',
                   'grader_calibration_digest', 'subjective_grading_required'},
}


def validate_project_evaluation(action, arguments):
    """Closed reference-only requests, shared by the owner and wire decoder."""
    from .history_contracts import HistoryError, _DIGEST, _ID, matches, valid_integer

    from .project_learning_owner import LIFECYCLE_ARGUMENTS, validate_project_lifecycle
    if type(action) is str and action in LIFECYCLE_ARGUMENTS:
        return validate_project_lifecycle(action, arguments)
    if type(action) is not str or action not in EVALUATION_ARGUMENTS or type(arguments) is not dict:
        raise HistoryError('history_invalid_request')
    if set(arguments) != EVALUATION_ARGUMENTS[action]:
        raise HistoryError('history_invalid_request')
    if action == 'calibrate':
        from .learning_contracts import validate_calibration_submission
        try:
            validate_calibration_submission(arguments)
        except (ContractError, TypeError, ValueError):
            raise HistoryError('history_invalid_request') from None
        return
    for name, value in arguments.items():
        if name in {'case_ids', 'subject_digests'}:
            pattern = _ID if name == 'case_ids' else _DIGEST
            good = type(value) is list and bool(value) and all(matches(item, pattern) for item in value)
            good = good and len(value) == len(set(value))
        elif name == 'client_version':
            good = type(value) is str and 0 < len(value) <= 128
        elif name == 'observed_at_ms':
            good = valid_integer(value)
        elif name == 'subjective_grading_required':
            good = type(value) is bool
        elif name == 'trial_id':
            good = matches(value, _ID)
        else:
            good = (name == 'grader_calibration_digest' and value is None) or matches(value, _DIGEST)
        if not good:
            raise HistoryError('history_invalid_request')


# Optional derived indexes: exact SQL is checked by ProjectHistory on every open.
# The reference expression has one meaning per record type; it never indexes
# arbitrary payload JSON from ordinary host events.
EVALUATION_REFERENCE = """CASE WHEN record_type IN ('candidate','promotion','evaluation_trial','feedback')
 AND json_valid(CAST(content AS TEXT)) THEN CASE record_type
 WHEN 'candidate' THEN json_extract(CAST(content AS TEXT),'$.candidate_digest')
 WHEN 'promotion' THEN json_extract(CAST(content AS TEXT),'$.candidate_digest')
 WHEN 'evaluation_trial' THEN json_extract(CAST(content AS TEXT),'$.evaluation_assignment_digest')
 WHEN 'feedback' THEN json_extract(CAST(content AS TEXT),'$.run_id') END END"""
EVALUATION_RUN = "CASE WHEN json_valid(CAST(content AS TEXT)) THEN json_extract(CAST(content AS TEXT),'$.run_id') END"
EVALUATION_SLICE = """CASE WHEN json_valid(CAST(content AS TEXT)) THEN CASE record_type
 WHEN 'candidate' THEN json_extract(CAST(content AS TEXT),'$.task_slice')
 WHEN 'outcome' THEN json_extract(CAST(content AS TEXT),'$.evaluation_case_digest') END END"""
EVALUATION_INDEXES = {
    f'{table}_evaluation_{suffix}':
        f'CREATE INDEX {table}_evaluation_{suffix} ON {table}'
        f"(project_id,{scope}record_type,{expression},source_sequence)"
    for table, scope in (('records', ''), ('project_learning_records', 'import_id,'))
    for suffix, expression in (('digest', 'content_digest'), ('reference', EVALUATION_REFERENCE), ('run', EVALUATION_RUN),
                               ('slice', EVALUATION_SLICE))
}


def _project_evaluation_rows(history, action=None, arguments=None, *, references=(), follow=True):
    """Read only a bounded dependency closure of the requested evaluation.

    Point lookups use record identity, content digest or the indexed per-kind
    reference. Limits apply to this request's evidence, never project lifetime.
    Sequence tuples preserve activated-import/live cutover ordering.
    """
    from .history_contracts import HistoryError
    from .learning_contracts import MAX_RECORD_BYTES, content_digest, parse_bounded_json
    from .learning_cycle_core import MAX_CASES, MAX_SNAPSHOT_BYTES
    from .project_learning_activation import activation

    cutover = activation(history)
    imported = None if cutover is None else cutover['import_id']
    pending = list(references)
    arguments = arguments or {}
    if 'candidate_digest' in arguments:
        pending.append(('candidate', 'reference', arguments['candidate_digest']))
    for identity in arguments.get('case_ids', []):
        pending.append(('evaluation_case', 'record_id', identity))
    for field, kind in (('evaluation_assignment_digest', 'evaluation_assignment'),
                        ('outcome_digest', 'outcome'), ('comparison_digest', 'comparison'),
                        ('independent_review_digest', 'evidence_review'),
                        ('grader_calibration_digest', 'grader_calibration')):
        if arguments.get(field) is not None:
            pending.append((kind, 'content_digest', arguments[field]))
    for digest in arguments.get('subject_digests', []):
        pending.extend((kind, 'content_digest', digest) for kind in ('evaluation_trial', 'outcome'))
    entries, seen, counts, used = {}, set(), {}, 0
    while pending:
        kind, field, value = pending.pop()
        if (kind, field, value) in seen:
            continue
        seen.add((kind, field, value))
        for origin, table, scope, params in (
                (0, 'project_learning_records', ' AND import_id=?', (imported,)),
                (1, 'records', '', ())):
            if origin == 0 and imported is None:
                continue
            expression = {'reference': EVALUATION_REFERENCE, 'run': EVALUATION_RUN, 'slice': EVALUATION_SLICE}.get(field, field)
            index = '' if field == 'record_id' else (
                f' INDEXED BY {table}_evaluation_' + ({'reference': 'reference', 'run': 'run', 'slice': 'slice'}.get(field, 'digest')))
            cursor = history._connection.execute(
                f'SELECT record_id,content,content_digest,source,source_sequence FROM {table}{index} '
                'WHERE project_id=?' + scope + f' AND record_type=? AND {expression}=? '
                'ORDER BY source_sequence DESC LIMIT ?',
                (history.project_id, *params, kind, value, MAX_CASES + 1))
            try:
                for identity, raw, digest, source, sequence in cursor:
                    record = parse_bounded_json(history._stored_blob(raw, maximum=MAX_RECORD_BYTES))
                    if (record.get('record_id') != identity or record.get('record_type') != kind
                            or content_digest(record) != digest):
                        raise HistoryError('history_incompatible')
                    entry = (record, digest, source, (origin, sequence))
                    previous = entries.get(identity)
                    if previous is not None:
                        if previous[:3] != entry[:3]:
                            raise HistoryError('history_conflict')
                        continue
                    entries[identity] = entry
                    counts[kind] = counts.get(kind, 0) + 1
                    used += len(raw)
                    if counts[kind] > MAX_CASES or used > MAX_SNAPSHOT_BYTES:
                        raise HistoryError('history_learning_capacity')
                    if not follow:
                        continue
                    if kind == 'candidate':
                        pending.extend(('outcome', 'content_digest', d) for d in record['evidence_digests'])
                        if action == 'evaluate':
                            pending.append(('promotion', 'reference', record['candidate_digest']))
                    elif kind == 'evaluation_case':
                        pending.append(('outcome', 'record_id', record['source_outcome_id']))
                    elif kind == 'evaluation_assignment':
                        pending.append(('candidate', 'reference', record['candidate_digest']))
                        pending.extend(('evaluation_case', 'record_id', i) for i in record['case_ids'])
                        pending.append(('evaluation_trial', 'reference', digest))
                    elif kind == 'evaluation_trial':
                        pending.append(('outcome', 'content_digest', record['outcome_digest']))
                    elif kind == 'comparison':
                        # Include the exact comparison population for canary replay exclusion.
                        pending.append(('evaluation_assignment', 'content_digest', record['evaluation_assignment_digest']))
                        pending.extend(('evaluation_trial', 'content_digest', d) for d in record['trial_digests'])
                    elif kind == 'canary_report':
                        # A later owner rejection must still block promotion of this report.
                        pending.extend(('outcome', 'content_digest', pair[field])
                                       for pair in record['case_outcomes']
                                       for field in ('champion_outcome_digest', 'candidate_outcome_digest'))
                    elif kind == 'outcome':
                        pending.append(('feedback', 'reference', record['run_id']))
                        if action == 'review':
                            pending.extend(('qa_evidence', 'content_digest', d) for d in record['evidence_digests'])
            finally:
                cursor.close()
    return entries


def _checked_evaluation_qa(history, outcome):
    """A sealed accepted operational QA linked to this exact durable outcome."""
    import secrets
    from .history_contracts import HistoryError
    from .learning_contracts import MAX_RECORD_BYTES, canonical_json, content_digest, keyed_digest, parse_bounded_json
    from .operational_qa_contracts import checked_operational_qa
    from .project_qa_commit import QA_COLUMNS, _QA_DOMAIN

    # outcome_record_id has an existing UNIQUE(project_id,outcome_record_id) index.
    row = history._connection.execute(
        'SELECT * FROM project_operational_qa WHERE project_id=? AND outcome_record_id=?',
        (history.project_id, outcome['record_id'])).fetchone()
    if row is None:
        return False
    try:
        value = dict(row)
        raw = history._stored_blob(value['qa'], maximum=MAX_RECORD_BYTES)
        qa = checked_operational_qa(parse_bounded_json(raw), allow_legacy=True)
        if (raw != canonical_json(qa) or content_digest(qa) != value['qa_digest']
                or value['qa_digest'] not in outcome['evidence_digests']
                or value['outcome_digest'] != content_digest(outcome)
                or qa['host_outcome_digest'] != value['worker_outcome_digest']
                or qa['verifier_host_outcome_digest'] != value['verifier_outcome_digest']
                or qa['accepted'] is not True):
            return False
        value['qa'] = qa
        material = {k: value[k] for k in QA_COLUMNS['project_operational_qa'] if k != 'record_seal'}
        return secrets.compare_digest(value['record_seal'], keyed_digest(
            history._result_key, _QA_DOMAIN + canonical_json(material)))
    except (HistoryError, KeyError, TypeError, ValueError):
        return False


def project_evaluation(history, action, arguments, *, clients, now_ms, policy=None, authority=None):
    """Derive and commit one P1 result from this project's durable evidence.

    The owner thread holds the store throughout validation and append. Imported
    evidence is read where it was activated; results always enter live records.
    The shared ledger's moved-project refusal remains authoritative there.
    """
    from .contracts import ContractError
    from .history_contracts import HistoryError
    from .learning_contracts import canonical_json, content_digest, validate_learning_record
    from .learning_engine import (
        build_evaluation_trial, candidate_matches_outcome, compare_candidate,
        create_evaluation_assignment, validate_runtime_candidate,
    )

    history._require_owner()
    validate_project_evaluation(action, arguments)
    from .project_learning_owner import LIFECYCLE_ARGUMENTS, project_lifecycle
    if action in LIFECYCLE_ARGUMENTS:
        return project_lifecycle(history, action, arguments, now_ms=now_ms, authority=authority)
    if action == 'calibrate':
        from .project_learning_live import record_calibration
        return record_calibration(history, arguments, now_ms=now_ms, authority=authority)
    rows = _project_evaluation_rows(history, action, arguments)

    def refuse():
        raise HistoryError('history_conflict')

    def kind(name):
        return [entry for entry in rows.values() if entry[0]['record_type'] == name]

    def one(name, digest=None, identity=None):
        found = [entry for entry in kind(name) if
                 (identity is None or entry[0]['record_id'] == identity) and
                 (digest is None or entry[1] == digest)]
        if len(found) != 1:
            refuse()
        return found[0]

    invalidated = {entry[0]['run_id'] for entry in kind('feedback')
                   if entry[0]['label'] in {'rejected', 'corrected'}}

    def candidate_for(digest):
        found = [entry for entry in kind('candidate') if entry[0]['candidate_digest'] == digest]
        if len(found) != 1:
            refuse()
        record = found[0][0]
        if any(entry[0]['run_id'] in invalidated for entry in kind('outcome')
               if entry[1] in record['evidence_digests']):
            refuse()
        return found[0]

    def assignment_for(digest):
        assigned = one('evaluation_assignment', digest)[0]
        candidate = candidate_for(assigned['candidate_digest'])[0]
        capability = clients.get(assigned['client_version'])
        if capability is None or content_digest(capability) != assigned['client_digest']:
            refuse()
        return assigned, candidate, capability

    def has_attestation(identity):
        from .project_learning_activation import activation
        if history._connection.execute(
                'SELECT 1 FROM project_owner_attestations WHERE project_id=? AND subject_record_id=?',
                (history.project_id, identity)).fetchone() is not None:
            return True
        cutover = activation(history)
        return (cutover is not None and cutover['import_id'] is not None and
                history._connection.execute(
                    'SELECT 1 FROM project_learning_attestations WHERE project_id=? AND import_id=? '
                    'AND subject_record_id=?', (history.project_id, cutover['import_id'], identity)).fetchone() is not None)

    def trial_for(assigned, planned, outcome):
        case = one('evaluation_case', identity=planned['case_id'])[0]
        if outcome['run_id'] in invalidated:
            refuse()
        return build_evaluation_trial(case=case, outcome=outcome, assignment=assigned,
                                      trial_id=planned['trial_id'])

    try:
        source = 'evaluator'
        if action == 'assignment':
            candidate, _, _, sequence = candidate_for(arguments['candidate_digest'])
            if policy is not None:
                validate_runtime_candidate(candidate, policy)
            cases = [one('evaluation_case', identity=identifier) for identifier in arguments['case_ids']]
            from .learning_engine import deduplicate_cases
            if (any(entry[3] >= sequence or entry[0]['corpus_state'] not in {'promotion_holdout', 'canary'}
                    or not entry[0]['frozen'] or not entry[0]['reviewed']
                    or entry[0]['task_slice'] != candidate['task_slice'] for entry in cases)
                    or len({entry[0]['corpus_state'] for entry in cases}) != 1
                    or any(deduplicate_cases([entry[0] for entry in cases]).values())):
                refuse()
            if any(entry[0]['run_id'] in invalidated for entry in kind('outcome')
                   if entry[0]['record_id'] in {case[0]['source_outcome_id'] for case in cases}):
                refuse()
            capability = clients.get(arguments['client_version'])
            if (capability is None or capability.get('app_server_coverage') != 'end_to_end_complete'
                    or capability.get('child_usage') is not True or capability.get('ordering_proven') is not True
                    or any(change['path_code'] != 'routing.model_effort'
                                         for change in candidate['change_manifest'])):
                refuse()
            record = create_evaluation_assignment(
                candidate=candidate, cases=[entry[0] for entry in cases],
                client_version=arguments['client_version'], client_capability=capability,
                observed_at_ms=arguments['observed_at_ms'])
        elif action == 'trial':
            assigned, candidate, _ = assignment_for(arguments['evaluation_assignment_digest'])
            planned = [plan for plan in assigned['trial_plan'] if plan['trial_id'] == arguments['trial_id']]
            outcome, _, provenance, _ = one('outcome', arguments['outcome_digest'])
            if len(planned) != 1 or provenance not in {'evaluator', 'verifier'}:
                refuse()
            if not candidate_matches_outcome(candidate, planned[0]['cohort'], outcome):
                refuse()
            record = trial_for(assigned, planned[0], outcome)
            if any(entry[0]['evaluation_assignment_digest'] == arguments['evaluation_assignment_digest']
                   and entry[0]['trial_id'] == record['trial_id'] and entry[0] != record
                   for entry in kind('evaluation_trial')):
                refuse()
        elif action == 'review':
            for digest in arguments['subject_digests']:
                subjects = [entry for entry in rows.values() if entry[1] == digest
                            and entry[0]['record_type'] in {'evaluation_trial', 'outcome'}]
                if len(subjects) != 1:
                    refuse()
                outcome = subjects[0][0]
                if outcome['record_type'] == 'evaluation_trial':
                    outcome = one('outcome', outcome['outcome_digest'])[0]
                if outcome['run_id'] in invalidated:
                    refuse()
                linked_qa = [entry for entry in kind('qa_evidence')
                             if entry[1] in outcome['evidence_digests']]
                operational = _checked_evaluation_qa(history, outcome)
                # Match the shared ledger: count every linked QA, then attest the
                # sole source. An unattested second record is still ambiguous.
                if (len(linked_qa) + int(operational) != 1
                        or (linked_qa and not has_attestation(linked_qa[0][0]['record_id']))):
                    refuse()
            material = dict(schema_version=1, record_type='evidence_review',
                            subject_digests=sorted(arguments['subject_digests']), accepted=True, observed_at_ms=now_ms)
            record = {**material, 'record_id': 'evidence_review:' + content_digest(material)}
            source = 'verifier'
        elif action == 'evaluate':
            from .learning_engine import CandidateLifecycle
            candidate = candidate_for(arguments['candidate_digest'])[0]
            comparison = one('comparison', arguments['comparison_digest'])[0]
            promotions = [entry[0] for entry in sorted(kind('promotion'), key=lambda entry: entry[3])
                          if entry[0]['candidate_digest'] == candidate['candidate_digest']]
            repeated = [record for record in promotions
                        if record['action'] in {'evaluated', 'rejected'}
                        and record['evidence_digest'] == arguments['comparison_digest']
                        and record['observed_at_ms'] == arguments['observed_at_ms']]
            if repeated:
                return {'stored': False, 'record': repeated[0]}
            # This transition consumes no grant; the authority is unused. Later
            # promotion/canary operations remain separate owner operations (P2).
            lifecycle = CandidateLifecycle.restore(
                candidate=candidate, champion_digest=candidate['base_digest'],
                project_id=history.project_id, authority=None, digest_key=history._result_key,
                promotions=promotions)
            record = lifecycle.mark_evaluated(comparison, evidence_digest=arguments['comparison_digest'],
                                              now_ms=arguments['observed_at_ms'])
            source = 'lifecycle'
        else:
            assigned, candidate, capability = assignment_for(arguments['evaluation_assignment_digest'])
            trials = [entry for entry in kind('evaluation_trial')
                      if entry[0]['evaluation_assignment_digest'] == arguments['evaluation_assignment_digest']]
            plans = {plan['trial_id']: plan for plan in assigned['trial_plan']}
            if (sorted(entry[0]['trial_id'] for entry in trials) != sorted(plans)
                    or [one('evaluation_case', identity=identifier)[1] for identifier in assigned['case_ids']]
                    != assigned['case_digests']):
                refuse()
            review, _, provenance, sequence = one('evidence_review', arguments['independent_review_digest'])
            if (provenance != 'verifier' or not review['accepted'] or
                    review['subject_digests'] != sorted(entry[1] for entry in trials) or
                    any(entry[3] >= sequence for entry in trials)):
                refuse()
            for trial, _, _, _ in trials:
                outcome = one('outcome', trial['outcome_digest'])[0]
                if (not candidate_matches_outcome(candidate, trial['cohort'], outcome) or
                        trial != trial_for(assigned, plans[trial['trial_id']], outcome)):
                    refuse()
            configurations = {'champion': set(), 'candidate': set()}
            unchanged = set(candidate['champion_configuration']) - {'model', 'effort'}
            normalized = set()
            for trial, _, _, _ in trials:
                outcome = one('outcome', trial['outcome_digest'])[0]
                configurations[trial['cohort']].add(outcome['configuration_digest'])
                normalized.add(content_digest({key: outcome[key] for key in sorted(unchanged)}))
            if len(normalized) != 1 or any(len(values) != 1 for values in configurations.values()):
                refuse()
            calibration = None
            if arguments['grader_calibration_digest'] is not None:
                calibration, _, provenance, _ = one('grader_calibration', arguments['grader_calibration_digest'])
                if (provenance != 'owner' or calibration['ready'] is not True
                        or not has_attestation(calibration['record_id'])):
                    refuse()
            record = compare_candidate(
                candidate=candidate, trials=[entry[0] for entry in trials],
                cases=[one('evaluation_case', identity=identifier)[0] for identifier in assigned['case_ids']],
                client_version=assigned['client_version'], client_capability=capability,
                independent_review_digest=arguments['independent_review_digest'],
                evaluation_assignment_digest=arguments['evaluation_assignment_digest'],
                grader_calibration=calibration, subjective_grading_required=arguments['subjective_grading_required'])
        record = validate_learning_record(record)
        raw = canonical_json(record)
        existing = _project_evaluation_rows(
            history, references=[(record['record_type'], 'record_id', record['record_id'])],
            follow=False).get(record['record_id'])
        if existing is not None:
            if existing[:3] != (record, content_digest(record), source):
                refuse()
            return {'stored': False, 'record': record}
        with history._transaction():
            history._append_locked({**record, 'observed_at_ms': record.get('observed_at_ms', now_ms)}, raw, source, now_ms)
        return {'stored': True, 'record': record}
    except (ContractError, KeyError, TypeError, ValueError):
        raise HistoryError('history_invalid_input') from None


def project_evaluation_binding(history, assignment_id, configuration, *, fixture_digest, task_slice):
    """Bind an original project result to its already durable evaluation plan.

    Ordinary results need only a bounded match lookup, not a learning snapshot.
    The caller supplies the task digest and configuration from original custody,
    never from a client-side evaluation label. This is the project equivalent of
    the legacy host-result owner's evaluation binding.
    """
    from .history_contracts import HistoryError
    from .learning_contracts import MAX_RECORD_BYTES, parse_bounded_json
    from .project_learning_activation import activation

    history._require_owner()
    cutover = activation(history)
    imported = None if cutover is None else cutover['import_id']
    assignments = {}
    for table, scope, params in (
            ('records', '', ()), ('project_learning_records', ' AND import_id=?', (imported,))):
        if table == 'project_learning_records' and imported is None:
            continue
        matches = history._connection.execute(
            f'SELECT content FROM {table} INDEXED BY {table}_evaluation_digest WHERE project_id=?' + scope +
            " AND record_type='evaluation_assignment' AND EXISTS("
            "SELECT 1 FROM json_each(CAST(content AS TEXT),'$.trial_plan') "
            "WHERE json_extract(value,'$.trial_id')=?) LIMIT ?",
            (history.project_id, *params, assignment_id, 2)).fetchall()
        for (raw,) in matches:
            record = parse_bounded_json(history._stored_blob(raw, maximum=MAX_RECORD_BYTES))
            previous = assignments.setdefault(record['record_id'], record)
            if previous != record:
                raise HistoryError('history_conflict')
    if not assignments:
        return {'evaluation_candidate_digest': None, 'evaluation_case_digest': None}
    if len(assignments) != 1:
        raise HistoryError('history_conflict')
    assigned = next(iter(assignments.values()))
    plans = [plan for plan in assigned['trial_plan'] if plan['trial_id'] == assignment_id]
    if len(plans) != 1:
        raise HistoryError('history_conflict')
    plan = plans[0]
    rows = _project_evaluation_rows(history, references=[
        ('candidate', 'reference', assigned['candidate_digest']),
        ('evaluation_case', 'record_id', plan['case_id'])], follow=False)
    candidates = [entry[0] for entry in rows.values() if entry[0]['record_type'] == 'candidate'
                  and entry[0]['candidate_digest'] == assigned['candidate_digest']]
    case = rows.get(plan['case_id'])
    if len(candidates) != 1 or case is None or case[0]['record_type'] != 'evaluation_case':
        raise HistoryError('history_conflict')
    candidate = candidates[0]
    expected = candidate['candidate_configuration' if plan['cohort'] == 'candidate' else 'champion_configuration']
    reference = candidate['candidate_digest' if plan['cohort'] == 'candidate' else 'base_digest']
    if (configuration != expected or configuration['client_digest'] != assigned['client_digest']
            or plan['configuration_digest'] != reference or case[0]['fixture_digest'] != fixture_digest
            or case[0]['task_slice'] != task_slice or assigned['task_slice'] != task_slice
            or dict(zip(assigned['case_ids'], assigned['case_digests'])).get(plan['case_id']) != case[1]):
        raise HistoryError('history_conflict')
    return {'evaluation_candidate_digest': reference, 'evaluation_case_digest': case[1]}
