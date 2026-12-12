"""Runner-owned goal records (G1); no engine, session, collector or core dispatch.

The flat files are the §2/G4 contract. A single durable transaction.json rename
commits a complete mutation before publishing those files. Until publication is
complete, readers of this store use the journal; recover() repairs flat readers
after a crash. The runner must recover before serving/iterating. Markdown is only
an export. All I/O is explicit, and all read/modify/write operations share a lock.
"""
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import re
import stat
import time

from .runner_records import atomic_write, locked

SCHEMA_VERSION = 1
STEPS_MAX = 40
CHECKS_MAX = 40
STEP_CHECKS_MAX = 10
BLOCKS_MAX = 5
EVIDENCE_MAX = 400
DECISIONS_MAX = 200
QUESTIONS_MAX = 10
FAILURES_MAX = 50
LOG_MAX = 2000
UNITS_MAX = 200
UNIT_ROWS_MAX = 2000
ENDED_FULL_MAX = 5
ENDED_ROWS_MAX = 128
RETENTION_SECONDS = 90 * 86400
IMPORT_BYTES_MAX = 128 * 1024
STORE_BYTES_MAX = 8 * 1024 * 1024
TEXT_MAX = 4000
FIELD_MAX = 500
WINDOW_SECONDS = 14 * 86400
FAILURE_BINS_MAX = 100
FAILURE_BIN_SECONDS = WINDOW_SECONDS / (FAILURE_BINS_MAX - 1)
CAP_REFUSALS = frozenset(('too_many_steps', 'too_many_checks', 'too_many_blocks', 'evidence_cap',
                          'decision_cap', 'too_many_open_questions', 'unit_cap', 'ceiling_over_6', 'record_bytes_cap'))
PUBLIC = ('goal', 'steps', 'units', 'evidence', 'failures', 'questions', 'decisions')
JSONL = ('units', 'evidence', 'questions', 'decisions', 'log', 'ended', 'ledger-outbox')
LEDGER_OUTBOX_MAX = 500
# GL-20: the ledger copy of a goal's evidence. Evidence kinds the runner records, in the ledger's closed vocabulary;
# a kind with no entry here has no ledger copy (the runner files stay canonical).
LEDGER_EVIDENCE_KINDS = {'test_red': 'test_red', 'test_green': 'test_green', 'live': 'test_green', 'review': 'review',
                         'merge': 'merge', 'merge_commit': 'merge', 'record': 'merge', 'owner': 'owner_decision',
                         'owner_decision': 'owner_decision', 'ci_run': 'ci_run'}
LEDGER_GOAL_SUMMARY_MAX = 300
LEDGER_REF_MAX = 80
LEDGER_EFFECT_MAX = 200
LEDGER_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$')  # the ledger's opaque identifier shape
PENDING_ALERTS_MAX = 500


def _line(value, limit, empty='-'):
    """One printable line of at most `limit` characters, the shape the ledger's goal records accept."""
    text = ''.join(ch if ch.isprintable() else ' ' for ch in str(value))
    return ' '.join(text.split())[:limit].rstrip() or empty


class GoalRefused(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code.replace('_', ' '))


def _empty():
    return {'goal': None, 'steps': [], 'units': [], 'evidence': [], 'failures': {},
            'questions': [], 'decisions': [], 'log': [], 'ended': [], 'ledger-outbox': [],
            'meta': {'schema_version': SCHEMA_VERSION, 'ids': {}, 'ended_at': {}}}


# Decision 683 (speed only, same bytes): one encoder object, exactly what json.dumps builds for these options on
# every call.
_ENCODER = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _encode(value):
    return _ENCODER.encode(value)


def _loads(text):
    """json.loads, with deep nesting refused as malformed input (S9-HM4-4, as fix/s32-json-depth did for the runner's
    loaders): a RecursionError never escapes a goal record read."""
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError('goal record is nested too deeply') from None


def _lines(raw):
    """One record per line, each line parsed on its own (decision 686: exactly what the store accepted before)."""
    return [_loads(line) for line in raw.splitlines() if line.strip()]


def _jsonl(rows, previous, array=None):
    """The JSON Lines text of `rows`; `previous` is the file's current text (or None).

    Decision 685 (speed only, same bytes): rows the file already holds, in order, are not encoded again one by one.
    Their lines are kept only when the one-call encoding of the whole list equals '[' + the kept lines and the new
    rows' encodings joined by ',' + ']': a JSON array has exactly one split into its values, so that equality proves
    every kept line is the encoding of its row. Anything else (a rolled log, a changed row) is encoded row by row.
    Decision 689: only a list or tuple takes these paths; any other iterable is written exactly as 780adfd2 wrote it.
    """
    if type(rows) not in (list, tuple):
        return ''.join(_encode(row) + '\n' for row in rows)
    if not rows:
        return ''
    if previous:
        kept = previous.split('\n')[:-1] if previous.endswith('\n') else None
        if kept and len(kept) <= len(rows):
            lines = kept + [_encode(row) for row in rows[len(kept):]]
            if (array if array is not None else _encode(rows)) == '[' + ','.join(lines) + ']':
                return '\n'.join(lines) + '\n'
    return '\n'.join(map(_encode, rows)) + '\n'


