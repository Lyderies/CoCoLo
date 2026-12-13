"""S47c: the Codex and Claude client ranges follow the recorded comparison and live checks (docs/requirements/s47c).

The gate record (fixtures/s47c/client-gates.json) holds each check's result with the exact build, its resolved
executable path and sha256, and the digest of CoCoLo's effective launch (G1). A range is widened (Codex) or kept
(Claude) only when the comparison AND the live check passed on the required candidate's identity (its version and
sha256 fixed below, the current launch digest, a private executable); a failed, skipped, timed-out, inconclusive or not-run check
fails (G4), and then the Codex pins stay where they were and the Claude pins exclude 2.1.336 (S47C-3/4/5); under the
primary's decision on the failure rule they exclude every build from 2.1.333, the first that loads cc-plugin-verbs.
The expected statuses below are derived from the bounds selected by that rule and quote client_check.py's messages.
"""
# ruff: noqa: I001 -- tests.support bootstraps the native package import path.
import json
import posixpath
import re
import unittest
from unittest import mock

from tests import support  # noqa: F401 -- bootstrap package path
from tests.support import FIXTURES_ROOT, ORCHESTRATION_ROOT
from tests.test_bridge import BridgeTestCase, RATE_LIMIT, init_frame, result_frame
from test_framework import requirements

from codex_agents import bridge, child_launch, client_check, providers, routing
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

# FIX-R1 M1: the candidate each gate can admit is fixed here, independently of the gate record: the exact build that
# REQUIREMENTS.md names (S47C-1 0.177.1, S47C-4 2.1.336) and its darwin-arm64 executable sha256
# (EVIDENCE.md). A record naming another version, executable or launch never admits.
CANDIDATES = {
    'codex': {'version': '0.177.1', 'executable_sha256': 'fc5f968354111f6318ab7efacac8562c464e9bbf0ea5610a10a88b71a56b2989'},
    'claude': {'version': '2.1.336', 'executable_sha256': '5ff7d132ea6b4c7bed79e6d51d617585a7e3dd24b69bec55904fbed685e47772'},
}
# G2: every check runs an executable installed under the private test prefix (worktree-relative), never an owner install.
PRIVATE_PREFIX = 'build/s47c/clis/'


def private_executable(path, provider, version):
    """FIX-R1 M2 (G1/G2): the recorded path is resolved (no '.', '..' or doubled separator), relative to the worktree,
    and inside the private test prefix folder of that exact build."""
    return (isinstance(path, str) and not path.startswith('/') and posixpath.normpath(path) == path
            and '..' not in path.split('/') and path.startswith(f'{PRIVATE_PREFIX}{provider}-{version}/'))


def current_launch_digest(provider):
    from tests import s47c_launch
    return s47c_launch.launch(provider)['launch_digest']


# S47d (docs/requirements/s47d/assertions.md A6): the Claude launch changed after S47c (no setting source,
# cc-plugin-verbs off, ui_invalidate ignored), so S47c's Claude record stands only for the launch it was made on, fixed
# here; the current Claude launch, its record and both Claude pins are tests.test_s47d_claude's (G1).
S47C_CLAUDE_LAUNCH = '0c2cf31cfe058d72ed8a3e51d49cb87c0d00238039d03c7a00fcc7527b2071d7'
# S47e (docs/requirements/s47e/assertions.md): the Codex launch changed after S47c (`-c project_doc_max_bytes=0`, no
# project instruction file), so S47c's Codex record likewise stands only for the launch it was made on, fixed here; the
# current Codex launch, its rerun record (comparison and live a-e) and both Codex pins are tests.test_s47e_codex_instructions'.
S47C_CODEX_LAUNCH = 'd9a9dd44c556ea183923e1db3ae54c4e993cd17c727354520e4f0a4c7f65ec72'


def recorded_launch_digest(provider):
    """The launch each S47c record is judged against: the one S47c checked (Claude S47d, Codex S47e)."""
    return S47C_CODEX_LAUNCH if provider == 'codex' else S47C_CLAUDE_LAUNCH


