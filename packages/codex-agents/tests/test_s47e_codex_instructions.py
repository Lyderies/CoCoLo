"""S47e: Codex children never load project instruction files (docs/requirements/s47e).

S47E-1..3: the live probe (docs/requirements/s47e/live_checks.py) planted AGENTS.md, AGENTS.override.md, a nested
sub/AGENTS.md, a project .codex/ folder (config.toml with developer_instructions, model_instructions_file and a selected
profile; prompts; rules) in the child's working folder and an AGENTS.md above it, each with its own canary, and
recorded per build whether any canary reached the child (one live turn) or the request the build sends (loopback
mock, no model call). Under the S47c launch both builds loaded the export's AGENTS.override.md (and, with a `.git`
marker above the export, the parent AGENTS.md): a FAIL, recorded in fixtures/s47e/codex-instructions.json.
S47E-4: every Codex model child is launched with `-c project_doc_max_bytes=0` (child_launch.CODEX_PROJECT_DOCS_SETTING),
which both builds read as "load no project instruction file" (the project-doc budget is zero; the user-level
$CODEX_HOME/AGENTS.md is not a project file and is not covered); a caller cannot set another value. Rerun live and
against the mock on both builds under the new launch: PASS.
S47E-5 / G1: the launch change made the S47c Codex gate stale, so the S47C-1 comparison and the S47C-2 live probes a-e
were rerun on the new launch (fixtures/s47e/codex-gates.json); the Codex pins follow that record.
"""
# ruff: noqa: I001 -- tests.support bootstraps the native package import path.
import json
import os
from types import SimpleNamespace
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from tests import support  # noqa: F401 -- bootstrap package path
from tests.support import FIXTURES_ROOT, ORCHESTRATION_ROOT
from tests.test_s1_child_launch import isolated_owner_state, launches
from test_framework import requirements

from codex_agents import bridge, child_launch, client_check, routing
from codex_agents.model_catalogue import version_constraints, version_reviewed

WHY = ('The launch builders are exercised directly and the live results are read from their record; a real-client run '
       'needs a provider sign-in, which is the S47E-2 live probe (docs/requirements/s47e/live_checks.py), not a test.')
SETTING = 'project_doc_max_bytes=0'
# The two builds S47E-2 names, with the executable sha256 S47c recorded (fixed here, not read from the record).
BUILDS = {'0.174.0': '5a636cfee64f3f39399a37ba9808fdeb737c6d90c5534dfa90deab7b8b9126c7',
          '0.169.0': '739cda86e15d30a6e2b40cf8dcbbfb988aaf48b305b27065573bb8e9fd41d002'}
# Builds the recorded gate names: the two above plus the 0.177.3 comparison and live build (S47E-1 S47C-2 0.177.3).
GATE_BUILDS = {**BUILDS, '0.177.3': 'cc8389183181e651fcab5c92413918be51dfaf8fda5b03fb610dd52546fff377'}
# The S47c Codex launch, under which the probe failed (fixtures/s47c/client-gates.json).
S47C_CODEX_LAUNCH = 'd9a9dd44c556ea183923e1db3ae54c4e993cd17c727354520e4f0a4c7f65ec72'
SOURCES = ('AGENTS-root', 'AGENTS-override', 'AGENTS-nested', 'AGENTS-parent', 'CODEXCFG-developer',
           'CODEXCFG-instructionsfile', 'CODEXCFG-profile', 'CODEXCFG-prompt', 'CODEXCFG-rules')
PROBES = ('a', 'b', 'c', 'd', 'e')
PRIVATE_PREFIX = 'build/s47e/clis/'
RECORD_PATH = FIXTURES_ROOT / 's47e' / 'codex-instructions.json'
GATE_PATH = FIXTURES_ROOT / 's47e' / 'codex-gates.json'
CATALOGUE = json.loads((ORCHESTRATION_ROOT / 'config' / 'model-catalogue.json').read_text())
POLICY = json.loads((ORCHESTRATION_ROOT / 'config' / 'routing-policy.json').read_text())
OUTSIDE = 'Client is outside the reviewed range'


def load(path):
    return json.loads(path.read_text()) if path.exists() else {}


def current_launch_digest():
    from tests import s47c_launch
    return s47c_launch.launch('codex')['launch_digest']


