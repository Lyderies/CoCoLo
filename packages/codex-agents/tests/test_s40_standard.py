"""S40 (M6 C1/C2): the CoCoLo standard 0.1 spec and schemas match the code and validate its real records.

docs/standard/COCOLO-STANDARD-0.1.md is the spec, docs/standard/schemas/ the published schemas, and
scripts/cocolo_standard.py builds the schemas from the shipped runtime's vocabularies. These tests prove:
every published schema validates real records the shipped code produces; every run-state code in the code is
in the spec and the schema and the reverse; a seeded wrong record fails validation.
"""
import copy
import importlib.util
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import support
from tests.core_api_support import CoreCase
from tests.learning_support import assignment as fixture_assignment
from test_framework import requirements

REPOSITORY = support.REPOSITORY_ROOT.parent.parent
STANDARD = REPOSITORY / 'docs/standard'
SPEC = STANDARD / 'COCOLO-STANDARD-0.1.md'
PLAN = STANDARD / 'CONFORMANCE-PLAN.md'
SCHEMAS = STANDARD / 'schemas'
WHY = 'Schema and vocabulary contracts over the shipped codecs and in-process services; no socket or process.'


def standard():
    spec = importlib.util.spec_from_file_location('cocolo_standard', REPOSITORY / 'scripts/cocolo_standard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def schema(name):
    return json.loads((SCHEMAS / name).read_text())


def sub(name, definition):
    """A schema rooted at one of `name`'s $defs, keeping its $defs for references."""
    root = schema(name)
    return {'$defs': root['$defs'], '$ref': '#/$defs/' + definition}


def spec_tables(kind):
    """{group: rows} from the spec's marked tables; a row is (first code, [codes in the second cell], cells)."""
    text = SPEC.read_text()
    tables = {}
    for match in re.finditer(r'<!-- std:%s ([a-z_]+) -->\n(.*?)<!-- std:end -->' % kind, text, re.S):
        rows = []
        for line in match.group(2).splitlines():
            if not line.startswith('| `'):
                continue
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            rows.append((cells[0].strip('`'), re.findall(r'`([^`]+)`', cells[1]) if len(cells) > 1 else [], cells))
        if match.group(1) in tables:
            raise AssertionError('two spec tables for ' + match.group(1))
        tables[match.group(1)] = rows
    return tables


class VocabularyTests(unittest.TestCase):
    __why_not_scenario__ = WHY
    @requirements('STD-23', 'STD-24')
    def test_published_schemas_are_exactly_what_the_code_builds(self):
        self.assertEqual([], standard().check(write=False))
        self.assertEqual(sorted(standard().SCHEMA_FILES), sorted(p.name for p in SCHEMAS.glob('*.json')))

    @requirements('STD-23')
    def test_every_published_schema_carries_the_standard_version(self):
        mod = standard()
        for name in mod.SCHEMA_FILES:
            with self.subTest(name):
                published = schema(name)
                self.assertEqual('0.1', published['x-cocolo-standard-version'])
                self.assertEqual('urn:cocolo:standard:0.1:' + name.split('.')[0], published['$id'])
        self.assertIn('Version: 0.1', SPEC.read_text())

    @requirements('STD-1', 'STD-24')
    def test_every_code_in_the_code_is_in_the_spec_and_the_reverse(self):
        vocab = standard().vocabularies()
        tables = spec_tables('vocabulary')
        self.assertEqual(sorted(vocab), sorted(tables))
        for group, codes in vocab.items():
            with self.subTest(group):
                self.assertEqual(sorted(codes), sorted(row[0] for row in tables[group]))

    @requirements('STD-1', 'STD-24')
    def test_every_run_state_code_in_the_schema_is_in_the_code_and_the_reverse(self):
        vocab = standard().vocabularies()
        defs = schema('run-states.schema.json')['$defs']
        for group, published in defs.items():
            with self.subTest(group):
                self.assertEqual(sorted(vocab[group]), sorted(published['enum']))
        self.assertEqual({'health', 'stop_reason', 'cancellation_state', 'execution_state', 'semantic_verdict',
                          'admission_state', 'result_status', 'evidence_outcome', 'orchestration_state',
                          'orchestration_terminal_state'}, set(defs))

    @requirements('STD-2', 'STD-4')
    def test_spec_transition_tables_equal_the_schema_and_the_code(self):
        derived = standard().explore_transitions()
        published = schema('run-states.schema.json')
        self.assertEqual(derived, published['x-transitions'])
        tables = spec_tables('transitions')
        self.assertEqual(sorted(derived), sorted(tables))
        for group, table in derived.items():
            with self.subTest(group):
                rows = {row[0]: sorted(row[1]) for row in tables[group]}
                finals = sorted(code for code, targets in rows.items() if not targets)
                self.assertEqual({k: sorted(v) for k, v in table.items()}, {k: v for k, v in rows.items() if v})
                self.assertEqual(published['x-final'][group], finals)
                self.assertEqual(sorted(published['$defs'][group]['enum']), sorted(rows))

    @requirements('STD-2', 'STD-4')
    def test_other_seeded_runs_never_leave_the_published_transitions(self):
        published = schema('run-states.schema.json')['x-transitions']
        for seed in (1, 7):
            seen = standard().explore_transitions(seed=seed, walks=1500)
            for group, table in seen.items():
                for source, targets in table.items():
                    self.assertLessEqual(set(targets), set(published[group].get(source, [])), (group, source))

    @requirements('STD-22')
    def test_orchestration_contract_vocabulary_is_published(self):
        from codex_agents import orchestration_api
        published = schema('host-control.schema.json')['x-orchestration']
        self.assertEqual(sorted(orchestration_api.ORCHESTRATION_OPERATIONS), published['operations'])
        self.assertEqual(sorted(orchestration_api.ORCHESTRATION_STATES), published['states'])
        self.assertEqual(orchestration_api.ORCHESTRATION_PROTOCOL_VERSION, published['protocol_version'])

    @requirements('STD-7')
    def test_result_envelope_is_the_shipped_result_schema(self):
        shipped = json.loads((support.ORCHESTRATION_ROOT / 'schemas/result.schema.json').read_text())
        published = schema('result-envelope.schema.json')
        for key in ('type', 'additionalProperties', 'required', 'properties'):
            self.assertEqual(shipped[key], published[key], key)
        from codex_agents import contracts
        properties = published['properties']
        self.assertEqual(sorted(contracts.RESULT_STATUSES), sorted(properties['status']['enum']))
        self.assertEqual(sorted(contracts.EXECUTION_STATES), sorted(properties['execution_state']['enum']))
        self.assertEqual(sorted(contracts.SEMANTIC_VERDICTS), sorted(properties['semantic_verdict']['enum']))
        self.assertEqual(sorted(contracts.ADMISSION_STATES), sorted(properties['admission_state']['enum']))

    @requirements('STD-24')
    def test_spec_numbers_its_requirements_and_the_plan_covers_each(self):
        ids = re.findall(r'^\*\*(STD-\d+)\*\*', SPEC.read_text(), re.M)
        self.assertEqual(['STD-%d' % n for n in range(1, len(ids) + 1)], ids)
        registry = json.loads((REPOSITORY / 'tests/requirements/s40.json').read_text())
        self.assertEqual(ids, [row['id'] for row in registry['requirements']])
        plan = PLAN.read_text()
        for requirement in ids:
            self.assertRegex(plan, r'(?m)^### %s\b' % requirement)


class RealRecordTests(unittest.TestCase):
    """Real records from the shipped code validate against the published schemas."""
    __why_not_scenario__ = WHY

    def assertValid(self, record, schema_value):
        self.assertEqual([], standard().validate(record, schema_value))

    @requirements('STD-7', 'STD-9')
    def test_real_results_validate_against_the_result_envelope(self):
        from codex_agents import bridge, contracts
        envelope = schema('result-envelope.schema.json')
        task = fixture_assignment()
        template = contracts.result_preflight(task)['template']
        template['summary'] = 'Marker found.'
        template['evidence'][0]['reference'] = 'source.txt'
        records = [contracts.validate_result(template, assignment=task)]
        for state in sorted(contracts.EXECUTION_STATES - {'completed'}):
            fenced = bridge._fenced_result(task, state, 'fixture')
            records.append(contracts.validate_result(fenced, assignment=task))
        self.assertEqual(len(contracts.EXECUTION_STATES), len(records))
        for record in records:
            with self.subTest(record['execution_state']):
                self.assertValid(record, envelope)

    @requirements('STD-1', 'STD-4', 'STD-17', 'STD-18')
    def test_real_control_requests_and_replies_validate_against_the_host_contract(self):
        from tests.test_control_api import CONTEXT, ControlApiTests
        from tests.test_project_monitor import binding
        from codex_agents.control_api import encode_control_request
        from codex_agents.service_protocol import ServiceTarget
        case = ControlApiTests('test_status_covers_activity_quiet_stale_and_recovery_without_refreshing_limits')
        case.setUp()
        self.addCleanup(case.doCleanups)
        requests, replies = [], []

        def call(operation='project.status', target=None):
            request = case.request(operation, target)
            raw = encode_control_request(request)
            requests.append(json.loads(raw))
            replies.append(json.loads(case.service.handle(raw, CONTEXT)))
            return replies[-1]

        call()
        case.monitor.startup(binding())
        call()
        case.clock.at(3)
        call()
        case.clock.at(6)
        call()
        call('project.cancel')
        case.monitor.observe_terminal(binding())
        call()
        case.monitor.observe_cleanup(binding())
        call()
        call(target=ServiceTarget(binding().orchestration_handle, None, None))
        raw = encode_control_request(case.request())
        replies.append(json.loads(case.service.handle(raw, object())))  # not authorized: a refused reply
        healths = {reply['result']['health'] for reply in replies if reply['result'] and 'health' in reply['result']}
        self.assertEqual({'starting', 'active', 'quiet', 'stale', 'stopping', 'cleaned'}, healths)
        self.assertEqual('control_not_authorized', replies[-1]['reason_code'])
        self.assertEqual({'running', 'stop_requested', 'cleanup_confirmed'},
                         {reply['result']['cancellation_state'] for reply in replies
                          if reply['result'] and 'cancellation_state' in reply['result']})
        for record in requests:
            self.assertValid(record, sub('host-control.schema.json', 'request'))
        for record in replies:
            self.assertValid(record, sub('host-control.schema.json', 'reply'))
            self.assertValid(record, schema('host-control.schema.json'))

    @requirements('STD-21')
    def test_real_refusal_frames_validate(self):
        from codex_agents.service_transport import SERVICE_REFUSALS, refusal_frame
        for reason in sorted(SERVICE_REFUSALS):
            frame = refusal_frame(reason)
            self.assertTrue(frame.endswith(b'\n') and frame.count(b'\n') == 1)
            self.assertValid(json.loads(frame), sub('host-control.schema.json', 'refusal'))


class CoreRecordTests(CoreCase):
    __why_not_scenario__ = WHY
    start_service = False

    def setUp(self):
        super().setUp()
        self.service = self.mod.CoreService(self.records, self.socket, clock=self.clock)
        self.addCleanup(self.service.stop)
        self.session = self.mod.Session(caller='in-process')

    def line(self, request):
        return self.service._handle_line(self.session, json.dumps(request).encode())

    def call(self, method, params=None, rid=1):
        return self.line({'jsonrpc': '2.0', 'id': rid, 'method': method, 'params': params or {}})

    def assertValid(self, record, schema_value):
        self.assertEqual([], standard().validate(record, schema_value))

    @requirements('STD-12', 'STD-13')
    def test_real_core_replies_validate_against_the_core_api_schema(self):
        replies = [self.call('units.list'),  # before initialize: not_initialized
                   self.service._handle_line(self.session, b'{not json'),
                   self.line({'jsonrpc': '1.0', 'id': 2, 'method': 'state.get'})]
        token = self.mod._mint_token(str(self.records), 'read')
        initialized = self.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION, 'token': token})
        replies.append(initialized)
        for method in ('schema.get', 'state.get', 'units.list', 'runs.list', 'health.get', 'no.such.method',
                       'install.run', 'control.stop'):
            replies.append(self.call(method))
        codes = [reply['error']['data']['code'] for reply in replies if 'error' in reply]
        self.assertEqual(['not_initialized', 'parse_error', 'invalid_request', 'method_not_found',
                          'owner_terminal_only', 'forbidden'], codes)
        core = schema('core-api.schema.json')
        for reply in replies:
            self.assertValid(reply, core)
        self.assertValid(initialized['result'], sub('core-api.schema.json', 'initialize_result'))
        self.assertValid(replies[4]['result'], sub('core-api.schema.json', 'schema_get_result'))
        request = {'jsonrpc': '2.0', 'id': 3, 'method': 'schema.get', 'params': {}}
        self.assertValid(request, sub('core-api.schema.json', 'request'))

    @requirements('STD-12')
    def test_schema_get_lists_exactly_the_published_vocabulary(self):
        token = self.mod._mint_token(str(self.records), 'read')
        self.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION, 'token': token})
        result = self.call('schema.get')['result']
        published = schema('core-api.schema.json')
        defs = published['$defs']['schema_get_result']['properties']
        self.assertEqual(sorted(defs['methods']['required']), sorted(result['methods']))
        self.assertEqual(published['x-method-scopes'], {name: row['scope'] for name, row in result['methods'].items()})
        self.assertEqual(sorted(published['x-needs-confirm']),
                         sorted(name for name, row in result['methods'].items() if row['confirm']))
        self.assertEqual(defs['walled']['items']['enum'], result['walled'])
        self.assertEqual(defs['event_kinds']['items']['enum'], result['event_kinds'])
        self.assertEqual(defs['notifications']['items']['enum'], result['notifications'])
        self.assertEqual(defs['error_codes']['items']['enum'], result['error_codes'])

    @requirements('STD-14')
    def test_real_events_validate_against_the_event_envelope(self):
        self.service.emit('unit.created', {'state': 'running', 'title': 'Build', 'kind': 'child', 'summary': 'x'},
                          unit_id='U-0001')
        self.service.emit('health.changed', {'summary': 'ok', 'code': 'ok'})
        events = [json.loads(line) for line in (self.records / 'events.jsonl').read_text().splitlines()]
        self.assertEqual(7, len(events))
        self.assertEqual(list(range(1, 8)), [event['seq'] for event in events])
        for event in events:
            self.assertValid(event, sub('core-api.schema.json', 'event'))


