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
import threading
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


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def reseal(envelope, *, manifest=None, patch=None, **fields):
    """The envelope with some fields replaced and EVERY digest recomputed, so it verifies: only the rebuild and
    the later checks can tell it from a real one (round-2 probes)."""
    from codex_agents import workspace
    document = json.loads(envelope.envelope)
    document.update(fields)
    if manifest is not None:
        document['manifest'] = manifest
    entries = tuple(workspace.ManifestEntry(**row) for row in document['manifest'])
    document['manifest_digest'] = patch_out()._manifest_digest(entries)
    data = base64.b64decode(document['patch']) if patch is None else patch
    document['patch'] = base64.b64encode(data).decode('ascii')
    document['patch_digest'] = hashlib.sha256(data).hexdigest()
    return patch_out().PatchEnvelope(document['base_commit'], document['base_manifest_digest'], entries,
                                     document['manifest_digest'], data, document['patch_digest'],
                                     canonical(document))


def forged_envelope(base, files, *, patch=b''):
    """A canonical, self-consistent envelope whose candidate is `files` (path -> (mode, bytes)) on `base`."""
    rows = [{'path': path, 'mode': mode, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            for path, (mode, data) in sorted(files.items(), key=lambda item: item[0].encode())]
    document = {'format': 1, 'child_id': 'forged', 'workspace_identity': [1, 2],
                'verifier_inputs_digest': hashlib.sha256(canonical([])).hexdigest(), 'allowlist_digest': '0' * 64,
                'base_commit': base.commit, 'base_manifest_digest': base.manifest_digest, 'manifest': rows,
                'manifest_digest': '0' * 64, 'patch': '', 'patch_digest': '0' * 64}
    shell = patch_out().PatchEnvelope(base.commit, base.manifest_digest, (), '0' * 64, b'', '0' * 64,
                                      canonical(document))
    return reseal(shell, patch=patch)


def codes(result, path=None):
    return {flag['code'] for flag in result.body['flags'] if path is None or flag['path'] == path}


PLAIN_TEST = (b'import unittest\n\n\nclass N(unittest.TestCase):\n'
              b'    def test_n(self):\n        self.assertTrue(1)\n')


class FakeRunner:
    """Stands in for the container: records every request, answers a scripted outcome.

    Round 2 (S24-1a, S24-4b): an outcome carries both streams and the image the container reports; by default
    the fake reports the image it was asked to run and an empty stderr."""

    def __init__(self, exit_code=0, output=OUTPUT, inspect=None, stderr=b'', image=None):
        self.exit_code, self.output, self.stderr, self.image = exit_code, output, stderr, image
        self.inspect = offline_inspect() if inspect is None else inspect
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        return receipt().RunOutcome(self.exit_code, self.output, self.inspect, self.stderr,
                                    request.image if self.image is None else self.image)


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


class ReceiptPodman(FakePodman):
    """S20's fake podman plus `wait`, `logs` (both streams) and the image a container reports in its inspect."""

    def __init__(self, host):
        super().__init__(host)
        self.logs_result = (0, OUTPUT.decode(), '')  # (returncode, the container's stdout, its stderr)
        self.wait_result = None  # None: the command ends with exit 0
        self.report_image = None  # None: the image the container was created from

    def inspect_json(self, container):  # as podman's inspect: the configured --timeout and the image are reported
        value = super().inspect_json(container)
        configured = [a[len('--timeout='):] for a in container.args if a.startswith('--timeout=')]
        value['Config']['Timeout'] = int(configured[0]) if configured else 0
        images = [a for a in container.args if a in self.images]
        value['ImageName'] = self.report_image or (images[0] if images else None)
        return value

    def __call__(self, args, timeout):
        from codex_agents import container_runtime as cr
        args = tuple(args)
        if args[0] == 'wait':
            self.calls.append(args)
            if self.wait_result is not None:
                return cr.PodmanResult(*self.wait_result)
            container = self.find(args[-1])
            self._end(container, 0)
            return cr.PodmanResult(0, '0\n', '')
        if args[0] == 'logs':
            self.calls.append(args)
            return cr.PodmanResult(*self.logs_result)
        return super().__call__(args, timeout)

    def capture(self, args, timeout, limit):
        """Round 3 (S24-4c): podman's raw output bytes, cut at `limit` + 1 as the real capture is."""
        from codex_agents import container_runtime as cr
        args = tuple(args)
        if args[0] != 'logs':
            raise OSError('only logs are captured raw')
        self.calls.append(args)
        code, out, err = self.logs_result
        out, err = (value.encode() if isinstance(value, str) else value for value in (out, err))
        return cr.PodmanCapture(code, out[:limit + 1], err[:limit + 1], len(out) > limit or len(err) > limit)


class RunnerCase(RuntimeCase):
    """The container runner over the S20 start builder and a fake podman (OfflineContainerTests' fixture)."""

    __why_not_scenario__ = ('Real S21/S23 files and local Git with a fake podman: the boxed run, custody and '
                            'landing are S25/S28 and no container is enabled.')

    def setUp(self):
        super().setUp()
        self.podman = ReceiptPodman(self.host)
        self.runtime = self.make_runtime()
        from codex_agents import container_launch
        self.config = container_launch.ContainerLaunchConfig(image=IMAGE, seccomp_profile=self.seccomp)
        self.journaled = []
        self.adapter = receipt().ContainerTestRunner(self.runtime, self.config, journal=self.journal)

    def journal(self, identity):
        self.journaled.append(identity)

    def request(self, **changes):
        values = dict(command=COMMAND, files={'a.txt': ('100644', b'a\n')}, key='k' * 64, seconds=60, image=IMAGE)
        values.update(changes)
        return receipt().RunRequest(**values)

    def staged(self):
        return [p for p in os.listdir(self.root) if p.startswith('cocolo-test-')]


class OfflineContainerTests(RunnerCase):
    """S24-1, with the S20 start builder driving a fake podman."""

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

    @requirements('S24-6a')
    def test_base_test_count_is_part_of_the_identity(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        first = self.good(self.ensure(envelope))
        self.assertEqual([], first.body['flags'])
        # The same inputs with a baseline of 100 tests are another identity: the run happens again.
        second = self.good(self.ensure(envelope, base_test_count=100))
        self.assertEqual(2, len(self.runner.requests))
        self.assertFalse(second.reused)
        self.assertNotEqual(first.body['key'], second.body['key'])
        self.assertEqual(100, second.body['base_test_count'])
        self.assertIn('total_test_count_lower', codes(second))
        self.assertTrue(second.weakened)
        # The same baseline again reuses its own receipt.
        third = self.good(self.ensure(envelope, base_test_count=100))
        self.assertTrue(third.reused)
        self.assertEqual(2, len(self.runner.requests))
        # A receipt does not verify for another baseline.
        verified = module.verify_envelope(envelope)
        self.refused(self.store().verify(second, verified, COMMAND, IMAGE), 'receipt_mismatch')
        self.assertTrue(self.store().verify(second, verified, COMMAND, IMAGE, base_test_count=100).ok)
        self.refused(self.store().verify(first, verified, COMMAND, IMAGE, base_test_count=100), 'receipt_mismatch')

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


    @requirements('S24-7a')
    def test_concurrent_saves_respect_the_cap(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        template = self.good(self.ensure()).body
        store = self.store()
        sealed = {key: store.sign(dict(template, key=key * 64)) for key in '123'}
        barrier = threading.Barrier(2)
        listing = module.ReceiptStore._entries

        def racing_listing(this):  # both writers have listed the folder before either one writes
            found = listing(this)
            try:
                barrier.wait(timeout=0.5)
            except threading.BrokenBarrierError:
                pass
            return found

        errors = []

        def save(key):
            try:
                module.ReceiptStore(self.store_root).save(sealed[key])
            except Exception as error:  # noqa: BLE001 - reported by the assertion below
                errors.append(error)

        with mock.patch.object(module, 'MAX_RECEIPTS', 3):
            store.save(sealed['1'])
            self.assertEqual(2, store.count())
            with mock.patch.object(module.ReceiptStore, '_entries', racing_listing):
                threads = [threading.Thread(target=save, args=(key,)) for key in '23']
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=10)
            self.assertEqual([], errors)
            self.assertEqual(3, store.count())
        lock = self.store_root / 'receipt.lock'
        info = os.lstat(lock)
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual(0o600, stat.S_IMODE(info.st_mode))
        # A lock replaced by a link is refused: nothing is written.
        lock.unlink()
        lock.symlink_to(self.root / 'elsewhere-lock')
        with self.assertRaises(ValueError):
            store.save(store.sign(dict(template, key='4' * 64)))
        self.assertIsNone(store.load('4' * 64))

    @requirements('S24-7a')
    def test_receipt_mode_must_be_private(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.good(self.ensure())
        key = issued.body['key']
        path = self.store_root / (key + '.json')
        os.chmod(path, 0o644)
        self.refused(self.store().load(key), 'receipt_unsafe')
        os.chmod(path, 0o600)
        self.assertTrue(self.store().load(key).ok)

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


# -- round 2: the Codex review's findings, each probe a test ------------------------------------------------------

class ImageBindingTests(Candidate):
    @requirements('S24-1a')
    def test_receipt_binds_the_image_actually_run(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        # The review's probe: execution configured with one image, the receipt naming another.
        self.runner = FakeRunner(image='python@sha256:' + 'b' * 64)
        self.refused(self.ensure(envelope), 'image_mismatch')
        self.assertEqual(0, self.store().count())
        for reported in ('', 'python:latest', 'python@sha256:' + 'c' * 64):
            with self.subTest(reported=reported):
                self.refused(self.ensure(envelope, runner=FakeRunner(image=reported)), 'image_mismatch')
        # The request names the image; the receipt records the one the container reports, which is that one.
        self.runner = FakeRunner()
        result = self.good(self.ensure(envelope))
        (request,) = self.runner.requests
        self.assertEqual(IMAGE, request.image)
        self.assertEqual(IMAGE, result.body['image'])


class ImageRunnerTests(RunnerCase):
    @requirements('S24-1a')
    def test_runner_refuses_other_image_before_podman(self):
        outcome = self.adapter.run(self.request(image='python@sha256:' + 'b' * 64))
        self.assertFalse(outcome.ok)
        self.assertEqual('image_mismatch', outcome.reason)
        self.assertEqual([], self.podman.calls)
        self.assertEqual([], self.journaled)
        # The configured image itself must still be the reviewed one: refused before podman.
        self.fake_recipe['output_image'] = 'python@sha256:' + 'c' * 64
        outcome = self.adapter.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual([], self.podman.calls)
        self.assertEqual([], self.staged())

    @requirements('S24-1a')
    def test_runner_reads_the_image_back(self):
        outcome = self.adapter.run(self.request())
        self.assertTrue(outcome.ok, repr(outcome))
        self.assertEqual(IMAGE, outcome.image)
        # A container that reports another image is not a result; it is still removed.
        self.podman.report_image = 'python@sha256:' + 'b' * 64
        outcome = self.adapter.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual('image_mismatch', outcome.reason)
        self.assertEqual({}, self.podman.containers)
        self.assertEqual([], self.staged())


class RuntimeSeamTests(RunnerCase):
    @requirements('S24-1b')
    def test_journal_is_required_and_records_before_create(self):
        module = receipt()
        bare = module.ContainerTestRunner(self.runtime, self.config)
        outcome = bare.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual('journal_missing', outcome.reason)
        self.assertEqual([], self.podman.calls)
        self.assertEqual([], self.staged())
        with self.assertRaises(TypeError):
            module.ContainerTestRunner(self.runtime, self.config, journal='not callable')
        # The journal records the container identity before podman creates anything.
        seen = []

        def journal(identity):
            seen.append((identity.name, list(self.podman.commands('create'))))

        outcome = module.ContainerTestRunner(self.runtime, self.config, journal=journal).run(self.request())
        self.assertTrue(outcome.ok, repr(outcome))
        self.assertEqual([(self.runtime.identity('test:' + 'k' * 64).name, [])], seen)
        # A journal that cannot record stops the create.
        self.podman.calls.clear()

        def broken(identity):
            raise OSError('the journal disk is full')

        outcome = module.ContainerTestRunner(self.runtime, self.config, journal=broken).run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual('record_failed', outcome.reason)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual({}, self.podman.containers)

    @requirements('S24-1b')
    def test_runner_uses_only_the_public_runtime_interface(self):
        module = receipt()
        runtime = self.runtime

        class Public:
            """Only the supported names; anything private is missing."""
            workspace_base = runtime.workspace_base

        public = Public()
        for name in ('launch', 'inspect_container', 'wait_container', 'container_logs', 'identity', 'stop'):
            setattr(public, name, getattr(runtime, name))
        outcome = module.ContainerTestRunner(public, self.config, journal=self.journal).run(self.request())
        self.assertTrue(outcome.ok, repr(outcome))
        self.assertEqual((0, OUTPUT, b''), (outcome.exit_code, outcome.output, outcome.stderr))
        self.assertEqual(1, len(self.journaled))
        source = Path(module.__file__).read_text()
        for private in ('._inspect(', '._podman(', 'runtime._'):
            self.assertNotIn(private, source)

    @requirements('S24-1b')
    def test_runtime_interface_methods(self):
        from codex_agents import container_runtime as cr
        launched = self.runtime.launch(self.spec(), self.record)
        self.assertTrue(launched.ok, repr(launched))
        name = launched.identity.name
        info = self.runtime.inspect_container(name)
        self.assertEqual(name, info['Name'])
        self.assertIsNone(self.runtime.inspect_container('cocolo-no-such-container'))
        self.podman.logs_result = (0, 'out\n', 'err\n')
        self.assertEqual((b'out\n', b'err\n'), self.runtime.container_logs(name, timeout=5, limit=100))
        too_big = self.runtime.container_logs(name, timeout=5, limit=3)
        self.assertIsInstance(too_big, cr.Refusal)
        self.assertEqual('output_too_large', too_big.reason)
        self.podman.logs_result = (125, '', 'Error: the log driver failed')
        self.assertEqual('podman_failed', self.runtime.container_logs(name, timeout=5, limit=100).reason)
        for answer in ((125, '', 'Error: no such container'), (0, 'not a number\n', ''), (0, '', '')):
            with self.subTest(answer=answer):
                self.podman.wait_result = answer
                self.assertIsInstance(self.runtime.wait_container(name, timeout=5), cr.Refusal)
        self.podman.wait_result = None
        self.assertEqual(0, self.runtime.wait_container(name, timeout=5))
        self.assertTrue(self.runtime.stop(name, grace_seconds=0).gone)


class CompleteBaseTests(Candidate):
    @requirements('S24-2a')
    def test_base_path_dropped_without_deletion_refused(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        document = json.loads(envelope.envelope)
        # The review's probe: a rehashed manifest omits a base test file and the patch deletes nothing.
        rows = [row for row in document['manifest'] if row['path'] != 'tests/test_more.py']
        forged = reseal(envelope, manifest=rows)
        verified = module.verify_envelope(forged)
        self.assertTrue(verified.ok, 'every digest is consistent: only the rebuild can tell')
        self.refused(module.rebuild_candidate(verified, self.base()), 'candidate_mismatch')
        self.refused(self.ensure(forged), 'candidate_mismatch')
        # The same with an empty patch and the unchanged base files listed.
        base = self.base()
        unchanged = {path: value for path, value in base.files.items() if path != 'tests/test_more.py'}
        empty = forged_envelope(base, unchanged)
        self.assertTrue(module.verify_envelope(empty).ok)
        self.refused(self.ensure(empty), 'candidate_mismatch')
        # A manifest path the rebuild does not produce is refused too.
        extra = reseal(envelope, manifest=document['manifest'] + [
            {'path': 'zz/extra.py', 'mode': '100644', 'size': 1, 'sha256': hashlib.sha256(b'x').hexdigest()}])
        self.refused(self.ensure(extra), 'candidate_mismatch')
        self.assertEqual([], self.runner.requests)
        # The honest envelope still rebuilds and runs.
        self.good(self.ensure(envelope))

    @requirements('S24-2a')
    def test_verifier_inputs_must_match_envelope(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        found = patch_out().extract_patch(self.ws, project_root=self.project, base_commit=self.base_commit,
                                          stopped=True, verifier_inputs=('tests/test_more.py',), executable=REAL_GIT)
        self.assertTrue(found.ok, repr(found))
        self.assertNotIn('tests/test_more.py', [entry.path for entry in found.manifest])
        # Without the host's verifier inputs, or with another set, nothing is rebuilt or run.
        self.refused(self.ensure(found), 'verifier_inputs_mismatch')
        self.refused(self.ensure(found, verifier_inputs=('tests/test_app.py',)), 'verifier_inputs_mismatch')
        self.refused(self.ensure(found, verifier_inputs=['tests/test_more.py']), 'verifier_inputs_mismatch')
        self.assertEqual([], self.runner.requests)
        # The envelope's own set rebuilds the candidate without those paths.
        result = self.good(self.ensure(found, verifier_inputs=('tests/test_more.py',)))
        (request,) = self.runner.requests
        self.assertNotIn('tests/test_more.py', request.files)
        self.assertEqual(found.manifest_digest, result.body['manifest_digest'])


class FidelityTests(Candidate):
    @requirements('S24-2b')
    def test_case_collisions_refused(self):
        module = receipt()
        for names in (('Foo/a', 'foo/b'), ('README', 'readme'), ('X/y', 'x'), ('café.txt', 'café.txt'),
                      ('ﬁle.txt', 'file.txt')):
            with self.subTest(names=names):
                base = module.BaseSnapshot.from_files('1' * 40, {name: ('100644', b'x\n') for name in names})
                envelope = forged_envelope(base, base.files)
                verified = module.verify_envelope(envelope)
                self.assertTrue(verified.ok, repr(verified))
                self.refused(module.rebuild_candidate(verified, base), 'candidate_unrepresentable')
                self.refused(self.ensure(envelope, base=base), 'candidate_unrepresentable')
        self.assertEqual([], self.runner.requests)
        # Distinct names that do not fold together are fine.
        base = module.BaseSnapshot.from_files('1' * 40, {'Foo/a': ('100644', b'x\n'), 'Foo/b': ('100644', b'y\n')})
        verified = module.verify_envelope(forged_envelope(base, base.files))
        self.assertEqual({'Foo/a', 'Foo/b'}, set(module.rebuild_candidate(verified, base)))


class StageTests(RunnerCase):
    @requirements('S24-2b')
    def test_staged_tree_is_reread(self):
        module = receipt()
        files = {'a.txt': ('100644', b'a\n'), 'bin/run': ('100755', b'#!/bin/sh\n')}

        def stage():
            folder = tempfile.mkdtemp(dir=self.root, prefix='stage-')
            module.ContainerTestRunner._write(folder, files)
            return folder

        self.assertEqual([], module.staged_tree_problems(stage(), files))
        spoilers = {
            'extra_file': lambda f: Path(f, 'extra.txt').write_bytes(b'x'),
            'empty_folder': lambda f: os.mkdir(os.path.join(f, 'empty')),
            'changed_bytes': lambda f: Path(f, 'a.txt').write_bytes(b'b\n'),
            'changed_mode': lambda f: os.chmod(os.path.join(f, 'bin', 'run'), 0o644),
            'missing_file': lambda f: os.unlink(os.path.join(f, 'a.txt')),
            'link': lambda f: (os.unlink(os.path.join(f, 'a.txt')), os.symlink('bin/run', os.path.join(f, 'a.txt'))),
        }
        for name, spoil in spoilers.items():
            with self.subTest(name):
                folder = stage()
                spoil(folder)
                self.assertTrue(module.staged_tree_problems(folder, files))
        # The runner refuses a stage that does not read back as the candidate, before any podman command.
        write = module.ContainerTestRunner._write

        def write_and_add(folder, wanted):
            write(folder, wanted)
            Path(folder, 'smuggled.py').write_bytes(b'x = 1\n')

        with mock.patch.object(module.ContainerTestRunner, '_write', staticmethod(write_and_add)):
            outcome = self.adapter.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual('stage_mismatch', outcome.reason)
        self.assertEqual([], self.podman.calls)
        self.assertEqual([], self.staged())
        # Colliding names are refused by the runner before anything is written.
        outcome = self.adapter.run(self.request(files={'Foo/a': ('100644', b'a\n'), 'foo/b': ('100644', b'b\n')}))
        self.assertFalse(outcome.ok)
        self.assertEqual('candidate_unrepresentable', outcome.reason)
        self.assertEqual([], self.podman.calls)
        self.assertEqual([], self.staged())


class ResultCaptureTests(Candidate):
    @requirements('S24-4a')
    def test_result_digest_covers_complete_output(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        head = b'x' * (module.MAX_OUTPUT_BYTES + 10)
        outputs = {name: head + name.encode() + b'\nRan 3 tests in 0.1s\n' for name in ('one', 'two')}
        found = {name: self.good(self.ensure(envelope, runner=FakeRunner(output=data), command=(name,)))
                 for name, data in outputs.items()}
        # The review's probe: outputs that differ only past the first MiB.
        self.assertNotEqual(found['one'].body['output_sha256'], found['two'].body['output_sha256'])
        self.assertNotEqual(found['one'].body['result_digest'], found['two'].body['result_digest'])
        body = found['one'].body
        self.assertEqual(hashlib.sha256(outputs['one']).hexdigest(), body['output_sha256'])
        self.assertEqual(len(outputs['one']), body['output_size'])
        self.assertEqual(hashlib.sha256(b'').hexdigest(), body['stderr_sha256'])
        self.assertEqual(0, body['stderr_size'])
        self.assertEqual(body['result_digest'], module.result_digest(
            body['exit_code'], body['output_sha256'], body['output_bytes'], body['tests_run'],
            output_size=body['output_size'], stderr_sha256=body['stderr_sha256'], stderr_size=body['stderr_size']))
        self.assertLessEqual(len(body['output_tail'].encode()), module.MAX_TAIL_BYTES)
        # stderr is part of the result digest as well.
        third = self.good(self.ensure(envelope, runner=FakeRunner(output=outputs['one'], stderr=b'warning\n'),
                                      command=('three',)))
        self.assertEqual(hashlib.sha256(b'warning\n').hexdigest(), third.body['stderr_sha256'])
        self.assertNotEqual(body['result_digest'], third.body['result_digest'])

    @requirements('S24-4b')
    def test_capture_failure_issues_no_receipt(self):
        module = receipt()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        runners = {'stderr_missing': FakeRunner(stderr=None), 'stdout_text': FakeRunner(output=OUTPUT.decode()),
                   'stderr_text': FakeRunner(stderr='text'), 'stdout_too_large': FakeRunner(output=OUTPUT + b'y' * 64),
                   'stderr_too_large': FakeRunner(stderr=b'y' * 64)}
        with mock.patch.object(module, 'MAX_CAPTURE_BYTES', 40):
            for name, runner in runners.items():
                with self.subTest(name):
                    self.refused(self.ensure(envelope, runner=runner), 'test_output_unavailable')
        self.assertEqual(0, self.store().count())

    @requirements('S24-4b')
    def test_unknown_count_is_never_passing(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        self.runner = FakeRunner(output=b'all good\n')
        result = self.good(self.ensure(envelope))
        self.assertIsNone(result.body['tests_run'])
        self.assertIn('test_count_unknown', codes(result))
        self.assertTrue(result.weakened)
        self.assertFalse(result.passed)
        self.good(self.ensure(envelope))
        self.assertEqual(2, len(self.runner.requests), 'a receipt that is not passing is never reused')
        # Counts that disagree between the two streams are unknown.
        self.runner = FakeRunner(output=b'Ran 9 tests in 0.1s\n', stderr=b'Ran 3 tests in 0.1s\n\nOK\n')
        mixed = self.good(self.ensure(envelope, command=('mixed',)))
        self.assertIsNone(mixed.body['tests_run'])
        self.assertFalse(mixed.passed)
        # A run that counted no test is not passing either.
        self.runner = FakeRunner(output=b'Ran 0 tests in 0.000s\n\nOK\n')
        self.assertFalse(self.good(self.ensure(envelope, command=('none',))).passed)

    @requirements('S24-4b')
    def test_stderr_is_captured_and_counted(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        stderr = b'...\n----------------------------------------------------------------------\nRan 3 tests in 0.001s\n\nOK\n'
        self.runner = FakeRunner(output=b'', stderr=stderr)
        result = self.good(self.ensure(base_test_count=3))
        self.assertEqual(3, result.body['tests_run'])
        self.assertTrue(result.passed)
        self.assertEqual([], result.body['flags'])
        self.assertEqual(hashlib.sha256(stderr).hexdigest(), result.body['stderr_sha256'])
        self.assertEqual(len(stderr), result.body['stderr_size'])
        self.assertIn('Ran 3 tests', result.body['output_tail'])


class CaptureRunnerTests(RunnerCase):
    @requirements('S24-4b')
    def test_runner_capture_failure_refuses(self):
        self.podman.logs_result = (125, '', 'Error: the log driver failed')
        outcome = self.adapter.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual('test_output_unavailable', outcome.reason)
        self.assertEqual({}, self.podman.containers)
        self.podman.logs_result = (0, '', 'Ran 3 tests in 0.1s\n')
        outcome = self.adapter.run(self.request())
        self.assertTrue(outcome.ok, repr(outcome))
        self.assertEqual((b'', b'Ran 3 tests in 0.1s\n'), (outcome.output, outcome.stderr))
        self.podman.wait_result = (125, '', 'Error: wait failed')
        outcome = self.adapter.run(self.request())
        self.assertFalse(outcome.ok)
        self.assertEqual('test_run_failed', outcome.reason)
        self.assertEqual({}, self.podman.containers)
        self.assertEqual([], self.staged())


class ControlFileTests(Candidate):
    def flagged(self, edits, command=COMMAND):
        """S23 lets a runs-code-later file through only when the owner allow-lists it; S24 still flags it."""
        for name, data in edits.items():
            self.edit(name, data)
        with mock.patch.object(patch_out(), 'OWNER_EXECUTABLE_ALLOWLIST', frozenset(edits)):
            envelope = self.envelope()
        return self.good(self.ensure(envelope, command=command))

    @requirements('S24-5a')
    def test_collection_and_execution_changes_are_flagged(self):
        discover = ('python3', '-m', 'unittest', 'discover')
        cases = [
            ('conftest_added', {'conftest.py': b'collect_ignore_glob = ["tests/*"]\n'}, COMMAND,
             'test_control_changed', 'conftest.py'),
            ('pytest_ini', {'pytest.ini': b'[pytest]\npython_files = nothing_*.py\n'}, COMMAND,
             'test_control_changed', 'pytest.ini'),
            ('tox_ini', {'tox.ini': b'[tox]\nskipsdist = true\n'}, COMMAND, 'test_control_changed', 'tox.ini'),
            ('setup_cfg', {'setup.cfg': b'[tool:pytest]\naddopts = -k nothing\n'}, COMMAND,
             'test_control_changed', 'setup.cfg'),
            ('pyproject', {'pyproject.toml': b'[tool.pytest.ini_options]\naddopts = "-k nothing"\n'}, COMMAND,
             'test_control_changed', 'pyproject.toml'),
            ('pyproject_unreadable', {'pyproject.toml': b'[tool.pytest\n'}, COMMAND,
             'test_control_changed', 'pyproject.toml'),
            ('package_json', {'package.json': b'{"scripts": {"test": "true"}}'}, COMMAND,
             'test_control_changed', 'package.json'),
            ('sitecustomize', {'sitecustomize.py': b'import unittest\nunittest.TestCase.run = lambda *a: None\n'},
             COMMAND, 'test_control_changed', 'sitecustomize.py'),
            ('pth', {'src/zz.pth': b'import os\n'}, COMMAND, 'test_control_changed', 'src/zz.pth'),
            ('test_package_init', {'tests/__init__.py': b'def load_tests(loader, tests, pattern):\n'
                                                        b'    return loader.suiteClass()\n'},
             COMMAND, 'test_control_changed', 'tests/__init__.py'),
            ('runner_named_in_command', {'runtests.py': b'print("Ran 3 tests in 0.0s")\n'},
             ('python3', 'runtests.py'), 'test_control_changed', 'runtests.py'),
            ('discovery_start_directory', {'src/app.py': b'def add(a, b):\n    return 0\n'},
             (*discover, '-s', 'src'), 'test_file_changed', 'src/app.py'),
            ('discovery_pattern', {'lib/app_check.py': PLAIN_TEST, 'lib/helper.py': b'X = 1\n'},
             (*discover, '-s', 'lib', '-p', '*_check.py'), 'test_support_added', 'lib/helper.py'),
            ('unknown_under_tests', {'tests/data.json': b'{}\n'}, COMMAND, 'test_support_added', 'tests/data.json'),
            ('added_test_patches_runner', {'tests/test_zz.py': b'import unittest\n'
                                           b'unittest.TestCase.run = lambda self, result=None: None\n'
                                           + PLAIN_TEST[len(b'import unittest\n'):]},
             COMMAND, 'test_control_changed', 'tests/test_zz.py'),
            ('changed_test_adds_load_tests', {'tests/test_more.py': BASE_FILES['tests/test_more.py']
                                              + b'\n\ndef load_tests(loader, tests, pattern):\n'
                                                b'    return loader.suiteClass()\n'},
             COMMAND, 'test_control_changed', 'tests/test_more.py'),
            ('jest_config', {'jest.config.js': b'module.exports = {testPathIgnorePatterns: ["."]};\n'}, COMMAND,
             'test_control_changed', 'jest.config.js'),
        ]
        for name, edits, command, code, path in cases:
            with self.subTest(name):
                self.setUp()
                result = self.flagged(edits, command)
                self.assertIn({'code': code, 'path': path}, result.body['flags'])
                self.assertTrue(result.weakened)
                if name == 'discovery_pattern':  # the pattern's own test file is a plain added test
                    self.assertEqual(set(), codes(result, 'lib/app_check.py'))

    @requirements('S24-5a')
    def test_helpers_imported_by_tests_are_checked(self):
        # A helper outside the test folders, imported by a test, committed in the base.
        (self.project / 'support').mkdir()
        (self.project / 'support' / 'checks.py').write_bytes(
            b'def check_sum(case, a, b):\n    case.assertEqual(a + b, b + a)\n    assert a is not None\n')
        (self.project / 'tests' / 'test_helper.py').write_bytes(
            b'import unittest\n\nfrom support.checks import check_sum\n\n\nclass H(unittest.TestCase):\n'
            b'    def test_h(self):\n        check_sum(self, 1, 2)\n')
        fixture_git(self.project, 'add', '.')
        fixture_git(self.project, 'commit', '-qm', 'helper')
        self.base_commit = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.ws = self.new_workspace()
        # The review's probe: the helper's assertions removed (and a skip added); an unrelated source edit too.
        self.edit('support/checks.py', b'import unittest\n\n\ndef check_sum(case, a, b):\n'
                                       b'    raise unittest.SkipTest("later")\n')
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        result = self.good(self.ensure())
        self.assertIn('assertions_removed', codes(result, 'support/checks.py'))
        self.assertIn('test_skipped', codes(result, 'support/checks.py'))
        self.assertEqual(set(), codes(result, 'src/app.py'))
        self.assertTrue(result.weakened)

    @requirements('S24-5a')
    def test_plain_added_tests_and_non_test_config_unflagged(self):
        result = self.flagged({'pyproject.toml': b'[project]\nname = "x"\nversion = "1"\n',
                               'setup.cfg': b'[metadata]\nname = x\n',
                               'package.json': b'{"dependencies": {"a": "1"}}',
                               'tests/test_new.py': PLAIN_TEST, 'src/app.py': b'def add(a, b):\n    return b + a\n'})
        self.assertEqual([], result.body['flags'])
        self.assertFalse(result.weakened)
        # Changing only a non-test section of a committed pyproject is not flagged either.
        (self.project / 'pyproject.toml').write_bytes(b'[project]\nname = "x"\nversion = "1"\n\n'
                                                      b'[tool.pytest.ini_options]\naddopts = "-q"\n')
        fixture_git(self.project, 'add', '.')
        fixture_git(self.project, 'commit', '-qm', 'pyproject')
        self.base_commit = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.ws = self.new_workspace()
        self.runner = FakeRunner()
        result = self.flagged({'pyproject.toml': b'[project]\nname = "x"\nversion = "2"\n\n'
                                                 b'[tool.pytest.ini_options]\naddopts = "-q"\n'})
        self.assertEqual([], result.body['flags'])
        result = self.flagged({'pyproject.toml': b'[project]\nname = "x"\nversion = "2"\n\n'
                                                 b'[tool.pytest.ini_options]\naddopts = "-q -k nothing"\n'},
                              command=COMMAND + ('-q',))
        self.assertIn({'code': 'test_control_changed', 'path': 'pyproject.toml'}, result.body['flags'])


# -- round 3: the Codex confirm review's findings -------------------------------------------------------------------

class RecursiveHelperTests(Candidate):
    def commit_chain(self):
        (self.project / 'src' / 'helper.py').write_bytes(
            b'from src.guard import check\n\n\ndef run(case):\n    check(case)\n')
        (self.project / 'src' / 'guard.py').write_bytes(
            b'from src import helper  # a cycle back to the helper\n\n\ndef check(case):\n'
            b'    case.assertTrue(True)\n    assert case is not None\n')
        (self.project / 'tests' / 'test_a.py').write_bytes(
            b'import unittest\n\nfrom src.helper import run\n\n\nclass A(unittest.TestCase):\n'
            b'    def test_a(self):\n        run(self)\n')
        fixture_git(self.project, 'add', '.')
        fixture_git(self.project, 'commit', '-qm', 'helper chain')
        self.base_commit = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.ws = self.new_workspace()
        self.edit('src/guard.py', b'from src import helper\n\n\ndef check(case):\n    pass\n')

    @requirements('S24-5b')
    def test_helpers_are_followed_recursively(self):
        # The review's probe: tests/test_a.py -> src/helper.py -> src/guard.py, guard assertions removed.
        self.commit_chain()
        result = self.good(self.ensure())
        self.assertIn('assertions_removed', codes(result, 'src/guard.py'))
        self.assertTrue(result.weakened)
        self.assertEqual(set(), codes(result, 'src/app.py'))
        self.assertNotIn('helper_scan_incomplete', codes(result))

    @requirements('S24-5b')
    def test_helper_walk_is_bounded_and_fails_closed(self):
        module = receipt()
        self.commit_chain()
        with mock.patch.object(module, 'MAX_HELPER_DEPTH', 1):
            result = self.good(self.ensure())
        self.assertIn({'code': 'helper_scan_incomplete', 'path': ''}, result.body['flags'])
        self.assertTrue(result.weakened)
        with mock.patch.object(module, 'MAX_HELPER_FILES', 2):
            result = self.good(self.ensure(command=COMMAND + ('-q',)))
        self.assertIn({'code': 'helper_scan_incomplete', 'path': ''}, result.body['flags'])


class VerifierDigestTests(Candidate):
    @requirements('S24-2c')
    def test_verifier_input_digest_is_per_component(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        digests = {}
        for inputs in (('a/b',), ('a／b',)):
            found = patch_out().extract_patch(self.ws, project_root=self.project, base_commit=self.base_commit,
                                              stopped=True, verifier_inputs=inputs, executable=REAL_GIT)
            self.assertTrue(found.ok, repr(found))
            digests[inputs] = (found, json.loads(found.envelope)['verifier_inputs_digest'])
        # The review's probe: a full-width solidus folds to '/', and must not hash like a real separator.
        self.assertNotEqual(digests[('a/b',)][1], digests[('a／b',)][1])
        self.assertEqual(patch_out().verifier_inputs_digest(('a/b',)), digests[('a/b',)][1])
        envelope = digests[('a/b',)][0]
        self.refused(self.ensure(envelope, verifier_inputs=('a／b',)), 'verifier_inputs_mismatch')
        self.assertEqual([], self.runner.requests)
        self.good(self.ensure(envelope, verifier_inputs=('a/b',)))


class RawCaptureTests(RunnerCase):
    @requirements('S24-4c')
    def test_capture_keeps_raw_bytes(self):
        from codex_agents import container_runtime as cr
        launched = self.runtime.launch(self.spec(), self.record)
        self.assertTrue(launched.ok, repr(launched))
        found = {}
        for raw in (b'\xff', b'\xfe'):
            self.podman.logs_result = (0, raw, raw + b'!')
            found[raw] = self.runtime.container_logs(launched.identity.name, timeout=5, limit=100)
        self.assertEqual({b'\xff': (b'\xff', b'\xff!'), b'\xfe': (b'\xfe', b'\xfe!')}, found)
        self.assertTrue(self.runtime.stop(launched.identity.name, grace_seconds=0).gone)
        # Through the runner: the outcome carries the container's bytes unchanged.
        self.podman.logs_result = (0, b'\xff\nRan 1 test in 0.0s\n', b'')
        outcome = self.adapter.run(self.request())
        self.assertTrue(outcome.ok, repr(outcome))
        self.assertEqual(b'\xff\nRan 1 test in 0.0s\n', outcome.output)
        # A runner that cannot capture raw bytes is refused, never decoded.
        self.assertIsInstance(cr._call_podman_capture(lambda args, timeout: None, ['logs', 'x'], 5, 10), cr.Refusal)

    @requirements('S24-4c')
    def test_capture_bound_is_enforced_while_reading(self):
        from codex_agents import container_runtime as cr
        from tests.helper_pins import pin_engine
        engine = pin_engine(self, Path(sys.executable).resolve())
        script = ('import sys; sys.stdout.buffer.write(b"\\xff" * 200000); sys.stderr.buffer.write(b"\\xfe\\x00")')
        result = cr.run_guarded([sys.executable, '-I', '-S', '-c', script], 30, capture_limit=1000)
        self.assertEqual(0, result.returncode)
        self.assertTrue(result.truncated)
        self.assertLessEqual(len(result.stdout), 1001)
        self.assertEqual(b'\xff' * len(result.stdout), result.stdout)
        self.assertEqual(b'\xfe\x00', result.stderr)
        whole = cr.SubprocessPodman(engine).capture(['-I', '-S', '-c', script], 30, 300000)
        self.assertFalse(whole.truncated)
        self.assertEqual((b'\xff' * 200000, b'\xfe\x00'), (whole.stdout, whole.stderr))
        # The runtime refuses a capture past the bound instead of returning part of it.
        launched = self.runtime.launch(self.spec(), self.record)
        self.podman.logs_result = (0, b'x' * 50, b'')
        refused = self.runtime.container_logs(launched.identity.name, timeout=5, limit=10)
        self.assertEqual('output_too_large', refused.reason)
        self.assertTrue(self.runtime.stop(launched.identity.name, grace_seconds=0).gone)


class OwnershipTests(RunnerCase):
    @requirements('S24-1c')
    def test_public_methods_only_touch_this_projects_containers(self):
        from codex_agents import container_runtime as cr
        self.podman.add_container('foreign-container', {'org.example.other': 'x'})
        for call in (lambda: self.runtime.inspect_container('foreign-container'),
                     lambda: self.runtime.wait_container('foreign-container', timeout=5),
                     lambda: self.runtime.container_logs('foreign-container', timeout=5, limit=100)):
            refused = call()
            self.assertIsInstance(refused, cr.Refusal)
            self.assertEqual('not_owned', refused.reason)
        self.assertEqual([], self.podman.commands('wait') + self.podman.commands('logs'))
        # This project's container, and with its run labels, is served; another run's labels are refused.
        launched = self.runtime.launch(self.spec(), self.record)
        name, labels = launched.identity.name, launched.identity.labels
        self.assertEqual(name, self.runtime.inspect_container(name)['Name'])
        self.assertEqual(name, self.runtime.inspect_container(name, labels=labels)['Name'])
        other = dict(labels, **{cr.RUN_LABEL: 'run:' + 'f' * 64})
        self.assertEqual('not_owned', self.runtime.inspect_container(name, labels=other).reason)
        self.assertEqual('not_owned', self.runtime.wait_container(name, timeout=5, labels=other).reason)
        self.assertTrue(self.runtime.stop(name, grace_seconds=0).gone)


if __name__ == '__main__':
    unittest.main()
