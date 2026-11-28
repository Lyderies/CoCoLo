"""S25: exact review binding and atomic RS-D custody; no sockets or real providers."""
from __future__ import annotations

from contextlib import closing
from copy import deepcopy
from dataclasses import replace
import hashlib
import base64
import importlib
import json
import shutil
import sqlite3
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.learning_support import assignment, result
from tests.test_project_history import binding, PROJECT_A
from tests import test_result_publication as publication
from tests.test_result_publication import observation
from tests.test_s17c_provider_adapters import configuration, raw_result

from codex_agents import patch_out as po, test_receipt as tr, workspace as ws
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import canonical_json
from codex_agents.model_catalogue import load_catalogue
from codex_agents.project_history import ProjectHistory
from codex_agents.provider_registry import load_registry
from codex_agents.result_contracts import MAX_RESULT_BODY_BYTES

COMMAND = ('python3', '-m', 'unittest', 'discover')
IMAGE = 'python@sha256:' + 'a' * 64


class FakeRunner:
    def run(self, request):
        return tr.RunOutcome(0, b'Ran 3 tests in 0.001s\nOK\n',
            {'HostConfig': {'NetworkMode': 'none', 'Init': True, 'ReadonlyRootfs': True},
             'NetworkSettings': {'Networks': {}}}, b'', request.image)


def forged_envelope(base, files, *, patch):
    manifest = tuple(row[0] for _, row in sorted(files_for_patch(files).items()))
    digest = po._manifest_digest(manifest)
    pdigest = hashlib.sha256(patch).hexdigest()
    document = {'format': 1, 'child_id': 'fixture', 'workspace_identity': [1, 2],
                'verifier_inputs_digest': po.verifier_inputs_digest(()), 'allowlist_digest': '0' * 64,
                'base_commit': base.commit, 'base_manifest_digest': base.manifest_digest,
                'manifest': [vars(row) for row in manifest], 'manifest_digest': digest,
                'patch': base64.b64encode(patch).decode('ascii'), 'patch_digest': pdigest}
    return po.PatchEnvelope(base.commit, base.manifest_digest, manifest, digest, patch, pdigest,
                            canonical_json(document))


WHY = 'Internal record/custody seam on real temporary stores with fake execution, never native authority.'


def api():
    return importlib.import_module('codex_agents.review_binding')


def files_for_patch(files):
    return {p: (ws.ManifestEntry(p, mode, len(data), hashlib.sha256(data).hexdigest()), data)
            for p, (mode, data) in files.items()}


