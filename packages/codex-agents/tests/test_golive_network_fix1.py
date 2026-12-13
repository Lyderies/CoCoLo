"""GL-CON-2 fix round 1: hostile read-back, ownership, identity and concurrent lifecycle operations."""
from __future__ import annotations

import copy
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat

from tests.test_golive_network import ProxyTrustCase, _set
from test_framework import requirements
from codex_agents import container_runtime as cr, run_network as rn


class ProxyFixTests(ProxyTrustCase):
    @requirements('GL-CON-2', 'U17C-M1')
    def test_all_container_effects_use_verified_ids(self):
        self.prepared()
        old = self.proxy()['id']
        self.networks.release_run('run:a')
        self.networks.stop_proxy()
        effects = [c for c in self.podman.calls if c[0] in ('exec', 'start', 'rm') or
                   c[:2] in (('network', 'connect'), ('network', 'disconnect'))]
        self.assertTrue(effects)
        for call in effects:
            with self.subTest(operation=call[:2]):
                self.assertEqual(old, call[1] if call[0] == 'exec' else call[-1])

    @requirements('GL-CON-2', 'U17C-M1')
    def test_name_rebound_after_inspection_is_never_used(self):
        self.ready()
        old = self.proxy()['id']
        original = self.podman
        swapped = False
        def runner(args, timeout):
            nonlocal swapped
            result = original(args, timeout)
            if args[:2] == ['container', 'inspect'] and not swapped:
                swapped = True
                owned = original.containers.pop(self.networks.proxy_name)
                original.containers['renamed-owned'] = owned
                original.add_container(self.networks.proxy_name, owned['labels'], args=owned['args'])
            return result
        self.networks.runner = runner
        before = len(original.calls)
        self.networks.ensure_proxy()
        effects = [c for c in original.calls[before:] if c[0] in ('exec', 'start', 'rm')]
        self.assertTrue(effects)
        self.assertTrue(all((c[1] if c[0] == 'exec' else c[-1]) == old for c in effects),
                        'an operation targeted the rebound name')

    @requirements('GL-CON-2', 'U17C-M1', 'U17C-M4')
    def test_release_never_executes_a_proxy_without_hardened_readback(self):
        self.prepared()
        self.podman.tamper = {'*': _set(('HostConfig', 'Privileged'), True)}
        before = len(self.podman.calls)
        self.make().release_run('run:a')
        self.assertFalse([c for c in self.podman.calls[before:] if c[0] == 'exec'],
                         'release executed policy in a proxy that failed hardened read-back')

    @requirements('GL-CON-2', 'U17C-M2')
    def test_competing_create_failure_never_removes_the_winner(self):
        original = self.podman
        def runner(args, timeout):
            if args[0] == 'create':
                original.add_container(self.networks.proxy_name, {rn.PROXY_LABEL: self.project})
                return cr.PodmanResult(125, '', 'name already in use')
            return original(args, timeout)
        self.networks.runner = runner
        self.assertIsInstance(self.networks.ensure_proxy(), cr.Refusal)
        self.assertIn(self.networks.proxy_name, original.containers, 'the competing container was removed')
        self.assertFalse(original.commands('rm'))

    @requirements('GL-CON-2', 'U17C-M2', 'U17C-L4')
    def test_every_record_tamper_refuses_and_preserves_container(self):
        self.ready()
        path = Path(self.networks.proxy_record)
        raw = path.read_bytes()
        old = self.proxy()['id']
        original = copy.deepcopy(self.proxy())
        def rewrite(**values):
            body = json.loads(raw)
            body.update(values)
            path.write_text(json.dumps(body))
        def relink():
            copy_path = Path(self.root) / 'record-copy'
            copy_path.write_bytes(raw)
            copy_path.chmod(0o600)
            path.unlink()
            path.symlink_to(copy_path)
        changes = {
            'id': lambda: rewrite(id=secrets.token_hex(32)), 'digest': lambda: rewrite(digest='0' * 64),
            'project': lambda: rewrite(project='other'), 'name': lambda: rewrite(name='other'),
            'version': lambda: rewrite(version=2), 'mode': lambda: path.chmod(0o644), 'symlink': relink,
            'hardlink': lambda: os.link(path, Path(self.root) / 'hardlink'),
            'directory mode': lambda: path.parent.chmod(0o755),
            'malformed': lambda: path.write_text('{broken'),
            'oversized': lambda: path.write_text(' ' * 70000 + '{}'), 'removed': path.unlink,
        }
        for label, change in changes.items():
            with self.subTest(record=label):
                try:
                    change()
                    before = len(self.podman.calls)
                    result = self.networks.ensure_proxy()
                    self.assertIsInstance(result, cr.Refusal, 'unsafe record was adopted or replaced')
                    self.assertIn(self.networks.proxy_name, self.podman.containers, 'ownership failure removed container')
                    self.assertEqual(old, self.proxy()['id'])
                    self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('rm', 'start', 'exec', 'create')])
                finally:
                    path.parent.chmod(0o700)
                    if path.is_symlink() or path.exists():
                        path.unlink()
                    path.write_bytes(raw)
                    path.chmod(0o600)
                    self.podman.containers[self.networks.proxy_name] = copy.deepcopy(original)

    @requirements('GL-CON-2', 'U17C-M2')
    def test_stop_and_reuse_leave_lookalike_alone(self):
        self.ready()
        self.proxy()['id'] = secrets.token_hex(32)
        foreign = self.proxy()['id']
        for operation in (self.networks.ensure_proxy, self.networks.stop_proxy):
            with self.subTest(operation=operation.__name__):
                before = len(self.podman.calls)
                result = operation()
                refusal = result if isinstance(result, cr.Refusal) else getattr(result, 'refusal', None)
                self.assertIsInstance(refusal, cr.Refusal)
                self.assertEqual(foreign, self.proxy()['id'])
                self.assertFalse([c for c in self.podman.calls[before:] if c[0] in ('rm', 'exec', 'create')])

    @requirements('GL-CON-2', 'U17C-M3')
    def test_security_options_and_capdrop_are_exact(self):
        self.ready()
        view = self.podman._inspect_view(self.proxy())
        _, digest = self.networks._proxy_arguments()
        for field, value in [('SecurityOpt', ['no-new-privileges', 'label=disable']),
                             ('SecurityOpt', ['no-new-privileges', 'unmask=ALL']),
                             ('SecurityOpt', ['no-new-privileges', 'seccomp=unconfined']),
                             ('CapDrop', []), ('CapDrop', None)]:
            with self.subTest(field=field, value=value):
                row = copy.deepcopy(view)
                row['HostConfig'][field] = value
                self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']),
                                'unsafe security settings passed read-back')

    @requirements('GL-CON-2', 'U17C-M4')
    def test_missing_fields_namespace_and_tmpfs_drift_refuse(self):
        self.ready()
        view = self.podman._inspect_view(self.proxy())
        _, digest = self.networks._proxy_arguments()
        for group in (None, 'HostConfig', 'Config', 'State', 'NetworkSettings'):
            for field in (view if group is None else view[group]):
                if (group, field) == ('HostConfig', 'CgroupnsMode'):
                    # D1659: Podman 6.1 omits CgroupnsMode for the default private cgroup namespace; an absent key is
                    # accepted and every explicit non-private value is still refused (Podman61ReadBackTests).
                    continue
                with self.subTest(missing=(group, field)):
                    row = copy.deepcopy(view)
                    del (row if group is None else row[group])[field]
                    self.assertTrue(self.networks._proxy_problems(row, digest, view['Id']),
                                    f'missing {group}.{field} passed read-back')
        for field in ('NetworkMode', 'PidMode', 'IpcMode', 'UTSMode', 'UsernsMode', 'CgroupnsMode'):
            for value in (None, '', 'host', 'surprise', 'container:foreign', 'ns:/foreign'):
                if field == 'UsernsMode' and value == '':
                    continue
                with self.subTest(namespace=field, value=value):
                    row = copy.deepcopy(view)
                    row['HostConfig'][field] = value
                    self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))
        for value in ({'/tmp': f'size={rn.PROXY_TMPFS_BYTES},exec'},
                      {'/tmp': view['HostConfig']['Tmpfs']['/tmp'], '/extra': 'rw'},
                      {'/tmp': view['HostConfig']['Tmpfs']['/tmp'] + ',size=999'}):
            with self.subTest(tmpfs=value):
                row = copy.deepcopy(view)
                row['HostConfig']['Tmpfs'] = value
                self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))

        for field in view['Mounts'][0]:
            with self.subTest(missing_mount_field=field):
                row = copy.deepcopy(view)
                del row['Mounts'][0][field]
                self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))
        with self.subTest(missing_network_address=True):
            row = copy.deepcopy(view)
            row['NetworkSettings']['Networks'][self.networks.egress_name] = {}
            self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))

    @requirements('GL-CON-2', 'U17C-L1')
    def test_malformed_engine_shapes_refuse_without_exceptions(self):
        self.ready()
        for path in [('Config',), ('Config', 'Labels'), ('NetworkSettings',),
                     ('NetworkSettings', 'Networks'), ('State',), ('HostConfig',)]:
            for value in (['malformed'], 'malformed', 42):
                with self.subTest(path=path, value=value):
                    self.podman.tamper = {'*': _set(path, value)}
                    try:
                        result = self.networks.ensure_proxy()
                    except Exception as error:
                        self.fail(f'malformed engine shape raised {type(error).__name__}')
                    self.assertIsInstance(result, cr.Refusal)
                    self.podman.tamper = {}
                    if self.record() is None:
                        # M1 round 2 leaves a rejected pre-start create unproven; reset only the fake fixture.
                        self.podman.containers.pop(self.networks.proxy_name, None)
                        for net in self.podman.networks.values():
                            net['containers'].pop(self.networks.proxy_name, None)
                    if self.networks.proxy_name not in self.podman.containers:
                        self.ready()

        self.podman.tamper = {}
        network = self.prepared()
        original = self.podman
        for change in (lambda row: row.update(labels=['bad']),
                       lambda row: row['labels'].update({rn.PROVIDER_LABEL: []}),
                       lambda row: row.update(subnets=42)):
            with self.subTest(network_shape=change):
                def runner(args, timeout):
                    result = original(args, timeout)
                    if args[:2] == ['network', 'ls']:
                        rows = json.loads(result.stdout)
                        for row in rows:
                            if row['name'] == network.name:
                                change(row)
                        return cr.PodmanResult(0, json.dumps(rows), '')
                    return result
                self.networks.runner = runner
                try:
                    result = self.networks.ensure_proxy()
                except Exception as error:
                    self.fail(f'malformed network shape raised {type(error).__name__}')
                self.assertIsInstance(result, cr.Refusal)

    @requirements('GL-CON-2', 'U17C-L2')
    def test_proxy_lifecycle_respects_another_process_lock(self):
        self.prepared()
        path = Path(self.networks.proxy_record).with_suffix('.lock')
        with path.open('a+b') as stream:
            path.chmod(0o600)
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for operation in (lambda n: n.ensure_proxy(), lambda n: n.prepare_run('run:b', 'codex'),
                              lambda n: n.release_run('run:a'), lambda n: n.stop_proxy()):
                with self.subTest(operation=operation):
                    before = len(self.podman.calls)
                    result = operation(self.make())
                    refusal = result if isinstance(result, cr.Refusal) else getattr(result, 'refusal', None)
                    self.assertIsInstance(refusal, cr.Refusal, 'another process entered proxy lifecycle')
                    self.assertEqual(before, len(self.podman.calls), 'engine called without owning lock')
        self.ready()

    @requirements('GL-CON-2', 'U17C-L3')
    def test_failed_readback_records_and_surfaces_owner_alert(self):
        self.ready()
        old = self.proxy()['id']
        self.podman.tamper = {old: _set(('HostConfig', 'Memory'), 1)}
        with self.assertLogs(rn.__name__, level='WARNING') as caught:
            self.ready()
        self.assertTrue(any('read-back' in line and 'owner' in line.lower() for line in caught.output))
        path = Path(self.networks.proxy_record).with_suffix('.alert')
        self.assertTrue(path.is_file(), 'replacement erased persistent owner alert')
        self.assertIn('read-back', path.read_text())
        self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))
        self.ready()
        self.assertTrue(path.is_file(), 'normal reuse erased owner alert')

    @requirements('GL-CON-2', 'U17C-M2')
    def test_failed_create_id_readback_leaves_unproven_container_alone(self):
        self.podman.create_reports = secrets.token_hex(32)
        result = self.networks.ensure_proxy()
        self.assertIsInstance(result, cr.Refusal)
        self.assertIn(self.networks.proxy_name, self.podman.containers)
        self.assertFalse(self.podman.commands('rm'))
        self.assertFalse(self.podman.commands('start'))