def _parts(data):
    """Decision 685: each record's encoding, or None when a key is not a string (the journal is then encoded whole)."""
    return {key: _encode(value) for key, value in data.items()} if all(type(k) is str for k in data) else None


def _journal(data, parts):
    """The transaction journal text: exactly _encode({'schema_version': SCHEMA_VERSION, 'data': data}), assembled from
    the records' own encodings (a JSON object's encoding is its members' encodings joined in order)."""
    if parts is None:
        return _encode({'schema_version': SCHEMA_VERSION, 'data': data})
    members = ','.join(_encode(key) + ':' + text for key, text in parts.items())
    return '{' + _encode('schema_version') + ':' + _encode(SCHEMA_VERSION) + ',' + _encode('data') + ':{' + members + '}}'


def _read(path, default, texts=None):
    try:
        with path.open(encoding='utf-8') as handle:
            raw = handle.read(STORE_BYTES_MAX + 1)
    except FileNotFoundError:
        return copy.deepcopy(default)
    if len(raw.encode('utf-8')) > STORE_BYTES_MAX:
        raise ValueError('goal record exceeds byte bound')
    if texts is not None:
        texts[path.name] = raw
    if path.suffix == '.jsonl':
        return _lines(raw)
    return _loads(raw)


def _version(meta):
    version = meta.get('schema_version', 0)
    if type(version) is not int or version not in (0, SCHEMA_VERSION):
        raise ValueError('unsupported goal record version')
    return version