class ReviewBindingTests(unittest.TestCase):
    def setUp(self):
        self.fixture = publication.ResultPublicationTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.directory.parent
        self.base = tr.BaseSnapshot.from_files('a' * 40, {
            'src/change.py': ('100644', b'old\x00bytes\xff'),
            'src/delete.py': ('100755', b'delete\n'),
            'src/mode.py': ('100644', b'mode\n'),
            'README.md': ('100644', b'unchanged\n'),
        })
        self.candidate = {'src/change.py': ('100644', b'new\x00bytes\xfe'),
                          'src/add.py': ('100644', b'added\n'),
                          'src/mode.py': ('100755', b'mode\n'),
                          'README.md': ('100644', b'unchanged\n')}
        patch = po._patch(files_for_patch(self.base.files), files_for_patch(self.candidate),
                          'sha1', po.MAX_PATCH_BYTES, time.monotonic() + 10, ('src/mode.py', 'src/delete.py'))
        self.envelope = forged_envelope(self.base, self.candidate, patch=patch)
        self.receipts = tr.ReceiptStore(self.root / 'receipts')
        self.receipt = tr.ensure_receipt(self.envelope, base=self.base, command=COMMAND, runner=FakeRunner(),
                                         store=self.receipts, image=IMAGE)
        self.assertTrue(self.receipt.ok)
        registry, catalogue, adapters = configuration()
        # Prefixes deliberately lie: both ownership decisions must come from catalogue/adapter identity.
        catalogue['models'][0]['id'] = 'gpt-looks-codex-but-is-claude'
        catalogue['models'][0]['client_aliases']['claude-cli'] = 'claude-real-alias'
        catalogue['models'][1]['id'] = 'claude-looks-anthropic-but-is-codex'
        catalogue['models'][1]['client_aliases']['codex-cli'] = 'codex-real-alias'
        self.builder = catalogue['models'][1]['id']
        self.reviewer = catalogue['models'][0]['id']
        self.registry_data, self.catalogue_data, self.adapters = registry, catalogue, adapters
        self.load_configuration()
        self.target = binding()
        self.builder_record = {'schema_version': 1, 'provider': 'codex', 'requested_model': self.builder,
                               'adapter_version': '1.0.0', 'registry_revision': self.registry.revision,
                               'catalogue_revision': self.catalogue.revision, **raw_result()['stub_result']}

    def load_configuration(self):
        rpath, cpath = self.root / 'registry.json', self.root / 'catalogue.json'
        rpath.write_text(json.dumps(self.registry_data))
        cpath.write_text(json.dumps(self.catalogue_data))
        self.registry = load_registry(rpath, trusted_adapters=self.adapters)
        self.catalogue = load_catalogue(cpath, registry=self.registry)

    def inputs(self, **changes):
        values = dict(envelope=self.envelope, receipt=self.receipt, receipt_store=self.receipts,
                      base=self.base, builder_model=self.builder, builder_record=self.builder_record,
                      command=COMMAND, image=IMAGE, base_test_count=None,
                      run_id=self.target.run_id, attempt=self.target.attempt, reviewer_model=self.reviewer,
                      registry=self.registry, catalogue=self.catalogue, available_models=(self.reviewer,))
        values.update(changes)
        return values

    def review(self, **changes):
        request = api().review_request(**self.inputs())
        self.assertIsInstance(request, dict)
        review = {'binding': request, 'verdict': 'ready', 'reason': 'Independent fixture review.'}
        review.update(changes)
        return review

    def publish(self, *, review=None, number=1, captured=None, **changes):
        self.target = binding(number)
        return api().publish_review(self.fixture.store, binding(number), assignment(), result(), observation() if captured is None else captured,
                                    review=self.review() if review is None else review, **self.inputs(**changes))

    @requirements('S25-R2-1', why_not_scenario=WHY)
    def test_other_sealed_execution_expectations_refuse(self):
        for changes in ({'command': ['true']}, {'image': 'python@sha256:' + 'b' * 64},
                        {'base_test_count': 99}):
            with self.subTest(changes=changes):
                execution = {'command': COMMAND, 'image': IMAGE, 'base_test_count': None, **changes}
                other = tr.ensure_receipt(self.envelope, base=self.base, runner=FakeRunner(),
                                          store=self.receipts, **execution)
                self.assertTrue(other.ok)
                answer = api().review_request(**self.inputs(receipt=other))
                self.assertNotIsInstance(answer, dict)
                self.assertFalse(answer.ok)
        # The baseline is the caller's retained fact, including when a sealed
        # replacement omits it to hide a weakening signal.
        baseline = tr.ensure_receipt(self.envelope, base=self.base, runner=FakeRunner(),
                                    store=self.receipts, command=COMMAND, image=IMAGE, base_test_count=3)
        self.assertIsInstance(api().review_request(**self.inputs(receipt=baseline, base_test_count=3)), dict)
        self.assertFalse(api().review_request(**self.inputs(base_test_count=3)).ok)
        self.fixture.reserve()
        self.assertFalse(self.publish(receipt=other).ok)
        self.assertEqual((), self.fixture.store.pending_terminals())
        self.assertEqual([], list(self.fixture.directory.glob('.result-*')))

    @requirements('S25-R2-2', why_not_scenario=WHY)
    def test_self_rehashed_forged_undo_refuses_without_mutation(self):
        undo = api().make_undo(self.envelope, self.base)
        forged = deepcopy(undo)
        row = next(row for row in forged['changes'] if row['after'] is not None)
        row['after'] = {'mode': '100755', 'data': base64.b64encode(b'EVIL').decode('ascii')}
        evil = {**self.base.files, row['path']: ('100755', b'EVIL')}
        forged['target_manifest_digest'] = tr.BaseSnapshot.from_files(self.base.commit, evil).manifest_digest
        forged['digest'] = hashlib.sha256(canonical_json({k: v for k, v in forged.items()
                                                         if k != 'digest'})).hexdigest()
        before = deepcopy(self.candidate)
        answer = api().apply_undo(forged, self.candidate, base_commit=self.base.commit, envelope=self.envelope, base=self.base,
                                  patch_digest=self.envelope.patch_digest)
        self.assertNotIsInstance(answer, dict)
        self.assertFalse(answer.ok)
        self.assertEqual(before, self.candidate)
        self.assertEqual((), self.fixture.store.pending_terminals())
        self.assertEqual([], list(self.fixture.directory.glob('.result-*')))
        # Old callers holding just unkeyed hash strings cannot authorize undo.
        self.assertFalse(api().apply_undo(undo, self.candidate, base_commit=self.base.commit,
                                          patch_digest=self.envelope.patch_digest).ok)

    @requirements('S25-R2-3', why_not_scenario=WHY)
    def test_catalogue_reassignment_cannot_create_independence(self):
        moved = self.catalogue_data['models'][1]
        moved.update(provider='claude', client_aliases={'claude-cli': self.builder})
        self.catalogue_data['revision'] = 'catalogue-2'
        codex = deepcopy(moved)
        codex.update(id='new-codex-reviewer', provider='codex',
                     client_aliases={'codex-cli': 'new-codex-reviewer'})
        self.catalogue_data['models'].append(codex)
        self.load_configuration()
        answer = api().review_request(**self.inputs(reviewer_model=codex['id'], available_models=(codex['id'],)))
        self.assertNotIsInstance(answer, dict)
        self.assertFalse(answer.ok)

    @requirements('S25-R2-3', why_not_scenario=WHY)
    def test_captured_builder_pins_survive_revision_changes(self):
        self.registry_data['revision'] = 'registry-2'
        self.catalogue_data['revision'] = 'catalogue-2'
        self.adapters['installed.codex'].version = '2.0.0'
        self.registry_data['providers'][1]['adapter_version'] = '2.0.0'
        self.load_configuration()
        request = api().review_request(**self.inputs())
        self.assertEqual('1.0.0', request['builder_adapter_version'])
        self.assertEqual('registry-1', request['builder_registry_revision'])
        self.assertEqual('catalogue-1', request['builder_catalogue_revision'])
        self.assertEqual('registry-2', request['registry_revision'])
        self.assertEqual('catalogue-2', request['catalogue_revision'])
        captured = {**self.builder_record, 'provider': 'unknown-at-launch'}
        answer = api().review_request(**self.inputs(builder_record=captured))
        self.assertFalse(answer.ok)
        self.assertEqual('held', answer.state)
        self.assertIn('captured builder provider is unknown', answer.message)
        self.assertTrue(all(not adapter.calls for adapter in self.adapters.values()))

    @requirements('S25-R2-4', why_not_scenario=WHY)
    def test_request_binds_run_and_attempt(self):
        request = api().review_request(**self.inputs())
        self.assertEqual(binding().run_id, request.get('run_id'))
        self.assertEqual(binding().attempt, request.get('attempt'))
        self.fixture.reserve()
        for changed in ({'run_id': 'run-other'}, {'attempt': 2}, {'attempt': True}):
            with self.subTest(changed=changed):
                self.assertFalse(self.publish(**changed).ok)
        self.assertEqual((), self.fixture.store.pending_terminals())
        self.assertEqual([], list(self.fixture.directory.glob('.result-*')))

    @requirements('S25-R2-4', why_not_scenario=WHY)
    def test_read_reverifies_patch_and_receipt_digests(self):
        self.fixture.reserve()
        self.publish()
        body = json.loads(self.fixture.store.read_result(binding()))
        bundle = json.loads(body['summary'])
        for field, key in (('patch', 'patch_digest'), ('receipt', 'result_digest'),
                           ('receipt', 'seal'), ('review', 'binding')):
            with self.subTest(field=field, key=key):
                changed = deepcopy(bundle)
                changed[field][key] = 'f' * 64
                raw = canonical_json({**body, 'summary': canonical_json(changed).decode()})
                with mock.patch.object(self.fixture.store, 'read_result', return_value=raw):
                    with self.assertRaises(HistoryError):
                        api().read_review(self.fixture.store, binding())
        raw = canonical_json(body)
        for target in (binding(2), replace(binding(), attempt=2)):
            with self.subTest(target=target), mock.patch.object(self.fixture.store, 'read_result', return_value=raw):
                with self.assertRaises(HistoryError):
                    api().read_review(self.fixture.store, target)

    @requirements('S25-R2-4', why_not_scenario=WHY)
    def test_read_recovers_non_ascii_sealed_bytes_without_receipt_key(self):
        self.receipt = self.receipts.sign({**self.receipt.body, 'output_tail': 'résultat ✓'})
        self.fixture.reserve()
        self.publish()
        # Read verifies retained byte digests under RS-D custody, independently
        # of S24 folder pruning or today's provider installation.
        shutil.rmtree(self.receipts.root)
        bundle = api().read_review(self.fixture.store, binding())
        raw = tr._json(bundle['receipt'])
        self.assertEqual(self.receipt.to_bytes(), raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), bundle['review']['binding']['receipt_digest'])

    @requirements('S25-1', why_not_scenario=WHY)
    def test_each_binding_mismatch_refuses(self):
        module = api()
        review = self.review()
        self.fixture.reserve()
        for field in ('patch_digest', 'manifest_digest', 'base_commit', 'receipt_digest', 'test_result_digest',
                      'envelope_digest', 'base_manifest_digest', 'reviewer_provider', 'builder_provider',
                      'reviewer_adapter_version', 'builder_adapter_version', 'registry_revision', 'catalogue_revision',
                      'builder_model', 'reviewer_model'):
            with self.subTest(field=field):
                altered = deepcopy(review)
                altered['binding'][field] = 'different'
                answer = self.publish(review=altered)
                self.assertFalse(answer.ok)
                self.assertEqual('review_mismatch', answer.reason)
        self.assertEqual((), self.fixture.store.pending_terminals())
        self.assertEqual([], list(self.fixture.directory.glob('.result-*')))
        self.assertTrue(module.validate_review(review, review['binding']).ok)
        malformed = {**review, 'extra': True}
        self.assertFalse(module.validate_review(malformed, review['binding']).ok)

    @requirements('S25-1', why_not_scenario=WHY)
    def test_envelope_receipt_and_base_tamper_refuse(self):
        module = api()
        for changes in (
            {'envelope': replace(self.envelope, patch=self.envelope.patch + b'x')},
            {'receipt': replace(self.receipt, body={**self.receipt.body, 'result_digest': 'b' * 64})},
            {'base': replace(self.base, commit='b' * 40)},
            {'base': replace(self.base, files={**self.base.files, 'src/change.py': ('100644', b'wrong')})},
        ):
            with self.subTest(changes=changes):
                answer = module.review_request(**self.inputs(**changes))
                self.assertFalse(answer.ok)
        # A different, genuinely sealed result cannot be substituted under the original review.
        other = self.receipts.sign({**self.receipt.body, 'result_digest': 'c' * 64})
        self.fixture.reserve()
        self.assertFalse(self.publish(receipt=other).ok)
        self.assertEqual((), self.fixture.store.pending_terminals())

    @requirements('S25-2', why_not_scenario=WHY)
    def test_provider_identity_is_catalogue_owned(self):
        request = api().review_request(**self.inputs())
        self.assertEqual(('codex', 'claude'), (request['builder_provider'], request['reviewer_provider']))
        self.assertEqual(hashlib.sha256(self.receipt.to_bytes()).hexdigest(), request['receipt_digest'])
        self.assertEqual(self.receipt.body['result_digest'], request['test_result_digest'])
        self.assertEqual([], self.adapters['installed.claude'].calls)
        self.assertEqual([], self.adapters['installed.codex'].calls)

    @requirements('S25-2', why_not_scenario=WHY)
    def test_same_provider_is_not_independent(self):
        # Another MODEL on the same provider is still not independent.
        extra = deepcopy(self.catalogue_data['models'][1])
        extra.update(id='opaque-second-codex', client_aliases={'codex-cli': 'opaque-second-codex'})
        self.catalogue_data['models'].append(extra)
        self.load_configuration()
        answer = api().review_request(**self.inputs(reviewer_model=extra['id'], available_models=(extra['id'],)))
        self.assertFalse(answer.ok)
        self.assertEqual('not_independent', answer.reason)
        self.assertIn('not independent', answer.message)

    @requirements('S25-2', why_not_scenario=WHY)
    def test_no_other_provider_is_held(self):
        for available in ((), (self.builder,)):
            answer = api().review_request(**self.inputs(available_models=available))
            self.assertFalse(answer.ok)
            self.assertEqual('held', answer.state)
            self.assertIn('No other provider', answer.message)
        self.registry_data['providers'][0]['enabled'] = False
        self.load_configuration()
        answer = api().review_request(**self.inputs())
        self.assertEqual('held', answer.state)
        self.assertIn('No other provider', answer.message)
        answer = api().review_request(**self.inputs(builder_model='unknown'))
        self.assertFalse(answer.ok)

    @requirements('S25-1', why_not_scenario=WHY)
    def test_type_confusion_and_malformed_inputs_refuse(self):
        review = self.review()
        review['binding']['format'] = True  # bool == int must not weaken exact-byte binding.
        self.assertFalse(api().validate_review(review, self.review()['binding']).ok)
        review = self.review()
        review['binding'] = {'invalid': object()}
        self.assertFalse(api().validate_review(review, self.review()['binding']).ok)
        malformed = replace(self.base, files={'bad': ('100644', 'not bytes')})
        self.assertFalse(api().review_request(**self.inputs(base=malformed)).ok)
        malformed = replace(self.receipt, body=[])
        self.assertFalse(api().review_request(**self.inputs(receipt=malformed)).ok)

    @requirements('S25-2', why_not_scenario=WHY)
    def test_no_selected_reviewer_with_no_other_provider_is_held(self):
        answer = api().review_request(**self.inputs(reviewer_model=None, available_models=()))
        self.assertFalse(answer.ok)
        self.assertEqual('held', answer.state)
        self.assertIn('No other provider', answer.message)

    @requirements('S25-2', why_not_scenario=WHY)
    def test_finished_builder_need_not_still_be_enabled(self):
        self.registry_data['providers'][1]['enabled'] = False
        self.load_configuration()
        request = api().review_request(**self.inputs())
        self.assertIsInstance(request, dict)
        self.assertEqual(('codex', 'claude'), (request['builder_provider'], request['reviewer_provider']))

    @requirements('S25-3', why_not_scenario=WHY)
    def test_undo_is_exact_reverse(self):
        undo = api().make_undo(self.envelope, self.base)
        self.assertEqual(self.base.commit, undo['base_commit'])
        self.assertEqual(self.envelope.patch_digest, undo['patch_digest'])
        restored = api().apply_undo(undo, self.candidate, base_commit=self.base.commit, envelope=self.envelope, base=self.base,
                                    patch_digest=self.envelope.patch_digest)
        self.assertEqual(self.base.files, restored)
        self.assertEqual({'src/change.py', 'src/add.py', 'src/delete.py', 'src/mode.py'},
                         {row['path'] for row in undo['changes']})

    @requirements('S25-3', why_not_scenario=WHY)
    def test_changed_undo_input_refuses(self):
        undo = api().make_undo(self.envelope, self.base)
        for candidate, base, patch in (
            ({**self.candidate, 'README.md': ('100644', b'owner edit')}, self.base.commit, self.envelope.patch_digest),
            (self.candidate, 'b' * 40, self.envelope.patch_digest),
            (self.candidate, self.base.commit, 'b' * 64),
        ):
            answer = api().apply_undo(undo, candidate, base_commit=base, patch_digest=patch,
                                      envelope=self.envelope, base=self.base)
            self.assertFalse(answer.ok)
        altered = deepcopy(undo)
        altered['changes'][0]['before'] = None
        self.assertFalse(api().apply_undo(altered, self.candidate, base_commit=self.base.commit, envelope=self.envelope, base=self.base,
                                          patch_digest=self.envelope.patch_digest).ok)

    @requirements('S25-3', why_not_scenario=WHY)
    def test_restart_keeps_all_records_and_retry_identity(self):
        self.fixture.reserve()
        first = self.publish()
        raw = self.fixture.store.read_result(binding())
        deadline = self.fixture.store.result_reservation(binding()).retained_until_ms
        self.fixture.store.close()
        self.fixture.now = 1500
        self.fixture.store = self.fixture.open()
        bundle = api().read_review(self.fixture.store, binding())
        self.assertEqual(json.loads(self.envelope.envelope), bundle['patch'])
        self.assertEqual(json.loads(self.receipt.to_bytes()), bundle['receipt'])
        self.assertEqual(self.review(), bundle['review'])
        self.assertEqual(self.base.files, api().apply_undo(bundle['undo'], self.candidate,
                         base_commit=self.base.commit, patch_digest=self.envelope.patch_digest,
                         envelope=self.envelope, base=self.base))
        self.assertEqual(first, self.publish())
        self.assertEqual(raw, self.fixture.store.read_result(binding()))
        self.assertEqual(deadline, self.fixture.store.result_reservation(binding()).retained_until_ms)
        changed = self.review(reason='Changed review must not replace custody.')
        with self.assertRaisesRegex(HistoryError, 'history_conflict'):
            self.publish(review=changed)
        self.assertEqual((first,), self.fixture.store.pending_terminals())

    @requirements('S25-3', why_not_scenario=WHY)
    def test_crash_before_body_and_before_commit(self):
        from tests import test_publication_replay as replay
        fixture = replay.ReplayFixture(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for number, method in ((1, '_write_result_file'), (2, '_commit_publication_locked')):
            with self.subTest(method=method):
                fixture.bound(number)
                target = replay.claim_binding(number)
                self.target = target

                def publish():
                    return api().publish_review(fixture.store, target, assignment(), result(),
                        observation(bridge_run_id=target.claim_id), review=self.review(), **self.inputs())

                with mock.patch.object(fixture.store, method, side_effect=replay.Stop()):
                    with self.assertRaises(replay.Stop):
                        publish()
                with self.assertRaises(HistoryError):
                    api().read_review(fixture.store, target)
                fixture.successor()
                if number == 2:
                    fixture.store.replay_publication(target)
                delivery = publish()
                self.assertEqual(self.review(), api().read_review(fixture.store, target)['review'])
                self.assertEqual(1, sum(item.record_id == delivery.record_id
                                        for item in fixture.store.pending_terminals()))

    @requirements('S25-4', why_not_scenario=WHY)
    def test_private_copy_restore_keeps_bundle_and_older_result(self):
        self.fixture.reserve()
        self.publish()
        self.fixture.store.reserve_result(binding(2), assignment(), hard_deadline_at_ms=2000)
        old = canonical_json(result())
        self.fixture.store.publish_result(binding(2), assignment(), old, observation())
        expected = api().read_review(self.fixture.store, binding())
        copied = self.root / 'restored'
        copied.mkdir(mode=0o700)
        with closing(sqlite3.connect(copied / 'history.sqlite3')) as target:
            self.fixture.store._connection.backup(target)
        (copied / 'history.sqlite3').chmod(0o600)
        for source in self.fixture.directory.glob('.result-*'):
            shutil.copy2(source, copied / source.name)
        with closing(ProjectHistory(
                copied, PROJECT_A, result_key=self.fixture.store._result_key,
                result_capacity=self.fixture.capacity, result_clock_ms=lambda: self.fixture.now,
                allow_legacy_orchestration_reference=True)) as restored:
            self.assertEqual(expected, api().read_review(restored, binding()))
            self.assertEqual(old, restored.read_result(binding(2)))
        # A sanitized learning backup is not used as a private-custody copy.

    @requirements('S25-4', why_not_scenario=WHY)
    def test_consented_upgrade_keeps_bundle_and_before_copy(self):
        self.fixture.reserve()
        self.publish()
        raw = self.fixture.store.read_result(binding())
        # Supported pre-takeover schema 21: remove exactly the later owner tables.
        self.fixture.store._connection._write_fence = None
        self.fixture.store._fence.epoch = None
        for table in ('runtime_takeover', 'takeover_obligations', 'takeover_runs', 'takeover_record', 'runtime_floor'):
            self.fixture.store._connection.execute('DROP TABLE IF EXISTS ' + table)
        self.fixture.store._connection.execute('PRAGMA user_version=21')
        self.fixture.store.close()
        before = (self.fixture.directory / 'history.sqlite3').read_bytes()
        with self.assertRaisesRegex(HistoryError, 'history_incompatible'):
            self.fixture.open()
        self.assertEqual(before, (self.fixture.directory / 'history.sqlite3').read_bytes())
        self.fixture.store = self.fixture.open(allow_schema_upgrade=True)
        self.assertEqual(raw, self.fixture.store.read_result(binding()))
        self.assertEqual(self.review(), api().read_review(self.fixture.store, binding())['review'])
        copies = list(self.fixture.directory.glob('history.sqlite3.before-23.*'))
        self.assertEqual(1, len(copies))
        with closing(sqlite3.connect(copies[0])) as connection:
            self.assertEqual(21, connection.execute('PRAGMA user_version').fetchone()[0])

    @requirements('S25-4', why_not_scenario=WHY)
    def test_body_cap_and_retention_allow_later_work(self):
        self.fixture.store.close()
        self.fixture.capacity = replace(self.fixture.capacity, max_entries=1)
        self.fixture.store = self.fixture.open()
        self.fixture.reserve()
        too_big = self.review(reason='x' * MAX_RESULT_BODY_BYTES)
        answer = self.publish(review=too_big)
        self.assertFalse(answer.ok)
        self.assertEqual('review_too_large', answer.reason)
        self.assertEqual((), self.fixture.store.pending_terminals())
        first = self.publish()
        with self.assertRaisesRegex(HistoryError, 'history_result_capacity'):
            self.fixture.store.reserve_result(binding(2), assignment(), hard_deadline_at_ms=2000)
        expires = self.fixture.store.result_reservation(binding()).retained_until_ms
        self.fixture.now = expires
        self.fixture.store.expire_results()
        with self.assertRaises(HistoryError):
            api().read_review(self.fixture.store, binding())
        self.fixture.store.reserve_result(binding(2), assignment(), hard_deadline_at_ms=expires + 1000)
        later = self.publish(number=2, captured=observation(observed_at_ms=expires))
        self.assertNotEqual(first.record_id, later.record_id)
        self.assertEqual(self.review(), api().read_review(self.fixture.store, binding(2))['review'])

    @requirements('S25-5', why_not_scenario=WHY)
    def test_dormant_shipped_and_inert(self):
        from codex_agents import container_launch
        from codex_agents.runtime_files import RUNTIME_FILES
        module = api()
        self.assertIn('codex_agents/review_binding.py', RUNTIME_FILES)
        before = deepcopy(self.candidate)
        with mock.patch('builtins.open', side_effect=AssertionError('import I/O')), \
                mock.patch('os.open', side_effect=AssertionError('import I/O')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('provider launch')), \
                mock.patch('sqlite3.connect', side_effect=AssertionError('import DB')):
            importlib.reload(module)
        self.fixture.reserve()
        self.publish(review=self.review(verdict='not-ready', reason='Needs changes.'))
        self.assertEqual('not-ready', module.read_review(self.fixture.store, binding())['review']['verdict'])
        self.assertEqual(before, self.candidate)
        self.assertIsNone(container_launch.SETTINGS)
        self.assertTrue(all(not adapter.calls for adapter in self.adapters.values()))


if __name__ == '__main__':
    unittest.main()
