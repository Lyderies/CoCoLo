"""S24: the offline test container and the receipt that binds it to one candidate.

Real S21 workspaces, real S23 envelopes and the real local Git of the S23 tests are used for the
candidate; every container is a fake podman (nothing is built, pulled, started or signed in).
"""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import TEMP_ROOT
from tests.test_container_runtime import FakePodman, RuntimeCase
from tests.test_hardened_git import REAL_GIT, fixture_git

IMAGE = 'python@sha256:' + 'a' * 64
BASE_FILES = {
    'README.md': b'readme\n',
    'src/app.py': b'def add(a, b):\n    return a + b\n',
    'tests/test_app.py': (b'import unittest\n\n\nclass T(unittest.TestCase):\n'
                          b'    def test_add(self):\n        self.assertEqual(1 + 1, 2)\n'
                          b'        self.assertEqual(2 + 2, 4)\n\n'
                          b'    def test_zero(self):\n        self.assertEqual(0, 0)\n'),
    'tests/test_more.py': (b'import unittest\n\n\nclass M(unittest.TestCase):\n'
                           b'    def test_one(self):\n        self.assertTrue(True)\n'),
}
COMMAND = ('python3', '-m', 'unittest', 'discover', '-s', 'tests')
OUTPUT = b'...\nRan 3 tests in 0.001s\n\nOK\n'


def receipt():
    from codex_agents import test_receipt as module
    return module


def patch_out():
    from codex_agents import patch_out as module
    return module


def offline_inspect(**changes):
    info = {'HostConfig': {'NetworkMode': 'none', 'Init': True, 'ReadonlyRootfs': True},
            'NetworkSettings': {'Networks': {}}}
    for key, value in changes.items():
        section, name = key.split('__')
        info[section][name] = value
    return info


class FakeRunner:
    """Stands in for the container: records every request, answers a scripted outcome."""

    def __init__(self, exit_code=0, output=OUTPUT, inspect=None):
        self.exit_code, self.output = exit_code, output
        self.inspect = offline_inspect() if inspect is None else inspect
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        return receipt().RunOutcome(self.exit_code, self.output, self.inspect)


class Candidate(unittest.TestCase):
    """An owner repository at a base commit and a prepared S21 workspace to edit."""

    __why_not_scenario__ = ('Real S21/S23 files and local Git with a fake podman: the boxed run, custody and '
                            'landing are S25/S28 and no container is enabled.')

    def setUp(self):
        from codex_agents import workspace
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(os.path.realpath(temp.name))
        self.project = self.root / 'owner'
        self.project.mkdir()
        fixture_git(self.project, 'init', '-q')
        for name, data in BASE_FILES.items():
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_bytes(data)
        fixture_git(self.project, 'add', '.')
        fixture_git(self.project, 'commit', '-qm', 'base')
        self.base_commit = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.state = self.root / 'state'
        self.child = 0
        self.workspace_module = workspace
        self.ws = self.new_workspace()
        self.store_root = self.root / 'receipts'
        self.runner = FakeRunner()

    def new_workspace(self):
        self.child += 1
        workspace = self.workspace_module.prepare_workspace(
            project_root=self.project, base_commit=self.base_commit, child_id=f'receipt-child-{self.child}',
            state_root=self.state, project_id='prj_' + 'a' * 32, instance='b' * 32, executable=REAL_GIT)
        self.assertTrue(workspace.ok, repr(workspace))
        return workspace

    def edit(self, name, data):
        path = self.ws.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def remove(self, name):
        (self.ws.repo / name).unlink()

    def envelope(self, workspace=None):
        found = patch_out().extract_patch(workspace or self.ws, project_root=self.project,
                                          base_commit=self.base_commit, stopped=True, executable=REAL_GIT)
        self.assertTrue(found.ok, repr(found))
        return found

    def base(self):
        found = receipt().load_base_snapshot(self.project, self.base_commit, executable=REAL_GIT)
        self.assertTrue(found.ok, repr(found))
        return found

    def store(self):
        return receipt().ReceiptStore(self.store_root)

    def ensure(self, envelope=None, **options):
        values = dict(base=self.base(), command=COMMAND, runner=self.runner, store=self.store(), image=IMAGE)
        values.update(options)
        return receipt().ensure_receipt(envelope or self.envelope(), **values)

    def good(self, result):
        self.assertTrue(result.ok, repr(result))
        return result

    def refused(self, result, reason):
        self.assertFalse(result.ok, repr(result))
        self.assertEqual(reason, result.reason, result.message)
        return result


