"""Decision 908: offline update repair from original project terminal AND account cleanup evidence.

Both exclusive store owners must be held. No terminal, cleanup, process-exit or capacity-release fact is invented.
Each page bounds rows examined, with a keyset cursor so unknown/live rows never starve the rows behind them.
"""
from .account_claim_contracts import ClaimError
from .history_contracts import HistoryError
from .learning_contracts import canonical_json, keyed_digest

PAGE_ROWS = 64


def reconcile_page(ledger, history, *, after=''):
    from .account_cleanup import consume_released_binding, original_journal
    from .cleanup_contracts import CleanupError, verify_cleanup_evidence
    from .learning_store import LedgerError
    from .project_cleanup import read_cleanup
    from .project_release_ack import _record_account_release
    from .release_contracts import release_receipt
    from .service_record import _receipt_id

    history._require_owner()
    with ledger._held():
        rows = ledger._connection.execute(
            'SELECT h.handle_digest,h.run_id,a.bridge_run_id FROM host_run_bindings h '
            'LEFT JOIN active_run_capacity a ON a.project_id=h.project_id AND a.handle_digest=h.handle_digest '
            "AND a.run_id=h.run_id WHERE h.project_id=? AND h.handle_digest>? AND h.binding_state='pending' "
            'AND h.consumed_at_ms IS NULL ORDER BY h.handle_digest LIMIT ?',
            (history.project_id, after, PAGE_ROWS)).fetchall()
    for handle, run_id, claim_id in rows:
        try:
            row = history._connection.execute('SELECT * FROM result_reservations WHERE project_id=? AND claim_id=?',
                                              (history.project_id, claim_id)).fetchone()
            if row is None:
                continue
            reservation = history._reservation(row)
            binding = reservation.binding
            if (binding.run_id != run_id or keyed_digest(history._result_key, binding.run_handle) != handle
                    or reservation.state not in {'committed', 'expired'} or reservation.terminal_record_id is None):
                continue
            admission = history._host_result_receipt(history.record(_receipt_id(history, binding)))['admission']
            if (admission['run_id'] != run_id
                    or admission['dispatch_result']['record_id'] != reservation.terminal_record_id
                    or admission['dispatch_result']['result_digest'] != reservation.result_digest):
                continue
            lease_row = history._connection.execute('SELECT * FROM result_leases WHERE project_id=? AND claim_id=?',
                                                    (history.project_id, claim_id)).fetchone()
            if lease_row is None:
                continue
            lease = history._lease(lease_row).binding
            raw = read_cleanup(history, lease)  # validates the original terminal, provenance and local terminal ACK
            evidence = verify_cleanup_evidence(history._result_key, lease, raw)
            digest = keyed_digest(history._result_key, raw)

            def checked_release(actual):
                if actual != evidence:
                    raise HistoryError('history_conflict')
                released = ledger._known_capacity_release(history.project_id, binding.run_handle, claim_id)
                with ledger._held():
                    journal = original_journal(ledger, lease, evidence.grant)
                if (released is None or journal['cleanup_digest'] != digest
                        or journal['receipt_digest'] != released['receipt_digest']
                        or journal['terminal_record_id'] != reservation.terminal_record_id):
                    raise HistoryError('history_result_not_ready')
                return released

            released = checked_release(evidence)
            receipt = release_receipt(history._result_key, evidence, digest, released['released_at_ms'],
                                      released['receipt_digest'], known=True)
            # Project ACK first. A kill here leaves the ledger pending; replay recovers the same ACK before consuming.
            _record_account_release(history, lease, canonical_json(receipt), check=checked_release)
            with ledger._account_transaction():
                checked_release(evidence)
                consume_released_binding(ledger, history.project_id, handle, released['released_at_ms'],
                                         reservation.terminal_record_id)
        except (HistoryError, ClaimError, CleanupError, LedgerError):
            continue  # unverifiable/live is retained and continues to alarm; never a reason to release capacity
    return rows[-1][0] if len(rows) == PAGE_ROWS else None