FIXTURE = Path(__file__).with_name('fixtures') / 'podman61-proxy-created.json'


class Podman61ReadBackTests(ProxyTrustCase):
    """D1659 (GL-CON-2): the read-back accepts exactly the shape real Podman 6.1.0/6.1.4 reports for the reviewed proxy
    (captured in fixtures/podman61-proxy-created.json) and refuses each change that would weaken it."""

    def observed(self):
        return json.loads(FIXTURE.read_text())['observed']

    def created_view(self, **host):
        """The fake's proxy view with the real created-not-started fields laid over it (State, caps, host, network)."""
        self.ready()
        view = copy.deepcopy(self.podman._inspect_view(self.proxy()))
        real = self.observed()
        view['State'] = {'Status': 'created', 'Running': False}
        view['EffectiveCaps'], view['BoundingCaps'] = real['EffectiveCaps'], real['BoundingCaps']
        for name in ('CapAdd', 'CapDrop', 'SecurityOpt', 'Tmpfs', 'UsernsMode', 'Privileged'):
            view['HostConfig'][name] = copy.deepcopy(real['HostConfig'][name])
        view['HostConfig'].pop('CgroupnsMode')  # Podman 6.1 does not report it
        net, = real['NetworkSettings']['Networks'].values()
        view['NetworkSettings']['Networks'] = {self.networks.egress_name: copy.deepcopy(net)}
        view['HostConfig'].update(host)
        return view

    def profile(self):
        return self.observed()['HostConfig']['SecurityOpt'][1].split('=', 1)[1]

    def problems(self, view, **options):
        _, digest = self.networks._proxy_arguments()
        options.setdefault('profile', self.profile())
        return self.networks._proxy_problems(view, digest, view['Id'], **options)

    def started_view(self):
        view = self.created_view()
        view['State'] = {'Status': 'running', 'Running': True}
        view['EffectiveCaps'], view['BoundingCaps'] = [], []
        view['HostConfig']['SecurityOpt'] = [
            'no-new-privileges',
            f'seccomp={self.networks.state_root}/container-profiles/start-8ziae1j9/seccomp.json']
        net, = view['NetworkSettings']['Networks'].values()
        net['IPAddress'] = '10.89.1.2'
        return view

    @requirements('GL-CON-2')
    def test_the_real_podman_61_created_proxy_reads_back_clean(self):
        self.assertEqual([], self.problems(self.created_view(), before_start=True))

    @requirements('GL-CON-2')
    def test_the_real_podman_61_started_proxy_reads_back_clean_by_the_private_profile_folder(self):
        self.assertEqual([], self.problems(self.started_view(), profile=None))

    @requirements('GL-CON-2')
    def test_a_capdrop_listing_every_default_capability_or_more_means_all_dropped(self):
        extra = self.observed()['HostConfig']['CapDrop'] + ['CAP_NET_RAW']
        self.assertEqual([], self.problems(self.created_view(CapDrop=extra), before_start=True))
        self.assertEqual(11, len(rn.PODMAN_DEFAULT_CAPABILITIES))
        self.assertEqual(set(self.observed()['HostConfig']['CapDrop']), set(rn.PODMAN_DEFAULT_CAPABILITIES))

    @requirements('GL-CON-2')
    def test_real_shape_refusals_keep_their_security_meaning(self):
        dropped = self.observed()['HostConfig']['CapDrop']
        seccomp = self.observed()['HostConfig']['SecurityOpt'][1]
        cases = {
            'capability added': dict(CapAdd=['CAP_NET_RAW']),
            'privileged': dict(Privileged=True),
            'default capability missing from CapDrop': dict(CapDrop=[c for c in dropped if c != 'CAP_SETUID']),
            'CapDrop emptied': dict(CapDrop=[]),
            'CapDrop is junk': dict(CapDrop=['ALL', 7]),
            'extra security option': dict(SecurityOpt=['no-new-privileges', seccomp, 'label=disable']),
            'other seccomp path': dict(SecurityOpt=['no-new-privileges', 'seccomp=/etc/other/seccomp.json']),
            'seccomp unconfined': dict(SecurityOpt=['no-new-privileges', 'seccomp=unconfined']),
            'seccomp missing': dict(SecurityOpt=['no-new-privileges']),
            'no-new-privileges missing': dict(SecurityOpt=[seccomp, 'label=disable']),
            'two seccomp options': dict(SecurityOpt=[seccomp, seccomp]),
            'host user namespace': dict(UsernsMode='host'),
            'foreign user namespace': dict(UsernsMode='ns:/proc/1/ns/user'),
            'host cgroup namespace': dict(CgroupnsMode='host'),
            'null cgroup namespace': dict(CgroupnsMode=None),
            'tmpfs read-only': dict(Tmpfs={'/tmp': 'size=16777216,ro,rprivate,nosuid,nodev,tmpcopyup'}),
            'tmpfs executable': dict(Tmpfs={'/tmp': 'size=16777216,rprivate,nosuid,tmpcopyup'}),
            'tmpfs resized': dict(Tmpfs={'/tmp': 'size=999,rprivate,nosuid,nodev,tmpcopyup'}),
            'tmpfs duplicated option': dict(Tmpfs={'/tmp': 'size=16777216,rw,rw,rprivate,nosuid,nodev,tmpcopyup'}),
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.assertTrue(self.problems(self.created_view(**change), before_start=True), label)

    @requirements('GL-CON-2')
    def test_tmpfs_options_may_be_a_list_or_carry_rw_explicitly(self):
        for value in ('size=16777216,rw,rprivate,nosuid,nodev,tmpcopyup',
                      ['size=16777216', 'rprivate', 'nosuid', 'nodev', 'tmpcopyup']):
            with self.subTest(value=value):
                self.assertEqual([], self.problems(self.created_view(Tmpfs={'/tmp': value}), before_start=True))

    @requirements('GL-CON-2')
    def test_unreported_capability_sets_mean_none_held_in_both_states_but_held_ones_refuse(self):
        view = self.created_view()
        self.assertTrue(self.problems(view), 'a created proxy read as started passed')  # state (not the null caps)
        running = self.started_view()
        for name in ('EffectiveCaps', 'BoundingCaps'):
            for value in (None, ['CAP_CHOWN'], 'none'):
                with self.subTest(name=name, value=value):
                    after = copy.deepcopy(running)
                    after[name] = value
                    if value is None:  # D1665: real Podman 6.1 reports null for a running proxy too
                        self.assertEqual([], self.problems(after, profile=None))
                    else:
                        self.assertTrue(self.problems(after, profile=None), 'a started proxy with held caps passed')
                    before = self.created_view()
                    before[name] = value
                    if value is None:
                        self.assertEqual([], self.problems(before, before_start=True))
                    else:
                        self.assertTrue(self.problems(before, before_start=True))
            with self.subTest(name=name, value='absent'):
                after = copy.deepcopy(running)
                del after[name]
                self.assertTrue(self.problems(after, profile=None))

    @requirements('GL-CON-2')
    def test_d1665_the_real_running_podman_61_proxy_reports_null_caps_and_reads_back_clean(self):
        """D1665 (d1664-raw.txt): a RUNNING proxy on Podman 6.1 reports EffectiveCaps and BoundingCaps as null (key present),
        Privileged false, CapAdd [] and every default capability in CapDrop. null or [] means nothing is held, in both states."""
        running = self.started_view()
        running['EffectiveCaps'], running['BoundingCaps'] = None, None
        self.assertEqual([], self.problems(running, profile=None))
        for held in (None, []):
            for name in ('EffectiveCaps', 'BoundingCaps'):
                with self.subTest(name=name, held=held):
                    one = copy.deepcopy(running)
                    one[name] = held
                    self.assertEqual([], self.problems(one, profile=None))

    @requirements('GL-CON-2')
    def test_d1665_a_started_proxy_that_holds_or_hides_capabilities_is_still_refused(self):
        running = self.started_view()
        running['EffectiveCaps'], running['BoundingCaps'] = None, None
        for name in ('EffectiveCaps', 'BoundingCaps'):
            for value in (['CAP_CHOWN'], ['CAP_NET_RAW'], 'none', 0, {}):
                with self.subTest(name=name, value=value):
                    after = copy.deepcopy(running)
                    after[name] = value
                    self.assertTrue(self.problems(after, profile=None), 'a started proxy holding capabilities passed')
            with self.subTest(name=name, value='missing key'):
                after = copy.deepcopy(running)
                del after[name]
                self.assertTrue(self.problems(after, profile=None), 'a started proxy without the key passed')
        for change in (dict(Privileged=True), dict(CapAdd=['CAP_NET_RAW']), dict(CapDrop=[])):
            with self.subTest(change=change):
                after = copy.deepcopy(running)
                after['HostConfig'].update(change)
                self.assertTrue(self.problems(after, profile=None))

    @requirements('GL-CON-2')
    def test_an_empty_address_is_allowed_only_before_start_and_the_egress_network_is_always_required(self):
        running = self.started_view()
        net, = running['NetworkSettings']['Networks'].values()
        net['IPAddress'] = ''
        self.assertTrue(self.problems(running, profile=None), 'a started proxy without an address passed')
        for address in ('not-an-ip', None, 7):
            with self.subTest(address=address):
                view = self.created_view()
                next(iter(view['NetworkSettings']['Networks'].values()))['IPAddress'] = address
                self.assertTrue(self.problems(view, before_start=True))
        view = self.created_view()
        view['NetworkSettings']['Networks'] = {'podman': {'IPAddress': ''}}
        self.assertTrue(self.problems(view, before_start=True), 'the egress network was not joined')

    @requirements('GL-CON-2')
    def test_the_private_profile_folder_rule_refuses_look_alike_paths(self):
        folder = f'{self.networks.state_root}/container-profiles'
        for path in (f'{folder}/start-ab/other.json', f'{folder}/../start-ab/seccomp.json',
                     f'{folder}/x/seccomp.json', f'{self.root}/elsewhere/container-profiles/start-ab/seccomp.json',
                     '/usr/share/containers/seccomp.json'):
            with self.subTest(path=path):
                view = self.started_view()
                view['HostConfig']['SecurityOpt'] = ['no-new-privileges', 'seccomp=' + path]
                self.assertTrue(self.problems(view, profile=None))
