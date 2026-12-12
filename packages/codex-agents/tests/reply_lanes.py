"""Coordinate real service replay from the checkout under test. No persisted lane results."""
import collections
import contextlib
import hashlib
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest import mock


class LaneError(RuntimeError):
    pass


def plan(drivers):
    account, (group, outcomes), host = drivers
    project = 'test_project_driver'
    if outcomes.count(project) != 1:
        raise ValueError('expected exactly one project driver')
    return account, (group, tuple(n for n in outcomes if n != project)), (group, (project,)), host


def require_all(indices, count):
    if sorted(indices) != list(range(count)):
        raise ValueError('incomplete or duplicate replay lanes')


def sources(modules):
    return {name: hashlib.sha256(Path(__file__).with_name(name + '.py').read_bytes()).hexdigest()
            for name in modules}


def check_origin(module, path, digest):
    if (path.resolve(strict=True) != path or Path(module.__file__).resolve() != path
            or Path(module.__spec__.origin).resolve() != path
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
        raise ValueError('replay source mismatch: ' + path.name)


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('duplicate result key')
        return result
    return json.loads(raw, object_pairs_hook=unique)


def validate(record, pins, token, pid):
    fields = {'ids', 'events', 'count', 'sources', 'token', 'pid', 'seen', 'bad', 'diagnostics', 'complete'}
    if (type(record) is not dict or set(record) != fields or record['token'] != token
            or type(record['pid']) is not int or record['pid'] != pid or record['sources'] != pins
            or record['complete'] is not True or not isinstance(record['diagnostics'], str)):
        raise ValueError('invalid replay identity or incomplete report')
    ids, events, count = record['ids'], record['events'], record['count']
    if (type(ids) is not list or not ids or type(count) is not int or count != len(ids)
            or type(events) is not list or len(events) != count
            or not all(isinstance(name, str) and name.startswith('tests.') for name in ids)):
        raise ValueError('missing test identities')
    issues = []
    for name, event in zip(ids, events):
        if (type(event) is not list or len(event) != 2 or event[0] != name
                or event[1] not in ('ok', 'skipped', 'failure', 'error', 'unexpectedSuccess', 'expectedFailure')):
            raise ValueError('incorrect or missing test event')
        if event[1] != 'ok':
            issues.append(event)
    for field in ('seen', 'bad'):
        variants = record[field]
        if type(variants) is not dict:
            raise ValueError('bad reply table')
        for op, rows in variants.items():
            if not op or type(rows) is not list or not rows:
                raise ValueError('empty reply evidence')
            for row in rows:
                if (type(row) is not list or any(type(x) is not str for x in row)
                        or sorted(set(row)) != row):
                    raise ValueError('malformed reply fields')
    if record['diagnostics']:
        issues.append(record['diagnostics'])
    return issues


def combine(recorder, results):
    for group, record, issues in results:
        for name in ('seen', 'bad'):
            for operation, variants in record[name].items():
                getattr(recorder, name)[operation].update(map(tuple, variants))
        if issues:
            recorder.driver_failures.append((group, str(issues)))
    return recorder


class Associations(dict):
    def __init__(self):
        super().__init__()
        self.conflicts = []

    def __setitem__(self, digest, operation):
        if digest in self and self[digest] != operation:
            self.conflicts.append((self[digest], operation))
        super().__setitem__(digest, operation)


@contextlib.contextmanager
def track(recorder):
    from tests.test_reply_shape_live import SYNTHETIC
    counts = SimpleNamespace(attributed=collections.Counter(), missing=0)
    previous = recorder.note

    def note(operation, result):
        if type(result) is dict and (operation, tuple(sorted(result))) not in SYNTHETIC:
            if operation is None:
                counts.missing += 1
            else:
                counts.attributed[operation] += 1
        return previous(operation, result)

    recorder.operations = Associations()
    with mock.patch.object(recorder, 'note', note):
        yield counts


def exchange(command, deadline, *, limit=4096, env=None):
    """Bound both the message and lifetime, even if this coordinator exits first."""
    watcher = Path(__file__).with_name('reply_lane_watch.py')
    argv = [sys.executable, '-I', '-B', '-S', str(watcher), str(deadline), *command]
    data = bytearray()
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as proc:
        try:
            with selectors.DefaultSelector() as monitor:
                monitor.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    if not monitor.select(max(0, deadline - time.monotonic())):
                        raise LaneError('lane timed out')
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > limit:
                        raise LaneError('lane output too long')
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
            if code != 0:
                raise LaneError(f'lane exited {code}')
            header, raw = data.split(b'\n', 1)
            return int(header), decode(raw)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            raise LaneError('invalid or incomplete lane reply') from exc
        finally:
            proc.stdin.close()
            proc.stdout.close()
            proc.wait(timeout=5)

