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


def check_modules(modules, ids):
    from itertools import groupby
    order = tuple(key for key, _ in groupby(name.split('.')[1] for name in ids))
    if order != modules:
        raise ValueError('unexpected driver order or missing driver')


def paths(modules):
    base = Path(__file__).resolve().parent
    runtime = base.parent / 'native-package' / '.codex' / 'orchestration' / 'codex_agents'
    result = {'tests.' + key: base / (key + '.py')
              for key in (*modules, 'support', 'learning_support', 'test_reply_shape_live',
                          'reply_lanes', 'reply_lane_watch', 'reply_provenance')}
    result.update({'codex_agents.' + key: runtime / (key + '.py')
                   for key in ('account_api', 'history_api', 'account_service', 'history_service', 'reply_shapes')})
    return result


def manifest(files):
    result = {}
    for key, path in files.items():
        if path.resolve(strict=True) != path:
            raise ValueError('unexpected source path')
        result[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def run_one(group, modules, deadline):
    import secrets
    import tempfile
    token = secrets.token_hex(16)
    files = paths(modules)
    pins = manifest(files)
    with tempfile.TemporaryDirectory(prefix='lr-', dir='/private/tmp' if sys.platform == 'darwin' else '/tmp') as tmp:
        env = {key: os.environ[key] for key in ('PATH', 'LANG', 'LC_ALL', 'COCOLO_SKIP_REAL_PODMAN')
               if key in os.environ}
        env.update(HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp + '/.cache')
        # D1761: the replayed modules start helper processes, which the native-spawn guard refuses while the account has no
        # owner state (a CI runner has none): this lane's own private account (its HOME) holds an empty owner-only one; the
        # lane process reads it as its account (see capture). The guard is untouched.
        state = tmp + '/.local/state'
        for folder in (tmp + '/.local', state, state + '/codex-agents'):
            os.mkdir(folder, 0o700)
        cmd = [sys.executable, '-I', '-B', '-X', 'pycache_prefix=/dev/null',
               str(Path(__file__).resolve()), token, *modules]
        pid, record = exchange(cmd, deadline, env=env, limit=4 * 1024 * 1024)
        from tests.reply_provenance import FRAME
        proof = record.pop('proof')
        issues = validate(record, pins, token, pid)
        expected = int('test_account_api' in modules)
        if (set(proof) != {'frames', 'unexplained', 'real', 'multiplicities'}
                or any(type(proof[key]) is not int for key in ('frames', 'unexplained', 'real'))
                or proof['frames'] != expected or record['ids'].count(FRAME) != expected
                or proof['unexplained'] != 0 or proof['real'] < 0
                or len(proof['multiplicities']) != 64
                or any(c not in '0123456789abcdef' for c in proof['multiplicities'])):
            raise LaneError('incomplete service attribution')
        record['proof'] = proof
        print(f"attribution {modules[0]}: {proof}", file=sys.stderr, flush=True)
        check_modules(modules, record['ids'])
        if manifest(files) != pins:
            raise LaneError('replay source changed during run')
        def fingerprint(data):
            return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        print(f"{group} {modules[0]}: exited 0, pid {pid}, {len(modules)} modules, "
              f"{record['count']} cases, {len(issues)} issues, "
              f"sources {fingerprint(pins)}, events {fingerprint(record['events'])}, "
              f"variants {fingerprint([record['seen'], record['bad']])}", file=sys.stderr, flush=True)
        return group, record, issues


def identities(test):
    import unittest
    if isinstance(test, unittest.TestSuite):
        for child in test:
            yield from identities(child)
    else:
        yield test.id()


def capture(modules, token):
    import unittest
    from tests import test_reply_shape_live as live

    from tests.reply_provenance import FIXTURE_SHA, Proof
    proof = Proof()

    class Outcomes(unittest.TextTestResult):
        def startTest(self, test):
            proof.active = test
            self.before = len(self.errors), len(self.failures)
            super().startTest(test)

        def stopTest(self, test):
            if len(self.errors) > self.before[0]:
                status = 'error'
            elif len(self.failures) > self.before[1]:
                status = 'failure'
            elif test in self.unexpectedSuccesses:
                status = 'unexpectedSuccess'
            elif any(t is test for t, _ in self.skipped):
                status = 'skipped'
            elif any(t is test for t, _ in self.expectedFailures):
                status = 'expectedFailure'
            else:
                status = 'ok'
            events.append([test.id(), status])
            super().stopTest(test)
            proof.active = None

    events = []
    files = paths(modules)
    pins = manifest(files)
    recorder = live.Recorder()
    if 'test_account_api' in modules and pins['tests.test_account_api'] != FIXTURE_SHA:
        raise ValueError('direct frame test source changed')
    with (track(recorder) as trace, live.driver_context(recorder) as stream,
          proof.observe_services(recorder), contextlib.ExitStack() as accounts):
        suite = unittest.defaultTestLoader.loadTestsFromNames([f'tests.{name}' for name in modules])
        # D1761: this lane's private account home (see run_one), read as the account for the replayed run only and
        # restored afterwards (capture runs in the one-shot lane child; see the __main__ block).
        home = os.environ.get('HOME')
        if not home or not os.path.isabs(home):
            raise LaneError('lane account home missing: HOME is not an absolute path')
        for name, module in list(sys.modules.items()):
            if name.endswith('host_paths') and callable(getattr(module, 'account_home', None)):
                accounts.enter_context(mock.patch.object(module, 'account_home', return_value=Path(home)))
        ids = list(identities(suite))
        check_modules(modules, ids)
        for key, path in files.items():
            if key not in ('tests.reply_lanes', 'tests.reply_lane_watch'):
                check_origin(sys.modules[key], path, pins[key])
        result = unittest.TextTestRunner(stream=stream, verbosity=0, resultclass=Outcomes).run(suite)
    notes = []
    if not result.wasSuccessful() or result.skipped or result.expectedFailures:
        notes.append(stream.getvalue()[-4000:])
    proof.require_frame(ids, 'test_account_api' in modules)
    if (trace.missing != proof.frames or recorder.operations.conflicts
            or trace.attributed.total() != proof.events.total()):
        raise ValueError('independent reply association or count mismatch')
    return dict(token=token, pid=os.getpid(), sources=pins, ids=ids, events=events, count=result.testsRun,
                proof=proof.report(),
                seen={k: sorted(v) for k, v in recorder.seen.items()},
                bad={k: sorted(v) for k, v in recorder.bad.items()},
                diagnostics='\n'.join(notes), complete=True)


def replay(live):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import resource
    started = time.monotonic()
    deadline = started + 840
    lanes = plan(live.DRIVERS)
    received = {}
    problems = []

    def measure(index):
        start = time.monotonic()
        try:
            if start >= deadline:
                raise LaneError('deadline expired before launch')
            return run_one(*lanes[index], deadline)
        finally:
            print(f'replay lane {index}: start {start - started:.3f}s, '
                  f'end {time.monotonic() - started:.3f}s', file=sys.stderr, flush=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(measure, i): i for i in range(len(lanes))}
        for future in as_completed(futures):
            index = futures[future]
            try:
                received[index] = future.result()
            except Exception as exc:
                problems.append(f'{lanes[index][0]}: {type(exc).__name__} {exc}')
    if problems:
        raise LaneError('incomplete replay: ' + ' / '.join(problems))
    require_all(received, len(lanes))
    result = combine(live.Recorder(), [received[i] for i in range(len(lanes))])
    if time.monotonic() >= deadline:
        raise LaneError('replay deadline exceeded')
    print(f'replay total {time.monotonic() - started:.3f}s, '
          f'children maxrss {resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss}', file=sys.stderr)
    return result


if __name__ == '__main__':
    base = Path(__file__).resolve().parent.parent
    sys.path[:0] = [str(base), str(base.parents[1] / 'scripts'), str(base / 'tests')]
    # Reserve an independent non-inheritable report channel before loading any driver.
    with os.fdopen(os.dup(1), 'w', encoding='utf-8') as channel:
        os.dup2(2, 1)
        output = capture(tuple(sys.argv[2:]), sys.argv[1])
        json.dump(output, channel, allow_nan=False)
