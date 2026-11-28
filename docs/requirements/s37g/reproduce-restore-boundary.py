"""Disposable, socket-free reproduction of the R8b-10 portable-format boundary.

Run with the builder Python, -B, COCOLO_SKIP_REAL_PODMAN=1. No live state is used.
This is a diagnostic, not an R8b acceptance test.
"""
from pathlib import Path
import sqlite3
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / 'packages/codex-agents'))
    sys.path.insert(0, str(root / 'scripts'))
    from tests.test_learning_source_image import LearningSourceImageTests
    from codex_agents import learning_store
    from codex_agents.history_contracts import HistoryError
    from codex_agents.orchestration_api import (
        ORCHESTRATION_OPERATIONS, OrchestrationLimits, OrchestrationRequest, OrchestrationScope,
        decode_orchestration_response, encode_orchestration_request, orchestration_request_digest,
    )
    from codex_agents.orchestration_service import OrchestrationAuthorization, OrchestrationService
    from codex_agents.project_history import ProjectHistory
    from codex_agents.result_contracts import ResultCapacity, MAX_RESULT_BODY_BYTES

    case = LearningSourceImageTests()
    case.setUp()
    try:
        with tempfile.TemporaryDirectory(prefix='s37g-restore-', dir='/tmp') as folder:
            source_dir = Path(folder).resolve() / 'source-history'
            target_dir = source_dir.with_name('target-history')
            for directory in (source_dir, target_dir):
                directory.mkdir(mode=0o700)
            scope = OrchestrationScope(case.project, 'primary', 'a' * 64, 'supervisor', 1)
            source = ProjectHistory(source_dir, case.project, result_key=case.key,
                result_capacity=ResultCapacity(8, 4 * MAX_RESULT_BODY_BYTES, 60_000, 120_000),
                result_clock_ms=lambda: 1000, orchestration_limits=OrchestrationLimits(8, 12))
            try:
                opened = source._orchestration_owner().apply(
                    OrchestrationRequest(1, 'orchestration.open', 'open', scope, {}),
                    client_version='codex-host-v1', before_commit=lambda: None)['current']['snapshot']
                print('source sealed project lifecycle rows:', source._connection.execute(
                    'SELECT COUNT(*) FROM project_orchestrations').fetchone()[0])
                case.refresh()
                print('format3 verified:', case.source.verify_sanitized_backup(
                    case.project, file_id=case.file_id)['verified'])
                with sqlite3.connect(case.backup) as backup:
                    tables = {row[0] for row in backup.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                image = case.capture()
                body = learning_store._snapshot_project_partition(case.connection, case.project,
                    ledger_schema_version=learning_store.LEDGER_SCHEMA_VERSION)
                learning_store._verify_project_backup_body(body, expected_project_id=case.project)
                print('format2 isolated verification: passed')
                lifecycle = {'project_orchestrations', 'project_orchestration_checkpoints',
                             'project_orchestration_requests'}
                for name, exported in [('format3', tables), ('source_image', dict(image['counts'])),
                                       ('format2', body['tables'])]:
                    print(name, 'sealed project lifecycle tables:', sorted(lifecycle.intersection(exported)))
                    print(name, 'imported takeover_record:', 'takeover_record' in exported)
                print('source history still holds its lifecycle row:', source._connection.execute(
                    'SELECT COUNT(*) FROM project_orchestrations').fetchone()[0])
            finally:
                source.close()

            # A new project history has no row to which the portable ledger's
            # legacy statistics could confer sealed lifecycle authority.
            target = ProjectHistory(target_dir, case.project, result_key=case.key,
                result_capacity=ResultCapacity(8, 4 * MAX_RESULT_BODY_BYTES, 60_000, 120_000),
                result_clock_ms=lambda: 1000, orchestration_limits=OrchestrationLimits(8, 12))
            current = OrchestrationScope(**{**scope.as_data(), 'runtime_digest': 'b' * 64})
            def authorize(request, context):
                return OrchestrationAuthorization(current, orchestration_request_digest(request),
                    'codex-host-v1', ORCHESTRATION_OPERATIONS)
            service = OrchestrationService(case.project, current.runtime_digest, lambda: target,
                                           authorizer=authorize, close_history=False)
            try:
                request = OrchestrationRequest(1, 'orchestration.status', 'status', current,
                    {'orchestration_handle': opened['orchestration_handle']})
                try:
                    decode_orchestration_response(service.handle(encode_orchestration_request(request)), request)
                except HistoryError as error:
                    print('current-scope service lookup without separately copied history:', error.reason_code)
                print('target imported takeover rows:', target._connection.execute(
                    'SELECT COUNT(*) FROM takeover_record').fetchone()[0])
            finally:
                service.close()
                target.close()
    finally:
        case.doCleanups()


if __name__ == '__main__':
    main()
