"""S32-R3-1: answered-query early return must not bypass the canonical record."""
import contextlib
from unittest import mock

from test_framework import requirements
from tests.core_api_support import CoreCase, read_jsonl


class ReplyRecords(CoreCase):
    __why_not_scenario__ = 'Real in-process core calls against disposable records isolate the replay regression.'
    start_service = False

    @requirements('S32-R3-1')
    def test_answered_query_shortcut_still_appends_owner_reply_record(self):
        self.service = self.mod.CoreService(self.records, 'unused')
        clients = {}
        for scope in ('confirm', 'orchestrator', 'owner'):
            client = self.mod.in_process(self.service, self.mod._mint_token(self.records, scope))
            self.addCleanup(client.close)
            client.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION})
            clients[scope] = client
        query = clients['confirm'].call('query.ask', {'text': 'Choose?', 'mode': 'forward'})['query_id']
        params = {'query_id': query, 'text': 'first answer', 'tokens_used': 7}
        clients['orchestrator'].call('query.reply', params)
        path = self.records / 'queries.jsonl'
        before, inode = path.read_bytes(), path.stat().st_ino
        audit = self.records / 'commands.jsonl'
        audit_before, audit_inode = audit.read_bytes(), audit.stat().st_ino
        held = []
        real_lock, real_append = self.mod._records_lock, self.mod._append_jsonl

        @contextlib.contextmanager
        def locked(*args, **kwargs):
            with real_lock(*args, **kwargs):
                held.append(True)
                try:
                    yield
                finally:
                    held.pop()

        def append(record, row):
            if record in (path, audit):
                self.assertTrue(held, 'answer and audit appends require the records lock')
            return real_append(record, row)

        with mock.patch.object(self.mod, '_records_lock', locked), mock.patch.object(self.mod, '_append_jsonl', append):
            result = clients['owner'].call('query.reply', {**params, 'text': 'replacement', 'tokens_used': 99})
        self.assertGreater(path.stat().st_size, len(before), 'answered-query early return lost the allowed reply record')
        self.assertTrue(path.read_bytes().startswith(before))
        self.assertEqual(inode, path.stat().st_ino)
        rows = read_jsonl(path)
        self.assertEqual(2, len(rows))
        self.assertEqual(['first answer', 'first answer'], [row['text'] for row in rows])
        self.assertEqual([7, 7], [row['tokens_used'] for row in rows])
        self.assertEqual(clients['owner'].session.caller, rows[-1]['by'])
        self.assertEqual(7, result['tokens_used'])
        self.assertEqual('first answer', clients['confirm'].call('queries.get', {'id': query})['query']['reply'])
        self.assertEqual(1, sum(event['kind'] == 'query.answered' for event in self.service._events_in_file()))
        self.assertTrue(audit.read_bytes().startswith(audit_before))
        self.assertEqual(audit_inode, audit.stat().st_ino)
        self.assertEqual(['intent', 'ok'], [row['outcome'] for row in read_jsonl(audit)
                                          if row.get('caller') == clients['owner'].session.caller])
