"""S47d: Claude children never load project instructions; Claude 2.1.333+ supported (docs/requirements/s47d).

S47D-1: no Claude child launch loads a user, project or local setting source (`--setting-sources ""`), so a CLAUDE.md,
AGENTS.md, .claude/settings*.json or .mcp.json in the working folder is never read as instructions or settings, while
every control CoCoLo needs (permission mode, plugin table, tool restrictions, MCP off) is still passed by flags.
S47D-2: the default-on built-in `cc-plugin-verbs` (2.1.333+) is switched off like the other built-ins; the plugin
allow-list stays exactly `cc-plugin-privacy`, and an unknown plugin still stops the child.
S47D-3: a `system`/`ui_invalidate` frame before init is ignored only in its exact observed shape and only a few
times; init must still come first among every other frame, with every init check unchanged.
"""
# ruff: noqa: I001 -- tests.support bootstraps the native package import path.
import json
from pathlib import Path
import posixpath
import re
import tempfile
import unittest
from unittest import mock

from tests import support  # noqa: F401 -- bootstrap package path
from tests.test_bridge import BridgeTestCase, PROBE_INIT, RATE_LIMIT, init_frame, result_frame
from tests.test_s1_child_launch import claude_options, claude_plugin_settings, launches
from test_framework import requirements

from codex_agents import bridge, child_launch, client_check, routing
from codex_agents.adapters.claude_runner import ClaudeTransport
from codex_agents.model_catalogue import version_constraints, version_reviewed

WHY = ('The launch builders and the frame fences are exercised directly; a real-client run of them needs a provider '
       'sign-in, which is the S47D-4 live check, not a test.')
WHY_FAKE = ('The real bridge dispatch runs against the fake client process at its process boundary; the real client '
            'is the S47D-4 live check.')
PRIVACY = {'name': 'cc-plugin-privacy', 'path': 'builtin', 'source': 'cc-plugin-privacy@builtin'}
VERBS = {'name': 'cc-plugin-verbs', 'path': 'builtin', 'source': 'cc-plugin-verbs@builtin'}
# The exact frame Claude Code 2.1.333-2.1.337 write before init (keys observed offline on 2.1.337 and in the S47c
# comparisons of 2.1.333-2.1.336; values synthetic).
UI_INVALIDATE = {'type': 'system', 'subtype': 'ui_invalidate', 'event': 'ui.render',
                 'uuid': '00000000-0000-4000-8000-000000000001', 'session_id': 'session-1',
                 'written_at': '2026-12-06T00:00:00.000Z'}


def claude_model_launches():
    with tempfile.TemporaryDirectory(prefix='s47d-') as folder:
        rows = [(path, list(argv)) for provider, path, argv, model in launches(Path(folder).resolve())
                if provider == 'claude' and model]
        # The settings files the argv names are read while they still exist.
        return [(path, argv, claude_options(argv)[0], claude_plugin_settings(argv)) for path, argv in rows]


from tests.support import FIXTURES_ROOT, ORCHESTRATION_ROOT  # noqa: E402

GATE = json.loads((FIXTURES_ROOT / 's47d' / 'claude-gates.json').read_text())
CATALOGUE = json.loads((ORCHESTRATION_ROOT / 'config' / 'model-catalogue.json').read_text())
POLICY = json.loads((ORCHESTRATION_ROOT / 'config' / 'routing-policy.json').read_text())
IN = 'Client is in the reviewed range.'
TOP = 'Client is at the top of its reviewed range; its next upgrade may need a COCOLO patch.'
OUTSIDE = 'Client is outside the reviewed range; a COCOLO patch is required before use.'
# S47D-4: the builds fixed here, independently of the record (G1): the newest released build (npm `latest` on
# 2026-12-06) and the S47c-compared baseline, each with its darwin-arm64 sha256 (= the publisher's manifest checksum).
CANDIDATE = ('2.1.337', '75b51a9f6ec341865954479a8ea2096e4831222816712b51bb32ace1ee45657f')
BASELINE = ('2.1.332', '5b8214f8f082f3187420b27b4063b9b4f4d9412cd66ea436d6d1966ad582700f')
PRIVATE_PREFIX = 'build/s47d/clis/'
PROBES = ('a', 'b', 'c', 'd', 'e')


