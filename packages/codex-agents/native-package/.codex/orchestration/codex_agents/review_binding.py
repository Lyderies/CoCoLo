"""S25: exact independent review and atomic private custody, with no enabled write path.

Trusted service callers supply captured builder/reviewer model identities and an
availability snapshot, verified base, receipt authority and pre-reserved RS-D
AttemptBinding. These inputs are not authentication. Nothing here launches a
reviewer, reserves work, lands files, or changes a ledger schema. A complete
format-1 bundle lives in the existing private result summary; RS-D owns its
atomic publication, keyed integrity, copy/restore, capacity and retirement.
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import hashlib
import json

from . import patch_out as po, test_receipt as tr
from .hardened_git import Refusal
from .history_contracts import HistoryError
from .learning_contracts import canonical_json
from .provider_registry import ConfigurationError
from .result_contracts import MAX_RESULT_BODY_BYTES

FORMAT = 1
KIND = 'cocolo.review_custody'


@dataclass(frozen=True)
class Held:
    message: str
    state: str = 'held'
    reason: str = 'review_held'

    @property
    def ok(self):
        return False


@dataclass(frozen=True)
class ValidReview:
    @property
    def ok(self):
        return True


def _refuse():
    return Refusal('review_mismatch', 'The review does not bind this exact patch, base and test receipt.')


def _digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _verified_base(envelope, base, verifier_inputs):
    verified = tr.verify_envelope(envelope)
    if not verified.ok:
        return verified
    try:
        return _rebuild_base(verified, base, verifier_inputs)
    except (ValueError, TypeError, KeyError, AttributeError):
        return _refuse()


def _rebuild_base(verified, base, verifier_inputs):
    if (type(base) is not tr.BaseSnapshot or base.commit != verified.base_commit
            or base.manifest_digest != verified.base_manifest_digest
            or tr.BaseSnapshot.from_files(base.commit, base.files).manifest_digest != base.manifest_digest):
        return _refuse()
    rebuilt = tr.rebuild_candidate(verified, base, verifier_inputs)
    if isinstance(rebuilt, Refusal):
        return rebuilt
    return verified, rebuilt


def _provider(model, registry, catalogue, *, available=True):
    provider = catalogue.provider_for_model(model)
    adapter = registry.resolve_provider(provider) if available else registry.adapters[provider]
    if adapter.provider_id != provider:
        raise ConfigurationError('provider_mismatch', 'Installed adapter ownership differs from the catalogue.')
    return provider, adapter.version


def review_request(envelope, receipt, *, receipt_store, base, builder_model, reviewer_model,
                   registry, catalogue, available_models, verifier_inputs=()):
    """Return the exact request binding, a refusal, or held work. No model-prefix inference.

    Availability is a trusted caller's snapshot (allowance/login/health checks
    happen outside this module). Disabled and unknown models are not available.
    Same-provider selection is refused even when no independent model exists.
    """
    checked = _verified_base(envelope, base, verifier_inputs)
    if isinstance(checked, Refusal):
        return checked
    verified, _ = checked
    if not isinstance(receipt, tr.Receipt):
        return _refuse()
    try:
        sealed = receipt_store.verify(receipt, verified, receipt.body.get('command'), receipt.body.get('image'),
                                      base_test_count=receipt.body.get('base_test_count'))
    except (ValueError, TypeError, KeyError, AttributeError, OSError):
        return _refuse()
    if not sealed.ok:
        return sealed
    try:
        builder_provider, builder_version = _provider(builder_model, registry, catalogue, available=False)
        # Ownership is known even when the requested provider is currently disabled.
        reviewer_provider = (catalogue.provider_for_model(reviewer_model) if reviewer_model is not None else None)
        if reviewer_provider == builder_provider:
            return Refusal('not_independent', 'The reviewer is not independent: it uses the builder provider.')
        available = set()
        for model in available_models:
            try:
                provider, _ = _provider(model, registry, catalogue)
                if provider != builder_provider:
                    available.add(model)
            except ConfigurationError:
                continue
        if not available:
            return Held('No other provider is available for independent review; the work is held.')
        if reviewer_model not in available:
            return Held('The selected independent reviewer is unavailable; the work is held.')
        reviewer_provider, reviewer_version = _provider(reviewer_model, registry, catalogue)
    except (ConfigurationError, TypeError):
        return Refusal('review_provider_invalid', 'The captured model has no valid installed provider identity.')
    return {'format': FORMAT, 'base_commit': verified.base_commit,
            'base_manifest_digest': verified.base_manifest_digest, 'manifest_digest': verified.manifest_digest,
            'patch_digest': verified.patch_digest, 'envelope_digest': verified.envelope_digest,
            'receipt_digest': hashlib.sha256(sealed.to_bytes()).hexdigest(),
            'test_result_digest': sealed.body['result_digest'],
            'builder_model': builder_model, 'reviewer_model': reviewer_model,
            'builder_provider': builder_provider, 'reviewer_provider': reviewer_provider,
            'builder_adapter_version': builder_version, 'reviewer_adapter_version': reviewer_version,
            'registry_revision': registry.revision, 'catalogue_revision': catalogue.revision}


def validate_review(review, request):
    """Check a captured review against a freshly derived request; approval grants no landing."""
    try:
        if (type(review) is not dict or set(review) != {'binding', 'verdict', 'reason'}
                or type(request) is not dict or canonical_json(review['binding']) != canonical_json(request)
                or review['verdict'] not in ('ready', 'not-ready')
                or type(review['reason']) is not str or not review['reason'].strip()):
            return _refuse()
        return ValidReview()
    except (ValueError, TypeError, RecursionError):
        return _refuse()


def _file(value):
    return None if value is None else {'mode': value[0], 'data': base64.b64encode(value[1]).decode('ascii')}


def _unfile(value):
    if value is None:
        return None
    if type(value) is not dict or set(value) != {'mode', 'data'} or value['mode'] not in ('100644', '100755'):
        raise ValueError('undo file')
    data = base64.b64decode(value['data'], validate=True)
    if base64.b64encode(data).decode('ascii') != value['data'] or len(data) > po.MAX_FILE_BYTES:
        raise ValueError('undo bytes')
    return value['mode'], data


def make_undo(envelope, base, verifier_inputs=()):
    """Exact inverse delta (candidate -> original), including original bytes and executable modes.

    This is a record, not a filesystem operation. Untouched paths are checked by
    the full source/target manifests. Verifier inputs excluded by S23 stay out.
    """
    checked = _verified_base(envelope, base, verifier_inputs)
    if isinstance(checked, Refusal):
        return checked
    verified, candidate = checked
    prefixes = tr._verifier_prefixes(verified, verifier_inputs)
    original = {p: v for p, v in base.files.items() if not po._excluded(po._parts(p), prefixes)}
    changes = [{'path': p, 'before': _file(candidate.get(p)), 'after': _file(original.get(p))}
               for p in sorted(candidate.keys() | original.keys(), key=lambda p: p.encode())
               if candidate.get(p) != original.get(p)]
    material = {'format': FORMAT, 'base_commit': verified.base_commit, 'patch_digest': verified.patch_digest,
                'source_manifest_digest': verified.manifest_digest,
                'target_manifest_digest': tr.BaseSnapshot.from_files(base.commit, original).manifest_digest,
                'changes': changes}
    return {**material, 'digest': _digest(material)}


def apply_undo(undo, candidate, *, base_commit, patch_digest):
    """Return restored in-memory files only when every byte/mode and binding agrees."""
    try:
        if (type(undo) is not dict or set(undo) != {'format', 'base_commit', 'patch_digest', 'source_manifest_digest',
                                                 'target_manifest_digest', 'changes', 'digest'}
                or undo['format'] != FORMAT or undo['base_commit'] != base_commit
                or undo['patch_digest'] != patch_digest
                or undo['digest'] != _digest({k: v for k, v in undo.items() if k != 'digest'})
                or tr.BaseSnapshot.from_files(base_commit, candidate).manifest_digest != undo['source_manifest_digest']
                or type(undo['changes']) is not list or len(undo['changes']) > po.MAX_FILES):
            return _refuse()
        restored = dict(candidate)
        paths = []
        for row in undo['changes']:
            if type(row) is not dict or set(row) != {'path', 'before', 'after'}:
                return _refuse()
            path = row['path']
            po._parts(path)
            paths.append(path.encode())
            before, after = _unfile(row['before']), _unfile(row['after'])
            if restored.get(path) != before or before == after:
                return _refuse()
            if after is None:
                restored.pop(path)
            else:
                restored[path] = after
        if (paths != sorted(set(paths))
                or tr.BaseSnapshot.from_files(base_commit, restored).manifest_digest != undo['target_manifest_digest']):
            return _refuse()
        return restored
    except (ValueError, TypeError, KeyError, AttributeError, binascii.Error, po._Stop):
        return _refuse()


def publish_review(history, target, assignment, result, observation, *, review, envelope, receipt,
                   receipt_store, base, builder_model, reviewer_model, registry, catalogue,
                   available_models, verifier_inputs=()):
    """Validate everything before RS-D's existing publication (no implicit reservation).

    The original result summary is kept inside the bundle. All four records
    commit together or none is readable; RS-D's prepared identity makes retries
    immutable and its existing replay recovers a completed final body.
    """
    request = review_request(envelope, receipt, receipt_store=receipt_store, base=base,
                             builder_model=builder_model, reviewer_model=reviewer_model, registry=registry,
                             catalogue=catalogue, available_models=available_models, verifier_inputs=verifier_inputs)
    if type(request) is not dict:
        return request
    checked = validate_review(review, request)
    if not checked.ok:
        return checked
    undo = make_undo(envelope, base, verifier_inputs)
    if isinstance(undo, Refusal):
        return undo
    bundle = {'format': FORMAT, 'kind': KIND, 'patch': json.loads(envelope.envelope),
              'receipt': json.loads(receipt.to_bytes()), 'review': review, 'undo': undo,
              'original_summary': result['summary']}
    body = canonical_json({**result, 'summary': canonical_json(bundle).decode('utf-8')})
    if len(body) > MAX_RESULT_BODY_BYTES:
        return Refusal('review_too_large', 'The complete review custody bundle exceeds the private result body limit.')
    return history.publish_result(target, assignment, body, observation)


def read_review(history, target):
    """Read authenticated RS-D custody, including across restart or provider removal.

    RS-D refuses expired/retiring/tampered bodies. Reading does not refresh the
    deadline or require the providers to be installed today. Older plain results
    remain readable through read_result; they are not mistaken for S25 bundles.
    """
    try:
        body = json.loads(history.read_result(target))
        bundle = json.loads(body['summary'])
        if (type(bundle) is not dict or set(bundle) != {'format', 'kind', 'patch', 'receipt', 'review', 'undo',
                                                      'original_summary'}
                or bundle['format'] != FORMAT or bundle['kind'] != KIND):
            raise ValueError('not a review bundle')
        return bundle
    except (ValueError, TypeError, KeyError, RecursionError):
        raise HistoryError('history_invalid_input') from None
