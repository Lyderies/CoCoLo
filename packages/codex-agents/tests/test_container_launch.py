"""H-U21C-2 production-entry regressions; containers remain disabled outside this fixture.

These tests intentionally describe the missing launch integration. Network and workload
engines are fake; admission, journal, login store, launcher and runtime are production code.
No test calls ProxyTransport, release_run or validate_effective directly.
"""
from pathlib import Path
import time
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_launch_journal import HANDLE
from tests.test_golive_identity import ADMITTED, ContainedCase
from tests.test_run_network import option_values
from codex_agents import container_launch, host_paths, run_network
from codex_agents.adapters.codex import CodexAdapter


class TrustedLaunchTests(ContainedCase):
    __why_not_scenario__ = ('Real admitted launch and durable journal with fake engines; native listener/process '
                            'and live platform proofs remain separate acceptance gates.')

    def setUp(self):
        super().setUp()
        # Supply the trusted platform path that the wrapper's clean environment
        # omits. Keep the real protected_roots and effective-mount checks enabled.
        self.enterContext(mock.patch.object(host_paths, 'host_scratch_base',
                                           return_value=str(Path(self.workspace).parent)))
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)

    def dispatch(self):
        return self.launcher.start_dispatch(self.bridge_id, CodexAdapter(), {'prompt': 'inspect'},
            workspace=self.workspace, run_tag='a' * 32,
            deadline_ns=time.monotonic_ns() + 60_000_000_000)

    def workload_arguments(self):
        [arguments] = self.podman.commands('create')
        return arguments

    @requirements('U21C2-R1')
    def test_launch_creates_run_network_with_explicit_subnet_and_gateway(self):
        self.dispatch()
        [arguments] = [args for args in self.netpod.commands('network', 'create') if '--internal' in args]
        self.assertEqual(1, len(option_values(arguments, '--subnet')), 'listener placement needs a fixed subnet')
        self.assertEqual(1, len(option_values(arguments, '--gateway')), 'an internal bridge needs an explicit gateway')
        self.assertIn('--disable-dns', arguments)

    @requirements('U21C2-R2')
    def test_launch_stages_a_read_only_public_ca_row(self):
        self.dispatch()
        mounts = option_values(self.workload_arguments(), '--volume')
        certificates = [row for row in mounts if row.endswith(':/run/cocolo-trust/ca.pem:ro')]
        self.assertEqual(1, len(certificates), 'the production launch must stage one public certificate plan row')
        source = certificates[0].rsplit(':', 2)[0]
        certificate = Path(source).read_bytes()
        self.assertIn(b'BEGIN CERTIFICATE', certificate)
        self.assertNotIn(b'PRIVATE KEY', certificate)
        for arguments in [*self.podman.commands('create'), *self.netpod.commands('create')]:
            with self.subTest(container=option_values(arguments, '--name')):
                for argument in arguments:
                    self.assertNotIn(str(self.state), argument, 'state-root paths must stay outside every container')
                    self.assertNotIn('ca.key', argument)
                    self.assertNotIn('.tls/', argument)

    @requirements('U21C2-R3')
    def test_login_launch_sets_only_https_proxy_in_both_cases(self):
        self.dispatch()
        environment = dict(value.split('=', 1) for value in option_values(self.workload_arguments(), '--env'))
        proxies = {name: value for name, value in environment.items() if name.upper().endswith('PROXY')}
        self.assertEqual({'HTTPS_PROXY', 'https_proxy'}, set(proxies))
        self.assertEqual(proxies['HTTPS_PROXY'], proxies['https_proxy'])
        self.assertEqual('/run/cocolo-trust/ca.pem', environment.get('SSL_CERT_FILE'))
        self.assertEqual('/run/cocolo-trust/ca.pem', environment.get('NODE_EXTRA_CA_CERTS'))

    @requirements('U21C2-R5')
    def test_spec_failure_removes_the_partial_project_proxy(self):
        # The network and project proxy exist before client_spec is evaluated.
        with mock.patch.object(run_network, 'client_spec', side_effect=ValueError('synthetic spec refusal')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertEqual([], self.podman.commands('create'), 'the workload never crossed create')
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertNotIn(self.networks.proxy_name, set(self.netpod.containers),
                         'failed preparation must not orphan the last-user project proxy')
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)

    @requirements('U21C2-R5')
    def test_release_timeout_retains_recoverable_custody(self):
        started = self.dispatch()
        # OS death is durable; a separate failure to retire network resources cannot
        # discard the owner or finish the selected-login custody.
        runtime = self.launcher.runtime_of(started)
        lock = mock.Mock()
        lock.acquire.return_value = False
        with mock.patch.object(self.launcher, '_network_lock', lock), \
                mock.patch.object(runtime, 'finish_login_lease') as finish, \
                mock.patch.object(runtime, 'recover_login') as recover:
            self.assertTrue(self.launcher.stop(started, now=True))
            self.assertTrue(self.journal.custody_closed(started.token))
            self.assertFalse(self.launcher.complete_custody(started))
            finish.assert_not_called()
            recover.assert_not_called()
        self.assertIn(started.token, self.launcher._network_runs)
        self.assertIn(started.token, self.launcher._runtimes)