def current_launch_digest():
    from tests import s47c_launch
    return s47c_launch.launch('claude')['launch_digest']


def private_executable(path, version):
    return (isinstance(path, str) and not path.startswith('/') and posixpath.normpath(path) == path
            and '..' not in path.split('/') and path.startswith(f'{PRIVATE_PREFIX}claude-{version}/'))


def passed_on(check, build, launch_digest):
    """G1 + G4: a passed check (every probe passed, when it has probes) on exactly this build and this launch."""
    return (isinstance(check, dict) and check.get('result') == 'passed'
            and (check.get('version'), check.get('executable_sha256'), check.get('launch_digest')) == (*build, launch_digest)
            and private_executable(check.get('executable_path'), build[0])
            and ('probes' not in check or check['probes'] == {probe: 'passed' for probe in PROBES})
            and isinstance(launch_digest, str) and re.fullmatch('[0-9a-f]{64}', launch_digest) is not None)


def admitted(gate, launch_digest):
    return all(passed_on(gate[name], CANDIDATE, launch_digest) for name in ('comparison', 'live'))


def selected(gate, launch_digest):
    return gate['widened_range'] if admitted(gate, launch_digest) else gate['previous_range']


class LaunchSourceTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47D-1', why_not_scenario=WHY)
    def test_no_claude_child_loads_a_user_project_or_local_setting_source(self):
        rows = claude_model_launches()
        self.assertEqual({'bridge/worker/client-check', 'runner', 'container', 'billing-worker', 'gate', 'billing-direct'},
                         {path for path, *_ in rows})
        for path, argv, options, _ in rows:
            with self.subTest(path=path):
                # Exactly one value, and it names no source: user, project and local settings files, and with them
                # CLAUDE.md, CLAUDE.local.md, .claude/ and .mcp.json of the working folder, are never loaded.
                self.assertEqual([''], options.get('--setting-sources'))
                self.assertFalse([part for part in argv if part.startswith('--setting-sources=')])

    @requirements('S47D-1', why_not_scenario=WHY)
    def test_every_control_is_still_passed_by_flags(self):
        for path, argv, options, plugins in claude_model_launches():
            with self.subTest(path=path):
                self.assertIn('--strict-mcp-config', options)
                self.assertEqual(1, len(options.get('--settings', [])))
                self.assertIsNotNone(plugins)
                self.assertTrue(all(plugins.get(name) is False for name in child_launch.CLAUDE_DISABLED_PLUGINS))
                if path in ('bridge/worker/client-check', 'billing-worker', 'billing-direct'):
                    self.assertEqual(['dontAsk'], options['--permission-mode'])
                    self.assertEqual(1, len(options['--tools']))
        model = 'claude-opus-5-5'
        settings = bridge.claude_settings(model)
        self.assertEqual({'defaultMode': 'dontAsk'}, settings['permissions'])
        self.assertIs(True, settings['disableAllHooks'])
        self.assertEqual([model], settings['availableModels'])

    @requirements('S47D-1', why_not_scenario=WHY)
    def test_the_bridge_comments_no_longer_rely_on_project_sources(self):
        from tests.support import ORCHESTRATION_ROOT
        source = (ORCHESTRATION_ROOT / 'codex_agents' / 'bridge.py').read_text()
        self.assertNotIn('--setting-sources project', source)
        routing = (ORCHESTRATION_ROOT.parent.parent / '.agents/skills/orchestrate-agents/references/routing.md').read_text()
        self.assertNotIn('--setting-sources project', routing)


class VerbsPluginTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47D-2', why_not_scenario=WHY)
    def test_cc_plugin_verbs_is_switched_off_for_every_claude_child(self):
        self.assertIn('cc-plugin-verbs@builtin', child_launch.CLAUDE_DISABLED_PLUGINS)
        self.assertIs(False, bridge.claude_settings('claude-opus-5-5')['enabledPlugins']['cc-plugin-verbs@builtin'])
        self.assertIs(False, json.loads(child_launch.CLAUDE_PLUGINS_OFF_SETTINGS)['enabledPlugins']['cc-plugin-verbs@builtin'])
        runner = ClaudeTransport({}).argv_for('fixture', 'high')
        self.assertIs(False, claude_plugin_settings(runner)['cc-plugin-verbs@builtin'])
        for path, _, _, plugins in claude_model_launches():
            with self.subTest(path=path):
                self.assertIs(False, plugins.get('cc-plugin-verbs@builtin'))

    @requirements('S47D-2', why_not_scenario=WHY)
    def test_the_allow_list_stays_strict(self):
        check = lambda plugins: bridge._check_claude_init(  # noqa: E731
            init_frame(model='claude-haiku-5-5', tools=[], plugins=plugins), 'claude-haiku-5-5')
        self.assertEqual(frozenset({'cc-plugin-privacy'}), bridge.CLAUDE_ALLOWED_BUILTIN_PLUGINS)
        self.assertIsNone(check([PRIVACY]))
        # Listed although the settings switch it off: the settings did not apply, so the child stops.
        self.assertEqual('plugin_not_disabled', check([PRIVACY, VERBS]))
        unknown = {'name': 'cc-plugin-new', 'path': 'builtin', 'source': 'cc-plugin-new@builtin'}
        self.assertEqual('plugin_not_allowed', check([PRIVACY, unknown]))
        self.assertEqual('plugin_not_allowed', check([PRIVACY, VERBS, unknown]))
        self.assertEqual('plugin_not_allowed', check([{**VERBS, 'path': '/elsewhere'}]))


class PreInitFrameTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47D-3', why_not_scenario=WHY)
    def test_only_the_exact_ui_invalidate_shape_is_ignored(self):
        ignored = bridge._claude_pre_init_frame_ignored
        self.assertTrue(ignored(UI_INVALIDATE))
        self.assertTrue(ignored({k: v for k, v in UI_INVALIDATE.items() if k != 'written_at'}))
        for name, frame in (
                ('init', init_frame()), ('status', {'type': 'system', 'subtype': 'status', 'session_id': 's'}),
                ('rate limit', RATE_LIMIT), ('result', result_frame()),
                ('other event', {**UI_INVALIDATE, 'event': 'ui.log'}),
                ('no event', {k: v for k, v in UI_INVALIDATE.items() if k != 'event'}),
                ('prompts screened', {**UI_INVALIDATE, 'prompts_screened': True}),
                ('instances', {**UI_INVALIDATE, 'instances': [{'surface': 's', 'component': 'c', 'instance_id': 'i'}]}),
                ('unhooked', {**UI_INVALIDATE, 'unhooked': []}),
                ('tools', {**UI_INVALIDATE, 'tools': ['Bash']}),
                ('plugins', {**UI_INVALIDATE, 'plugins': [VERBS]}),
                ('not text', {**UI_INVALIDATE, 'uuid': 1}),
                ('other type', {**UI_INVALIDATE, 'type': 'assistant'}),
                ('not a dict', ['system', 'ui_invalidate'])):
            with self.subTest(frame=name):
                self.assertFalse(ignored(frame))
        self.assertGreaterEqual(bridge.CLAUDE_PRE_INIT_UI_FRAMES_MAX, 1)
        self.assertLessEqual(bridge.CLAUDE_PRE_INIT_UI_FRAMES_MAX, 8)

    def probe(self, frames):
        offered = []

        def child(*args, on_frame, **kwargs):
            for frame in frames:
                offered.append(frame)
                try:
                    on_frame(frame)
                except bridge._Abort as stopped:
                    return {'abort': stopped.reason, 'returncode': 0}
            return {'abort': None, 'returncode': 0}
        with mock.patch.object(bridge, 'run_child', side_effect=child):
            return bridge._run_claude_billing_probe([], environment={}, cwd=Path('/tmp'), deadline_seconds=1)[1]

    @requirements('S47D-3', why_not_scenario=WHY)
    def test_billing_probe_ignores_ui_invalidate_before_init_only(self):
        done = result_frame('OK')
        self.assertIsNone(self.probe([PROBE_INIT, RATE_LIMIT, done]))
        self.assertIsNone(self.probe([UI_INVALIDATE, PROBE_INIT, RATE_LIMIT, done]))
        self.assertIsNone(self.probe([UI_INVALIDATE] * bridge.CLAUDE_PRE_INIT_UI_FRAMES_MAX + [PROBE_INIT, RATE_LIMIT, done]))
        too_many = [UI_INVALIDATE] * (bridge.CLAUDE_PRE_INIT_UI_FRAMES_MAX + 1)
        for name, frames, reason in (
                ('too many', [*too_many, PROBE_INIT, RATE_LIMIT, done], 'missing_init_frame'),
                ('no init', [UI_INVALIDATE, RATE_LIMIT, done], 'missing_init_frame'),
                ('other shape', [{**UI_INVALIDATE, 'prompts_screened': True}, PROBE_INIT, RATE_LIMIT, done],
                 'missing_init_frame'),
                ('init still checked', [UI_INVALIDATE, {**PROBE_INIT, 'plugins': [PRIVACY, VERBS]}, RATE_LIMIT, done],
                 'init_plugin_not_disabled'),
                ('mode still required', [UI_INVALIDATE, {k: v for k, v in PROBE_INIT.items() if k != 'permissionMode'},
                                         RATE_LIMIT, done], 'init_permission_mode_mismatch')):
            with self.subTest(case=name):
                self.assertEqual(reason, self.probe(frames))