class SeededFaultTests(unittest.TestCase):
    """A seeded wrong record fails validation."""
    __why_not_scenario__ = WHY

    def assertInvalid(self, record, schema_value):
        self.assertNotEqual([], standard().validate(record, schema_value))

    def control_reply(self):
        from tests.test_control_api import CONTEXT, ControlApiTests
        from codex_agents.control_api import encode_control_request
        case = ControlApiTests('test_status_covers_activity_quiet_stale_and_recovery_without_refreshing_limits')
        case.setUp()
        self.addCleanup(case.doCleanups)
        request = case.request('project.cancel')
        raw = encode_control_request(request)
        return json.loads(raw), json.loads(case.service.handle(raw, CONTEXT))

    @requirements('STD-1', 'STD-4', 'STD-17', 'STD-18')
    def test_seeded_wrong_host_records_fail(self):
        request, reply = self.control_reply()
        reply_schema, request_schema = sub('host-control.schema.json', 'reply'), sub('host-control.schema.json', 'request')
        standard_module = standard()
        self.assertEqual([], standard_module.validate(reply, reply_schema))
        faults = {
            'unknown health': ('result', 'health', 'sleeping'),
            'unknown cancellation state': ('result', 'cancellation_state', 'cancelling'),
            'unknown stop reason': ('result', 'stop_reason', 'bored'),
            'durable claim': ('result', 'durable', True),
            'unknown reason code': (None, 'reason_code', 'control_oops'),
            'wrong version': (None, 'protocol_version', 2),
        }
        for name, (inner, field, value) in faults.items():
            with self.subTest(name):
                bad = copy.deepcopy(reply)
                (bad[inner] if inner else bad)[field] = value
                self.assertInvalid(bad, reply_schema)
        missing = copy.deepcopy(reply)
        del missing['result']['cleanup_confirmed']
        self.assertInvalid(missing, reply_schema)
        extra = copy.deepcopy(reply)
        extra['result']['note'] = 'x'
        self.assertInvalid(extra, reply_schema)
        for field, value in (('operation', 'project.restart'), ('protocol_version', 2), ('project_id', 'prj_x')):
            bad = dict(request, **{field: value})
            self.assertInvalid(bad, request_schema)

    @requirements('STD-7')
    def test_seeded_wrong_results_fail(self):
        from codex_agents import bridge
        envelope = schema('result-envelope.schema.json')
        record = bridge._fenced_result(fixture_assignment(), 'timed_out', 'fixture')
        self.assertEqual([], standard().validate(record, envelope))
        for field, value in (('execution_state', 'exploded'), ('status', 'done'), ('semantic_verdict', 'great'),
                             ('admission_state', 'maybe'), ('artifacts', 'one'), ('surprise', 1)):
            with self.subTest(field):
                self.assertInvalid(dict(record, **{field: value}), envelope)
        missing = dict(record)
        del missing['summary']
        self.assertInvalid(missing, envelope)

    @requirements('STD-12', 'STD-13', 'STD-14')
    def test_seeded_wrong_core_records_fail(self):
        core = schema('core-api.schema.json')
        good = {'jsonrpc': '2.0', 'id': 1, 'result': {'seq_at': 0}}
        self.assertEqual([], standard().validate(good, core))
        self.assertInvalid({'jsonrpc': '2.0', 'id': 1, 'result': {}}, core)  # no seq_at
        self.assertInvalid({'jsonrpc': '2.0', 'id': 1, 'error': {'code': -32000, 'message': 'x',
                                                                 'data': {'code': 'oops', 'seq_at': 0}}}, core)
        event = sub('core-api.schema.json', 'event')
        good_event = {'seq': 1, 'ts': 1.0, 'kind': 'unit.updated', 'data': {}, 'v': 1}
        self.assertEqual([], standard().validate(good_event, event))
        for field, value in (('v', 2), ('kind', 'unit.exploded'), ('seq', 0)):
            self.assertInvalid(dict(good_event, **{field: value}), event)
        listing = sub('core-api.schema.json', 'schema_get_result')
        self.assertInvalid({'protocol': '1.0', 'methods': {}, 'walled': [], 'event_kinds': [], 'notifications': [],
                            'error_codes': [], 'seq_at': 0}, listing)

    @requirements('STD-1', 'STD-24')
    def test_seeded_wrong_run_state_record_fails_and_unknown_keywords_are_refused(self):
        states = schema('run-states.schema.json')
        self.assertEqual([], standard().validate({'health': 'active', 'cancellation_state': 'running'}, states))
        self.assertInvalid({'health': 'idle'}, states)
        self.assertInvalid({'cancellation_state': 'cancel_requested'}, states)
        with self.assertRaises(ValueError):
            standard().validate('x', {'format': 'date-time'})

    @requirements('STD-24')
    def test_a_seeded_stale_schema_is_reported(self):
        mod = standard()
        directory = Path(tempfile.mkdtemp(dir=support.TEMP_ROOT))
        self.addCleanup(shutil.rmtree, directory, ignore_errors=True)
        for path in SCHEMAS.glob('*.json'):
            shutil.copy(path, directory / path.name)
        broken = json.loads((directory / 'run-states.schema.json').read_text())
        broken['$defs']['health']['enum'].append('sleeping')
        (directory / 'run-states.schema.json').write_text(mod.render(broken))
        mod.SCHEMA_DIR = directory
        self.assertEqual(['run-states.schema.json'], mod.check(write=False))



