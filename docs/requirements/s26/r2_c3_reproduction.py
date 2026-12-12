"""Reproduce C3's container/process difference without services, sockets or a child."""


def main():
    import json

    from tests.test_account_claim_storage import AccountClaimStorageTests
    from codex_agents.account_claim_contracts import ClaimError
    from codex_agents.claim_denial import FenceClaimInput
    from codex_agents.learning_store import COLLECTOR_RUNTIME_DIGEST

    for route in ('process', 'container'):
        fixture = AccountClaimStorageTests('runTest')
        try:
            fixture.setUp()
            lease = fixture.arm()
            fixture.ledger._connection.execute("UPDATE launch_observations SET identity_digest=?", ('e' * 64,))
            identity = None if route == 'process' else fixture.base.launch.identity_digest
            fence = FenceClaimInput(fixture.scope.run_handle, identity, fixture.request.request_id, lease.lease_digest)
            try:
                reply = fixture.ledger._fence_claim(fixture.project, runtime_digest=COLLECTOR_RUNTIME_DIGEST,
                    caller_scope='a' * 64, fence=fence, storage_binding=fixture.scope, storage_evidence=fixture.evidence)
                answer = reply['receipt']['reason_code']
            except ClaimError as error:
                answer = error.reason_code
            state = fixture.ledger._connection.execute('SELECT binding_state FROM host_run_bindings WHERE run_id=?',
                                                       (fixture.scope.run_id,)).fetchone()[0]
            count = fixture.ledger._connection.execute(
                "SELECT COUNT(*) FROM records WHERE record_type='claim_denial_settlement'").fetchone()[0]
            print(json.dumps({'route': route, 'answer': answer, 'binding': state, 'settlements': count}))
        finally:
            if not fixture.doCleanups():
                raise RuntimeError('disposable claim fixture cleanup failed')


if __name__ == '__main__':
    main()