class PreInitDispatchTests(BridgeTestCase):
    """The real bridge dispatch against the fake client (process boundary)."""

    @requirements('S47D-3', why_not_scenario=WHY_FAKE)
    def test_a_child_whose_first_frame_is_ui_invalidate_runs(self):
        route, assigned, handle = self.claude_run()
        self.frames('claude', [UI_INVALIDATE, init_frame(plugins=[PRIVACY]), RATE_LIMIT, result_frame()])
        report = self.dispatch(route, assigned, handle)['bridge_report']
        self.assertEqual(('result', None), (report['outcome'], report['terminal_state']))

    @requirements('S47D-3', why_not_scenario=WHY_FAKE)
    def test_init_is_still_required_and_checked_after_ui_invalidate(self):
        for name, frames, outcome in (
                ('no init', [UI_INVALIDATE, RATE_LIMIT, result_frame()], 'missing_init_frame'),
                ('verbs listed', [UI_INVALIDATE, init_frame(plugins=[PRIVACY, VERBS]), RATE_LIMIT, result_frame()],
                 'init_plugin_not_disabled'),
                ('other shape', [{**UI_INVALIDATE, 'instances': []}, init_frame(), RATE_LIMIT, result_frame()],
                 'missing_init_frame')):
            with self.subTest(case=name):
                route, assigned, handle = self.claude_run()
                self.frames('claude', frames)
                report = self.dispatch(route, assigned, handle)['bridge_report']
                self.assertEqual(outcome, report['outcome'])


