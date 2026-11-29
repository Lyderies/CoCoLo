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


if __name__ == '__main__':
    unittest.main()
