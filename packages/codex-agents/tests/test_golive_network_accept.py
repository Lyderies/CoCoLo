"""U17c acceptance corrections: defer upgrades, explain cleanup, and describe routine updates."""
import copy
from pathlib import Path
import stat
from unittest import mock

from tests.test_golive_network import ProxyTrustCase, _set
from test_framework import requirements
from codex_agents import container_runtime as cr, run_network as rn


class ProxyAcceptanceTests(ProxyTrustCase):
    def setUp(self):
        super().setUp()
        self.launches = self.networks.state_root / 'projects' / self.project / 'launches'
        self.networks.state_root.mkdir(mode=0o700, exist_ok=True)
        self.launches.mkdir(mode=0o700, parents=True)

    def upgrade(self):
        upgraded = self.make()
        upgraded.proxy_source += '\n# acceptance upgrade\n'
        return upgraded

    def assert_preserved(self, upgraded):
        saved = copy.deepcopy((self.podman.containers, self.podman.networks, self.podman.policy))
        record = Path(upgraded.proxy_record).read_bytes()
        before = len(self.podman.calls)
        result = upgraded.ensure_proxy()
        self.assert_refused(result, 'proxy_unavailable')
        self.assertIn('the proxy is in use by a running task; the update finishes when that task ends', result.message)
        self.assertEqual(saved, (self.podman.containers, self.podman.networks, self.podman.policy))
        self.assertEqual(record, Path(upgraded.proxy_record).read_bytes())
        self.assertFalse(Path(upgraded.proxy_record).with_suffix('.alert').exists())
        self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('rm', 'stop', 'start', 'exec', 'create')
                          or c[:2] in (('network', 'create'), ('network', 'rm'),
                                      ('network', 'connect'), ('network', 'disconnect'))])

    @requirements('GL-CON-2', 'U17C-ACC-C1')
    def test_upgrade_waits_for_attached_run_then_replaces(self):
        self.prepared()
        upgraded = self.upgrade()
        self.assert_preserved(upgraded)
        old = self.proxy()['id']
        self.assertEqual('removed', upgraded.release_run('run:a').outcome)
        before, creates = len(self.podman.calls), len(self.podman.commands('create'))
        self.assertIsInstance(upgraded.ensure_proxy(), rn.ProxyReady)
        self.assert_replaced_before_use(before, old, creates)

    @requirements('GL-CON-2', 'U17C-ACC-C1')
    def test_upgrade_waits_for_project_launch_record_without_network(self):
        self.ready()
        entry = self.launches / ('lnc_' + 'a' * 32 + '.json')
        # Every token counts, including unreadable records and launch intents before network attachment.
        entry.write_text('unreadable record')
        upgraded = self.upgrade()
        self.assert_preserved(upgraded)
        entry.unlink()
        other = self.networks.state_root / 'projects' / 'other' / 'launches'
        other.mkdir(mode=0o700, parents=True)
        (other / ('lnc_' + 'b' * 32 + '.json')).write_text('{}')
        self.assertIsInstance(upgraded.ensure_proxy(), rn.ProxyReady)

    @requirements('GL-CON-2', 'U17C-ACC-C1')
    def test_upgrade_refuses_uncertain_liveness(self):
        self.ready()
        upgraded = self.upgrade()
        old = self.proxy()['id']
        saved = copy.deepcopy((self.podman.containers, self.podman.networks, self.podman.policy))
        record = Path(upgraded.proxy_record).read_bytes()

        def restore():
            self.podman.containers, self.podman.networks, self.podman.policy = copy.deepcopy(saved)
            Path(upgraded.proxy_record).write_bytes(record)
            Path(upgraded.proxy_record).with_suffix('.alert').unlink(missing_ok=True)

        for value in (None, {}, {'Networks': None}, {'Networks': {'unknown': None}}):
            with self.subTest(network_settings=value):
                restore()
                self.podman.tamper = {old: _set(('NetworkSettings',), value)}
                self.assert_preserved(upgraded)
        self.podman.tamper = {}
        for mode in (0o755, None):
            with self.subTest(journal_mode=mode):
                restore()
                if mode is None:
                    self.launches.rmdir()
                else:
                    self.launches.chmod(mode)
                self.assert_preserved(upgraded)

    @requirements('GL-CON-2', 'U17C-ACC-C2')
    def test_failed_create_readback_names_owner_cleanup_step(self):
        self.podman.tamper = {'*': _set(('HostConfig', 'Init'), False)}
        for attempt in range(2):
            with self.subTest(attempt=attempt):
                result = self.networks.ensure_proxy()
                self.assertIsInstance(result, cr.Refusal)
                self.assertIn(self.networks.proxy_name, result.message)
                self.assertIn(f'podman rm {self.networks.proxy_name}', result.message)
                self.assertIn('owner', result.message.lower())
                self.assertEqual('created', self.proxy()['status'])
                self.assertIsNone(self.record())
                self.assertFalse([c for c in self.podman.calls if c[0] in ('start', 'exec', 'rm', 'stop')])
        with mock.patch.object(self.podman, 'machine', 'cocolo-test', create=True):
            result = self.networks.ensure_proxy()
        self.assertIn(f'podman --connection cocolo-test rm {self.networks.proxy_name}', result.message)

    @requirements('GL-CON-2', 'U17C-ACC-C2')
    def test_unreadable_create_inspect_names_owner_cleanup_step(self):
        with mock.patch.object(self.networks, '_inspect_container', side_effect=[
                None, rn._Refused(cr.Refusal('podman_failed', 'inspect could not be read'))]):
            result = self.networks.ensure_proxy()
        self.assert_refused(result, 'proxy_unavailable')
        self.assertIn(f'podman rm {self.networks.proxy_name}', result.message)
        self.assertIsNone(self.record())
        self.assertEqual('created', self.proxy()['status'])
        self.assertFalse([c for c in self.podman.calls if c[0] in ('start', 'exec', 'rm', 'stop')])

    @requirements('GL-CON-2', 'U17C-ACC-C3')
    def test_upgrade_alert_describes_routine_cocolo_update(self):
        self.ready()
        upgraded = self.upgrade()
        with mock.patch.object(rn.logging.getLogger(rn.__name__), 'warning') as warning:
            self.assertIsInstance(upgraded.ensure_proxy(), rn.ProxyReady)
        alert = Path(upgraded.proxy_record).with_suffix('.alert')
        text = alert.read_text()
        self.assertIn('routine replacement after a CoCoLo update', text)
        self.assertNotIn('failed its read-back', text)
        self.assertNotIn('Inspect the private proxy state', text)
        self.assertEqual(0o600, stat.S_IMODE(alert.stat().st_mode))
        warning.assert_called_once_with(text.strip())