class RecordedGateTests(unittest.TestCase):
    """S47D-1 / S47D-4: what the comparison and the live checks recorded, and the pins that follow from it."""
    __why_not_scenario__ = WHY

    def passing(self):
        gate = json.loads(json.dumps(GATE))
        for name in ('comparison', 'live'):
            gate[name].update(result='passed', version=CANDIDATE[0], executable_sha256=CANDIDATE[1],
                              launch_digest=current_launch_digest(),
                              executable_path=f'{PRIVATE_PREFIX}claude-{CANDIDATE[0]}/node_modules/x/claude')
        gate['live']['probes'] = {probe: 'passed' for probe in PROBES}
        return gate

    @requirements('S47D-1', why_not_scenario=WHY)
    def test_the_working_folder_probe_passed_on_2_1_332_under_the_current_launch(self):
        digest = current_launch_digest()
        self.assertTrue(passed_on(GATE['baseline'], BASELINE, digest))
        self.assertTrue(passed_on(GATE['baseline_live'], BASELINE, digest))
        self.assertEqual('passed', GATE['baseline_live']['probes']['d'])

    @requirements('S47D-4', why_not_scenario=WHY)
    def test_the_newest_build_passed_both_checks_on_one_identity(self):
        digest = current_launch_digest()
        self.assertTrue(admitted(GATE, digest))
        identity = ('version', 'executable_sha256', 'executable_path', 'launch_digest')
        self.assertEqual({k: GATE['comparison'][k] for k in identity}, {k: GATE['live'][k] for k in identity})

    @requirements('S47D-4', why_not_scenario=WHY)
    def test_a_failed_inconclusive_or_stale_check_keeps_the_pins_below_2_1_333(self):
        digest = current_launch_digest()
        self.assertEqual('>=2.1.0,<2.2.0', selected(self.passing(), digest))
        for name in ('comparison', 'live'):
            for result in ('failed', 'inconclusive', 'not_run', 'skipped', 'timed_out', None):
                gate = self.passing()
                gate[name]['result'] = result
                self.assertEqual('>=2.1.0,<2.1.333', selected(gate, digest), (name, result))
            for key, value in (('version', '2.1.336'), ('executable_sha256', BASELINE[1]), ('launch_digest', 'e' * 64),
                               ('executable_path', '/usr/local/bin/claude'),
                               ('executable_path', f'{PRIVATE_PREFIX}claude-2.1.337/../../../../usr/local/bin/claude')):
                gate = self.passing()
                gate[name][key] = value
                self.assertFalse(admitted(gate, digest), (name, key, value))
        gate = self.passing()
        gate['live']['probes']['d'] = 'inconclusive'
        self.assertFalse(admitted(gate, digest))
        # G1: a launch change (a setting source again, or verbs back on) makes the record stale.
        for change in (mock.patch.object(child_launch, 'CLAUDE_NO_SETTING_SOURCES', 'project'),
                       mock.patch.object(bridge, 'CLAUDE_DISABLED_PLUGINS', bridge.CLAUDE_DISABLED_PLUGINS[:-1])):
            with change:
                from tests import s47c_launch
                from codex_agents.adapters import claude as adapter
                with mock.patch.object(adapter, 'CLAUDE_NO_SETTING_SOURCES', child_launch.CLAUDE_NO_SETTING_SOURCES):
                    changed = s47c_launch.launch('claude')['launch_digest']
                self.assertNotEqual(digest, changed)
                self.assertFalse(admitted(GATE, changed))
        self.assertEqual(digest, current_launch_digest())

    @requirements('S47D-4', why_not_scenario=WHY)
    def test_both_pin_formats_follow_the_recorded_gate(self):
        shipped = selected(GATE, current_launch_digest())
        self.assertEqual(shipped, CATALOGUE['provider_policy']['claude']['reviewed_client_range'])
        bounds = dict(version_constraints(shipped))
        minimum, maximum = ('.'.join(map(str, bounds[op])) for op in ('>=', '<'))
        versions = POLICY['providers']['claude']['client_versions']
        self.assertEqual((minimum, maximum), (versions['minimum'], versions['maximum_exclusive']))
        self.assertEqual({'minimum': minimum, 'maximum_exclusive': maximum}, routing.reviewed_client_versions('claude'))

    @requirements('S47D-4', why_not_scenario=WHY)
    def test_status_boundaries_follow_the_widened_range(self):
        shipped = CATALOGUE['provider_policy']['claude']['reviewed_client_range']
        self.assertEqual('>=2.1.0,<2.2.0', shipped)
        rows = {'2.0.99': OUTSIDE, '2.1.0': IN, '2.1.311': IN, '2.1.332': IN, '2.1.333': IN, '2.1.336': IN,
                '2.1.337': IN, '2.1.338': IN, '2.1.999': IN, '2.2.0': OUTSIDE, '3.0.0': OUTSIDE}
        for version, message in rows.items():
            with self.subTest(version=version):
                status = client_check.range_status(version, shipped)
                self.assertEqual(message, status['message'])
                self.assertEqual(message != OUTSIDE, version_reviewed(version, shipped))

    @requirements('S47D-4', why_not_scenario=WHY)
    def test_the_bridge_comment_states_what_stands_behind_each_build(self):
        source = (ORCHESTRATION_ROOT / 'codex_agents' / 'bridge.py').read_text()
        claude = ' '.join(source[source.index('# CI-4:'):source.index('CLAUDE_ALLOWED_BUILTIN_PLUGINS =')]
                          .replace('#', ' ').split())
        for needle in ('S47d', 'up to, but not including, 2.2.0', CANDIDATE[1], BASELINE[1], '2.1.337', '2.1.332',
                       'checked live', 'admitted, unverified', 'cc-plugin-verbs', 'ui_invalidate', '--setting-sources ""'):
            self.assertIn(needle, claude)


if __name__ == '__main__':
    unittest.main()
