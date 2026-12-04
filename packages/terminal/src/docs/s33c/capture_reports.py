"""Create disposable real project records and call the learning-report implementations.

Uses existing package fixtures only for record setup. No provider, service start or socket.
The fixed fixture digest key keeps opaque usage row IDs reproducible.
"""
import contextlib
import importlib.util
import io
import json
import sys
from unittest.mock import patch


def reports(core_path):
    package = core_path.parents[4]
    sys.path.insert(0, str(package))
    sys.path.insert(0, str(package.parents[1] / 'scripts'))
    sys.path.insert(0, str(core_path.parent.parent))
    from codex_agents.collector_paths import CollectorPaths
    from codex_agents.project_capacity_report import capacity_report
    from codex_agents.project_orchestration_report import orchestration_report
    from codex_agents.project_usage_report import usage_report
    from tests.test_project_orchestration import ProjectOrchestrationTests
    from tests.test_usage_report import HOUR, T0, UsageReportCase

    usage_case = UsageReportCase()
    orch_case = ProjectOrchestrationTests()
    try:
        with patch('codex_agents.learning_store.secrets.token_bytes', side_effect=lambda n=32: b's' * n):
            usage_case.setUp()
        usage_case.addCleanup(usage_case.store.close)
        usage_case.finished(T0 + HOUR, usage={'input_tokens': 1000, 'cached': 800, 'output_tokens': 50})
        usage_case.finished(T0 + 2 * HOUR, model='claude-sonnet-5-5', role='claude_agents_researcher',
                            usage={'input_tokens': 120, 'cached': 400, 'creation': 80, 'output_tokens': 30})
        usage_case.finished(T0 + 3 * HOUR)
        # An out-of-window run proves these are window counts.
        usage_case.finished(T0 - HOUR, usage={'input_tokens': 9999, 'cached': 0, 'output_tokens': 1})
        usage = usage_report(CollectorPaths(usage_case.state_root), usage_case.project, T0, T0 + 4 * HOUR)
        command = usage_case.report(T0, T0 + 4 * HOUR)
        del command['ready']
        assert command == usage, 'core projection differs from learning-usage-report --since --until'
        orch_case.setUp()
        opened = orch_case.opened()
        for index in range(3):
            handle = 'hrn_' + str(index + 1) * 48
            orch_case.store.record_registered_run(opened['orchestration_handle'], handle, 'run-' + str(index),
                                                   1, instance='supervisor', now_ms=1000)
        orch_case.store.record_run_failed_before_open('hrn_' + '1' * 48, 1, 'preparation_export_failed', now_ms=1010)
        counts = orchestration_report(orch_case.store, opened['orchestration_id'])['runs']
        # Run the actual CLI parser/dispatch/printing in-process. Only its service boundary is
        # replaced, with the same real store report; never start a project host or open a socket.
        spec = importlib.util.spec_from_file_location('s33c_report_cli', core_path.parent.parent / 'cli.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        def read_counts(state_root, project_root, orchestration_id, **kwargs):
            assert orchestration_id == opened['orchestration_id']
            return orchestration_report(orch_case.store, orchestration_id)
        argv = ['cli.py', 'learning-orchestration-report', '--state-root', str(usage_case.state_root),
                '--project-root', str(usage_case.project), '--orchestration-id', opened['orchestration_id']]
        with patch.object(sys, 'argv', argv), patch.object(cli, '_start_project_host'), \
                patch.object(cli, '_require_protected_runtime'), patch.object(cli, '_require_own_roots'), \
                patch.object(cli, 'orchestration_report_client', side_effect=read_counts) as cli_read, \
                patch('socket.socket', side_effect=AssertionError('capture may not open sockets')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            assert cli.main() == 0, output.getvalue()
        assert cli_read.call_count == 1
        counts_cli = json.loads(output.getvalue())['runs']
        assert counts_cli == counts, 'core projection differs from learning-orchestration-report CLI'
        capacity = capacity_report(orch_case.store)
        return {'counts': counts, 'counts_cli': counts_cli, 'usage': usage, 'capacity': capacity}
    finally:
        usage_case.doCleanups()
        orch_case.doCleanups()
