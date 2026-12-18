"""U17f Stage C: selected-login refusal and precise bridge failure attribution."""
from dataclasses import replace
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import bridge, result_scrubbing as rs
from codex_agents.adapters.claude import ClaudeAdapter
from tests import test_golive_results as results
from tests.login_identity_support import PLACEHOLDER

TOKEN = 'stage-c-bound-login-secret-123456789'


@requirements('GL-CON-5', why_not_scenario='Real admission, fake engine launch, selected login files and feed; no live provider.')
class SelectionTests(unittest.TestCase):
    setUp = results.ContainedResultsTests.setUp
    admit = results.ContainedResultsTests.admit
    ticket = results.ContainedResultsTests.ticket

    def test_c2_missing_admission_and_binding_refuses_config_fallback(self):
        (self.store.login('claude', 'reader').path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        for bridge_id in (self.bridge_id, None, 'brg_' + 'f' * 48):
            with self.subTest(bridge_id=bridge_id), self.assertRaisesRegex(ValueError, rs.REFUSAL):
                scrub = self.launcher.result_scrubber('claude', bridge_id)
                scrub.feed({'text': TOKEN})

    def test_c2_generic_helper_gets_no_login_and_never_borrows_one(self):
        # D1259: C2 must not refuse generic contained helpers, which never have a provider login.
        (self.store.login('claude', 'reader').path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        for bridge_id in (None, 'brg_' + 'f' * 48):
            with self.subTest(bridge_id=bridge_id):
                try:
                    scrub = self.launcher.result_scrubber(None, bridge_id)
                except ValueError as exc:
                    self.fail(f'generic helper without a login must be accepted: {exc}')
                self.assertEqual((), scrub._folders)
                # No login is read, so the configured login's token is not a known secret here.
                self.assertEqual([{'text': TOKEN}], scrub.feed({'text': TOKEN}) + scrub.finish())
        entry = self.journal.container_entry(self.bridge_id)
        self.launcher.admit_dispatch(entry['run_handle'], 'claude', PLACEHOLDER)
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            self.launcher.result_scrubber(None, self.bridge_id)

    def test_c2_post_launch_bound_login_survives_config_change(self):
        (self.store.login('claude', 'reader').path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        self.store.login('claude', 'other')
        entry = self.journal.container_entry(self.bridge_id)
        self.launcher.admit_dispatch(entry['run_handle'], 'claude', PLACEHOLDER)
        started = self.launcher.start_dispatch(self.bridge_id, ClaudeAdapter(), {'prompt': 'fixture'},
            workspace=self.workspace, run_tag='a' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000)
        self.assertNotIn(entry['run_handle'], self.launcher._admissions)
        self.assertIn(started.token, self.launcher._bound)
        self.launcher.config = replace(self.launcher.config, login_names=(('claude', 'other'),))
        scrub = self.launcher.result_scrubber('claude', self.bridge_id)
        output = scrub.feed({'text': TOKEN}) + scrub.finish()
        self.assertEqual([{'text': '[removed]'}], output)
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            self.launcher.result_scrubber('codex', self.bridge_id)


@requirements('GL-CON-5', why_not_scenario='Actual bridge run_child parses an OS pipe and calls real scrubber; engine and custody are synthetic.')
class BridgeRefusalTests(unittest.TestCase):
    setUp = results.ContainedResultsTests.setUp
    admit = results.ContainedResultsTests.admit
    ticket = results.ContainedResultsTests.ticket

    def run_lines(self, payload, callback=None, finish_refusal=False):
        from tests.test_bridge import init_frame
        payload = json.dumps(init_frame(tools=['Read', 'Glob', 'Grep'])).encode() + b'\n' + payload
        (self.store.login('claude', 'reader').path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        registry, ticket = self.ticket()
        ticket.prepare_container(ClaudeAdapter(), {'prompt': 'fixture'}, Path(self.workspace))
        entry = self.journal.container_entry(self.bridge_id)
        self.launcher.admit_dispatch(entry['run_handle'], 'claude', PLACEHOLDER)
        observed = []
        def create(entry, argv, options):
            read, write = os.pipe()
            os.write(write, payload)
            os.close(write)
            return SimpleNamespace(pid=99999999, stdout=os.fdopen(read, 'rb'), stdin=None, returncode=0)
        tree = mock.Mock(identified=True, root_birth=1)
        tree.identify.return_value = True
        tree.root_exited.return_value = True
        def get_tree(ticket, process):
            tree.run_tag = registry._entry(ticket).tree.run_tag
            return tree
        def receive(frame):
            if frame.get('type') == 'system' and frame.get('subtype') == 'init':
                return
            observed.append(frame)
            if callback:
                callback(frame)
        with mock.patch.object(registry, '_create', side_effect=create), \
                mock.patch.object(registry, 'tree', side_effect=get_tree), \
                mock.patch.object(registry, 'watchdog_container', return_value=None), \
                mock.patch.object(registry, 'watchdog_marker', return_value=None), \
                mock.patch.object(registry, 'bind'), mock.patch.object(registry, 'watched'), \
                mock.patch.object(registry, 'finish'), \
                mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, 'process_table', return_value={}), \
                mock.patch.object(bridge, '_stop_child'), \
                mock.patch.object(bridge, '_WatchdogOwner') as watchdog:
            watchdog.return_value.reap.return_value = True
            # Rotate the credential file after feed: finish must attribute its
            # own refresh failure, without swallowing a consumer's ValueError.
            if finish_refusal:
                def rotate(frame):
                    (self.store.login('claude', 'reader').path / 'auth.json').write_text('{')
                callback = rotate
            outcome = bridge.run_child(['fake-engine'], environment={}, cwd=Path(self.workspace),
                deadline_seconds=5, on_frame=receive, _execution=ticket)
        return outcome, observed

    def test_c3_scrubber_feed_refusal_is_plain_launch_failure(self):
        outcome, observed = self.run_lines(json.dumps({'text': 'z' * 200, 'id': TOKEN}).encode() + b'\n')
        self.assertEqual('launch_failed', outcome['abort'])
        self.assertIn('credential', outcome['launch_refusal'].lower())
        self.assertEqual([], observed)

    def test_c3_scrubber_finish_refusal_is_plain_launch_failure(self):
        outcome, observed = self.run_lines(b'{"text":"plain."}\n', finish_refusal=True)
        self.assertEqual('launch_failed', outcome['abort'])
        self.assertIn('credential', outcome['launch_refusal'].lower())
        self.assertEqual([{'text': 'plain.'}], observed)

    def test_c3_malformed_line_keeps_unparseable_stream(self):
        outcome, observed = self.run_lines(b'not json private material\n')
        self.assertEqual('unparseable_stream', outcome['abort'])
        self.assertNotIn('launch_refusal', outcome)
        self.assertEqual([], observed)
        self.assertNotIn('private', json.dumps(outcome))

    def test_c3_callback_abort_keeps_unparseable_stream(self):
        def refuse(frame):
            raise bridge._Abort('unparseable_stream')
        outcome, _ = self.run_lines(b'{"text":"plain."}\n', callback=refuse)
        self.assertEqual('unparseable_stream', outcome['abort'])
        self.assertNotIn('launch_refusal', outcome)

    def test_c3_finish_consumer_error_is_not_a_scrubber_refusal(self):
        def refuse(frame):
            raise ValueError('consumer failure')
        with self.assertRaisesRegex(ValueError, 'consumer failure'):
            self.run_lines(json.dumps({'text': TOKEN[:5]}).encode() + b'\n', callback=refuse)
