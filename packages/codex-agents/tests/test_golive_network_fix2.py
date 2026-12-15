"""GL-CON-2 round 2: create-time proof and ownership across upgrades; fake engine only."""
import copy
import json
from pathlib import Path
import secrets
import stat
from unittest import mock

from tests.test_golive_network import ENGINE_TAMPERS, ProxyTrustCase, _set
from test_framework import requirements
from codex_agents import container_runtime as cr, run_network as rn


class ProxyFix2Tests(ProxyTrustCase):
    @requirements('GL-CON-2', 'U17C-R2-M1')
    def test_create_reply_naming_existing_foreign_container_has_no_effects(self):
        # An existing, differently named container has exactly the requested labels and configuration.
        self.ready()
        foreign = self.podman.containers.pop(self.networks.proxy_name)
        foreign['name'] = 'foreign-container'
        self.podman.containers[foreign['name']] = foreign
        for net in self.podman.networks.values():
            if self.networks.proxy_name in net['containers']:
                net['containers'][foreign['name']] = net['containers'].pop(self.networks.proxy_name)
        Path(self.networks.proxy_record).unlink()
        saved = copy.deepcopy(foreign)
        self.podman.create_reports = foreign['id']
        before = len(self.podman.calls)
        with mock.patch.object(self.networks, '_write_record', wraps=self.networks._write_record) as write:
            self.assert_refused(self.networks.ensure_proxy(), 'proxy_unavailable')
        self.assertEqual([], [c for c in self.podman.calls[before:] if c[0] in ('start', 'exec', 'rm')],
                         'a foreign create reply authorized container effects')
        write.assert_not_called()
        self.assertEqual(saved, self.podman.containers[foreign['name']])
        self.assertIsNone(self.record())

    @requirements('GL-CON-2', 'U17C-R2-M1')
    def test_create_fields_are_verified_before_record_or_start(self):
        changes = {**ENGINE_TAMPERS, 'wrong name': _set(('Name',), 'foreign'),
                   'wrong image': _set(('Config', 'Image'), 'foreign'),
                   'already running': _set(('State',), {'Status': 'running', 'Running': True})}
        for label, change in changes.items():
            with self.subTest(field=label):
                try:
                    self.podman.tamper = {'*': change}
                    before = len(self.podman.calls)
                    with mock.patch.object(self.networks, '_write_record', wraps=self.networks._write_record) as write:
                        self.assert_refused(self.networks.ensure_proxy(), 'proxy_unavailable')
                    self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('start', 'exec', 'rm')],
                                     'unverified create fields authorized container effects')
                    write.assert_not_called()
                    self.assertIsNone(self.record())
                finally:
                    self.podman.tamper = {}
                    self.podman.containers.clear()
                    self.podman.networks.clear()
                    Path(self.networks.proxy_record).unlink(missing_ok=True)

    def upgraded(self, change):
        upgraded = self.make()
        if change == 'source':
            upgraded.proxy_source += '\n# upgraded proxy source\n'
        elif change == 'image':
            upgraded.image = self.fake_recipe['output_image'] = 'python@sha256:' + 'b' * 64
            self.podman.images.add(upgraded.image)
        else:
            upgraded.max_record_bytes += 1024
        return upgraded

    @requirements('GL-CON-2', 'U17C-R2-M2', 'U17C-L3', 'U17C-ACC-C1')
    def test_upgrade_replaces_only_proven_owned_proxy_and_alerts(self):
        for change in ('source', 'image', 'arguments'):
            with self.subTest(upgrade=change):
                self.podman.containers.clear()
                self.podman.networks.clear()
                Path(self.networks.proxy_record).unlink(missing_ok=True)
                self.fake_recipe['output_image'] = self.networks.image
                network = self.prepared()
                old = self.proxy()['id']
                launches = self.networks.state_root / 'projects' / self.project / 'launches'
                launches.mkdir(mode=0o700, parents=True, exist_ok=True)
                upgraded = self.upgraded(change)
                before = len(self.podman.calls)
                self.assert_refused(upgraded.ensure_proxy(), 'proxy_unavailable')
                self.assertEqual(old, self.proxy()['id'])
                self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('rm', 'stop', 'exec', 'create')])
                # The run has ended: retain an unattached orphan network to exercise reconnection.
                self.podman(['network', 'disconnect', network.name, old], 1)
                before = len(self.podman.calls)
                creates = len(self.podman.commands('create'))
                with mock.patch.object(rn.logging.getLogger(rn.__name__), 'warning') as warning:
                    result = upgraded.ensure_proxy()
                self.assertIsInstance(result, rn.ProxyReady, result)
                self.assert_replaced_before_use(before, old, creates)
                self.assertFalse([c for c in self.podman.calls[before:] if c[0] == 'exec' and c[1] == old])
                self.assertIn(network.name, self.proxy()['networks'])
                self.assertEqual(['run:a'], [entry['run'] for entry in self.podman.policy['runs']])
                self.assertEqual(upgraded._proxy_arguments()[1], self.record()['digest'])
                warning.assert_called_once()
                alert = Path(upgraded.proxy_record).with_suffix('.alert')
                self.assertIn('Owner alert', alert.read_text())
                self.assertEqual(0o600, stat.S_IMODE(alert.stat().st_mode))
                # Without the record, even this otherwise matching stale proxy is unproven.
                Path(upgraded.proxy_record).unlink()
                upgraded.proxy_source += '\n# next upgrade\n'
                before = len(self.podman.calls)
                saved = copy.deepcopy(self.proxy())
                self.assert_refused(upgraded.ensure_proxy(), 'proxy_name_in_use')
                self.assertEqual(saved, self.proxy())
                self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('start', 'exec', 'rm', 'create')])
                self.podman.containers.clear()
                self.podman.networks.clear()

    @requirements('GL-CON-2', 'U17C-R2-M2')
    def test_release_run_cleans_stale_owned_proxy_network_without_exec(self):
        network = self.prepared()
        old = self.proxy()['id']
        upgraded = self.upgraded('source')
        before = len(self.podman.calls)
        result = upgraded.release_run('run:a')
        self.assertEqual('removed', result.outcome, result)
        self.assertNotIn(network.name, self.podman.networks)
        self.assertNotIn(network.name, self.proxy()['networks'])
        self.assertEqual(old, self.proxy()['id'])
        self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('exec', 'start', 'create', 'rm')])
        self.assertIn(('network', 'disconnect', network.name, old), self.podman.calls[before:])

    @requirements('GL-CON-2', 'U17C-R2-M2')
    def test_stop_proxy_cleans_stale_owned_proxy_and_preserves_unproven(self):
        self.prepared()
        upgraded = self.upgraded('arguments')
        path = Path(upgraded.proxy_record)
        raw = path.read_bytes()
        old = self.proxy()['id']
        # Ownership checks still cover record Id, digest, private mode and exact labels on all cleanup routes.
        for tamper in ('missing', 'id', 'digest', 'mode', 'labels'):
            with self.subTest(unproven=tamper):
                original_labels = dict(self.proxy()['labels'])
                if tamper == 'missing':
                    path.unlink()
                elif tamper == 'mode':
                    path.chmod(0o644)
                elif tamper == 'labels':
                    self.proxy()['labels'][rn.ROLE_LABEL] = 'foreign'
                else:
                    body = json.loads(raw)
                    body[tamper] = secrets.token_hex(32)
                    path.write_text(json.dumps(body))
                before = len(self.podman.calls)
                for result in (upgraded.ensure_proxy(), upgraded.release_run('run:a'), upgraded.stop_proxy()):
                    refusal = result if isinstance(result, cr.Refusal) else result.refusal
                    self.assert_refused(refusal, 'proxy_name_in_use')
                self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('start', 'exec', 'rm', 'create')
                                  or c[:2] in (('network', 'disconnect'), ('network', 'rm'))])
                self.assertEqual(old, self.proxy()['id'])
                path.write_bytes(raw)
                path.chmod(0o600)
                self.proxy()['labels'] = original_labels
        # Cleanup must not need the current command/profile to prove historical ownership.
        before = len(self.podman.calls)
        with mock.patch.object(upgraded, '_proxy_arguments', side_effect=ValueError('unavailable current profile')):
            result = upgraded.stop_proxy()
        self.assertEqual('removed', result.outcome, result)
        self.assertNotIn(upgraded.proxy_name, self.podman.containers)
        self.assertNotIn(upgraded.egress_name, self.podman.networks)
        self.assertIsNone(self.record())
        self.assertIn(('rm', '--force', '--time=0', old), self.podman.calls[before:])
        self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('exec', 'start', 'create')])