class OfflineContainerTests(RuntimeCase):
    """S24-1, with the S20 start builder driving a fake podman."""

    __why_not_scenario__ = ('Real S21/S23 files and local Git with a fake podman: the boxed run, custody and '
                            'landing are S25/S28 and no container is enabled.')

    def setUp(self):
        super().setUp()

        from codex_agents import container_runtime as cr

        class Podman(FakePodman):
            def inspect_json(self, container):  # as podman's inspect: the configured --timeout is reported
                value = super().inspect_json(container)
                configured = [a[len('--timeout='):] for a in container.args if a.startswith('--timeout=')]
                value['Config']['Timeout'] = int(configured[0]) if configured else 0
                return value

            def __call__(self, args, timeout):
                args = tuple(args)
                if args[0] == 'wait':
                    self.calls.append(args)
                    container = self.find(args[-1])
                    self._end(container, 0)
                    return cr.PodmanResult(0, '0\n', '')
                if args[0] == 'logs':
                    self.calls.append(args)
                    return cr.PodmanResult(0, OUTPUT.decode(), '')
                return super().__call__(args, timeout)

        self.podman = Podman(self.host)
        self.runtime = self.make_runtime()
        from codex_agents import container_launch
        self.config = container_launch.ContainerLaunchConfig(image=IMAGE, seccomp_profile=self.seccomp)
        self.adapter = receipt().ContainerTestRunner(self.runtime, self.config)

    def request(self, **changes):
        values = dict(command=COMMAND, files={'a.txt': ('100644', b'a\n')}, key='k' * 64, seconds=60)
        values.update(changes)
        return receipt().RunRequest(**values)

    @requirements('S24-1')
    def test_container_is_offline_and_read_back(self):
        outcome = self.adapter.run(self.request())
        self.assertTrue(outcome.ok, repr(outcome))
        self.assertEqual((0, OUTPUT), (outcome.exit_code, outcome.output))
        create = self.podman.commands('create')[0]
        self.assertIn('--network=none', create)
        self.assertEqual(['--network=none'], [arg for arg in create if arg.startswith('--network')])
        for flag in ('--init', '--read-only', '--pull=never', '--cap-drop=ALL', '--http-proxy=false',
                     '--security-opt=no-new-privileges'):
            self.assertIn(flag, create)
        self.assertEqual(1, len([a for a in create if a.startswith('--security-opt=seccomp=')]))
        self.assertIn(IMAGE, create)
        self.assertTrue(any(a.endswith(':/workspace:ro') for a in create), create)
        self.assertEqual([], receipt().offline_readback_problems(outcome.inspect))
        self.assertEqual({}, outcome.inspect['NetworkSettings']['Networks'])
        # The container and the staged candidate are removed afterwards.
        self.assertEqual({}, self.podman.containers)
        self.assertEqual([], [p for p in os.listdir(self.root) if p.startswith('cocolo-test-')])

    @requirements('S24-1')
    def test_readback_mismatch_issues_no_receipt(self):
        module = receipt()
        for change, text in (({'HostConfig__NetworkMode': 'bridge'}, 'network'),
                             ({'NetworkSettings__Networks': {'podman': {}}}, 'network'),
                             ({'HostConfig__Init': False}, 'init'),
                             ({'HostConfig__ReadonlyRootfs': False}, 'read-only')):
            with self.subTest(change=change):
                self.assertTrue(module.offline_readback_problems(offline_inspect(**change)))
        self.assertTrue(module.offline_readback_problems({}))
        self.assertTrue(module.offline_readback_problems(None))
        # A runner whose container shows a network never produces a receipt.
        runner = FakeRunner(inspect=offline_inspect(HostConfig__NetworkMode='bridge'))
        store = module.ReceiptStore(Path(self.root) / 'receipts')
        envelope, base = _make_candidate_pair(self)
        refused = module.ensure_receipt(envelope, base=base, command=COMMAND, runner=runner, store=store, image=IMAGE)
        self.assertFalse(refused.ok)
        self.assertEqual('test_not_offline', refused.reason)
        self.assertEqual(0, store.count())

    @requirements('S24-1')
    def test_unreviewed_image_refuses_before_podman(self):
        self.fake_recipe['output_image'] = None
        outcome = self.adapter.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual([], self.podman.calls)
        other = receipt().ContainerTestRunner(
            self.runtime, dataclasses.replace(self.config, image='python@sha256:' + 'b' * 64))
        self.fake_recipe['output_image'] = IMAGE
        outcome = other.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual([], self.podman.calls)
        # No network, mounts or dependencies can be requested through the adapter.
        outcome = self.adapter.run(self.request(dependencies=('/data',)))
        self.assertFalse(outcome.ok)
        self.assertEqual('dependencies_not_allowed', outcome.reason)
        self.assertEqual([], self.podman.calls)
        self.assertFalse(hasattr(receipt().RunRequest, 'network'))


