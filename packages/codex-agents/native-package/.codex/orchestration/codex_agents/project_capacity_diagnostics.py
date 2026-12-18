"""Read the project writer's current admission room and last recovery observations."""
from itertools import islice

from .capacity_diagnostics_contracts import DIGEST_PREFIX_LENGTH, MAX_DIAGNOSTIC_RUNS, RUN_PREFIX_LENGTH
from .history_contracts import _DIGEST, _RUN, matches
from .learning_contracts import canonical_json
from .project_history import RESULT_RESERVATION_CHARGED
from .project_takeover import unverified_hold_condition


def _blockers(history, reasons, lease_charges):
    # Row IDs from admission's verified charge set fit the SQLite length limit even at MAX_LEASE_ROWS.
    rows = history._connection.execute(
        "SELECT c.run_handle, h.state, h.request_digest, " + unverified_hold_condition('h') + " AS unverified "
        "FROM (SELECT 'reservation' AS kind, claim_id AS identity, run_handle FROM result_reservations "
        f"WHERE project_id=? AND state<>'expired' AND {RESULT_RESERVATION_CHARGED} UNION ALL "
        "SELECT 'lease', l.run_handle||':'||l.attempt, l.run_handle "
        "FROM json_each(?) charged JOIN result_leases l ON l.rowid=charged.value WHERE l.project_id=?) c "
        "LEFT JOIN project_holds h ON h.project_id=? AND h.kind=c.kind AND h.identity=c.identity "
        "ORDER BY unverified DESC, (h.state='releasing') DESC, c.run_handle, c.identity LIMIT ?",
        (history.project_id, canonical_json(lease_charges).decode('ascii'), history.project_id,
         history.project_id, MAX_DIAGNOSTIC_RUNS))
    blockers = []
    for handle, state, digest, unverified in rows:
        if not matches(handle, _RUN):
            continue
        reason = 'unverified' if unverified else reasons.get(handle)
        blockers.append({
            'run_handle': handle[:RUN_PREFIX_LENGTH],
            'hold_state': state or 'untracked',
            'request_digest_prefix': digest[:DIGEST_PREFIX_LENGTH] if matches(digest, _DIGEST) else None,
            'reason': reason or ('releasing' if state == 'releasing' else 'charged'),
        })
    return blockers


def capacity_diagnostics(history):
    history._require_owner(read_only=True)
    lease_charges = []
    room = max(0, min(history._result_admission_room(*history._result_counts(lease_charges=lease_charges))))
    notes = getattr(history, '_recovery_notes', None)
    reasons = {} if notes is None else notes.pending_runs()
    runs = ({'run_handle': handle[:RUN_PREFIX_LENGTH], 'reason': reason or 'reason_unknown'}
            for handle, reason in sorted(reasons.items()) if matches(handle, _RUN))
    return {
        'admission_room': room,
        'result_blockers': [] if room else _blockers(history, reasons, lease_charges),
        'recovery_runs': list(islice(runs, MAX_DIAGNOSTIC_RUNS)),
    }
