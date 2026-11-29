"""S40 C3: behavioural conformance and one independently detected mutation per plan fault."""
import importlib.util
import io
import unittest
from contextlib import redirect_stdout

from tests import support
from test_framework import requirements


def runner():
    path = support.REPOSITORY_ROOT.parent.parent / 'scripts/cocolo_conformance.py'
    spec = importlib.util.spec_from_file_location('cocolo_conformance', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ConformanceTests(unittest.TestCase):
    __why_not_scenario__ = 'In-process adapter fixtures only; no socket, subprocess, provider or container.'

    def verify(self, number, faults):
        mod = runner()
        check = mod.CHECKS['STD-%d' % number]
        with mod.CoCoLoAdapter() as target:
            self.assertTrue(mod.run_check(check, target)['passed'])
        for fault in faults:
            with self.subTest(fault=fault), mod.FaultyAdapter(fault) as target:
                report = mod.run_check(check, target)
                self.assertFalse(report['passed'], fault)
                self.assertEqual('STD-%d' % number, report['std'])
                self.assertTrue(report['reason'])

    @requirements('STD-1')
    def test_std_01(self):
        self.verify(1, ['health_word'])

    @requirements('STD-2')
    def test_std_02(self):
        self.verify(2, ['revive'])

    @requirements('STD-3')
    def test_std_03(self):
        self.verify(3, ['stop_flag'])

    @requirements('STD-4')
    def test_std_04(self):
        self.verify(4, ['cancel_state'])

    @requirements('STD-5')
    def test_std_05(self):
        self.verify(5, ['summary_count'])

    @requirements('STD-6')
    def test_std_06(self):
        self.verify(6, ['stopped_success'])

    @requirements('STD-7')
    def test_std_07(self):
        self.verify(7, ['extra_field'])

    @requirements('STD-8')
    def test_std_08(self):
        self.verify(8, ['lenient_results'])

    @requirements('STD-9')
    def test_std_09(self):
        self.verify(9, ['optimistic_bridge'])

    @requirements('STD-10')
    def test_std_10(self):
        self.verify(10, ['parse_closes'])

    @requirements('STD-11')
    def test_std_11(self):
        self.verify(11, ['no_handshake_gate'])

    @requirements('STD-12')
    def test_std_12(self):
        self.verify(12, ['missing_method'])

    @requirements('STD-13')
    def test_std_13(self):
        self.verify(13, ['no_seq_at'])

    @requirements('STD-14')
    def test_std_14(self):
        self.verify(14, ['event_gap'])

    @requirements('STD-15')
    def test_std_15(self):
        self.verify(15, ['open_wall', 'hierarchical_scopes'])

    @requirements('STD-16')
    def test_std_16(self):
        self.verify(16, ['provider_field'])

    @requirements('STD-17')
    def test_std_17(self):
        self.verify(17, ['accept_v2'])

    @requirements('STD-18')
    def test_std_18(self):
        self.verify(18, ['ready_refusal'])

    @requirements('STD-19')
    def test_std_19(self):
        self.verify(19, ['unavailable_without_reason'])

    @requirements('STD-20')
    def test_std_20(self):
        self.verify(20, ['cancel_extends'])

    @requirements('STD-21')
    def test_std_21(self):
        self.verify(21, ['chatty_refusal'])

    @requirements('STD-22')
    def test_std_22(self):
        self.verify(22, ['extra_state'])

    @requirements('STD-23')
    def test_std_23(self):
        self.verify(23, ['version_ignored'])

    @requirements('STD-24')
    def test_std_24(self):
        self.verify(24, ['stale_schema'])

    @requirements('STD-25')
    def test_std_25(self):
        self.verify(25, ['resend_early'])

    @requirements('STD-26')
    def test_std_26(self):
        self.verify(26, ['grant_ignored'])

    @requirements('STD-27')
    def test_std_27(self):
        self.verify(27, ['unlisted_command'])

    @requirements('STD-28')
    def test_std_28(self):
        self.verify(28, ['relay_extra_field'])

    @requirements('STD-29')
    def test_std_29(self):
        self.verify(29, ['edited_result_recorded'])

    @requirements('STD-30')
    def test_std_30(self):
        self.verify(30, ['labels_trusted'])

    @requirements('STD-31')
    def test_std_31(self):
        self.verify(31, ['release_on_deadline'])

    @requirements('STD-32')
    def test_std_32(self):
        self.verify(32, ['money_leak'])

    @requirements('STD-33')
    def test_std_33(self):
        self.verify(33, ['stored_strict'])

    @requirements('L20.1')
    def test_l20_1_conformance_passes_and_every_fault_exits_nonzero(self):
        mod = runner()
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, mod.main([]))
        self.assertEqual(33, output.getvalue().count('PASS STD-'))
        for case in ('SC-01', 'SC-03', 'SC-04', 'SC-05', 'SC-06', 'SC-09', 'SC-11',
                     'SC-12', 'SC-14', 'SC-15', 'SC-17'):
            self.assertIn(case, output.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, mod.main(['--verify-seeded-faults']))
        for fault, std in mod.FAULTS.items():
            with self.subTest(fault=fault), redirect_stdout(io.StringIO()):
                self.assertEqual(1, mod.main(['--seeded-fault', fault, '--std', std]))

    @requirements('STD-13')
    def test_replies_from_later_checks_are_validated_too(self):
        mod = runner()
        from unittest.mock import patch
        with mod.CoCoLoAdapter() as target:
            original = target.call
            calls = 0
            def call(session, method, params=None):
                nonlocal calls
                reply = original(session, method, params)
                if method == 'state.get':
                    calls += 1
                    if calls > 1:
                        reply['result'].pop('seq_at', None)
                return reply
            with patch.object(target, 'call', side_effect=call):
                reports = mod.run(target, ['STD-13', 'STD-32'])
            self.assertFalse(next(row for row in reports if row['std'] == 'STD-13')['passed'])

    @requirements('STD-32')
    def test_privacy_probe_reads_a_real_unit_detail(self):
        mod = runner()
        from unittest.mock import patch
        with mod.CoCoLoAdapter() as target:
            original = target.call
            replies = {}
            def call(session, method, params=None):
                reply = original(session, method, params)
                replies[method] = reply
                return reply
            with patch.object(target, 'call', side_effect=call):
                self.assertTrue(mod.run_check(mod.CHECKS['STD-32'], target)['passed'])
            self.assertIn('result', replies['units.get'])
            self.assertEqual('U-0001', replies['units.get']['result']['unit']['id'])

    @requirements('STD-16')
    def test_model_family_names_are_loaded_from_the_catalogue(self):
        mod = runner()
        from unittest.mock import patch
        with mod.CoCoLoAdapter() as target:
            original = target.call
            def call(session, method, params=None):
                reply = original(session, method, params)
                if method == 'units.list':
                    reply['result']['sol_thread'] = 'fixture'
                return reply
            with patch.object(target, 'call', side_effect=call):
                self.assertFalse(mod.run_check(mod.CHECKS['STD-16'], target)['passed'])

    @requirements('L20.1')
    def test_external_adapter_is_used_and_exceptions_fail_closed(self):
        mod = runner()
        from unittest.mock import patch
        from types import SimpleNamespace
        from unittest.mock import Mock
        target = mod.FaultyAdapter('stop_flag')
        imported = Mock(return_value=SimpleNamespace(factory=Mock(return_value=target)))
        with patch.object(mod, 'importlib', SimpleNamespace(import_module=imported)):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, mod.main(['--adapter', 'example:factory', '--std', 'STD-3']))
            imported.assert_called_once_with('example')
        with mod.CoCoLoAdapter() as target:
            def broken(_):
                raise RuntimeError('private canary')
            broken.__name__ = 'check_std_3'
            report = mod.run_check(broken, target)
            self.assertFalse(report['passed'])
            self.assertNotIn('private canary', str(report))