def _make_candidate_pair(case):
    """A real envelope and base snapshot for a test that is not itself a Candidate."""
    holder = Candidate()
    Candidate.setUp(holder)
    case.addCleanup(holder.doCleanups)
    holder.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
    return holder.envelope(), holder.base()


class CandidateTests(Candidate):
    @requirements('S24-2')
    def test_candidate_rebuilt_from_base_and_patch(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        self.edit('src/new.py', b'NEW = 1\n')
        self.edit('tests/test_new.py', b'def test_x():\n    assert True\n')
        self.remove('README.md')
        envelope = self.envelope()
        verified = module.verify_envelope(envelope)
        self.assertTrue(verified.ok, repr(verified))
        files = module.rebuild_candidate(verified, self.base())
        self.assertTrue(getattr(files, 'ok', True), repr(files))
        self.assertEqual({'src/app.py', 'src/new.py', 'tests/test_app.py', 'tests/test_more.py',
                          'tests/test_new.py'}, set(files))
        self.assertEqual(b'def add(a, b):\n    return b + a\n', files['src/app.py'][1])
        self.assertEqual(b'NEW = 1\n', files['src/new.py'][1])
        self.assertEqual(BASE_FILES['tests/test_more.py'], files['tests/test_more.py'][1])
        self.assertNotIn('README.md', files)
        # Exactly the sealed manifest: a runner sees these files and no others.
        result = self.good(self.ensure(envelope))
        (request,) = self.runner.requests
        self.assertEqual(files, request.files)
        self.assertEqual(envelope.manifest_digest, result.body['manifest_digest'])

    @requirements('S24-2')
    def test_candidate_mismatch_refused(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        # A base snapshot whose bytes differ from the envelope's base.
        files = {path: ('100644', data) for path, data in BASE_FILES.items()}
        files['tests/test_more.py'] = ('100644', b'changed\n')
        other = module.BaseSnapshot.from_files(self.base_commit, files)
        self.refused(self.ensure(envelope, base=other), 'base_changed')
        # A snapshot claiming the right digest but with different content cannot rebuild the candidate.
        forged = module.BaseSnapshot(self.base_commit, self.base().manifest_digest, files)
        self.refused(self.ensure(envelope, base=forged), 'candidate_mismatch')
        # A snapshot missing a file the candidate keeps.
        short = dict(self.base().files)
        short.pop('tests/test_more.py')
        forged = module.BaseSnapshot(self.base_commit, self.base().manifest_digest, short)
        self.refused(self.ensure(envelope, base=forged), 'candidate_mismatch')
        self.assertEqual([], self.runner.requests)


class VerifyFirstTests(Candidate):
    @requirements('S24-3')
    def test_nothing_runs_before_envelope_verified(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        document = json.loads(envelope.envelope)

        def canonical(value):
            return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()

        def with_field(name, value):
            changed = dict(document, **{name: value})
            return dataclasses.replace(envelope, envelope=canonical(changed))

        patch = base64.b64decode(document['patch'])
        tampered = {
            'patch_bytes': with_field('patch', base64.b64encode(patch + b'x').decode()),
            'patch_digest': with_field('patch_digest', '0' * 64),
            'manifest_digest': with_field('manifest_digest', '0' * 64),
            'manifest_entry': with_field('manifest', [dict(document['manifest'][0], sha256='0' * 64)]
                                         + document['manifest'][1:]),
            'base_commit': with_field('base_commit', '1' * 40),
            'base_digest': with_field('base_manifest_digest', '2' * 64),
            'format': with_field('format', 2),
            'extra_field': with_field('extra', 1),
            'not_canonical': dataclasses.replace(envelope, envelope=json.dumps(document, indent=1).encode()),
            'object_patch': dataclasses.replace(envelope, patch=patch + b'x'),
            'object_digest': dataclasses.replace(envelope, patch_digest='3' * 64),
            'object_base': dataclasses.replace(envelope, base_commit='4' * 40),
            'garbage': dataclasses.replace(envelope, envelope=b'not json'),
            'not_an_envelope': object(),
        }
        store = self.store()
        for name, forged in tampered.items():
            with self.subTest(name):
                self.assertFalse(module.verify_envelope(forged).ok)
                result = self.ensure(forged, store=store)
                self.refused(result, 'envelope_unverified')
        self.assertEqual([], self.runner.requests)
        self.assertEqual(0, store.count())
        self.assertFalse(self.store_root.exists(), 'a refused envelope must not even create the store')
        good = self.good(self.ensure(envelope, store=store))
        self.assertEqual(1, len(self.runner.requests))
        self.assertEqual(envelope.patch_digest, good.body['patch_digest'])


class ReceiptBindingTests(Candidate):
    def issued(self, **edits):
        for name, data in (edits or {'src/app.py': b'def add(a, b):\n    return b + a\n'}).items():
            self.edit(name, data)
        envelope = self.envelope()
        return envelope, self.good(self.ensure(envelope))

    @requirements('S24-4')
    def test_tamper_each_field_refused(self):
        module = receipt()
        envelope, issued = self.issued()
        body = issued.body
        for field in ('base_commit', 'base_manifest_digest', 'manifest_digest', 'patch_digest', 'envelope_digest',
                      'command', 'image', 'network', 'exit_code', 'result_digest', 'output_sha256', 'tests_run',
                      'flags', 'weakened', 'policy', 'key', 'finished_at', 'output_tail', 'output_bytes',
                      'format'):
            self.assertIn(field, body)
        store = self.store()
        raw = json.loads(issued.to_bytes())
        self.assertIn('seal', raw)
        for field in sorted(raw):
            with self.subTest(field):
                changed = dict(raw)
                value = raw[field]
                if isinstance(value, bool):
                    changed[field] = not value
                elif isinstance(value, int):
                    changed[field] = value + 1
                elif isinstance(value, str):
                    changed[field] = value[:-1] + ('0' if value[-1] != '0' else '1')
                elif isinstance(value, list):
                    changed[field] = value + ['x']
                elif isinstance(value, dict):
                    changed[field] = dict(value, extra=1)
                else:
                    changed[field] = 'x'
                forged = json.dumps(changed, sort_keys=True, separators=(',', ':')).encode()
                result = store.parse(forged)
                self.refused(result, 'receipt_tampered')
        for text in (b'', b'[]', b'not json', issued.to_bytes() + b' ', b'{}'):
            self.refused(store.parse(text), 'receipt_tampered')
        # A receipt made under another store's key does not verify here.
        elsewhere = module.ReceiptStore(self.root / 'other')
        sealed = elsewhere.sign(dict(body))
        self.refused(store.parse(sealed.to_bytes()), 'receipt_tampered')
        # The unmodified receipt parses and verifies.
        verified = module.verify_envelope(envelope)
        again = store.parse(issued.to_bytes())
        self.assertTrue(again.ok, repr(again))
        self.assertTrue(store.verify(again, verified, COMMAND, IMAGE).ok)

    @requirements('S24-4')
    def test_receipt_not_valid_for_other_candidate_or_command(self):
        module = receipt()
        envelope, issued = self.issued()
        store = self.store()
        verified = module.verify_envelope(envelope)
        self.assertTrue(store.verify(issued, verified, COMMAND, IMAGE).ok)
        self.refused(store.verify(issued, verified, COMMAND + ('-v',), IMAGE), 'receipt_mismatch')
        self.refused(store.verify(issued, verified, COMMAND, 'python@sha256:' + 'c' * 64), 'receipt_mismatch')
        # Another patch, same base.
        self.edit('src/app.py', b'def add(a, b):\n    return a + b + 0\n')
        second = self.envelope()
        self.assertNotEqual(envelope.patch_digest, second.patch_digest)
        self.refused(store.verify(issued, module.verify_envelope(second), COMMAND, IMAGE), 'receipt_mismatch')
        # Same files, a different base commit and base manifest.
        for field, value in (('base_commit', '5' * 40), ('base_manifest_digest', '6' * 64),
                             ('manifest_digest', '7' * 64), ('patch_digest', '8' * 64)):
            with self.subTest(field):
                other = dataclasses.replace(verified, **{field: value})
                self.refused(store.verify(issued, other, COMMAND, IMAGE), 'receipt_mismatch')
        # The result digest binds the exit code and output, not just the fields beside it.
        digest = module.result_digest(issued.body['exit_code'], issued.body['output_sha256'],
                                      issued.body['output_bytes'], issued.body['tests_run'])
        self.assertEqual(digest, issued.body['result_digest'])
        self.assertNotEqual(digest, module.result_digest(1, issued.body['output_sha256'],
                                                         issued.body['output_bytes'], issued.body['tests_run']))
        self.assertEqual(hashlib.sha256(OUTPUT).hexdigest(), issued.body['output_sha256'])
        self.assertEqual(0, issued.body['exit_code'])
        self.assertEqual(3, issued.body['tests_run'])
        self.assertEqual('none', issued.body['network'])
        self.assertEqual(list(COMMAND), issued.body['command'])


class WeakenedTestTests(Candidate):
    def flags(self, **edits):
        removed = edits.pop('remove', ())
        for name, data in edits.items():
            self.edit(name.replace('__', '/'), data)
        for name in removed:
            self.remove(name)
        return self.good(self.ensure())

    @requirements('S24-5')
    def test_weakening_is_flagged(self):
        cases = {
            'test_file_deleted': dict(remove=('tests/test_more.py',)),
            'test_skipped': {'tests__test_more.py': BASE_FILES['tests/test_more.py'].replace(
                b'    def test_one', b'    @unittest.skip("later")\n    def test_one')},
            'assertions_removed': {'tests__test_app.py': BASE_FILES['tests/test_app.py'].replace(
                b'        self.assertEqual(2 + 2, 4)\n', b'        pass\n')},
            'test_count_lower': {'tests__test_app.py': BASE_FILES['tests/test_app.py'].replace(
                b'    def test_zero(self):\n        self.assertEqual(0, 0)\n', b'')},
            'test_file_changed': {'tests__test_more.py': BASE_FILES['tests/test_more.py'] + b'# harmless\n'},
        }
        for code, edits in cases.items():
            with self.subTest(code):
                self.setUp()
                result = self.flags(**edits)
                found = {flag['code'] for flag in result.body['flags']}
                self.assertIn(code, found, result.body['flags'])
                self.assertTrue(result.body['weakened'])
                for flag in result.body['flags']:
                    self.assertTrue(flag['path'].startswith('tests/'))
        # A lower total than the base's own count, and a run that ran no tests.
        self.setUp()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        lowered = self.good(self.ensure(base_test_count=4))
        self.assertIn('total_test_count_lower', {flag['code'] for flag in lowered.body['flags']})
        self.assertTrue(lowered.body['weakened'])
        self.setUp()
        self.runner = FakeRunner(output=b'Ran 0 tests in 0.000s\n\nOK\n')
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        empty = self.good(self.ensure())
        self.assertIn('no_tests_run', {flag['code'] for flag in empty.body['flags']})
        self.assertTrue(empty.body['weakened'])

    @requirements('S24-5')
    def test_added_tests_are_not_flagged(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        self.edit('tests/test_new.py', b'import unittest\n\n\nclass N(unittest.TestCase):\n'
                                       b'    def test_n(self):\n        self.assertTrue(1)\n')
        result = self.good(self.ensure(base_test_count=3))
        self.assertEqual([], result.body['flags'])
        self.assertFalse(result.body['weakened'])
        self.assertEqual(3, result.body['tests_run'])
        # Source edits and an unchanged count are also unflagged.
        self.setUp()
        self.edit('README.md', b'changed readme\n')
        result = self.good(self.ensure(base_test_count=3))
        self.assertEqual([], result.body['flags'])
        self.assertFalse(result.body['weakened'])
        self.assertTrue(result.passed)
        # A failing run is recorded as failing.
        self.setUp()
        self.runner = FakeRunner(exit_code=1)
        self.edit('README.md', b'changed again\n')
        failed = self.good(self.ensure())
        self.assertFalse(failed.passed)
        self.assertEqual(1, failed.body['exit_code'])


class ChangedBaseTests(Candidate):
    @requirements('S24-6')
    def test_same_inputs_reuse_receipt(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        first = self.good(self.ensure(envelope))
        second = self.good(self.ensure(envelope))
        self.assertEqual(1, len(self.runner.requests))
        self.assertEqual(first.to_bytes(), second.to_bytes())
        self.assertTrue(second.reused)
        self.assertFalse(first.reused)
        # A different command or image is a different receipt and runs again.
        self.good(self.ensure(envelope, command=COMMAND + ('-v',)))
        self.assertEqual(2, len(self.runner.requests))
        self.good(self.ensure(envelope, image='python@sha256:' + 'c' * 64))
        self.assertEqual(3, len(self.runner.requests))
        # A failing run is never reused as a pass.
        self.runner = FakeRunner(exit_code=1)
        self.good(self.ensure(envelope, command=('false',)))
        self.good(self.ensure(envelope, command=('false',)))
        self.assertEqual(2, len(self.runner.requests))

    @requirements('S24-6')
    def test_changed_base_retests(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        old = self.good(self.ensure(envelope))
        self.assertEqual(1, len(self.runner.requests))
        # The owner advances the base after the envelope was cut.
        (self.project / 'docs.txt').write_bytes(b'new owner commit\n')
        fixture_git(self.project, 'add', '.')
        fixture_git(self.project, 'commit', '-qm', 'owner advances')
        advanced = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        newer = module.load_base_snapshot(self.project, advanced, executable=REAL_GIT)
        self.assertTrue(newer.ok, repr(newer))
        self.assertNotEqual(self.base().manifest_digest, newer.manifest_digest)
        self.refused(self.ensure(envelope, base=newer), 'base_changed')
        self.assertEqual(1, len(self.runner.requests), 'a changed base never runs the old candidate')
        # The old receipt is not current for the new base.
        verified = module.verify_envelope(envelope)
        self.assertTrue(self.store().verify(old, verified, COMMAND, IMAGE).ok)
        self.assertFalse(module.receipt_current(old, newer).ok)
        self.assertTrue(module.receipt_current(old, self.base()).ok)
        # The same change cut against the new base is a new envelope: it retests.
        again = self.new_workspace_on(advanced)
        (again.repo / 'src' / 'app.py').write_bytes(b'def add(a, b):\n    return b + a\n')
        fresh = patch_out().extract_patch(again, project_root=self.project, base_commit=advanced, stopped=True,
                                          executable=REAL_GIT)
        self.assertTrue(fresh.ok, repr(fresh))
        result = self.good(self.ensure(fresh, base=newer))
        self.assertEqual(2, len(self.runner.requests))
        self.assertFalse(result.reused)
        self.assertEqual(advanced, result.body['base_commit'])
        self.assertNotEqual(old.body['key'], result.body['key'])

    def new_workspace_on(self, commit):
        self.child += 1
        workspace = self.workspace_module.prepare_workspace(
            project_root=self.project, base_commit=commit, child_id=f'receipt-child-{self.child}',
            state_root=self.state, project_id='prj_' + 'a' * 32, instance='b' * 32, executable=REAL_GIT)
        self.assertTrue(workspace.ok, repr(workspace))
        return workspace


class StoreTests(Candidate):
    @requirements('S24-7')
    def test_store_survives_restart_and_disk_tamper_refused(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        issued = self.good(self.ensure(envelope))
        key = issued.body['key']
        directory = self.store_root
        self.assertEqual(0o700, stat.S_IMODE(directory.stat().st_mode))
        files = sorted(os.listdir(directory))
        self.assertIn(key + '.json', files)
        self.assertEqual(0o600, stat.S_IMODE((directory / (key + '.json')).stat().st_mode))
        # A new store object (a restart) reads the same sealed receipt back.
        restarted = module.ReceiptStore(self.store_root)
        loaded = restarted.load(key)
        self.assertTrue(loaded.ok, repr(loaded))
        self.assertEqual(issued.to_bytes(), loaded.to_bytes())
        # Editing the stored bytes (even keeping them valid JSON) is refused and not reused.
        path = directory / (key + '.json')
        raw = json.loads(path.read_bytes())
        raw['exit_code'] = 7
        path.write_bytes(json.dumps(raw, sort_keys=True, separators=(',', ':')).encode())
        self.refused(restarted.load(key), 'receipt_tampered')
        before = len(self.runner.requests)
        result = self.good(self.ensure(envelope))
        self.assertEqual(before + 1, len(self.runner.requests), 'a tampered receipt is retested, not reused')
        self.assertFalse(result.reused)
        self.assertEqual(0, result.body['exit_code'])
        self.assertIsNone(restarted.load('f' * 64))

    @requirements('S24-7')
    def test_lifetime_cap_evicts_oldest_and_new_still_works(self):
        module = receipt()
        store = self.store()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        template = self.good(self.ensure(envelope)).body
        with mock.patch.object(module, 'MAX_RECEIPTS', 3):
            keys = []
            for number in range(5):
                body = dict(template, key=f'{number:064x}')
                store.save(store.sign(body))
                keys.append(body['key'])
                self.assertLessEqual(store.count(), 3)
            self.assertEqual(3, store.count())
            self.assertIsNone(store.load(keys[0]))
            self.assertIsNone(store.load(keys[1]))
            for key in keys[2:]:
                self.assertTrue(store.load(key).ok)
            # A real run past the cap still gets its receipt; the oldest goes.
            self.good(self.ensure(envelope, command=COMMAND + ('-q',)))
            self.assertEqual(3, store.count())
            self.assertIsNone(store.load(keys[2]))
        # Output kept is bounded however much the tests print.
        big = FakeRunner(output=b'x' * (module.MAX_OUTPUT_BYTES + 5000) + b'\nRan 3 tests in 0.1s\n')
        result = self.good(self.ensure(envelope, runner=big, command=('noisy',)))
        self.assertLessEqual(len(result.to_bytes()), module.MAX_RECEIPT_BYTES)
        self.assertLessEqual(len(result.body['output_tail'].encode()), module.MAX_TAIL_BYTES)
        self.assertEqual(module.MAX_OUTPUT_BYTES, result.body['output_bytes'])
        self.assertTrue(result.body['output_truncated'])
        # Only well-named receipt files count; strangers are neither read nor counted.
        (self.store_root / 'notes.txt').write_bytes(b'hi')
        self.assertLessEqual(self.store().count(), module.MAX_RECEIPTS)

    @requirements('S24-7')
    def test_unsafe_store_refused(self):
        module = receipt()
        target = self.root / 'elsewhere'
        target.mkdir()
        link = self.root / 'link'
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            module.ReceiptStore(link).count()
        loose = self.root / 'loose'
        loose.mkdir(mode=0o755)
        os.chmod(loose, 0o755)
        with self.assertRaises(ValueError):
            module.ReceiptStore(loose).count()
        # A key or receipt replaced by a link is refused rather than followed.
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.good(self.ensure())
        stored = self.store_root / (issued.body['key'] + '.json')
        outside = self.root / 'outside.json'
        outside.write_bytes(issued.to_bytes())
        stored.unlink()
        stored.symlink_to(outside)
        self.refused(self.store().load(issued.body['key']), 'receipt_unsafe')
        stored.unlink()
        key = self.store_root / 'receipt.key'
        key.unlink()
        key.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.store().sign({'a': 1})


class PolicyTests(Candidate):
    @requirements('S24-8')
    def test_interim_policy_single_config_point(self):
        module = receipt()
        self.assertEqual('committed_tools_only', module.POLICY.dependencies)
        self.assertEqual('retest', module.POLICY.on_base_change)
        self.assertTrue(module.POLICY.interim)
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        result = self.good(self.ensure())
        self.assertEqual(dataclasses.asdict(module.POLICY), result.body['policy'])
        # Anything this unit does not implement fails closed before any run.
        for changed in (dataclasses.replace(module.POLICY, dependencies='approved_read_only_folders'),
                        dataclasses.replace(module.POLICY, on_base_change='ignore')):
            with self.subTest(changed=changed), mock.patch.object(module, 'POLICY', changed):
                self.refused(self.ensure(command=COMMAND + ('-x',)), 'policy_unsupported')
        self.assertEqual(1, len(self.runner.requests))
        # Containers stay off.
        from codex_agents import container_launch
        self.assertIsNone(container_launch.SETTINGS)

    @requirements('S24-9')
    def test_ships_and_import_is_inert(self):
        from codex_agents import container_launch, runtime_files
        self.assertIn('codex_agents/test_receipt.py', runtime_files.RUNTIME_FILES)
        source = (Path(receipt().__file__)).read_text()
        for forbidden in ('SETTINGS =', 'subprocess', 'import socket', 'urllib', 'http.client'):
            self.assertNotIn(forbidden, source)
        self.assertIsNone(container_launch.SETTINGS)
        import importlib.util
        spec = importlib.util.spec_from_file_location('codex_agents.test_receipt_probe', receipt().__file__)
        probe = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {spec.name: probe}), \
                mock.patch('os.open', side_effect=AssertionError('import touched a file')), \
                mock.patch('os.mkdir', side_effect=AssertionError('import touched a file')), \
                mock.patch('builtins.open', side_effect=AssertionError('import touched a file')):
            spec.loader.exec_module(probe)
        self.assertEqual(dataclasses.asdict(receipt().POLICY), dataclasses.asdict(probe.POLICY))


if __name__ == '__main__':
    unittest.main()