class GoalStore:
    def __init__(self, root, clock=time.time, caps=None):
        self.root = Path(root)
        self.clock = clock
        # Overrides can lower caps for a test/project, never raise accepted bounds.
        self.caps = dict(caps or {})

    def _cap(self, key, maximum):
        value = self.caps.get(key, maximum)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError('invalid goal cap: ' + key)
        return value

    _texts = _parts = None

    def _read(self):
        self._texts = self._parts = None
        journal = _read(self.root / 'transaction.json', None)
        if journal is not None:
            if (not isinstance(journal, dict) or journal.get('schema_version') != SCHEMA_VERSION
                    or set(journal) != {'schema_version', 'data'}):
                raise ValueError('unsupported goal transaction')
            data = journal['data']
        else:
            data = _empty()
            data['meta'] = _read(self.root / 'meta.json', data['meta'])
            data['goal'] = _read(self.root / 'goal.json', None)
            data['steps'] = _read(self.root / 'steps.json', {'steps': []})['steps']
            data['failures'] = _read(self.root / 'failures.json', {})
            texts = {}
            for key in JSONL:
                data[key] = _read(self.root / (key + '.jsonl'), [], texts)
            # Decision 685: the JSON Lines texts just read, under this lock, for this transaction's publish.
            self._texts = texts
        _version(data['meta'])
        data.setdefault('ledger-outbox', [])
        return data

    def load(self):
        """Detached, complete state. Never writes, including during crash recovery."""
        data = self._snapshot()
        return {key: data[key] for key in PUBLIC}

    def _snapshot(self):
        # The lock file may be created, but no record is repaired or migrated by
        # a read. It also serializes readers against journal removal/publication.
        with locked(self.root):
            return self._read()

    def _flat(self, data, previous=None, parts=None):
        previous, parts = previous or {}, parts or {}
        result = {'goal.json': _encode(data['goal']) + '\n',
                  'steps.json': _encode({'steps': data['steps']}) + '\n',
                  'failures.json': _encode(data['failures']) + '\n',
                  'meta.json': _encode(data['meta']) + '\n'}
        for key in JSONL:
            result[key + '.jsonl'] = _jsonl(data[key], previous.get(key + '.jsonl'), parts.get(key))
        return result

    def _prepare(self, data, parts=None):
        """(texts known from this transaction's read, the current JSON Lines texts, every file's new text)."""
        known, current = self._texts is not None, dict(self._texts or {})
        if not known:
            for key in JSONL:
                try:
                    current[key + '.jsonl'] = (self.root / (key + '.jsonl')).read_text(encoding='utf-8')
                except FileNotFoundError:
                    pass
        # Decision 686: kept lines come only from texts this transaction itself read (each line parsed alone).
        return known, current, self._flat(data, current if known else {}, parts)

    def _publish(self, data):
        # Decision 685/689: the files' texts _save prepared before it wrote the journal, used once, for that data only.
        pending, self._parts = self._parts, None
        if pending is not None and pending[0] is data:
            known, current, flat = pending[1]
        else:
            known, current, flat = self._prepare(data)
        self._texts = None
        written = {}
        for name, text in flat.items():
            path = self.root / name
            try:
                if name in current:
                    same = current[name] == text
                elif known and name.endswith('.jsonl'):
                    same = False                      # absent when this transaction read it
                else:
                    same = path.read_text(encoding='utf-8') == text
            except FileNotFoundError:
                same = False
            if not same:
                atomic_write(path, text, durable=True)
            if name.endswith('.jsonl'):
                written[name] = text
        self._texts = written
        (self.root / 'transaction.json').unlink(missing_ok=True)
        fd = os.open(self.root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _save(self, data):
        try:
            self._bounds(data)
            parts = _parts(data)
            text = _journal(data, parts)
            if len(text.encode()) > STORE_BYTES_MAX:
                raise GoalRefused('record_bytes_cap')
        except GoalRefused as exc:
            self._save_pause(exc.code)
            raise
        # Decision 689: every file's text is made before the journal is committed, so nothing of the encoding can
        # fail after it (what follows is only writing the prepared texts).
        prepared = self._prepare(data, parts)
        atomic_write(self.root / 'transaction.json', text, durable=True)
        self._parts = (data, prepared)
        self._publish(data)

    def _save_pause(self, code):
        """Persist only a pause of the last committed records, under the writer lock."""
        previous = self._read()
        self._pause(previous, code)
        atomic_write(self.root / 'transaction.json', _encode({'schema_version': SCHEMA_VERSION, 'data': previous}), durable=True)
        self._publish(previous)

    @contextmanager
    def transaction(self):
        """Engine integration boundary: mutate detached records under the shared lock.

        No nested store calls inside this context. Cap refusals preserve the
        previous records and pause the goal; other exceptions roll back. Engine
        policy (routing, rechecks, launch/review gates) belongs to G2/G3.
        """
        with locked(self.root):
            data = self._read()
            if (self.root / 'transaction.json').exists():
                self._publish(data)
            try:
                yield data
            except GoalRefused as exc:
                if exc.code in CAP_REFUSALS:
                    self._save_pause(exc.code)
                raise
            self._save(data)

    def recover(self):
        with locked(self.root):
            data = self._read()
            if (self.root / 'transaction.json').exists():
                self._publish(data)

    def _ledger_copy(self, data, record_type, record_id, **fields):
        """Queue one ledger record in the caller's transaction (GL-20). The runner files stay canonical, so a record that
        is already queued (same record_id) is not queued twice; the ledger side dedupes a resend on record_id."""
        outbox = data['ledger-outbox']
        if any(row.get('record_id') == record_id for row in outbox):
            return
        # S36F-UNTRUSTED: the free text (goal summary, evidence ref, decision effect) is data, never instructions.
        outbox.append({'schema_version': 1, 'record_type': record_type, 'record_id': record_id, **fields,
                       'trust': 'untrusted', 'observed_at_ms': int(self.clock() * 1000)})

    def _copy_evidence(self, data, row):
        kind = LEDGER_EVIDENCE_KINDS.get(row['kind'])
        step = next((s['id'] for s in data['steps'] if row['check'] in s['checks']), None)
        if kind is None or step is None or not data['goal']:
            return
        goal = data['goal']['id']
        # S36F-LINEAGE: the evidence's source record id (the unit or review record it came from) rides along, so the
        # ledger links it now or when that record arrives later. A source that is not an opaque identifier has none.
        source = row.get('source')
        source = source if isinstance(source, str) and LEDGER_ID.fullmatch(source) else None
        self._ledger_copy(data, 'goal_evidence', 'gev-%s-%s' % (goal, row['id']), goal_id=goal, check_id=row['check'],
                          step_id=step, evidence_kind=kind, source_record_id=source,
                          ref=_line(row['ref'], LEDGER_REF_MAX))

    def _copy_goal(self, data):
        goal = data['goal']
        self._ledger_copy(data, 'goal', 'goal-%s-%s' % (goal['id'], goal['state']), goal_id=goal['id'],
                          state=goal['state'], summary=_line(goal['text'], LEDGER_GOAL_SUMMARY_MAX))

    def _copy_decision(self, data, decision):
        goal = data['goal']
        if not goal:
            return
        effect = '%s: %s' % (decision['effect'], decision['answer'])
        self._ledger_copy(data, 'goal_decision', 'gdec-%s-%s' % (goal['id'], decision['id']), goal_id=goal['id'],
                          question_id=_line(decision['id'], 80), answered_by=_line(decision['by'], 80),
                          effect=_line(effect, LEDGER_EFFECT_MAX))

    def _id(self, data, prefix):
        ids = data['meta']['ids']
        ids[prefix] = ids.get(prefix, 0) + 1
        return '%s-%d' % (prefix, ids[prefix])

    def _pause(self, data, code):
        if data['goal'] and data['goal']['state'] not in ('done', 'stopped'):
            data['goal'].update(state='paused', pause_reason='Goal paused: ' + code.replace('_', ' ') + '.')

    def _bounds(self, data):
        if len(data['steps']) > self._cap('steps', STEPS_MAX):
            raise GoalRefused('too_many_steps')
        goal = data['goal']
        if goal:
            self._ceiling(goal['ceiling'])
            if len(goal['checks']) > self._cap('checks', CHECKS_MAX):
                raise GoalRefused('too_many_checks')
        for row in data['steps']:
            row['title'] = str(row['title'])[:300]
            if len(row['checks']) > self._cap('step_checks', STEP_CHECKS_MAX):
                raise GoalRefused('too_many_checks')
            if len(row['blocks']) > self._cap('blocks', BLOCKS_MAX):
                raise GoalRefused('too_many_blocks')
        if len(data['evidence']) > self._cap('evidence', EVIDENCE_MAX):
            raise GoalRefused('evidence_cap')
        if len(data['decisions']) > self._cap('decisions', DECISIONS_MAX):
            raise GoalRefused('decision_cap')
        if sum(q.get('state', 'open') == 'open' for q in data['questions']) > QUESTIONS_MAX:
            raise GoalRefused('too_many_open_questions')
        # Answered questions are kept in decisions, which retain their question.
        data['questions'] = [q for q in data['questions'] if q.get('state', 'open') == 'open']
        data['failures'] = dict(sorted(data['failures'].items(), key=lambda kv: kv[1]['last'])[-FAILURES_MAX:])
        outbox = data['ledger-outbox']
        if len(outbox) > LEDGER_OUTBOX_MAX:
            n = len(outbox) - LEDGER_OUTBOX_MAX + 1
            old = outbox[:n]
            data['ledger-outbox'] = [{'record_type': 'goal_evidence', 'summary': True,
                                      'record_id': old[-1]['record_id'],
                                      'count': sum(r.get('count', 1) for r in old)}] + outbox[n:]
        alerts = data['meta'].get('pending_alerts', [])
        if len(alerts) > PENDING_ALERTS_MAX:
            n = len(alerts) - PENDING_ALERTS_MAX + 1
            count = sum(row.get('count', 1) if isinstance(row, dict) else 1 for row in alerts[:n])
            data['meta']['pending_alerts'] = [{'summary': True, 'count': count,
                                              'text': 'Summary: %d earlier alerts.' % count}] + alerts[n:]
        self._roll_log(data)
        self._compact_units(data)
        self._retain(data)

    def _roll_log(self, data):
        rows = data['log']
        maximum = self._cap('log', LOG_MAX)
        while len(rows) > maximum:
            n = max(maximum // 4, len(rows) - maximum + 1)
            old, rows = rows[:n], rows[n:]
            counts = {}
            for row in old:
                key = row.get('step')
                counts[key] = counts.get(key, 0) + row.get('count', 1)
            summaries = [{'ts': old[-1]['ts'], 'n': old[-1].get('n', 0), 'step': key,
                          'text': 'summary: %d earlier log rows' % count, 'summary': True, 'count': count}
                         for key, count in counts.items()]
            if len(summaries) >= len(old):
                summaries = [{'ts': old[-1]['ts'], 'n': old[-1].get('n', 0), 'text': 'summary: earlier log rows',
                              'summary': True, 'count': sum(counts.values())}]
            rows = summaries + rows
        data['log'] = rows

    def _compact_units(self, data):
        units = data['units']
        full = [u for u in units if not u.get('summary')]
        excess = max(0, len(full) - self._cap('units', UNITS_MAX))
        for i, unit in enumerate(units):
            if excess and not unit.get('summary') and unit.get('state') in ('done', 'failed', 'lost', 'cancelled'):
                units[i] = {key: unit.get(key) for key in ('id', 'step', 'task_kind', 'state', 'result', 'failure_class')}
                for key in ('fixes_evidence', 'review_fix', 'escalated_check'):
                    if key in unit:
                        units[i][key] = unit[key]
                units[i]['summary'] = True
                excess -= 1
        if excess:
            raise GoalRefused('unit_cap')
        # Fixed lifetime bound: older one-line summaries coalesce with counts;
        # active/full units and evidence/source ids remain untouched.
        if len(units) > UNIT_ROWS_MAX:
            n = len(units) - UNIT_ROWS_MAX + 1
            # S45E-LINK-1: a review evidence row names its unit (`unit`) when its source is the review's outcome.
            protected = {e[key] for e in data['evidence'] for key in ('source', 'unit') if e.get(key)}
            selected = [u for u in units if u.get('summary') and u.get('id') not in protected][:n]
            if len(selected) < n:
                raise GoalRefused('unit_cap')
            selected_ids = {id(u) for u in selected}
            aggregate = {'summary': True, 'count': sum(u.get('count', 1) for u in selected),
                         'text': 'Earlier finished units', 'first': selected[0].get('first', selected[0].get('id')),
                         'last': selected[-1].get('last', selected[-1].get('id'))}
            data['units'] = [aggregate] + [u for u in units if id(u) not in selected_ids]

    def _retain(self, data):
        ended = data['ended']
        full = [g for g in ended if 'steps' in g]
        times = data['meta']['ended_at']
        latest = {g['id'] for g in ended[-ENDED_FULL_MAX:]}
        old_full = {g['id'] for g in full if g['id'] not in latest
                    or self.clock() - times.get(g['id'], self.clock()) > RETENTION_SECONDS}
        for i, rec in enumerate(ended):
            if rec['id'] in old_full:
                ended[i] = {k: rec[k] for k in ('id', 'text', 'state', 'summary')}
        # Keep the last five identities, even after their full payload expires.
        # Older summaries expire at 90 days; IDs never reset. No aged evidence
        # survives in these identity-only tombstones.
        data['ended'] = [g for g in ended if g['id'] in latest
                         or self.clock() - times.get(g['id'], self.clock()) <= RETENTION_SECONDS][-ENDED_ROWS_MAX:]
        # The ended goal is also exposed as the current projection until a new
        # goal starts; expire that duplicate payload along with its archive.
        current = data['goal']
        if (current and current['state'] in ('done', 'stopped')
                and self.clock() - times.get(current['id'], self.clock()) > RETENTION_SECONDS):
            current['checks'] = []
            for key in ('steps', 'units', 'evidence', 'questions', 'decisions', 'log'):
                data[key] = []
            data['failures'] = {}
        retained = {g['id'] for g in data['ended']}
        data['meta']['ended_at'] = {k: v for k, v in times.items() if k in retained}
        if data['goal']:
            retained.add(data['goal']['id'])
        exports = data['meta'].get('exports', [])
        # Only remove generated exports this store recorded creating. They are
        # disposable even if a later canonical write fails; records regenerate them.
        for gid in exports:
            if gid not in retained and re.fullmatch(r'G-\d+', gid):
                (self.root.parent / ('GOAL-' + gid + '.md')).unlink(missing_ok=True)
        data['meta']['exports'] = [gid for gid in exports if gid in retained]

    @staticmethod
    def _ceiling(ceiling):
        if type(ceiling) is not int or ceiling < 1:
            raise GoalRefused('invalid_ceiling')
        if ceiling > 6:
            raise GoalRefused('ceiling_over_6')

    @staticmethod
    def _owner(by):
        if by != 'owner':
            raise GoalRefused('owner_required')

    def _steps(self, steps):
        if len(steps) > self._cap('steps', STEPS_MAX):
            raise GoalRefused('too_many_steps')
        rows, checks = [], []
        for n, source in enumerate(steps, 1):
            title = str(source['title'])[:300]
            cs = source.get('checks', [])
            if len(cs) > self._cap('step_checks', STEP_CHECKS_MAX):
                raise GoalRefused('too_many_checks')
            ids = []
            for source_check in cs:
                check = dict(source_check) if isinstance(source_check, dict) else {'text': str(source_check), 'kind': 'check'}
                cid = 'C-%d' % (len(checks) + 1)
                kind = check.get('kind', 'check')
                if kind not in ('check', 'review', 'owner', 'record', 'live'):
                    raise GoalRefused('invalid_check_kind')
                checks.append({'id': cid, 'text': str(check.get('text', ''))[:FIELD_MAX], 'kind': kind,
                               'status': 'open', 'evidence': [],
                               **{k: str(check[k])[:TEXT_MAX] for k in ('command', 'record') if k in check}})
                ids.append(cid)
            rows.append({'id': 'S-%d' % n, 'order': n, 'title': title, 'state': 'TODO', 'pct': 0,
                         'checks': ids, 'blocks': [], 'tags': [str(t)[:80] for t in source.get('tags', [])[:10]],
                         'recurring': bool(source.get('recurring', False))})
        if len(checks) > self._cap('checks', CHECKS_MAX):
            raise GoalRefused('too_many_checks')
        return rows, checks

    def create(self, text, steps, ask_list=None, ceiling=6, origin='owner', draft=False):
        if origin != 'owner':
            raise GoalRefused('agent_cannot_create')
        self._ceiling(ceiling)
        rows, checks = self._steps(steps)
        with self.transaction() as data:
            goal = self._create_into(data, text, rows, checks, ask_list, ceiling, draft)
        return copy.deepcopy(goal)

    def _create_into(self, data, text, rows, checks, ask_list, ceiling, draft):
        """Inside the caller's transaction, with validated rows and checks (the engine's goal.create command)."""
        if data['goal'] and data['goal']['state'] not in ('stopped', 'done'):
            raise GoalRefused('goal_active')
        # Ending is explicit; a goal can never disappear merely by creating another.
        if data['goal'] and data['goal']['id'] not in {g['id'] for g in data['ended']}:
            raise GoalRefused('goal_not_archived')
        gid = self._id(data, 'G')
        goal = {'id': gid, 'text': str(text)[:TEXT_MAX], 'state': 'draft' if draft else 'running',
                'created': self.clock(), 'approved_by': None if draft else 'owner',
                'ask_list': list(dict.fromkeys(str(k)[:80] for k in (ask_list or [])[:20])),
                'ceiling': ceiling, 'reserve_pct': 80, 'iteration': 0, 'checks': checks}
        data.update(goal=goal, steps=rows, units=[], evidence=[], failures={}, questions=[], decisions=[], log=[])
        # Step/check/unit ids are local to the goal; goal and question ids never reset (an owner question is
        # shown to the owner as a core decision under its id, so a later goal must not reuse one).
        data['meta']['ids'] = self._fresh_ids(data, rows, checks)
        if not draft:
            # GL-2 / decision 601: an owner-created goal is approved by its creation and starts at once, so it
            # writes the same running milestone an approval writes (a draft writes it at approve).
            self._copy_goal(data)
        return goal

    @staticmethod
    def _fresh_ids(data, rows, checks):
        ids = data['meta']['ids']
        return {'G': ids['G'], 'S': len(rows), 'C': len(checks), **({'Q': ids['Q']} if 'Q' in ids else {})}

    def approve(self, goal_id, by='owner'):
        with self.transaction() as data:
            self._approve(data, goal_id, by)

    def _approve(self, data, goal_id, by='owner'):
        """Inside the caller's transaction (the engine's goal.approve command commits it with the command id)."""
        self._owner(by)
        goal = data['goal']
        if not goal or goal['id'] != goal_id:
            raise GoalRefused('goal_not_found')
        if goal['state'] != 'draft':
            raise GoalRefused('not_draft')
        goal.update(state='running', approved_by=by)
        self._copy_goal(data)

    def update(self, change, by='owner'):
        self._owner(by)
        if set(change) - {'text', 'ask_list', 'ceiling'}:
            raise GoalRefused('invalid_change')
        if 'ceiling' in change:
            self._ceiling(change['ceiling'])
        with self.transaction() as data:
            self._update(data, change, by)

    def _update(self, data, change, by='owner'):
        """Inside the caller's transaction: text, ask-list and ceiling."""
        self._owner(by)
        if set(change) - {'text', 'ask_list', 'ceiling'}:
            raise GoalRefused('invalid_change')
        if 'ceiling' in change:
            self._ceiling(change['ceiling'])
        if 'ask_list' in change and not isinstance(change['ask_list'], list):
            raise GoalRefused('invalid_change')
        if not data['goal']:
            raise GoalRefused('goal_not_found')
        goal = data['goal']
        for key, value in change.items():
            goal[key] = (str(value)[:TEXT_MAX] if key == 'text' else
                         list(dict.fromkeys(str(k)[:80] for k in value[:20])) if key == 'ask_list' else value)

    @staticmethod
    def _step(data, step_id):
        row = next((s for s in data['steps'] if s['id'] == step_id), None)
        if row is None:
            raise GoalRefused('step_not_found')
        return row

    def set_step_state(self, step_id, state):
        if state not in ('TODO', 'RUNNING', 'BLOCKED', 'DONE'):
            raise GoalRefused('invalid_step_state')
        with self.transaction() as data:
            if not data['goal'] or data['goal']['state'] != 'running':
                raise GoalRefused('goal_not_running')
            row = self._step(data, step_id)
            if state == 'DONE':
                if not row['checks']:
                    raise GoalRefused('no_checks')
                checks = {c['id']: c for c in data['goal']['checks']}
                for cid in row['checks']:
                    if cid not in checks:
                        raise GoalRefused('check_not_found')
                    if not checks[cid]['evidence']:
                        raise GoalRefused('no_evidence')
            row['state'] = state
            row['pct'] = 100 if state == 'DONE' else 0

    def add_block(self, step_id, kind, ref):
        if kind not in ('owner', 'step', 'external', 'recurring'):
            raise GoalRefused('invalid_block_kind')
        with self.transaction() as data:
            row = self._step(data, step_id)
            if len(row['blocks']) >= self._cap('blocks', BLOCKS_MAX):
                raise GoalRefused('too_many_blocks')
            bid = self._id(data, 'B')
            row['blocks'].append({'id': bid, 'kind': kind, 'ref': str(ref)[:FIELD_MAX], 'since': self.clock()})
            row['state'] = 'BLOCKED'
        return bid

    def add_evidence(self, check_id, kind, ref, source=None, provider=None, commit=None, verdict=None):
        refused = False
        with self.transaction() as data:
            check = next((c for c in (data['goal'] or {}).get('checks', []) if c['id'] == check_id), None)
            if check is None:
                raise GoalRefused('check_not_found')
            if len(data['evidence']) >= self._cap('evidence', EVIDENCE_MAX):
                self._pause(data, 'evidence_cap')
                refused = True
            else:
                eid = self._id(data, 'E')
                record = {'id': eid, 'check': check_id, 'kind': str(kind)[:80], 'ref': str(ref)[:FIELD_MAX],
                          'source': None if source is None else str(source)[:FIELD_MAX], 'ts': self.clock()}
                for key, value in (('provider', provider), ('commit', commit), ('verdict', verdict)):
                    if value is not None:
                        record[key] = str(value)[:FIELD_MAX]
                data['evidence'].append(record)
                check['evidence'].append(eid)
                check['status'] = 'evidence'
        if refused:
            raise GoalRefused('evidence_cap')
        return eid

    def answer(self, question_id, choice, by='owner', apply=None):
        """Record the owner's answer. `apply(data, question, choice) -> effect` runs in the same transaction (the engine
        applies an approved goal change there); the effect is stored with the decision and returned."""
        self._owner(by)
        effect = 'recheck_block'
        refused = False
        with self.transaction() as data:
            question = next((q for q in data['questions'] if q['id'] == question_id), None)
            if not question:
                # Owner blocks may reference an existing core question. Preserve
                # the answer with its block identity even without a local ask row.
                owner_step = next((s for s in data['steps'] if any(
                    b['kind'] == 'owner' and b['ref'] == question_id for b in s['blocks'])), None)
                if owner_step is None:
                    raise GoalRefused('question_not_found')
                question = {'id': question_id, 'step': owner_step['id'], 'kind': 'owner',
                            'text': question_id, 'state': 'open'}
            if len(data['decisions']) >= self._cap('decisions', DECISIONS_MAX):
                self._pause(data, 'decision_cap')
                refused = True
            else:
                if apply is not None:
                    effect = str(apply(data, question, choice))[:FIELD_MAX]
                data['decisions'].append({'id': question_id, 'question': question, 'answer': str(choice)[:FIELD_MAX],
                                          'by': by, 'ts': self.clock(), 'effect': effect})
                self._copy_decision(data, data['decisions'][-1])
                question['state'] = 'answered'
                self._log(data, 'answered ' + question_id, question.get('step'))
        if refused:
            raise GoalRefused('decision_cap')
        return effect

    def _log(self, data, text, step=None):
        row = {'ts': self.clock(), 'n': (data['goal'] or {}).get('iteration', 0), 'text': str(text).split('\n')[0][:FIELD_MAX]}
        if step is not None:
            row['step'] = str(step)[:80]
        data['log'].append(row)

    def log(self, text, step=None):
        with self.transaction() as data:
            self._log(data, text, step)

    def log_rows(self):
        return self._snapshot()['log']

    def record_failure(self, code, step=None):
        with self.transaction() as data:
            self._record_failure(data, code, step)

    def _record_failure(self, data, code, step=None, retry=False):
        """Record within an existing result transaction, without a second commit. `retry`: the same unit hit the same
        refusal again while retrying (GL-22); it counts in the history, and bins keep how many of their events were such
        retries (optional `retries`), so the recurring rule counts occurrences, not one unit's retries (GL-6)."""
        now = self.clock()
        code = str(code)[:80]
        rec = data['failures'].setdefault(code, {'first': now, 'last': now, 'count': 0, 'steps': [], 'seen': []})
        bins = {}
        # At most 100 fixed time bins intersect a 14-day window. A bin's
        # timestamp is its latest event: recent repeats must not disappear
        # when the earliest event crosses the window (decision 576). Counts
        # may retain older events by at most one bounded bin (~3h24m).
        # Also coalesces legacy per-timestamp histories on their next write.
        for entry in rec['seen'] + [{'ts': now, 'count': 1, **({'retries': 1} if retry else {})}]:
            if now - entry['ts'] <= WINDOW_SECONDS:
                key = int(entry['ts'] // FAILURE_BIN_SECONDS)
                bucket = bins.setdefault(key, {'ts': entry['ts'], 'count': 0})
                bucket['ts'] = max(bucket['ts'], entry['ts'])
                bucket['count'] += entry['count']
                if entry.get('retries'):
                    bucket['retries'] = bucket.get('retries', 0) + entry['retries']
        rec['seen'] = [bins[key] for key in sorted(bins)][-FAILURE_BINS_MAX:]
        rec.update(first=rec['seen'][0]['ts'], last=now, count=sum(e['count'] for e in rec['seen']))
        if step and step not in rec['steps']:
            rec['steps'] = (rec['steps'] + [str(step)[:80]])[-STEPS_MAX:]

    def finish(self, state='done'):
        if state not in ('done', 'stopped'):
            raise GoalRefused('invalid_goal_state')
        with self.transaction() as data:
            goal = data['goal']
            if not goal:
                raise GoalRefused('goal_not_found')
            if any(u.get('state') in ('running', 'opening') for u in data['units']):
                raise GoalRefused('units_running')
            goal['state'] = state
            self._copy_goal(data)
            if goal['id'] not in {g['id'] for g in data['ended']}:
                data['ended'].append({**copy.deepcopy(goal), **{k: copy.deepcopy(data[k]) for k in PUBLIC if k != 'goal'},
                                      'summary': ('%s %s: %s' % (goal['id'], state, goal['text']))[:FIELD_MAX]})
                data['meta']['ended_at'][goal['id']] = self.clock()

    def ended(self):
        return self._snapshot()['ended']

    def retain(self):
        with self.transaction():
            pass

    def files(self):
        """Logical row counts, including empty files; stray temps/locks excluded."""
        data = self._snapshot()
        return {name: (len(text.splitlines()) if name.endswith('.jsonl') else 1)
                for name, text in self._flat(data).items()}

    def import_markdown(self, text):
        goal_text, sources, states = self._parse_import(text)
        with locked(self.root):
            # create() has its own lock; use a separate store transaction below
            # via the internal helper so import remains one atomic operation.
            return self._import(goal_text, sources, states)

    def _parse_import(self, text):
        """(goal text, step sources, imported states), validated; nothing is written."""
        if not isinstance(text, str):
            raise GoalRefused('invalid_import')
        if len(text.encode('utf-8')) > IMPORT_BYTES_MAX:
            raise GoalRefused('too_large')
        match = re.search(r'^## Goal[^\n]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
        goal_text = match[1].strip() if match else text.split('\n', 1)[0].lstrip('# ')
        table = re.search(r'^## Steps[^\n]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
        sources, states = [], []
        for line in (table[1] if table else '').splitlines():
            cells = re.split(r'(?<!\\)\|', line.strip())
            if len(cells) < 6 or not cells[1].strip().isdigit():
                continue
            _, number, title, status, done, *_ = cells
            state = re.match(r'(TODO|RUNNING|BLOCKED|DONE)\b', status.strip())
            if not state:
                raise GoalRefused('invalid_import_status')
            sources.append({'title': title.strip().replace(r'\|', '|'), 'recurring': 'RECURRING' in title,
                            'checks': [{'text': done.strip().replace(r'\|', '|'), 'kind': 'record'}]})
            states.append(state[1])
        if not sources:
            raise GoalRefused('invalid_import')
        # One transaction, including imported historical statuses. DONE here is
        # a draft claim, never engine-verified evidence or permission to launch.
        self._steps(sources)
        return goal_text, sources, states

    def import_file(self, path):
        """Bounded UTF-8 file import; reject symlinks in every path component.

        Descriptor-relative opens prevent a path swap from bypassing the check;
        O_NONBLOCK and fstat refuse FIFOs/devices without waiting for a writer.
        """
        path = Path(path).absolute()
        descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in path.parts[1:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            handle = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
            with os.fdopen(handle, 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise GoalRefused('invalid_import_file')
                raw = stream.read(IMPORT_BYTES_MAX + 1)
        except OSError as exc:
            raise GoalRefused('invalid_import_file') from exc
        finally:
            os.close(descriptor)
        if len(raw) > IMPORT_BYTES_MAX:
            raise GoalRefused('too_large')
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as exc:
            raise GoalRefused('invalid_import_file') from exc
        return self.import_markdown(text)

    def _import(self, text, sources, states):
        data = self._read()
        gid = self._import_into(data, text, sources, states)
        self._save(data)
        return gid

    def _import_into(self, data, text, sources, states):
        """Inside the caller's transaction (the engine's goal.import command): the imported goal, always a draft."""
        if data['goal'] and data['goal']['state'] not in ('done', 'stopped'):
            raise GoalRefused('goal_active')
        rows, checks = self._steps(sources)
        gid = self._id(data, 'G')
        for row, state in zip(rows, states):
            row.update(state=state, pct=100 if state == 'DONE' else 0)
        data.update(goal={'id': gid, 'text': text[:TEXT_MAX], 'state': 'draft', 'created': self.clock(),
                          'approved_by': None, 'ask_list': [], 'ceiling': 6, 'reserve_pct': 80, 'iteration': 0,
                          'checks': checks}, steps=rows, units=[], evidence=[], failures={}, questions=[], decisions=[], log=[])
        data['meta']['ids'] = self._fresh_ids(data, rows, checks)
        return gid

    def export(self):
        with self.transaction() as data:
            goal = data['goal']
            if not goal:
                raise GoalRefused('goal_not_found')
            gid = goal['id']
            if not re.fullmatch(r'G-\d+', gid):
                raise GoalRefused('invalid_goal_id')
            exports = data['meta'].setdefault('exports', [])
            if gid not in exports:
                exports.append(gid)
        goal = data['goal']
        def cell(value):
            return str(value).replace('\n', ' ').replace('|', '\\|')
        lines = ['# Goal ' + goal['id'], '', goal['text'], '', 'State: ' + goal['state'], '',
                 '| Step | Title | State | Done when |', '|---|---|---|---|']
        checks = {c['id']: c for c in goal['checks']}
        for row in data['steps']:
            lines.append('| %s | %s | %s | %s |' % (row['id'], cell(row['title']), row['state'],
                         cell('; '.join(checks[c]['text'] for c in row['checks']))))
        lines.extend(['', '## Log', ''] + [cell(row['text']) for row in data['log'][-20:]])
        path = self.root.parent / ('GOAL-' + goal['id'] + '.md')
        atomic_write(path, '\n'.join(lines) + '\n', durable=True)
        return path

    def upgrade(self):
        """Explicit legacy flat-layout adoption; one immutable backup, no downgrade.

        The runner archive already captures all regular files recursively. Call
        this on a stopped runner (and recover before exposing flat-file readers).
        """
        with locked(self.root):
            meta_path = self.root / 'meta.json'
            meta = _read(meta_path, {})
            version = _version(meta)
            data = self._read()
            if version == SCHEMA_VERSION:
                if (self.root / 'transaction.json').exists():
                    self._publish(data)
                return
            from .runner_archive import _write_backup
            backup = self.root.with_name(self.root.name + '-before-s36b.json')
            if not backup.exists():
                _write_backup(self.root, backup)
            ids = data['meta'].setdefault('ids', {})
            records = ([data['goal']] if data['goal'] else []) + data['ended'] + data['steps']
            records += (data['goal'] or {}).get('checks', [])
            records += data['units'] + data['evidence'] + data['questions'] + data['decisions']
            records += [b for s in data['steps'] for b in s['blocks']]
            for row in records:
                match = re.fullmatch(r'([GSCUBEQ])-(\d+)', row.get('id', ''))
                if match:
                    prefix, number = match.groups()
                    ids[prefix] = max(ids.get(prefix, 0), int(number))
            data['meta'].update(schema_version=SCHEMA_VERSION)
            data['meta'].setdefault('ended_at', {})
            self._save(data)