# -- Round 2 (decision 737): the Codex spec review's HIGH and nine MEDs --

ROUND2_WHY = WHY
RUN_STATES_PAGE = REPOSITORY / 'docs/run-states.md'
INTEGER_USAGE = ('input_tokens', 'cached_tokens', 'output_tokens', 'reasoning_tokens', 'tool_calls', 'latency_ms')


def recovery_view(steps, *, replacement=None):
    """The project host's usage-recovery view (RunDriver._usage_view), run on a real UsageRecovery."""
    import types
    from codex_agents import project_driver
    handle = 'hrn_' + '2' * 48
    recovery = project_driver.UsageRecovery(handle, {'id': 'task-1'}, owner='owner-1')
    for step in steps:
        step(recovery)
    entry = {'recovery': recovery, 'originals': {'orchestration_handle': 'orc_' + 'a' * 48}}
    if replacement:
        entry['reply'] = {'open': {'run_handle': replacement}}
    fake = types.SimpleNamespace(_usage={handle: entry})
    return project_driver.RunDriver._usage_view(fake, handle)


class Round2VocabularyTests(unittest.TestCase):
    __why_not_scenario__ = ROUND2_WHY

    @requirements('STD-8')
    def test_result_validation_reason_codes_are_published_from_the_code(self):
        from codex_agents import contracts
        vocab = standard().vocabularies()
        self.assertEqual(sorted(contracts.RESULT_VALIDATION_REASON_CODES), vocab['result_validation_reason_code'])
        self.assertIn('failed_completed_evidence', vocab['result_validation_reason_code'])
        envelope = schema('result-envelope.schema.json')
        self.assertEqual(vocab['result_validation_reason_code'], envelope['x-result-validation-reason-codes'])
        self.assertEqual(sorted(contracts.RESULT_DIAGNOSTIC_REASON_CODES - contracts.RESULT_VALIDATION_REASON_CODES),
                         envelope['x-result-diagnostic-only-reason-codes'])

    @requirements('STD-8')
    def test_each_result_consistency_rule_is_refused_with_its_published_code(self):
        from codex_agents import contracts
        task = fixture_assignment()
        two = dict(task, required_evidence=task['required_evidence'] + [{'id': 'second', 'description': 'x'}])
        review = dict(task, role='codex_agents_verification_worker')
        good = contracts.result_preflight(task)['template']
        good['summary'], good['evidence'][0]['reference'] = 'Marker found.', 'source.txt'
        contracts.validate_result(good, assignment=task)
        evidence = good['evidence'][0]
        not_done = dict(good, status='failed', execution_state='failed', semantic_verdict='not-applicable')
        cases = {
            'axes_status_verdict_mismatch': (dict(good, status='failed'), task),
            'axes_verdict_without_completion': (dict(not_done, semantic_verdict='pass'), task),
            'axes_admission_without_completion': (dict(not_done, admission_state='accepted'), task),
            'axes_retry_lineage': (dict(good, retry={'attempt': 1, 'retry_of_assignment_id': 'assignment-0'}), task),
            'missing_evidence': (dict(good, evidence=[]), task),
            'missing_required_evidence': (good, two),
            'duplicate_criterion': (dict(good, evidence=[evidence, dict(evidence)]), task),
            'failed_completed_evidence': (dict(good, evidence=[dict(evidence, outcome='fail')]), task),
            'missing_required_fields': ({k: v for k, v in good.items() if k != 'semantic_verdict'}, review),
        }
        produced = {}
        for code, (record, assignment) in cases.items():
            with self.subTest(code):
                with self.assertRaises(contracts.ResultContractError) as raised:
                    contracts.validate_result(record, assignment=assignment)
                self.assertEqual(code, raised.exception.reason_code)
                produced[code] = True
        not_run = dict(good, evidence=[dict(evidence, outcome='not_run')])
        with self.assertRaises(contracts.ResultContractError) as raised:
            contracts.validate_result(dict(not_run, semantic_verdict='ready'), assignment=task)
        self.assertEqual('failed_completed_evidence', raised.exception.reason_code)
        negative = dict(not_run, semantic_verdict='not-ready')
        contracts.validate_result(negative, assignment=task)  # a negative verdict may carry fail or not_run evidence
        rows = spec_tables('rules')['result_consistency']
        self.assertEqual(sorted(cases), sorted(row[0] for row in rows))

    @requirements('STD-7')
    def test_usage_boundary_values_agree_between_the_schema_and_the_runtime(self):
        from codex_agents import contracts
        envelope = schema('result-envelope.schema.json')
        task = fixture_assignment()
        base = contracts.result_preflight(task)['template']
        base['summary'], base['evidence'][0]['reference'] = 'Marker found.', 'source.txt'
        records = [(field, value, True) for field in INTEGER_USAGE for value in (0, 1, 2 ** 53, None)]
        records += [(field, value, False) for field in INTEGER_USAGE for value in (0.5, 1.0, -1, True, '1')]
        records += [('cost', value, True) for value in (0, 0.5, 2 ** 53, None)]
        records += [('cost', value, False) for value in (-0.5, True, '1')]
        for field, value, valid in records:
            record = dict(base, usage={field: value})
            with self.subTest(field=field, value=value):
                self.assertEqual(valid, standard().validate(record, envelope) == [])
                if valid:
                    contracts.validate_result(record, assignment=task)
                else:
                    with self.assertRaises(contracts.ResultContractError) as raised:
                        contracts.validate_result(record, assignment=task)
                    self.assertEqual('invalid_usage', raised.exception.reason_code)

    @requirements('STD-15')
    def test_the_scope_method_matrix_is_published_whole_and_is_not_hierarchical(self):
        from codex_agents import core_api
        published = schema('core-api.schema.json')
        self.assertEqual({scope: sorted(methods) for scope, methods in core_api.SCOPE_METHODS.items()},
                         published['x-scope-methods'])
        self.assertNotIn('goal.propose', published['x-scope-methods']['owner'])
        self.assertNotIn('query.reply', published['x-scope-methods']['confirm'])
        rows = {row[0]: row for row in spec_tables('vocabulary')['core_method']}
        for method in sorted(core_api.ALL_METHODS - {'initialize'}):
            with self.subTest(method):
                allowed = sorted(s for s in core_api.SCOPES if method in core_api.SCOPE_METHODS[s])
                self.assertEqual(allowed, sorted(rows[method][1]))
                self.assertEqual('`%s`' % published['x-method-scopes'][method], rows[method][2][2])
        text = SPEC.read_text()
        self.assertNotIn('lowest token scope', text)
        self.assertNotIn('Everything allowed over the API', text)

    @requirements('STD-25')
    def test_the_usage_recovery_axis_is_published_from_the_code(self):
        from codex_agents import project_driver
        mod = standard()
        consumer = schema('consumer-lifecycle.schema.json')
        self.assertEqual(sorted(project_driver.UsageRecovery.STATES), consumer['$defs']['usage_recovery_state']['enum'])
        self.assertEqual(sorted(project_driver.UsageRecovery.STATES), mod.vocabularies()['usage_recovery_state'])
        self.assertEqual(['usage_exhausted', 'waiting_for_usage'], mod.vocabularies()['usage_recovery_reason_code'])
        derived = mod.explore_usage_recovery()
        self.assertEqual(derived, consumer['x-transitions']['usage_recovery_state'])
        rows = {row[0]: sorted(row[1]) for row in spec_tables('recovery-transitions')['usage_recovery_state']}
        self.assertEqual({k: sorted(v) for k, v in derived.items()}, {k: v for k, v in rows.items() if v})
        self.assertEqual(consumer['x-final']['usage_recovery_state'], sorted(k for k, v in rows.items() if not v))
        for seed in (3, 11):
            for source, targets in mod.explore_usage_recovery(seed=seed).items():
                self.assertLessEqual(set(targets), set(derived.get(source, [])), source)

    @requirements('STD-26', 'STD-27')
    def test_the_consumer_lifecycle_names_shipped_commands_and_existing_schemas(self):
        import hashlib
        from codex_agents import host_commands
        consumer = schema('consumer-lifecycle.schema.json')
        commands = set(host_commands.PRIMARY_HOST_COMMANDS)
        listed = [command for step in consumer['x-steps'] for command in step['commands']]
        self.assertLessEqual(set(listed), commands)
        self.assertEqual(commands, set(listed) | set(consumer['x-not-in-0.1-commands']))
        self.assertFalse(set(listed) & set(consumer['x-not-in-0.1-commands']))
        for name, entry in consumer['x-input-schemas'].items():
            with self.subTest(name):
                raw = (support.ORCHESTRATION_ROOT / entry['path']).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), entry['sha256'])
        self.assertEqual({'task', 'assignment', 'parent_grant', 'result', 'operational_checks'},
                         set(consumer['x-input-schemas']))
        rows = spec_tables('lifecycle')['consumer']
        self.assertEqual([step['step'] for step in consumer['x-steps']], [row[0] for row in rows])
        for row, step in zip(rows, consumer['x-steps']):
            self.assertEqual(step['commands'], row[1], row[0])
        text = SPEC.read_text()
        self.assertNotIn('as the local-routing\nproject does', text)
        self.assertIn('not part of version 0.1', text)

    @requirements('STD-23')
    def test_the_run_states_page_points_to_the_standard_and_agrees_with_it(self):
        page = RUN_STATES_PAGE.read_text()
        self.assertIn('standard/COCOLO-STANDARD-0.1.md', page)
        self.assertIn('`usage_exhausted`', page)
        self.assertIn('waiting_for_usage', page)
        self.assertNotIn('version 1 on every interface', page)
        self.assertIn('same major', page)

    @requirements('STD-24')
    def test_every_runtime_code_list_is_published_or_excluded_by_name(self):
        mod = standard()
        rt = mod._runtime()
        self.assertEqual([], mod.inventory_drift(rt))
        self.assertEqual([], mod.build(rt)[1])

    @requirements('STD-3', 'STD-20', 'STD-30', 'STD-31', 'STD-32')
    def test_the_conformance_plan_states_the_round_2_checks(self):
        plan = PLAN.read_text()
        def section(n):
            return re.search(r'(?ms)^### %s\n(.*?)(?=^### |\Z)' % n, plan).group(1)
        self.assertIn('liveness` is null', section('STD-3'))
        self.assertNotIn('equals the first', section('STD-20'))
        self.assertIn('deadline', section('STD-20'))
        for requirement in ('STD-30', 'STD-31', 'STD-32'):
            self.assertIn('Fault `', section(requirement))

    @requirements('STD-24')
    def test_each_local_routing_scenario_is_mapped_to_a_check_or_deferred(self):
        rows = spec_tables_in(PLAN, 'scenarios')['local_routing']
        self.assertEqual(['SC-%02d' % n for n in range(1, 18)], [row[0] for row in rows])
        ids = set(re.findall(r'^\*\*(STD-\d+)\*\*', SPEC.read_text(), re.M))
        for case, _, cells in rows:
            with self.subTest(case):
                self.assertIn(cells[1], ('accepted', 'deferred'))
                named = set(re.findall(r'STD-\d+', cells[2]))
                self.assertLessEqual(named, ids)
                if cells[1] == 'accepted':
                    self.assertTrue(named)
                self.assertTrue(cells[3] and cells[4], 'check/reason and evidence limit')


