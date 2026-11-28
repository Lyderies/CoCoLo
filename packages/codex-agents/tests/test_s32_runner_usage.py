"""TERM-7: the runner projects the exact read-only usage report, including its window."""
import io
import unittest

from test_framework import requirements
from tests import test_usage_report as fixture
from codex_agents.core_api import CoreService, _mint_token, in_process
from codex_agents.runner import Runner, load_policy
from codex_agents.runner_lifetime import ProductEndpoint


class RunnerUsageTests(unittest.TestCase):
    __why_not_scenario__ = 'A real record-writer and read-only usage report isolate window and unknown-usage semantics.'
    for _name in ('setUp', 'append', 'finished'):
        locals()[_name] = getattr(fixture.UsageReportCase, _name)

    @requirements('TERM-7')
    def test_usage_projection_matches_same_since_until_command_report(self):
        from codex_agents.project_usage_report import usage_report
        from codex_agents.collector_paths import CollectorPaths
        self.addCleanup(self.store.close)
        self.finished(fixture.T0 + fixture.HOUR, usage={'input_tokens': 42, 'cached': 12, 'output_tokens': 5})
        self.finished(fixture.T0 + 2 * fixture.HOUR)
        since, until = fixture.T0, fixture.T0 + 4 * fixture.HOUR
        endpoint = ProductEndpoint(self.state_root, self.project, 'codex-host-v1', since=since, until=until)
        _, usage = endpoint.reports({'orchestration_id': 'not-running'})
        expected = usage_report(CollectorPaths(self.state_root), self.project, since, until)
        self.assertEqual(expected, usage)
        self.assertEqual(2, len(usage['runs']))
        r = Runner(self.project, load_policy(), out=io.StringIO())
        self.addCleanup(r.shutdown)
        r.publish_reports(None, usage)
        core = CoreService(r.core.dir, 'unused')
        c = in_process(core, _mint_token(r.core.dir, 'read'))
        c.call('initialize', {'protocol': '1.0'})
        self.assertEqual(expected, c.call('usage.get')['usage']['extra'])
        endpoint.since = -1
        _, usage = endpoint.reports({'orchestration_id': 'not-running'})
        self.assertIsNone(usage)
        r.publish_reports(None, usage)
        self.assertEqual('unknown', c.call('usage.get')['usage'])

    @requirements('TERM-6.R2.SNAPSHOT')
    def test_report_timestamp_survives_unrelated_state_updates(self):
        import json
        self.addCleanup(self.store.close)
        r = Runner(self.project, load_policy(), clock=lambda: 1_000_000, out=io.StringIO())
        self.addCleanup(r.shutdown)
        r.publish_reports({'runs': {'admitted': 3}}, {'models': []})
        r.records._mutate(activity='later activity')
        state = json.loads((r.core.dir / 'state.json').read_text())
        self.assertEqual(1_000_000, state['report_saved_at'])