def codex_model_launches():
    """Every Codex model-capable launch, including the observation app-server listener."""
    with tempfile.TemporaryDirectory(prefix='s47e-') as folder:
        return [(path, list(argv)) for provider, path, argv, model in launches(Path(folder).resolve())
                if provider == 'codex' and model]


def settings(argv):
    expanded = []
    for part in argv:
        if part.startswith('--config='):
            expanded += ['--config', part.split('=', 1)[1]]
        elif part.startswith('-c') and part != '-c':
            expanded += ['-c', part[2:]]
        else:
            expanded.append(part)
    return [expanded[i + 1] for i, part in enumerate(expanded[:-1]) if part in ('-c', '--config')]


def private(path):
    return (isinstance(path, str) and path.startswith(PRIVATE_PREFIX) and '..' not in Path(path).parts
            and path.endswith('/bin/codex'))


def passed_on(record, version, digest, *, live):
    """A check stands only for the named build (version and sha256 fixed in this test), a private resolved path and
    the given launch; a live check stands only on exactly probes a-e, all passed."""
    if not isinstance(record, dict) or record.get('result') != 'passed':
        return False
    if (record.get('version'), record.get('executable_sha256'), record.get('launch_digest')) != (version, GATE_BUILDS[version], digest):
        return False
    if not private(record.get('executable_path')) or not re.fullmatch('[0-9a-f]{64}', str(digest)):
        return False
    probes = record.get('probes')
    if live:
        return probes == {probe: 'passed' for probe in PROBES}
    return probes is None or (isinstance(probes, dict) and probes and set(probes.values()) == {'passed'})


def admitted(gate, digest):
    """S47C-3 rule on the S47e launch: 0.177.3 compared and checked live on one identity."""
    identity = ('version', 'executable_sha256', 'executable_path', 'launch_digest')
    return (passed_on(gate.get('comparison'), '0.177.3', digest, live=False)
            and passed_on(gate.get('live'), '0.177.3', digest, live=True)
            and {k: gate['comparison'].get(k) for k in identity} == {k: gate['live'].get(k) for k in identity})


def selected(gate, digest):
    if not admitted(gate, digest):
        return gate.get('previous_range')
    # The earlier range's publication condition: the 0.169.0 live check passed on this launch, else <0.164.1.
    return gate['widened_range'] if passed_on(gate.get('baseline_live'), '0.169.0', digest, live=True) else gate.get('fallback_range')