def spec_tables_in(path, kind):
    global SPEC
    saved, SPEC = SPEC, path
    try:
        return spec_tables(kind)
    finally:
        SPEC = saved


class Round2RecordTests(unittest.TestCase):
    __why_not_scenario__ = ROUND2_WHY

    def assertValid(self, record, schema_value):
        self.assertEqual([], standard().validate(record, schema_value))

    @requirements('STD-25', 'STD-28')
    def test_real_usage_recovery_views_validate(self):
        reply = sub('consumer-lifecycle.schema.json', 'run_control_reply')
        views = [
            recovery_view([lambda r: r.refused(reset_at_ms=1000)]),
            recovery_view([lambda r: r.refused(reset_at_ms=None)]),
            recovery_view([lambda r: r.exhausted(reset_at_ms=5000, discard=lambda p: None, partial=None)]),
            recovery_view([lambda r: r.refused(reset_at_ms=1000), lambda r: r.cancel(actor='owner-1')]),
            recovery_view([lambda r: r.refused(reset_at_ms=1000),
                           lambda r: r.resume(now_ms=1000, actor='cocolo', resend=lambda t: {'ready': True})],
                          replacement='hrn_' + '3' * 48),
        ]
        self.assertEqual(['waiting_for_usage', 'waiting_for_usage', 'usage_exhausted', 'cancelled', 'running'],
                         [view['state'] for view in views])
        self.assertEqual('hrn_' + '3' * 48, views[-1]['replacement_run_handle'])
        for view in views:
            for ready in (True, False):
                self.assertValid({'ready': ready, **view}, reply)
        bad = {'ready': True, **views[0], 'state': 'parked'}
        self.assertNotEqual([], standard().validate(bad, reply))
        self.assertNotEqual([], standard().validate({'ready': True, **views[0], 'reset_at_ms': 0.5}, reply))

    @requirements('STD-28')
    def test_real_run_control_relay_replies_validate(self):
        from tests.test_control_api import CONTEXT, ControlApiTests
        from tests.test_project_monitor import binding
        from codex_agents.control_api import encode_control_request
        from codex_agents.service_protocol import ServiceTarget
        case = ControlApiTests('test_status_covers_activity_quiet_stale_and_recovery_without_refreshing_limits')
        case.setUp()
        self.addCleanup(case.doCleanups)
        reply_schema = sub('consumer-lifecycle.schema.json', 'run_control_reply')
        relayed = []
        for operation, target in (('project.status', None), ('project.cancel', None),
                                  ('project.status', ServiceTarget(binding().orchestration_handle, None, None))):
            raw = json.loads(case.service.handle(encode_control_request(case.request(operation, target)), CONTEXT))
            relayed.append({'ready': True, 'observed_at_ns': raw['observed_at_ns'], **raw['result']})
        relayed.append({'ready': False, 'reason_code': 'control_unavailable', 'error': 'run control is unavailable'})
        relayed.append({'ready': False, 'reason_code': 'run_lost', 'terminal_state': 'abandoned', 'outcome': 'unknown',
                        'capacity_state': 'held', 'error': 'the service that ran this run stopped'})
        for record in relayed:
            self.assertValid(record, reply_schema)
        self.assertNotEqual([], standard().validate(dict(relayed[0], note='x'), reply_schema))
        self.assertNotEqual([], standard().validate(dict(relayed[-1], capacity_state='gone'), reply_schema))


