"""How near a project's store is to each of its limits (0.3.4 R9): counts and limits only.

Each live count follows the same rule its limit enforces, so the report and the refusal agree.
"""

from .history_contracts import HistoryError
from .orchestration_store import OrchestrationOwner
from .project_cleanup import MAX_CLEANUP_RESERVATIONS
from .project_history import MAX_RESULT_BODY_BYTES
from .project_qa_checks import MAX_CHECK_RECEIPTS

CAPACITY_NAMES = ('results', 'results_in_flight', 'orchestrations', 'cleanup_reservations', 'operational_qa', 'qa_check_receipts')


def capacity_report(history):
    history._require_owner()
    db, project = history._connection, history.project_id
    results = db.execute("SELECT COUNT(*) FROM result_reservations WHERE project_id=? AND state!='expired'",
                         (project,)).fetchone()[0]
    for row in db.execute('SELECT * FROM result_leases WHERE project_id=?', (project,)).fetchall():
        try:
            results += history._lease(row).state not in {'bound', 'expired'}
        except HistoryError:
            results += 1  # Unverifiable counts as live, as in the limit.
    limits = history._orchestration_limits
    capacity = history._result_capacity
    _, in_flight, _ = history._result_counts()
    counts = {
        'results': (results, capacity.max_entries),
        # O10 RC-2: results running now, each holding a whole body's space, against how many fit.
        'results_in_flight': (in_flight, capacity.max_reserved_bytes // MAX_RESULT_BODY_BYTES),
        'orchestrations': (OrchestrationOwner(history)._open_count(), None if limits is None else limits.max_orchestrations),
        # Live: the account's release not yet acknowledged (R6).
        'cleanup_reservations': (db.execute('SELECT COUNT(*) FROM project_cleanup_reservations WHERE project_id=? '
                                            'AND account_release_digest IS NULL', (project,)).fetchone()[0],
                                 MAX_CLEANUP_RESERVATIONS),
        'operational_qa': (db.execute('SELECT COUNT(*) FROM project_operational_qa WHERE project_id=?',
                                      (project,)).fetchone()[0], MAX_CHECK_RECEIPTS),
        'qa_check_receipts': (db.execute('SELECT COUNT(*) FROM project_qa_check_receipts WHERE project_id=?',
                                         (project,)).fetchone()[0], MAX_CHECK_RECEIPTS),
    }
    return {name: {'live': live, 'limit': limit} for name, (live, limit) in counts.items()}


def result_holders(history):
    """D-CAP-1 round 2 (DCAP1-10): the store's result reservations by holder, so a busy refusal explains itself.

    `live`: not yet written (a running child, or a run still holding its reservation), each charged a whole body;
    `committed_unclosed`: written, kept until its orchestration closes or retention ends (its bytes count);
    `retiring`: settled or closed, given back at the store's next expiry pass."""
    history._require_owner()
    row = history._connection.execute(
        "SELECT SUM(CASE WHEN state='reserved' OR (state='committed' AND body_size IS NULL) THEN 1 ELSE 0 END),"
        "SUM(CASE WHEN state='committed' AND body_size IS NOT NULL THEN 1 ELSE 0 END),"
        "SUM(CASE WHEN state='retiring' THEN 1 ELSE 0 END) "
        "FROM result_reservations WHERE project_id=?", (history.project_id,)).fetchone()
    return {'live': row[0] or 0, 'committed_unclosed': row[1] or 0, 'retiring': row[2] or 0}
