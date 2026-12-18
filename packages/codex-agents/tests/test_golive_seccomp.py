"""D1294 / U20: static Choice 6 profile review corrections; no kernel or engine calls."""
import hashlib
import json
from pathlib import Path
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_launch, container_runtime as cr


class SeccompReviewTests(unittest.TestCase):
    def setUp(self):
        self.raw = Path(cr.BUNDLED_SECCOMP_PATH).read_bytes()
        self.profile = json.loads(self.raw)

    def allows(self, name, *arguments):
        """Evaluate all ALLOW rules, including unconditional rules, with conjunctive args."""
        def matches(arg):
            value = arguments[arg['index']]
            if arg['op'] == 'SCMP_CMP_EQ':
                return value == arg['value']
            if arg['op'] == 'SCMP_CMP_MASKED_EQ':
                return value & arg['value'] == arg['valueTwo']
            self.fail('unhandled profile comparison: ' + arg['op'])

        return any(rule['action'] == 'SCMP_ACT_ALLOW' and name in rule['names']
                   and all(matches(arg) for arg in rule.get('args', []))
                   for rule in self.profile['syscalls'])

    @requirements('U20-SECCOMP-1')
    def test_socket_calls_are_never_unconditional(self):
        for rule in self.profile['syscalls']:
            if rule['action'] == 'SCMP_ACT_ALLOW' and not rule.get('args'):
                self.assertTrue({'socket', 'socketpair'}.isdisjoint(rule['names']), rule)

    @requirements('U20-SECCOMP-1')
    def test_exactly_five_filtered_socket_rules(self):
        expected = []
        for name, domain in (('socket', 1), ('socket', 2), ('socket', 10), ('socket', 16), ('socketpair', 1)):
            args = [{'index': 0, 'value': domain, 'op': 'SCMP_CMP_EQ'}]
            if domain == 16:
                args.append({'index': 2, 'value': 0, 'op': 'SCMP_CMP_EQ'})
            expected.append({'names': [name], 'action': 'SCMP_ACT_ALLOW', 'args': args})
        actual = [rule for rule in self.profile['syscalls']
                  if rule['action'] == 'SCMP_ACT_ALLOW' and {'socket', 'socketpair'}.intersection(rule['names'])]
        self.assertCountEqual(expected, actual)

    @requirements('U20-SECCOMP-1')
    def test_socket_domains_and_netlink_protocols_are_filtered(self):
        for name, domain, protocol in (('socket', 38, 0), ('socket', 40, 0), ('socket', 17, 0),
                                       ('socket', 16, 1), ('socket', 16, 16), ('socketpair', 2, 0)):
            with self.subTest(name=name, domain=domain, protocol=protocol):
                self.assertFalse(self.allows(name, domain, 1, protocol))
        for name, domain, protocol in (('socket', 1, 0), ('socket', 2, 6), ('socket', 10, 17),
                                       ('socket', 16, 0), ('socketpair', 1, 0)):
            with self.subTest(name=name, domain=domain, protocol=protocol):
                self.assertTrue(self.allows(name, domain, 1, protocol))

    @requirements('U20-SECCOMP-2')
    def test_global_sync_absent_and_scoped_flushes_preserved(self):
        self.assertNotIn('sync', {name for rule in self.profile['syscalls'] for name in rule['names']})
        for name in ('fsync', 'fdatasync', 'msync', 'sync_file_range'):
            self.assertTrue(self.allows(name), name)

    @requirements('U20-SECCOMP-3')
    def test_profile_digest_matches_runtime_constant(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), cr.BUNDLED_SECCOMP_SHA256)

    @requirements('U20-SECCOMP-3')
    def test_default_errno_signalfd_clone_mask_and_clone3_preserved(self):
        self.assertEqual('SCMP_ACT_ERRNO', self.profile['defaultAction'])
        self.assertEqual(1, self.profile['defaultErrnoRet'])
        self.assertTrue(self.allows('signalfd'))
        self.assertTrue(self.allows('signalfd4'))
        clone = [rule for rule in self.profile['syscalls'] if 'clone' in rule['names']]
        self.assertEqual([{'names': ['clone'], 'action': 'SCMP_ACT_ALLOW', 'args': [
            {'index': 0, 'value': 2114060288, 'valueTwo': 0, 'op': 'SCMP_CMP_MASKED_EQ'}]}], clone)
        self.assertTrue(self.allows('clone', 17))
        self.assertFalse(self.allows('clone', cr.CLONE_NEWUSER))
        clone3 = [rule for rule in self.profile['syscalls'] if 'clone3' in rule['names']]
        self.assertEqual([{'names': ['clone3'], 'action': 'SCMP_ACT_ERRNO', 'errnoRet': 38}], clone3)

    @requirements('U20-SECCOMP-4')
    def test_review_records_current_digest_without_opening_gate(self):
        review = Path(__file__).resolve().parents[3] / 'docs/requirements/s26/REVIEW-choice6-seccomp.md'
        self.assertTrue(review.is_file(), 'D1294 review record missing')
        self.assertIn(cr.BUNDLED_SECCOMP_SHA256, review.read_text())
        self.assertIn('choice6_seccomp_review', dict(container_launch.ACTIVATION_BLOCKERS))
        self.assertIsNone(container_launch.SETTINGS)