class Round2BehaviourTests(unittest.TestCase):
    """The shipped monitor already behaves as STD-20 and STD-31 say (characterisation; C3 adds the faults)."""
    __why_not_scenario__ = ROUND2_WHY

    @requirements('STD-20', 'STD-31')
    def test_a_repeated_cancel_keeps_its_stop_and_deadline_and_the_slot_waits_for_cleanup(self):
        from tests.test_liveness_clock import FakeClock, SECOND
        from tests.test_project_monitor import binding, limits, scope
        from codex_agents import control_service
        from codex_agents.project_monitor import ProjectMonitor, ProjectMonitorError
        clock = FakeClock()
        monitor = ProjectMonitor(scope(), limits(), max_tracked_attempts=1, clock_ns=clock)
        monitor.register(binding(), hard_deadline_ns=100 * SECOND)
        clock.at(1)
        first = control_service._attempt(monitor.cancel(binding()))
        clock.at(4)
        second = control_service._attempt(monitor.cancel(binding()))
        for field in ('stop_reason', 'stop_requested', 'cancellation_state'):
            self.assertEqual(first[field], second[field], field)
        self.assertLessEqual(second['liveness']['hard_deadline_remaining_ms'],
                             first['liveness']['hard_deadline_remaining_ms'])  # never extended (a stopped view is frozen)
        self.assertTrue(second['liveness_frozen'])
        self.assertEqual(1, len(monitor.pending_stops()))
        monitor.observe_terminal(binding())
        third = control_service._attempt(monitor.cancel(binding()))
        self.assertTrue(third['terminal_observed'] and not first['terminal_observed'])  # a newer observation
        self.assertEqual(('cancel_requested', 'stop_requested'), (third['stop_reason'], third['cancellation_state']))
        clock.at(500)  # far past the hard deadline: the slot is still held
        for call in (lambda: monitor.forget(binding()),
                     lambda: monitor.register(binding(2), hard_deadline_ns=600 * SECOND)):
            with self.assertRaises(ProjectMonitorError) as raised:
                call()
            self.assertIn(raised.exception.reason_code, {'monitor_attempt_live', 'monitor_capacity_exceeded'})
        cleaned = control_service._attempt(monitor.observe_cleanup(binding()))
        self.assertEqual('cleanup_confirmed', cleaned['cancellation_state'])
        monitor.forget(binding())
        monitor.register(binding(2), hard_deadline_ns=600 * SECOND)