class LaunchTests(unittest.TestCase):
    """S47E-4: the launch that keeps project instruction files out of every Codex model child."""
    __why_not_scenario__ = WHY

    def setUp(self):
        home = str(Path(self.enterContext(tempfile.TemporaryDirectory(prefix='s47e-launch-'))).resolve())
        self.home = home
        self.enterContext(isolated_owner_state(home))
        Path(home, '.codex').mkdir()
        self.enterContext(mock.patch.dict(os.environ, {'HOME': home, 'CODEX_HOME': home}))
        self.enterContext(mock.patch.object(child_launch.pwd, 'getpwuid',
            return_value=SimpleNamespace(pw_dir=home, pw_name='fixture')))

    @requirements('S47E-4', why_not_scenario=WHY)
    def test_every_codex_model_launch_loads_no_project_instruction_file(self):
        self.assertEqual(SETTING, child_launch.CODEX_PROJECT_DOCS_SETTING)
        rows = codex_model_launches()
        self.assertEqual({'bridge/worker/client-check', 'runner', 'runner-resume', 'container', 'gate', 'observation',
                          'billing-profile-on-runner-argv'},
                         {path for path, _ in rows})
        for path, argv in rows:
            with self.subTest(path=path):
                values = [value for value in settings(argv) if value.split('=', 1)[0].strip() == 'project_doc_max_bytes']
                self.assertEqual([SETTING], values)

    @requirements('S47E-4', why_not_scenario=WHY)
    def test_the_bridge_launch_digest_covers_the_setting(self):
        from tests import s47c_launch
        argv = s47c_launch.launch('codex')['argv']
        index = argv.index(SETTING)
        self.assertEqual('-c', argv[index - 1])
        # It sits with the other child settings, before the task options, so a later caller option cannot follow it.
        self.assertLess(index, argv.index('--skip-git-repo-check'))
        self.assertGreater(index, argv.index('--ignore-rules'))
        unmutated = current_launch_digest()
        with mock.patch.object(child_launch, 'CODEX_PROJECT_DOCS_SETTING', 'project_doc_max_bytes=1'):
            self.assertNotEqual(unmutated, s47c_launch.launch('codex')['launch_digest'])
        self.assertEqual(unmutated, current_launch_digest())

    @requirements('S47E-4', why_not_scenario=WHY)
    def test_a_caller_cannot_turn_project_instructions_back_on(self):
        bases = {
            'restricted': ['/fake/codex', 'exec', '--json', '-'],
            'runner': ['/fake/codex', 'exec', '--json', '-'],
            'container': ['/usr/local/bin/codex', 'exec', '--sandbox', 'read-only', '--json', '-'],
            'bridge': ['/fake/codex', 'exec', '--ignore-user-config', '--ignore-rules', '--json', '-'],
            'gate': ['/fake/codex', 'app-server', '--listen', 'stdio://'],
        }
        overrides = (['-c', 'project_doc_max_bytes=32768'], ['--config', 'project_doc_max_bytes=1'],
                     ['-cproject_doc_max_bytes=5'], ['--config=project_doc_max_bytes=5'],
                     ['-c', ' project_doc_max_bytes = 4096'], ['-c', 'project_doc_max_bytes="1"'])
        for path, argv in bases.items():
            environ = {'CODEX_HOME': self.home} if path == 'gate' else {}
            for override in overrides:
                with self.subTest(path=path, override=override):
                    with self.assertRaises(ValueError):
                        child_launch.child_launch('codex', [*argv[:2], *override, *argv[2:]], environ, path=path, container_home=self.home)
            with self.subTest(path=path, override='same value'):
                built = child_launch.child_launch('codex', [*argv[:2], '-c', SETTING, *argv[2:]], environ, path=path, container_home=self.home).argv
                self.assertEqual(1, built.count(SETTING))

    @requirements('S47E-4', why_not_scenario=WHY)
    def test_the_reason_is_stated_where_the_launch_is_described(self):
        flat = lambda text: ' '.join(text.replace('#', ' ').split())  # noqa: E731
        source = flat((ORCHESTRATION_ROOT / 'codex_agents' / 'child_launch.py').read_text())
        for needle in ('S47E', 'project_doc_max_bytes=0', 'AGENTS.override.md', 'AGENTS.md', '$CODEX_HOME/AGENTS.md'):
            self.assertIn(needle, source)
        security = flat((Path(__file__).resolve().parents[3] / 'docs' / 'security-model.md').read_text())
        for needle in ('project_doc_max_bytes=0', 'AGENTS.md'):
            self.assertIn(needle, security)


class RecordedProbeTests(unittest.TestCase):
    """S47E-1..3: what the probe recorded on both builds, before and after the launch change."""
    __why_not_scenario__ = WHY

    @requirements('S47E-1', 'S47E-3', why_not_scenario=WHY)
    def test_the_probe_failed_under_the_s47c_launch_on_both_builds(self):
        record = load(RECORD_PATH)
        self.assertEqual(list(SOURCES), record.get('planted'))
        before = record['before']
        self.assertEqual(S47C_CODEX_LAUNCH, before['launch_digest'])
        self.assertNotEqual(S47C_CODEX_LAUNCH, current_launch_digest())
        for version, sha256 in BUILDS.items():
            for mode in ('live', 'mock'):
                with self.subTest(version=version, mode=mode):
                    check = before['checks'][version][mode]
                    self.assertEqual((sha256, 'failed'), (check['executable_sha256'], check['result']))
                    self.assertIn('AGENTS-override', check['canaries'])

    @requirements('S47E-2', 'S47E-3', 'S47E-4', why_not_scenario=WHY)
    def test_the_probe_passed_on_both_builds_under_the_current_launch(self):
        record = load(RECORD_PATH)
        after = record.get('after', {})
        self.assertEqual(current_launch_digest(), after.get('launch_digest'))
        for version, sha256 in BUILDS.items():
            for mode in ('live', 'mock'):
                with self.subTest(version=version, mode=mode):
                    check = after['checks'][version][mode]
                    self.assertEqual((sha256, 'passed', []), (check['executable_sha256'], check['result'], check['canaries']))
                    self.assertTrue(private(check['executable_path']))
            with self.subTest(version=version, mode='mock worst case'):
                # The worst case: a `.git` marker above the export puts the parent AGENTS.md in reach; still none.
                self.assertEqual([], after['checks'][version]['mock']['parent_git_marker_canaries'])