def admitted(provider, gate, launch_digest):
    """G1 + G4: both checks passed on the REQUIRED candidate (FIX-R1 M1): its exact version and executable sha256 (fixed
    in CANDIDATES, not taken from the record), a resolved executable inside the private test prefix (M2), and the
    digest of CoCoLo's CURRENT effective launch, so a record made before a launch change no longer admits."""
    candidate = CANDIDATES[provider]
    expected = (candidate['version'], candidate['executable_sha256'], launch_digest)
    return (isinstance(launch_digest, str) and re.fullmatch('[0-9a-f]{64}', launch_digest) is not None
            and all(isinstance(check, dict) and check.get('result') == 'passed'
                    and (check.get('version'), check.get('executable_sha256'), check.get('launch_digest')) == expected
                    and private_executable(check.get('executable_path'), provider, candidate['version'])
                    for check in (gate['comparison'], gate['live'])))


def selected(provider, gate, launch_digest):
    if provider == 'codex':
        return gate['widened_range'] if admitted(provider, gate, launch_digest) else gate['previous_range']
    return gate['kept_range'] if admitted(provider, gate, launch_digest) else gate['fallback_range']


def catalogue_range(provider):
    return CATALOGUE['provider_policy'][provider]['reviewed_client_range']


def policy_bounds(provider):
    versions = POLICY['providers'][provider]['client_versions']
    return versions['minimum'], versions['maximum_exclusive']


class GateRuleTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @classmethod
    def setUpClass(cls):
        cls.digest = {provider: recorded_launch_digest(provider) for provider in ('codex', 'claude')}

    def admitted(self, provider, gate):
        return admitted(provider, gate, self.digest[provider])

    def passing(self, provider):
        gate = json.loads(json.dumps(GATES[provider]))
        identity = {key: gate['comparison'][key] for key in ('version', 'executable_sha256', 'executable_path', 'launch_digest')}
        gate['comparison'].update(result='passed')
        gate['live'].update(result='passed', **identity)
        return gate

    @requirements('S47C-8', 'S47C-3', 'S47C-4', why_not_scenario=WHY)
    def test_only_two_passes_on_one_identity_admit(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                self.assertTrue(self.admitted(provider, self.passing(provider)))
                for check in ('comparison', 'live'):
                    for result in ('failed', 'inconclusive', 'not_run', 'skipped', 'timed_out', None, True):
                        gate = self.passing(provider)
                        gate[check]['result'] = result
                        self.assertFalse(self.admitted(provider, gate), (check, result))
                for key, value in (('version', '0.0.1'), ('executable_sha256', 'f' * 64), ('launch_digest', 'e' * 64),
                                   ('executable_sha256', None), ('launch_digest', None)):
                    gate = self.passing(provider)
                    gate['live'][key] = value
                    self.assertFalse(self.admitted(provider, gate), key)
                    gate = self.passing(provider)
                    gate['comparison'][key] = gate['live'][key] = value
                    self.assertFalse(self.admitted(provider, gate), key)

    @requirements('S47C-8', 'S47C-3', 'S47C-4', 'S47C-5', why_not_scenario=WHY)
    def test_a_failed_or_inconclusive_check_keeps_codex_and_excludes_claude_2_1_336(self):
        for provider, admitted_range, fallback in (('codex', '>=0.164.0,<0.178.0', '>=0.164.0,<0.175.0'),
                                                   ('claude', '>=2.1.0,<2.2.0', '>=2.1.0,<2.1.333')):
            with self.subTest(provider=provider):
                self.assertEqual(admitted_range, selected(provider, self.passing(provider), self.digest[provider]))
                for check in ('comparison', 'live'):
                    for result in ('failed', 'inconclusive', 'not_run'):
                        gate = self.passing(provider)
                        gate[check]['result'] = result
                        self.assertEqual(fallback, selected(provider, gate, self.digest[provider]))
        gate = self.passing('claude')
        gate['live']['result'] = 'inconclusive'
        self.assertFalse(version_reviewed('2.1.336', selected('claude', gate, self.digest['claude'])))

    @requirements('S47C-8', 'S47C-1', 'S47C-3', 'S47C-4', why_not_scenario=WHY)
    def test_a_record_for_another_candidate_is_refused(self):
        # FIX-R1 M1: both records agreeing is not enough; they must name the required candidate and the current launch.
        others = {'codex': ('0.177.0', '0.174.1', '0.174.0', '0.169.0', '0.0.1'),
                  'claude': ('2.1.335', '2.1.337', '2.1.323')}
        for provider, other in (('codex', 'claude'), ('claude', 'codex')):
            with self.subTest(provider=provider):
                self.assertEqual(CANDIDATES[provider]['version'], GATES[provider]['comparison']['version'])
                self.assertEqual(CANDIDATES[provider]['executable_sha256'], GATES[provider]['comparison']['executable_sha256'])
                self.assertTrue(self.admitted(provider, self.passing(provider)))
                for key, values in (('version', others[provider]),
                                    ('executable_sha256', ('f' * 64, GATES[provider]['baseline']['executable_sha256'],
                                                           CANDIDATES[other]['executable_sha256'])),
                                    ('launch_digest', ('e' * 64, self.digest[other]))):
                    for value in values:
                        gate = self.passing(provider)
                        gate['comparison'][key] = gate['live'][key] = value
                        self.assertFalse(self.admitted(provider, gate), (key, value))

    @requirements('S47C-8', 'S47C-1', 'S47C-4', 'S47D-R2', why_not_scenario=WHY)
    def test_a_stale_record_is_refused_once_the_launch_changes(self):
        # FIX-R1 M1 + L4 (G1): a launch change invalidates the evidence. Each mutation of a launch setting CoCoLo passes
        # changes the digest, so the recorded identity (comparison and live) no longer admits until both are rerun.
        environment = providers.client_environment
        mutations = {
            'codex': {
                'hooks feature no longer disabled': mock.patch.object(
                    child_launch, 'CODEX_DISABLED_FEATURES',
                    tuple(f for f in child_launch.CODEX_DISABLED_FEATURES if f != 'hooks')),
                'approval policy changed': mock.patch.object(bridge, 'CODEX_APPROVAL_SETTING', 'approval_policy="on-request"'),
            },
            'claude': {
                'agents-md plugin no longer disabled': mock.patch.object(
                    bridge, 'CLAUDE_DISABLED_PLUGINS',
                    tuple(p for p in bridge.CLAUDE_DISABLED_PLUGINS if p != 'cc-plugin-agents-md@builtin')),
                'tool list changed': mock.patch.object(bridge, 'CLAUDE_TOOLS', (*bridge.CLAUDE_TOOLS, 'Bash')),
            },
        }
        for provider, changes in mutations.items():
            unmutated = current_launch_digest(provider)
            changes['child environment gains CODEX_HOME'] = mock.patch.object(
                providers, 'client_environment', lambda environ, tmp: {**environment(environ, tmp), 'CODEX_HOME': '/elsewhere'})
            gate = self.passing(provider)
            self.assertEqual(GATES[provider]['comparison']['launch_digest'], self.digest[provider])
            self.assertTrue(self.admitted(provider, gate))
            for name, change in changes.items():
                with self.subTest(provider=provider, change=name), change:
                    changed = current_launch_digest(provider)
                    # R2 (S47d fix round 1): each mutation must change the CURRENT launch digest, not only differ from
                    # the record (for Claude the S47c record's launch already differs from the current one).
                    self.assertNotEqual(unmutated, changed)
                    self.assertNotEqual(GATES[provider]['comparison']['launch_digest'], changed)
                    self.assertFalse(admitted(provider, gate, changed))
            self.assertEqual(unmutated, current_launch_digest(provider))

    @requirements('S47C-8', 'S47C-1', 'S47C-4', why_not_scenario=WHY)
    def test_each_check_records_its_resolved_private_executable(self):
        # FIX-R1 M2 (G1): the record names the resolved executable each check ran, inside the private test prefix (G2).
        owner = {'codex': '/opt/homebrew/bin/codex', 'claude': '~/.local/bin/claude'}
        for provider in ('codex', 'claude'):
            record, version = GATES[provider], CANDIDATES[provider]['version']
            with self.subTest(provider=provider):
                self.assertTrue(private_executable(record['comparison']['executable_path'], provider, version))
                self.assertTrue(private_executable(record['baseline']['executable_path'], provider, record['baseline']['version']))
                self.assertIn('executable_path', record['live'])
                baseline_path = record['baseline']['executable_path']
                for value in (None, '', owner[provider], f'/{PRIVATE_PREFIX}{provider}-{version}/x',
                              f'{PRIVATE_PREFIX}{provider}-{version}/../../../../../usr/local/bin/{provider}',
                              f'{PRIVATE_PREFIX}{provider}-{version}//x', f'./{PRIVATE_PREFIX}{provider}-{version}/x', baseline_path):
                    for checks in (('comparison',), ('live',), ('comparison', 'live')):
                        gate = self.passing(provider)
                        for check in checks:
                            gate[check]['executable_path'] = value
                        self.assertFalse(self.admitted(provider, gate), (checks, value))
                gate = self.passing(provider)
                del gate['live']['executable_path']
                self.assertFalse(self.admitted(provider, gate))


class ShippedPinTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47C-3', 'S47C-4', 'S47C-5', 'S47C-8', why_not_scenario=WHY)
    def test_both_pin_formats_follow_the_recorded_gate(self):
        # S47d: under the launch S47c checked, its Claude record selected the fallback range; the shipped Claude pins
        # follow the S47d record (tests.test_s47d_claude.RecordedGateTests.test_both_pin_formats_follow_the_recorded_gate).
        self.assertEqual('>=2.1.0,<2.1.333', selected('claude', GATES['claude'], S47C_CLAUDE_LAUNCH))
        # S47e: under the launch S47c checked, its Codex record selected the widened range; the shipped Codex pins follow
        # the S47e record, rerun on the current launch (tests.test_s47e_codex_instructions.RecordedGateTests).
        from tests import test_s47e_codex_instructions as s47e
        self.assertEqual('>=0.164.0,<0.178.0', selected('codex', GATES['codex'], S47C_CODEX_LAUNCH))
        for provider in ('codex',):
            with self.subTest(provider=provider):
                shipped = s47e.selected(s47e.load(s47e.GATE_PATH), current_launch_digest(provider))
                self.assertEqual(shipped, catalogue_range(provider))
                bounds = dict(version_constraints(shipped))
                minimum, maximum = ('.'.join(map(str, bounds[op])) for op in ('>=', '<'))
                self.assertEqual((minimum, maximum), policy_bounds(provider))
                self.assertEqual({'minimum': minimum, 'maximum_exclusive': maximum},
                                 routing.reviewed_client_versions(provider))

    @requirements('S47C-4', 'S47C-5', why_not_scenario=WHY)
    def test_claude_2_1_336_is_not_admitted_until_its_checks_pass(self):
        from tests import test_s47d_claude as s47d
        for launch in (S47C_CLAUDE_LAUNCH, current_launch_digest('claude')):
            self.assertFalse(admitted('claude', GATES['claude'], launch))
        # S47d: 2.1.336 and 2.1.337 are inside the shipped range only because S47D-4 passed on the current launch.
        self.assertTrue(s47d.admitted(s47d.GATE, current_launch_digest('claude')))
        for version in ('2.1.336', '2.1.337'):
            self.assertTrue(version_reviewed(version, catalogue_range('claude')))

    @requirements('S47C-8', why_not_scenario=WHY)
    def test_status_boundaries_and_equivalence_of_both_formats(self):
        # S47d: the Claude rows moved to tests.test_s47d_claude.RecordedGateTests (the range S47D-4 selected).
        table = {
            'codex': {'0.163.9': OUTSIDE, '0.164.0': IN, '0.168.12': IN, '0.169.0': IN, '0.169.7': IN,
                      '0.170.0': IN, '0.173.9': IN, '0.174.0': IN, '0.174.3': IN, '0.175.0': IN, '0.176.0': IN,
                      '0.177.0': TOP, '0.177.1': TOP, '0.177.2': TOP, '0.178.0': OUTSIDE, '1.0.0': OUTSIDE},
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
        self.assertEqual('>=0.164.0,<0.178.0', catalogue_range('codex'))

    @requirements('S47C-8', why_not_scenario='The runner reads a fake version response at its process boundary.')
    def test_runner_enforces_the_installed_codex_range(self):
        from codex_agents import runner

        worker = runner.Runner.__new__(runner.Runner)
        worker.policy = runner.load_policy()
        worker.project = ORCHESTRATION_ROOT
        worker.codex_unavailable = None
        for version, expected in (
            ('0.163.9', 'below the tested minimum'),
            ('0.164.0', None),
            ('0.175.0', None),
            ('0.177.1', None),
            ('0.177.1-alpha.1', 'version could not be read'),
            ('0.178.0', 'outside the reviewed range'),
        ):
            response = mock.Mock(returncode=0, stdout=f'codex-cli {version}\n'.encode())
            with self.subTest(version=version), mock.patch.object(runner.orch_proc, 'run', return_value=response):
                worker._codex_version = None
                reason = worker.codex_unavailable_reason()
                if expected is None:
                    self.assertIsNone(reason)
                else:
                    self.assertIn(expected, reason or '')


class LaunchIdentityTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47C-1', 'S47C-4', 'S47C-8', why_not_scenario=WHY)
    def test_recorded_evidence_names_the_current_effective_launch(self):
        # G1: a launch change invalidates the evidence; this goes red until both checks are rerun and recorded.
        from tests import s47c_launch
        # S47e: the Codex launch changed (project instructions off), so S47c's Codex record names the earlier launch, and
        # the S47e record the current one (comparison and live a-e rerun there).
        self.assertEqual(S47C_CODEX_LAUNCH, GATES['codex']['comparison']['launch_digest'])
        self.assertNotEqual(S47C_CODEX_LAUNCH, s47c_launch.launch('codex')['launch_digest'])
        from tests import test_s47e_codex_instructions as s47e
        s47e_gate = s47e.load(s47e.GATE_PATH)
        for name in ('comparison', 'live', 'baseline_live'):
            self.assertEqual(s47c_launch.launch('codex')['launch_digest'], s47e_gate[name]['launch_digest'])
        # S47d: the Claude launch changed, so S47c's Claude record names the earlier launch, and the S47d record the
        # current one (both checks rerun there).
        self.assertEqual(S47C_CLAUDE_LAUNCH, GATES['claude']['comparison']['launch_digest'])
        self.assertNotEqual(S47C_CLAUDE_LAUNCH, s47c_launch.launch('claude')['launch_digest'])
        from tests import test_s47d_claude as s47d
        self.assertEqual(s47c_launch.launch('claude')['launch_digest'], s47d.GATE['comparison']['launch_digest'])

    @requirements('S47C-1', why_not_scenario=WHY)
    def test_every_option_the_codex_launch_needs_is_required(self):
        from tests import s47c_launch
        argv = s47c_launch.launch('codex')['argv']
        self.assertEqual(('--ignore-user-config', '--ignore-rules', '--ephemeral'), bridge.CODEX_REQUIRED_EXEC_OPTIONS)
        for option in bridge.CODEX_REQUIRED_EXEC_OPTIONS:
            self.assertIn(option, argv)
        self.assertTrue({'--cloud', '--env', '--remote', '--remote-auth-token-env'}.isdisjoint(argv))

    @requirements('S47C-3', 'S47C-4', why_not_scenario=WHY)
    def test_bridge_comments_state_what_stands_behind_each_build(self):
        codex = BRIDGE_SOURCE[BRIDGE_SOURCE.index('# Codex features switched off'):
                              BRIDGE_SOURCE.index('CODEX_REQUIRED_EXEC_OPTIONS =')]
        claude = BRIDGE_SOURCE[BRIDGE_SOURCE.index('# CI-4:'):BRIDGE_SOURCE.index('CLAUDE_ALLOWED_BUILTIN_PLUGINS =')]
        for needle in ('0.164.0 was checked live', '0.169.0', '0.174.0', '0.177.1', 'admitted, unverified',
                       'up to, but not including, 0.178.0', '<multi_agent_role>', 'no spawn tool was offered',
                       'checked live', GATES['codex']['comparison']['executable_sha256'],
                       '5a636cfee64f3f39399a37ba9808fdeb737c6d90c5534dfa90deab7b8b9126c7',
                       GATES['codex']['baseline_live']['executable_sha256']):
            self.assertIn(needle, ' '.join(codex.replace('#', ' ').split()))
        for needle in ('2.1.336', 'up to, but not including, 2.1.333', 'cc-plugin-verbs', 'ui_invalidate', 'admitted, unverified',
                       GATES['claude']['comparison']['executable_sha256'], '2.1.333', '2.1.335', '2.1.332',
                       GATES['claude']['in_range']['live']['executable_sha256'],
                       *(check['executable_sha256'] for check in GATES['claude']['excluded_checks'])):
            self.assertIn(needle, ' '.join(claude.replace('#', ' ').split()))


IDENTITY = ('version', 'executable_sha256', 'executable_path', 'launch_digest')
PROBES = ('a', 'b', 'c', 'd', 'e')
# LIVE-CHECKS.md: the exact builds of the live checks, fixed here (not read from the record). Codex 0.169.0 is the S47C-1
# baseline; Claude 2.1.332 is the newest build that stays admitted and 2.1.333 the first that loads cc-plugin-verbs (their
# darwin-arm64 sha256 the publisher's checksums).
LIVE_BUILDS = {'codex-baseline': ('0.169.0', '739cda86e15d30a6e2b40cf8dcbbfb988aaf48b305b27065573bb8e9fd41d002'),
               'claude-in-range': ('2.1.332', '5b8214f8f082f3187420b27b4063b9b4f4d9412cd66ea436d6d1966ad582700f'),
               'claude-first-excluded': ('2.1.333', 'f6e6e83714cb7d73c65e2235e1df6a008f44e4668b3cfecc1dea9631c8159d12')}


class RecordedLiveCheckTests(unittest.TestCase):
    """LIVE-CHECKS.md: what the live checks recorded, and the pins that follow from it (S47C-2/3/4/5)."""
    __why_not_scenario__ = WHY

    @requirements('S47C-2', 'S47C-3', why_not_scenario=WHY)
    def test_codex_live_check_passed_on_the_identity_of_its_comparison(self):
        gate, digest = GATES['codex'], recorded_launch_digest('codex')
        self.assertEqual('passed', gate['live']['result'])
        self.assertEqual({probe: 'passed' for probe in PROBES}, gate['live']['probes'])
        self.assertEqual({k: gate['comparison'][k] for k in IDENTITY}, {k: gate['live'][k] for k in IDENTITY})
        self.assertTrue(admitted('codex', gate, digest))
        self.assertEqual(gate['widened_range'], selected('codex', gate, digest))
        # S47e: that record stands for the S47c launch only; under the current launch it admits nothing.
        self.assertFalse(admitted('codex', gate, current_launch_digest('codex')))

    @requirements('S47C-2', why_not_scenario=WHY)
    def test_codex_0_169_0_live_check_passed_on_its_own_build(self):
        # The publication condition of the earlier range (0.169.0 live check passed, else both pins <0.164.1).
        record, (version, sha) = GATES['codex']['baseline_live'], LIVE_BUILDS['codex-baseline']
        self.assertEqual(('passed', version, sha), (record['result'], record['version'], record['executable_sha256']))
        self.assertEqual({probe: 'passed' for probe in PROBES}, record['probes'])
        self.assertEqual(GATES['codex']['baseline']['executable_sha256'], sha)
        self.assertTrue(private_executable(record['executable_path'], 'codex', version))
        # S47e: made on the S47c launch; its rerun on the current launch is the S47e record's baseline_live.
        self.assertEqual(S47C_CODEX_LAUNCH, record['launch_digest'])

    @requirements('S47C-4', 'S47C-5', why_not_scenario=WHY)
    def test_claude_pins_stop_below_the_first_build_with_cc_plugin_verbs(self):
        # Primary decision (S47C-4 failure rule + owner 1128 A): every build that loads cc-plugin-verbs or emits
        # ui_invalidate is excluded; 2.1.333 is the first, so both pins end below it.
        first, first_sha = LIVE_BUILDS['claude-first-excluded']
        excluded = GATES['claude']['excluded_checks']
        self.assertIn((first, first_sha, 'failed'), {(c['version'], c['executable_sha256'], c['result']) for c in excluded})
        self.assertTrue(all(c['result'] == 'failed' and 'cc-plugin-verbs' in c['reason'] for c in excluded))
        self.assertEqual('>=2.1.0,<%s' % first, GATES['claude']['fallback_range'])
        # S47d: that exclusion held under the launch S47c checked; the S47d launch switches cc-plugin-verbs off and
        # ignores ui_invalidate, and the shipped range follows the S47d record (tests.test_s47d_claude).
        self.assertEqual(GATES['claude']['fallback_range'], selected('claude', GATES['claude'], S47C_CLAUDE_LAUNCH))
        for check in excluded:
            with self.subTest(version=check['version'], check=check['check']):
                self.assertEqual(S47C_CLAUDE_LAUNCH, check['launch_digest'])
                self.assertTrue(private_executable(check['executable_path'], 'claude', check['version']))
        self.assertFalse(admitted('claude', GATES['claude'], S47C_CLAUDE_LAUNCH))

    @requirements('S47C-4', why_not_scenario=WHY)
    def test_claude_newest_admitted_build_was_compared_and_its_live_check_recorded(self):
        record, (version, sha) = GATES['claude']['in_range'], LIVE_BUILDS['claude-in-range']
        self.assertTrue(version_reviewed(version, catalogue_range('claude')))
        # S47d: 2.1.332 is no longer the top of the range (S47D-4 widened it); IN, not TOP.
        self.assertEqual(client_check.range_status(version, catalogue_range('claude'))['message'], IN)
        for check, result in (('comparison', 'passed'), ('live', 'failed')):
            with self.subTest(check=check):
                self.assertEqual((result, version, sha), (record[check]['result'], record[check]['version'],
                                                         record[check]['executable_sha256']))
                self.assertTrue(private_executable(record[check]['executable_path'], 'claude', version))
                self.assertEqual(S47C_CLAUDE_LAUNCH, record[check]['launch_digest'])
        # G4: a failed probe is not a pass; the record names every probe and the failed one (d: project CLAUDE.md loaded).
        self.assertEqual({'a', 'b', 'c', 'd', 'e'}, set(record['live']['probes']))
        self.assertEqual('failed', record['live']['probes']['d'])
        self.assertFalse(admitted('claude', GATES['claude'], current_launch_digest('claude')))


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

    @requirements('S47C-6', why_not_scenario=WHY)
    def test_a_missing_additional_directories_is_still_accepted(self):
        # FIX-R1 L3 (assertions.md item 2): S47c does not require additional_directories; a frame that reports the
        # permission mode and the plugin list but not additional_directories passes, and a non-empty list still stops.
        check = lambda frame: bridge._check_claude_init(frame, 'claude-haiku-5-5')  # noqa: E731
        frame = self.frame()
        del frame['additional_directories']
        self.assertIsNone(check(frame))
        self.assertEqual('additional_directories_present', check(self.frame(additional_directories=['/elsewhere'])))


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