class Round2CoreTests(CoreCase):
    __why_not_scenario__ = ROUND2_WHY
    start_service = False

    def setUp(self):
        super().setUp()
        self.service = self.mod.CoreService(self.records, self.socket, clock=self.clock)
        self.addCleanup(self.service.stop)

    def initialize(self, protocol):
        session = self.mod.Session(caller='in-process')
        token = self.mod._mint_token(str(self.records), 'read')
        request = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocol': protocol, 'token': token}}
        return self.service._handle_line(session, json.dumps(request).encode())

    @requirements('STD-11', 'STD-23')
    def test_same_major_versions_are_accepted_and_another_major_is_refused(self):
        for protocol in ('1.0', '1.999', '1'):
            with self.subTest(protocol):
                self.assertEqual('1.0', self.initialize(protocol)['result']['protocol'])
        for protocol in ('2.0', '0.9', '01.0'):
            with self.subTest(protocol):
                error = self.initialize(protocol)['error']['data']
                self.assertEqual(('version_mismatch', '1.0'), (error['code'], error['supported']))
        self.assertEqual('same-major', schema('core-api.schema.json')['x-protocol-acceptance'])
        self.assertEqual('exact', schema('host-control.schema.json')['x-protocol-acceptance'])


class Round2DriftTests(unittest.TestCase):
    """Source mutation: an added code or field in a copy of the runtime makes --check fail."""
    __why_not_scenario__ = ROUND2_WHY
    counter = 0

    def mutated_check(self, edits):
        import sys
        Round2DriftTests.counter += 1
        name = 'cocolo_mutant_%d' % Round2DriftTests.counter
        bundle = Path(tempfile.mkdtemp(dir=support.TEMP_ROOT)) / 'native-package'
        self.addCleanup(shutil.rmtree, bundle.parent, ignore_errors=True)
        root = bundle / '.codex/orchestration'  # the bundle layout: some modules read bundle/VERSION at import
        shutil.copytree(support.ORCHESTRATION_ROOT, root, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(support.ORCHESTRATION_ROOT.parent.parent / 'VERSION', bundle / 'VERSION')
        # A second copy under its own package name (the first stays: some modules digest it at import).
        shutil.copytree(root / 'codex_agents', root / name)
        for relative, (old, new) in edits.items():
            path = root / name / relative
            text = path.read_text()
            self.assertEqual(1, text.count(old), (relative, old))
            path.write_text(text.replace(old, new))
        try:
            return standard().check(write=False, runtime=(root, name))
        finally:
            for module in [m for m in sys.modules if m == name or m.startswith(name + '.')]:
                del sys.modules[module]
            if str(root) in sys.path:
                sys.path.remove(str(root))

    @requirements('STD-24')
    def test_an_unchanged_copy_of_the_runtime_passes(self):
        self.assertEqual([], self.mutated_check({}))

    @requirements('STD-24')
    def test_an_added_result_reason_code_fails_the_check(self):
        stale = self.mutated_check({'contracts.py': ('    "failed_completed_evidence",\n    "invalid_evidence",',
                                                     '    "failed_completed_evidence",\n    "zz_added_reason",\n'
                                                     '    "invalid_evidence",')})
        self.assertIn('result-envelope.schema.json', stale)

    @requirements('STD-24')
    def test_an_added_attempt_reply_field_fails_the_check(self):
        stale = self.mutated_check({
            'control_api.py': ('_ATTEMPT_FIELDS = {"kind", ', '_ATTEMPT_FIELDS = {"kind", "note", '),
            'control_service.py': ('"cancellation_state": cancellation, "durable": False}',
                                   '"cancellation_state": cancellation, "durable": False, "note": None}')})
        self.assertTrue(any(item.startswith('drift:') and 'note' in item for item in stale), stale)

    @requirements('STD-24')
    def test_an_added_unclassified_code_list_fails_the_check(self):
        stale = self.mutated_check({'core_api.py': ('FEATURES = ["events", ', 'PAUSE_KINDS = {"soft", "hard"}\nFEATURES = ["events", ')})
        self.assertTrue(any('PAUSE_KINDS' in item for item in stale), stale)

    @requirements('STD-24', 'STD-25')
    def test_an_added_usage_recovery_state_fails_the_check(self):
        stale = self.mutated_check({'project_driver.py': ("STATES = frozenset({'registered', ",
                                                          "STATES = frozenset({'parked', 'registered', ")})
        self.assertIn('consumer-lifecycle.schema.json', stale)

    @requirements('STD-24')
    def test_an_added_initialize_result_field_fails_the_check(self):
        stale = self.mutated_check({'core_api.py': ('"scope": session.scope or "none",\n                "seq_at": self._seq}',
                                                    '"scope": session.scope or "none",\n                "seq_at": self._seq,'
                                                    ' "new_field": None}')})
        self.assertIn('drift: initialize_result.new_field differs between the schema and the real keys', stale)

    @requirements('STD-24')
    def test_an_added_schema_get_or_event_field_fails_the_check(self):
        stale = self.mutated_check({'core_api.py': ('"error_codes": list(ERROR_CODES)}',
                                                    '"error_codes": list(ERROR_CODES), "new_field": []}')})
        self.assertIn('drift: schema_get_result.new_field differs between the schema and the real keys', stale)
        stale = self.mutated_check({'core_api.py': ('"data": self._event_data(kind, event.get("data"))}',
                                                    '"data": self._event_data(kind, event.get("data")), "new_field": 1}')})
        self.assertIn('drift: event.new_field differs between the schema and the real keys', stale)



# -- Round 3 (decision 739): stored results keep legacy usage values; new writes are strict --

LEGACY_USAGE = {'latency_ms': 0.5}


def _old_writer(original):
    """publish_result as a 0.8.x writer ran it: usage was checked as any non-negative number."""
    from codex_agents import contracts, result_contracts

    def lenient(result, *, assignment, **_):
        contracts.validate_result({**result, 'usage': None}, assignment=assignment)
        return dict(result)

    def publish(store, *args, **kwargs):
        with mock.patch.object(result_contracts, 'validate_result', lenient):
            return original(store, *args, **kwargs)
    return publish


class StoredLegacyUsageTests(unittest.TestCase):
    """STD-33: a result an older version stored with `latency_ms: 0.5` is still read and settled after an upgrade."""
    __why_not_scenario__ = 'In-process project stores and real stored-read callers; the reader clients are faked.'

    def setUp(self):
        from codex_agents.project_history import ProjectHistory
        from tests import test_project_operational_qa as qa, test_project_worker_result as worker
        patches = []
        for module in (worker, qa):
            original = module.result
            patches.append(mock.patch.object(module, 'result', side_effect=lambda original=original: {
                **original(), 'usage': dict(LEGACY_USAGE)}))
        patches.append(mock.patch.object(ProjectHistory, 'publish_result', _old_writer(ProjectHistory.publish_result)))
        for item in patches:
            item.start()
        try:
            # The fixture's admit_host_result runs unpatched: project_history._admit_host_result is a stored read.
            self.pair = qa.ProjectOperationalQATests(methodName='runTest')
            self.pair.setUp()
        finally:
            for item in patches:
                item.stop()
        self.addCleanup(self.pair.doCleanups)
        worker_fixture = self.pair.worker
        self.binding, self.store = worker_fixture.binding, worker_fixture.store
        self.assignment = worker_fixture.fixture.assigned
        self.body = self.store.read_result(self.binding)
        self.assertEqual(0.5, json.loads(self.body)['usage']['latency_ms'])
        self.terminal = json.loads(self.store.record(worker_fixture.delivery.record_id).content)
        self.reference = {'terminal_record_id': worker_fixture.delivery.record_id,
                          'result_digest': worker_fixture.delivery.result_digest}

    @requirements('STD-33')
    def test_project_history_admits_the_stored_legacy_result(self):
        self.assertTrue(self.pair.worker_digest)  # project_history._admit_host_result, run in setUp
        self.assertTrue(self.pair.verifier_digest)

    @requirements('STD-33')
    def test_operational_qa_reads_and_settles_the_stored_legacy_results(self):
        scope = self.pair.call()  # project_operational_qa.operational_qa_inputs
        self.assertEqual(self.pair.worker_digest, scope['worker']['host_outcome_digest'])
        report = {'deterministic_checks': [{'check_id': 'tests', 'passed': True, 'evidence_digest': 'a' * 64}],
                  'security_checks': [{'check_id': 'security', 'passed': True, 'evidence_digest': 'b' * 64}],
                  'observed_at_ms': self.pair.fixture.base.stamp}
        receipt = self.store.issue_operational_check_receipt(self.pair.context, self.pair.worker_digest,
            self.pair.verifier_digest, report, request_id='s40-legacy', before_commit=lambda: None)['check_receipt']
        summary = self.store.commit_operational_qa(self.pair.context, self.pair.worker_digest,
            self.pair.verifier_digest, receipt, before_commit=lambda: None)  # project_qa_commit
        self.assertIn('accepted', summary)

    def _readers(self):
        """Fake reader clients over the real store: they return exactly the stored bytes and records."""
        import types
        store, binding = self.store, self.binding
        reference, terminal = self.reference, self.terminal
        worker = self.pair.worker_context

        class History:
            def __init__(self, *args, **kwargs):
                pass

            def worker_input(self, digest):
                return {'worker': worker.snapshot()[1], 'reference': reference}

            def verification_worker_reference(self, bound, digest):
                return reference

            def read_record(self, record_id):
                return {'record': terminal, 'metadata': {'source': 'host'}}

        class Reader:
            def __init__(self, *args, **kwargs):
                pass

            def read_result(self, bound, digest=None):
                return store.read_result(bound)
        return History, Reader, types.SimpleNamespace(project_id=binding.project_id,
            runtime_digest=binding.runtime_digest, matches_attempt=lambda bound: True)

    @requirements('STD-33')
    def test_the_project_driver_reads_the_stored_legacy_worker_result(self):
        import types
        from codex_agents import history_api, project_driver, result_read_api
        History, Reader, scope = self._readers()
        driver = types.SimpleNamespace(_call=types.SimpleNamespace(), _history_endpoint=Path('/private/tmp/s40.sock'),
                                       _scope=scope)
        with mock.patch.object(history_api, 'HistoryClient', History), \
                mock.patch.object(result_read_api, 'ResultReadClient', Reader):
            worker, result = project_driver.RunDriver._read_worker_result(
                driver, self.binding.orchestration_handle, self.pair.worker_digest, object())
        self.assertEqual(0.5, result['usage']['latency_ms'])
        self.assertEqual(self.binding, worker.binding)

    @requirements('STD-33')
    def test_verifier_preparation_reads_the_stored_legacy_worker_result(self):
        import types
        from codex_agents import codex_preparation
        History, Reader, scope = self._readers()
        worker = types.SimpleNamespace(binding=self.binding, assignment=self.assignment)
        prospective = types.SimpleNamespace(worker=worker, scope=scope,
            orchestration_handle=self.binding.orchestration_handle,
            task={'family': 'verification', 'verification_for_outcome': self.pair.worker_digest})
        with mock.patch.object(codex_preparation, 'HistoryClient', History), \
                mock.patch.object(codex_preparation, 'ResultReadClient', Reader):
            result = codex_preparation._worker_input(prospective, '/private/tmp/s40.sock')
        self.assertEqual(0.5, result['usage']['latency_ms'])

    @requirements('STD-33')
    def test_the_original_open_scope_reads_the_stored_legacy_worker_result(self):
        import types
        from codex_agents import project_open_scope
        worker = types.SimpleNamespace(binding=self.binding, assignment=self.assignment)

        class Context:
            @classmethod
            def from_snapshot(cls, value):
                return context

            def snapshot(self):
                return None, None
        context = Context()
        context.worker = worker
        proof = {'facts': {'worker': {'terminal_record_id': self.reference['terminal_record_id']}}}
        with mock.patch.object(project_open_scope, 'OpenScopeContext', Context), \
                mock.patch.object(project_open_scope, 'current_open_scope', return_value=proof):
            self.assertEqual(proof, project_open_scope.original_open_scope(self.store, context, before_reply=lambda: None))

    @requirements('STD-33')
    def test_a_new_write_with_a_fractional_count_is_refused_with_invalid_usage(self):
        from codex_agents import bridge, contracts, result_contracts
        from codex_agents.history_contracts import HistoryError
        legacy = json.loads(self.body)
        with self.assertRaises(contracts.ResultContractError) as raised:
            contracts.validate_result(legacy, assignment=self.assignment)
        self.assertEqual('invalid_usage', raised.exception.reason_code)
        self.assertEqual('invalid_usage', bridge._unrecordable(legacy, self.assignment)[1])
        with self.assertRaises(HistoryError):
            result_contracts.checked_result_body(self.body, self.assignment, self.terminal)
        # A stored read keeps every other usage rule.
        contracts.validate_result(legacy, assignment=self.assignment, stored=True)
        for value in (-1, True, '1', float('inf')):
            with self.subTest(value=value), self.assertRaises(contracts.ResultContractError) as raised:
                contracts.validate_result({**legacy, 'usage': {'latency_ms': value}}, assignment=self.assignment,
                                          stored=True)
            self.assertEqual('invalid_usage', raised.exception.reason_code)


if __name__ == '__main__':
    unittest.main()
