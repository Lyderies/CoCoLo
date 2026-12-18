"""GL-CON-11: credential-free workload inputs and trusted proxy seam; no real engine/network."""
import importlib.util
from dataclasses import replace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_launch_journal import fake_launcher
from codex_agents import container_launch, container_runtime as cr, login_store
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.claude import ClaudeAdapter


class LoginConfidentialityTests(unittest.TestCase):
    __why_not_scenario__ = 'Real login store and launch argument builder with synthetic credentials and a fake engine.'

    @requirements('GL-CON-11')
    def test_child_tool_environment_has_no_login_material_path_or_variable(self):
        launcher = fake_launcher(self)
        store = login_store.LoginStore(launcher.runtime.state_root)
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            with self.subTest(provider=adapter.provider_id):
                selected = store.login(adapter.provider_id, 'primary')
                (selected.path / 'auth.json').write_text('SECRET-CANARY')
                plans = []
                lease = store.start(adapter, 'primary', request={'prompt': 'hello'}, run=plans.append)
                self.addCleanup(lease.finish, gone=True)
                plan = plans[0]
                self.assertIsNone(plan.mount, 'workload plans must never carry a login mount')
                spec = cr.ContainerSpec(run_id='lnc_' + 'a' * 32, image=launcher.config.image, command=plan.command,
                    workspace=self.workspace, seccomp_profile=self.seccomp, login=plan.login)
                args = launcher.runtime.create_arguments(spec, launcher.runtime.identity('lnc_' + 'a' * 32))
                for secret in (str(selected.path), str(store.root), 'SECRET-CANARY'):
                    self.assertNotIn(secret, str(args))
                    self.assertNotIn(secret, str(plan.environment))
                self.assertEqual(login_store.HOME + '/.codex', plan.environment['CODEX_HOME'])
                self.assertEqual(login_store.HOME + '/.claude', plan.environment['CLAUDE_CONFIG_DIR'])
                self.assertFalse(any('API_KEY' in arg or 'ACCESS_TOKEN' in arg for arg in args))
                self.assertIsNone(container_launch.SETTINGS)
                self.assertIn('login_confidentiality', dict(container_launch.ACTIVATION_BLOCKERS))
                launched = launcher.runtime.launch(spec, lambda identity: None)
                self.assertTrue(launched.ok, launched)
                container = self.podman.find(launched.identity.name)
                self.assertTrue(container.gate_open)
                info = self.podman.inspect_json(container)
                self.assertFalse(any(str(store.root) in str(m) for m in info['Mounts']))
                hostile = dict(info, Mounts=info['Mounts'] + [{'Source': str(selected.path),
                    'Destination': login_store.HOME + '/.' + adapter.provider_id, 'RW': True}])
                _, problems = launcher.runtime._start_checks(spec, launched.identity, hostile)
                self.assertIn('the mounts differ from the credential-free workspace and read-only git view', problems)
                for name in ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR'):
                    with self.assertRaises(ValueError):
                        login_store.child_environment(adapter.provider_id, {name: str(selected.path)})
                self.assertTrue(launcher.runtime.stop(launched.identity.name, grace_seconds=0).gone)
                lease.finish(gone=True)

    @requirements('GL-CON-11')
    def test_start_check_accepts_the_expected_mounts_in_any_order_and_refuses_every_other_set(self):
        launcher = fake_launcher(self)
        adapter = CodexAdapter()
        store = login_store.LoginStore(launcher.runtime.state_root)
        selected = store.login(adapter.provider_id, 'primary')
        plans = []
        lease = store.start(adapter, 'primary', request={'prompt': 'hello'}, run=plans.append)
        self.addCleanup(lease.finish, gone=True)
        plan = plans[0]
        spec = cr.ContainerSpec(run_id='lnc_' + 'b' * 32, image=launcher.config.image, command=plan.command,
            workspace=self.workspace, seccomp_profile=self.seccomp, login=plan.login)
        launched = launcher.runtime.launch(spec, lambda identity: None)
        self.assertTrue(launched.ok, launched)
        info = self.podman.inspect_json(self.podman.find(launched.identity.name))
        mounts = list(info['Mounts'])
        self.assertEqual(2, len(mounts), mounts)
        message = 'the mounts differ from the credential-free workspace and read-only git view'

        def problems_for(changed):
            return launcher.runtime._start_checks(spec, launched.identity, dict(info, Mounts=changed))[1]

        self.assertNotIn(message, problems_for(mounts))
        self.assertNotIn(message, problems_for(list(reversed(mounts))), 'podman may report the same mounts in another order')
        flipped = dict(mounts[0], RW=not mounts[0].get('RW'))
        extra = {'Source': str(selected.path), 'Destination': '/extra', 'RW': False}
        for label, changed in (('extra', mounts + [extra]), ('missing', mounts[:1]), ('empty', []),
                               ('duplicate', [mounts[0], mounts[0]]), ('duplicate-extra', mounts + [mounts[1]]),
                               ('rw-flipped', [flipped, mounts[1]]), ('rw-flipped-reversed', [mounts[1], flipped]),
                               ('moved', [dict(mounts[0], Destination='/elsewhere'), mounts[1]]),
                               ('source', [dict(mounts[0], Source='/elsewhere'), mounts[1]])):
            with self.subTest(label=label):
                self.assertIn(message, problems_for(changed))
        self.assertTrue(launcher.runtime.stop(launched.identity.name, grace_seconds=0).gone)
        lease.finish(gone=True)

    @requirements('GL-CON-11')
    def test_proxy_injection_is_bound_to_trusted_connection_and_restricts_authority(self):
        self.assertIsNotNone(importlib.util.find_spec('codex_agents.login_proxy'),
                             'trusted proxy injection seam must exist')
        from codex_agents import login_proxy as api
        launcher = fake_launcher(self)
        store = login_store.LoginStore(launcher.runtime.state_root)
        for provider, host, path in (('codex', 'api.openai.com', '/v1/responses'),
                                     ('claude', 'api.anthropic.com', '/v1/messages')):
            selected = store.reserve(provider, 'primary')
            self.addCleanup(selected.writer.finish, gone=True)
            store.bind_identity(provider, 'primary', 'a' * 64, selected=selected)
            binding = api.ProxyBinding('project', 'session', 'network', selected, 'a' * 64)
            credential = mock.Mock(return_value='SYNTHETIC-TOKEN')
            upstream = mock.Mock()
            upstream.verify.return_value = True
            upstream.send.return_value = 'synthetic response'
            proxy = api.LoginProxy(store, binding, frozenset({('POST', host, path)}), credential, upstream)
            kwargs = dict(connection='network', method='POST', host=host, path=path,
                          headers={'content-type': 'application/json'}, body=b'{}')
            self.assertEqual('synthetic response', proxy.forward(**kwargs))
            sent = upstream.send.call_args.kwargs
            header = 'authorization' if provider == 'codex' else 'x-api-key'
            self.assertIn('SYNTHETIC-TOKEN', sent['headers'][header])
            self.assertIs(sent['follow_redirects'], False)
            credential.assert_called_once_with(selected)
            for changes in (dict(connection='other-run'), dict(host='evil.example'),
                            dict(host='api.anthropic.com' if provider == 'codex' else 'api.openai.com'),
                            dict(path='/v1/api_keys'), dict(path=path + '?redirect=evil'),
                            dict(method='GET'), dict(headers={'Authorization': 'child-token'}),
                            dict(headers={'x-cocolo-account': 'other'}), dict(headers={'Host': 'evil'})):
                with self.subTest(provider=provider, changes=changes):
                    credential.reset_mock()
                    upstream.send.reset_mock()
                    with self.assertRaisesRegex(api.ProxyRefused, 'refused'):
                        proxy.forward(**{**kwargs, **changes})
                    credential.assert_not_called()
                    upstream.send.assert_not_called()
            for failure in ('tls', 'refresh', 'revoked', 'identity', 'writer'):
                with self.subTest(provider=provider, failure=failure):
                    upstream.send.reset_mock()
                    upstream.verify.return_value = failure != 'tls'
                    credential.side_effect = RuntimeError('SECRET-CANARY') if failure == 'refresh' else None
                    credential.return_value = None if failure == 'revoked' else 'SYNTHETIC-TOKEN'
                    if failure == 'identity':
                        store.bind_identity(provider, 'primary', 'b' * 64, selected=selected)
                    if failure == 'writer':
                        store.bind_identity(provider, 'primary', 'a' * 64, selected=selected)
                        selected.writer.finish(gone=True)
                    with self.assertRaises(api.ProxyRefused) as caught:
                        proxy.forward(**kwargs)
                    self.assertNotIn('SECRET-CANARY', str(caught.exception))
                    upstream.send.assert_not_called()
            # A different admitted account still refuses.
            wrong = api.LoginProxy(store, replace(binding, account='b' * 64),
                                   frozenset({('POST', host, path)}), credential, upstream)
            with self.assertRaises(api.ProxyRefused):
                wrong.forward(**kwargs)

    def test_proxy_refuses_each_authority_change_on_its_own_check(self):
        # U17a acceptance (D1229): each refusal is reached with everything else valid (an ACTIVE writer), the checks
        # after the refresh are exercised, an unbound account never matches, and the refusal carries no original error.
        from codex_agents import login_proxy as api
        launcher = fake_launcher(self)
        store = login_store.LoginStore(launcher.runtime.state_root)
        host, path = 'api.openai.com', '/v1/responses'
        kwargs = dict(connection='network', method='POST', host=host, path=path,
                      headers={'content-type': 'application/json'}, body=b'{}')

        def proxy_for(account, refresh, *, bind=True, name='primary'):
            selected = store.reserve('codex', name)
            self.addCleanup(selected.writer.finish, gone=True)
            if bind:
                store.bind_identity('codex', 'primary', 'a' * 64, selected=selected)
            upstream = mock.Mock()
            upstream.verify.return_value = True
            binding = api.ProxyBinding('project', 'session', 'network', selected, account)
            return selected, upstream, api.LoginProxy(store, binding, frozenset({('POST', host, path)}), refresh, upstream)

        def refused(selected, upstream, proxy, refresh=None):
            with self.assertRaises(api.ProxyRefused) as caught:
                proxy.forward(**kwargs)
            self.assertIsNone(caught.exception.__context__)
            self.assertIsNone(caught.exception.__cause__)
            upstream.send.assert_not_called()
            if refresh is not None:
                refresh.assert_not_called()
            selected.writer.finish(gone=True)

        refresh = mock.Mock(return_value='SYNTHETIC-TOKEN')
        selected, upstream, proxy = proxy_for('b' * 64, refresh)   # wrong account, writer active
        self.assertTrue(selected.writer.active)
        refused(selected, upstream, proxy, refresh)

        def rebind(login):
            store.bind_identity('codex', 'primary', 'c' * 64, selected=login)
            return 'SYNTHETIC-TOKEN'
        refused(*proxy_for('a' * 64, mock.Mock(side_effect=rebind)))   # identity changed during the refresh

        holder = {}

        def finish_writer(login):
            holder['selected'].writer.finish(gone=True)
            return 'SYNTHETIC-TOKEN'
        selected, upstream, proxy = proxy_for('a' * 64, mock.Mock(side_effect=finish_writer))
        holder['selected'] = selected
        refused(selected, upstream, proxy)                          # writer ended during the refresh

        for account in (None, ''):                                  # an unbound login never matches
            with self.subTest(account=account):
                refresh = mock.Mock(return_value='SYNTHETIC-TOKEN')
                self.assertIsNone(store.bound_identity('codex', 'unbound'))
                refused(*proxy_for(account, refresh, bind=False, name='unbound'), refresh)
