"""S26 go-live U2 (GL-ID-1) test support: a stand-in for the owner's sign-in of CoCoLo logins (fixtures only).

Since U2 a contained dispatch needs its CoCoLo login bound to a trusted account identity (`LoginStore.bind_identity`)
and its run's before observation bound to that identity (`ContainerLauncher.bind_observation`). Suites that are not
about identity use `observed_sign_in` so the real binding checks pass for them; tests/test_golive_identity.py tests the
checks themselves. No provider, sign-in or engine is used.
"""
import os

from codex_agents.login_store import IDENTITY_FOLDER, LoginStore

PLACEHOLDER = '0' * 64


def observed_sign_in(launcher, *, observe_on_admit=None, placeholder=PLACEHOLDER):
    """Bind each selected login once to a fixed fake account. Observations always use the real check.

    Driver fixtures pass the identity their fake provider reports. Fixtures without a driver may bind their
    before observation at admission; this wrapper still calls the real admission and observation checks.
    """
    store = LoginStore(launcher.runtime.state_root)
    for provider, name in launcher.config.login_names:
        stem = store.root / IDENTITY_FOLDER / f'{provider}-{name}'
        if not any(os.path.lexists(str(stem) + suffix) for suffix in ('.identity', '.held')):
            fixture_bind_identity(store, provider, name, placeholder)
    original_admit = launcher.admit_dispatch

    def admit(handle, provider, *args, **kwargs):
        if not args and 'account_fingerprint' not in kwargs:
            kwargs['account_fingerprint'] = placeholder
        original_admit(handle, provider, *args, **kwargs)
        if observe_on_admit is not None:
            launcher.bind_observation(handle, observe_on_admit)
    if observe_on_admit is not None:
        launcher.admit_dispatch = admit
    return store


def fixture_bind_identity(store, provider, name, fingerprint, *, selected=None):
    """Synthetic account mutation using a real writer; never substitutes for controller-entry evidence."""
    owned = selected is None
    selected = store.reserve(provider, name) if owned else selected
    try:
        store.bind_identity(provider, name, fingerprint, selected=selected)
    finally:
        if owned:
            selected.writer.finish(gone=True)


def install_after_observer(test, driver, launcher, journal):
    """Fake only the account transport; exercise the real driver and launcher after proof."""
    from types import SimpleNamespace
    from unittest import mock
    from codex_agents import project_driver

    driver._containers, driver._journal = launcher, journal
    driver._account, driver._call = None, SimpleNamespace()
    driver._scope = SimpleNamespace(project_id=launcher.runtime.project_id)
    observations = []

    def observe(provider, *, request_id, run_handle, phase):
        entry = next(entry for entry in journal.entries() if entry['run_handle'] == run_handle)
        test.assertTrue(journal.custody_closed(entry['token']))
        test.assertEqual('gone', entry['state'])
        test.assertEqual(('codex', 'after'), (provider, phase))
        observations.append(request_id)
        return {'records': [{'record_type': 'provider_identity', 'account_fingerprint': PLACEHOLDER}]}

    test.enterContext(mock.patch.object(project_driver, 'AccountClient',
        return_value=SimpleNamespace(observe_provider=observe)))
    return observations