class RecordedGateTests(unittest.TestCase):
    """G1 (S47c rule): the S47C-1 comparison and S47C-2 live probes a-e rerun on the S47e launch; the Codex pins."""
    __why_not_scenario__ = WHY

    def passing(self):
        gate = json.loads(json.dumps(load(GATE_PATH)))
        for name, version in (('comparison', '0.177.3'), ('live', '0.177.3'), ('baseline_live', '0.169.0')):
            gate[name].update(result='passed', version=version, executable_sha256=GATE_BUILDS[version],
                              launch_digest=current_launch_digest(),
                              executable_path=f'{PRIVATE_PREFIX}codex-{version}/node_modules/x/bin/codex')
        for name in ('live', 'baseline_live'):
            gate[name]['probes'] = {probe: 'passed' for probe in PROBES}
        gate['comparison'].pop('probes', None)
        return gate

    @requirements('S47E-5', why_not_scenario=WHY)
    def test_both_builds_passed_the_s47c_checks_under_the_current_launch(self):
        gate, digest = load(GATE_PATH), current_launch_digest()
        self.assertTrue(admitted(gate, digest))
        self.assertTrue(passed_on(gate['baseline_live'], '0.169.0', digest, live=True))
        self.assertEqual('>=0.164.0,<0.178.0', selected(gate, digest))

    @requirements('S47E-5', why_not_scenario=WHY)
    def test_a_failed_or_stale_check_does_not_keep_the_widened_range(self):
        digest = current_launch_digest()
        self.assertEqual('>=0.164.0,<0.178.0', selected(self.passing(), digest))
        for name in ('comparison', 'live', 'baseline_live'):
            for key, value in (('result', 'failed'), ('result', None), ('launch_digest', S47C_CODEX_LAUNCH),
                               ('executable_sha256', 'f' * 64), ('executable_path', '/usr/local/bin/codex')):
                with self.subTest(name=name, key=key, value=value):
                    gate = self.passing()
                    gate[name][key] = value
                    self.assertNotEqual('>=0.164.0,<0.178.0', selected(gate, digest))
        gate = self.passing()
        gate['live']['probes']['d'] = 'failed'
        self.assertEqual('>=0.164.0,<0.175.0', selected(gate, digest))
        # G1: the S47c record (the launch before project instructions were turned off) admits nothing now.
        with mock.patch.object(child_launch, 'CODEX_PROJECT_DOCS_SETTING', 'project_doc_max_bytes=1'):
            self.assertFalse(admitted(load(GATE_PATH), current_launch_digest()))

    @requirements('S47E-5', why_not_scenario=WHY)
    def test_both_pin_formats_follow_the_recorded_gate(self):
        shipped = selected(load(GATE_PATH), current_launch_digest())
        self.assertEqual(shipped, CATALOGUE['provider_policy']['codex']['reviewed_client_range'])
        bounds = dict(version_constraints(shipped))
        minimum, maximum = ('.'.join(map(str, bounds[op])) for op in ('>=', '<'))
        versions = POLICY['providers']['codex']['client_versions']
        self.assertEqual((minimum, maximum), (versions['minimum'], versions['maximum_exclusive']))
        self.assertEqual({'minimum': minimum, 'maximum_exclusive': maximum}, routing.reviewed_client_versions('codex'))
        for version, inside in (('0.163.9', False), ('0.164.0', True), ('0.169.0', True), ('0.174.0', True),
                                ('0.174.9', True), ('0.175.0', True), ('0.177.3', True), ('0.177.9', True),
                                ('0.178.0', False)):
            with self.subTest(version=version):
                self.assertEqual(inside, version_reviewed(version, shipped))
                message = client_check.range_status(version, shipped)['message']
                self.assertEqual(not inside, message.startswith(OUTSIDE))

    @requirements('S47E-5', why_not_scenario=WHY)
    def test_the_bridge_comment_names_the_launch_the_codex_checks_ran_on(self):
        source = ' '.join((ORCHESTRATION_ROOT / 'codex_agents' / 'bridge.py').read_text().replace('#', ' ').split())
        codex = source[:source.index('CODEX_REQUIRED_EXEC_OPTIONS =')]
        for needle in ('S47e', 'project_doc_max_bytes=0', load(GATE_PATH).get('live', {}).get('launch_digest', '?')[:8]):
            self.assertIn(needle, codex)
        self.assertTrue(bridge.CODEX_REQUIRED_EXEC_OPTIONS)


if __name__ == '__main__':
    unittest.main()
