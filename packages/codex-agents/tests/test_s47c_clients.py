"""S47c: the Codex and Claude client ranges follow the recorded comparison and live checks (docs/requirements/s47c).

The gate record (fixtures/s47c/client-gates.json) holds each check's result with the exact build, its executable
sha256 and the digest of CoCoLo's effective launch (G1). A range is widened (Codex) or kept (Claude) only when the
comparison AND the live check passed on one identity; a failed, skipped, timed-out, inconclusive or not-run check
fails (G4), and then the Codex pins stay where they were and the Claude pins exclude 2.1.336 (S47C-3/4/5).
The expected statuses below are derived from the bounds selected by that rule and quote client_check.py's messages.
"""
# ruff: noqa: I001 -- tests.support bootstraps the native package import path.
import json
import re
import unittest

from tests import support  # noqa: F401 -- bootstrap package path
from tests.support import FIXTURES_ROOT, ORCHESTRATION_ROOT
from tests.test_bridge import BridgeTestCase, RATE_LIMIT, init_frame, result_frame
from test_framework import requirements

from codex_agents import bridge, client_check, routing
from codex_agents.bridge import BridgeRefused
from codex_agents.model_catalogue import version_constraints, version_reviewed

GATES = json.loads((FIXTURES_ROOT / 's47c' / 'client-gates.json').read_text())
CATALOGUE = json.loads((ORCHESTRATION_ROOT / 'config' / 'model-catalogue.json').read_text())
POLICY = json.loads((ORCHESTRATION_ROOT / 'config' / 'routing-policy.json').read_text())
BRIDGE_SOURCE = (ORCHESTRATION_ROOT / 'codex_agents' / 'bridge.py').read_text()
IN = 'Client is in the reviewed range.'
TOP = 'Client is at the top of its reviewed range; its next upgrade may need a COCOLO patch.'
OUTSIDE = 'Client is outside the reviewed range; a COCOLO patch is required before use.'
WHY = 'The shipped configuration files and the recorded gate are read as installed; no client is started.'
WHY_FAKE = ('The real bridge dispatch runs against the fake client process at its process boundary; a real-client run of '
            'these refusals needs a provider sign-in, which is the live check (S47C-2/4), not a test.')


def admitted(gate):
    """G1 + G4: both checks passed, on the same exact build, executable and effective launch."""
    comparison, live = gate['comparison'], gate['live']
    return (comparison['result'] == 'passed' and live['result'] == 'passed'
            and isinstance(comparison['executable_sha256'], str) and re.fullmatch('[0-9a-f]{64}', comparison['executable_sha256'])
            and isinstance(comparison['launch_digest'], str) and re.fullmatch('[0-9a-f]{64}', comparison['launch_digest'])
            and (comparison['version'], comparison['executable_sha256'], comparison['launch_digest'])
            == (live['version'], live['executable_sha256'], live['launch_digest'])) is True


def selected(provider, gate):
    if provider == 'codex':
        return gate['widened_range'] if admitted(gate) else gate['previous_range']
    return gate['kept_range'] if admitted(gate) else gate['fallback_range']


def catalogue_range(provider):
    return CATALOGUE['provider_policy'][provider]['reviewed_client_range']


def policy_bounds(provider):
    versions = POLICY['providers'][provider]['client_versions']
    return versions['minimum'], versions['maximum_exclusive']


class GateRuleTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    def passing(self, provider):
        gate = json.loads(json.dumps(GATES[provider]))
        identity = {key: gate['comparison'][key] for key in ('version', 'executable_sha256', 'launch_digest')}
        gate['comparison'].update(result='passed')
        gate['live'].update(result='passed', **identity)
        return gate

    @requirements('S47C-8', 'S47C-3', 'S47C-4', why_not_scenario=WHY)
    def test_only_two_passes_on_one_identity_admit(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                self.assertTrue(admitted(self.passing(provider)))
                for check in ('comparison', 'live'):
                    for result in ('failed', 'inconclusive', 'not_run', 'skipped', 'timed_out', None, True):
                        gate = self.passing(provider)
                        gate[check]['result'] = result
                        self.assertFalse(admitted(gate), (check, result))
                for key, value in (('version', '0.0.1'), ('executable_sha256', 'f' * 64), ('launch_digest', 'e' * 64),
                                   ('executable_sha256', None), ('launch_digest', None)):
                    gate = self.passing(provider)
                    gate['live'][key] = value
                    self.assertFalse(admitted(gate), key)
                    gate = self.passing(provider)
                    gate['comparison'][key] = gate['live'][key] = value
                    self.assertEqual(value is not None, admitted(gate), key)

    @requirements('S47C-8', 'S47C-3', 'S47C-4', 'S47C-5', why_not_scenario=WHY)
    def test_a_failed_or_inconclusive_check_keeps_codex_and_excludes_claude_2_1_336(self):
        for provider, admitted_range, fallback in (('codex', '>=0.164.0,<0.175.0', '>=0.164.0,<0.170.0'),
                                                   ('claude', '>=2.1.0,<2.2.0', '>=2.1.0,<2.1.336')):
            with self.subTest(provider=provider):
                self.assertEqual(admitted_range, selected(provider, self.passing(provider)))
                for check in ('comparison', 'live'):
                    for result in ('failed', 'inconclusive', 'not_run'):
                        gate = self.passing(provider)
                        gate[check]['result'] = result
                        self.assertEqual(fallback, selected(provider, gate))
        gate = self.passing('claude')
        gate['live']['result'] = 'inconclusive'
        self.assertFalse(version_reviewed('2.1.336', selected('claude', gate)))


class ShippedPinTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47C-3', 'S47C-4', 'S47C-5', 'S47C-8', why_not_scenario=WHY)
    def test_both_pin_formats_follow_the_recorded_gate(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                shipped = selected(provider, GATES[provider])
                self.assertEqual(shipped, catalogue_range(provider))
                bounds = dict(version_constraints(shipped))
                minimum, maximum = ('.'.join(map(str, bounds[op])) for op in ('>=', '<'))
                self.assertEqual((minimum, maximum), policy_bounds(provider))
                self.assertEqual({'minimum': minimum, 'maximum_exclusive': maximum},
                                 routing.reviewed_client_versions(provider))

    @requirements('S47C-4', 'S47C-5', why_not_scenario=WHY)
    def test_claude_2_1_336_is_not_admitted_until_its_checks_pass(self):
        self.assertFalse(admitted(GATES['claude']))
        for version in ('2.1.336', '2.1.337'):
            self.assertFalse(version_reviewed(version, catalogue_range('claude')))
            self.assertEqual(OUTSIDE, client_check.range_status(version, catalogue_range('claude'))['message'])

    @requirements('S47C-8', why_not_scenario=WHY)
    def test_status_boundaries_and_equivalence_of_both_formats(self):
        self.assertEqual('>=0.164.0,<0.170.0', catalogue_range('codex'))
        self.assertEqual('>=2.1.0,<2.1.336', catalogue_range('claude'))
        table = {
            'codex': {'0.163.9': OUTSIDE, '0.164.0': IN, '0.168.12': IN, '0.169.0': TOP, '0.169.7': TOP,
                      '0.170.0': OUTSIDE, '0.174.0': OUTSIDE, '0.174.3': OUTSIDE, '0.175.0': OUTSIDE, '1.0.0': OUTSIDE},
            'claude': {'2.0.99': OUTSIDE, '2.1.0': IN, '2.1.311': IN, '2.1.323': IN, '2.1.334': IN, '2.1.335': TOP,
                       '2.1.336': OUTSIDE, '2.1.337': OUTSIDE, '2.2.0': OUTSIDE, '3.0.0': OUTSIDE},
        }
        for provider, rows in table.items():
            minimum, maximum = (tuple(map(int, v.split('.'))) for v in policy_bounds(provider))
            for version, message in rows.items():
                with self.subTest(provider=provider, version=version):
                    status = client_check.range_status(version, catalogue_range(provider))
                    self.assertEqual(message, status['message'])
                    self.assertEqual({IN: 'reviewed', TOP: 'top', OUTSIDE: 'outside'}[message], status['status'])
                    inside = minimum <= tuple(map(int, version.split('.'))) < maximum
                    self.assertEqual(inside, version_reviewed(version, catalogue_range(provider)))
                    self.assertEqual(inside, message != OUTSIDE)


class LaunchIdentityTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47C-1', 'S47C-4', 'S47C-8', why_not_scenario=WHY)
    def test_recorded_evidence_names_the_current_effective_launch(self):
        # G1: a launch change invalidates the evidence; this goes red until both checks are rerun and recorded.
        from tests import s47c_launch
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                self.assertEqual(GATES[provider]['comparison']['launch_digest'],
                                 s47c_launch.launch(provider)['launch_digest'])

    @requirements('S47C-1', why_not_scenario=WHY)
    def test_every_option_the_codex_launch_needs_is_required(self):
        from tests import s47c_launch
        argv = s47c_launch.launch('codex')['argv']
        self.assertEqual(('--ignore-user-config', '--ignore-rules', '--ephemeral'), bridge.CODEX_REQUIRED_EXEC_OPTIONS)
        for option in bridge.CODEX_REQUIRED_EXEC_OPTIONS:
            self.assertIn(option, argv)

    @requirements('S47C-3', 'S47C-4', why_not_scenario=WHY)
    def test_bridge_comments_state_what_stands_behind_each_build(self):
        codex = BRIDGE_SOURCE[BRIDGE_SOURCE.index('# Codex features switched off'):
                              BRIDGE_SOURCE.index('CODEX_REQUIRED_EXEC_OPTIONS =')]
        claude = BRIDGE_SOURCE[BRIDGE_SOURCE.index('# CI-4:'):BRIDGE_SOURCE.index('CLAUDE_ALLOWED_BUILTIN_PLUGINS =')]
        for needle in ('0.164.0 was checked live', '0.169.0', '0.174.0', 'admitted, unverified', 'up to, but not including, 0.170.0',
                       GATES['codex']['comparison']['executable_sha256']):
            self.assertIn(needle, ' '.join(codex.replace('#', ' ').split()))
        for needle in ('2.1.336', 'up to, but not including, 2.1.336', 'cc-plugin-verbs', 'ui_invalidate', 'admitted, unverified',
                       GATES['claude']['comparison']['executable_sha256']):
            self.assertIn(needle, ' '.join(claude.replace('#', ' ').split()))


class InitFieldsFailClosedTests(unittest.TestCase):
    """S47C-6: a client that does not report permissionMode or the plugin list is refused, never skipped."""
    __why_not_scenario__ = WHY

    def frame(self, **changes):
        frame = init_frame(model='claude-haiku-5-5', tools=[], claude_code_version='2.1.323', permissionMode='dontAsk',
                           additional_directories=[], plugins=[{'name': 'cc-plugin-privacy', 'path': 'builtin',
                                                                 'source': 'cc-plugin-privacy@builtin'}])
        frame.update(changes)
        return frame

    @requirements('S47C-6', why_not_scenario=WHY)
    def test_missing_fields_fail_closed(self):
        check = lambda frame: bridge._check_claude_init(frame, 'claude-haiku-5-5')  # noqa: E731
        self.assertIsNone(check(self.frame()))
        for field, reason in (('permissionMode', 'permission_mode_mismatch'), ('plugins', 'plugin_not_allowed')):
            with self.subTest(field=field):
                frame = self.frame()
                del frame[field]
                self.assertEqual(reason, check(frame))
        older = init_frame(model='claude-haiku-5-5', tools=[], claude_code_version='2.1.311')
        older.pop('permissionMode', None)
        self.assertEqual('permission_mode_mismatch', check(older))


class RuntimeRefusalTests(BridgeTestCase):
    def codex_run(self):
        self.admit('codex')
        route = self.bridged_route('codex')
        assigned = self.assignment_for(route)
        return route, assigned, self.open(route, assigned)

    @requirements('S47C-1', why_not_scenario=WHY_FAKE)
    def test_a_codex_build_missing_ephemeral_is_refused_before_launch(self):
        launches = len(self.invocations('codex'))
        for help_text in ('Options:\n      --ignore-user-config\n      --ignore-rules\n      --json\n',
                          'Options:\n      --ephemeral\n      --ignore-rules\n',
                          'Options:\n      --ephemeral\n      --ignore-user-config\n'):
            with self.subTest(help_text=help_text):
                route, assigned, handle = self.codex_run()
                (self.tools / 'codex-exec-help.txt').write_text(help_text)
                with self.assertRaisesRegex(BridgeRefused, 'codex_exec_options_unavailable'):
                    self.dispatch(route, assigned, handle)
                self.assertEqual(launches, len(self.invocations('codex')))
                self.assertEqual([], self.workspace_entries())

    @requirements('S47C-6', why_not_scenario=WHY_FAKE)
    def test_a_claude_child_whose_init_omits_permission_mode_stops(self):
        route, assigned, handle = self.claude_run()
        init = init_frame(model=route['model'], plugins=[{'name': 'cc-plugin-privacy', 'path': 'builtin',
                                                          'source': 'cc-plugin-privacy@builtin'}], claude_code_version='2.1.323')
        init.pop('permissionMode', None)
        self.frames('claude', [init, RATE_LIMIT, result_frame()])
        report = self.dispatch(route, assigned, handle)['bridge_report']
        self.assertEqual('init_permission_mode_mismatch', report['outcome'])


if __name__ == '__main__':
    unittest.main()

