#!/usr/bin/env python3
"""S26 U11 G6 acceptance measurement (D1227), not a test.

One tracker pass over N owned custody groups whose leaders are REAL live processes (process table read, every group
adopted, durable publication of the custody journal and of the helper records), and how long a competing launch waits
for the custody lock while passes run. Budget: each at most 50 ms, a tenth of runner_proc.TRACK_INTERVAL_S (0.5 s).

    $PY -B scripts/run_measurement.py scripts/measure_u11_custody_scan.py -- --package <checkout>/packages/codex-agents

--package selects the code measured, so the same script measures a before and an after checkout.
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

MEASUREMENT_BUDGET = {"wall_seconds": 120, "data_mib": 64, "rss_mib": 1024}
BUDGET_MS = 50.0
GROUP_COUNTS = (1, 4, 16)


def _ms(values):
    return [round(statistics.median(values) * 1000, 2), round(max(values) * 1000, 2)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--package', required=True)
    parser.add_argument('--iterations', type=int, default=20)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(args.package).resolve() / 'native-package' / '.codex' / 'orchestration'))
    from codex_agents import process_tree, runner_proc as rp, runner_records as records

    base = Path(os.environ.get('MEASUREMENT_OUTPUT_DIR') or os.environ['TMPDIR']).resolve()
    state = base / 'state'
    state.mkdir(mode=0o700, exist_ok=True)

    def writer(path):
        return lambda data: records.atomic_write(path, data, durable=True, anchor=base)

    me = rp._record(os.getpid())
    boot = rp.boot_id()
    children, results = [], {}
    try:
        for count in GROUP_COUNTS:
            rp.set_journal(None)
            rp._owned.clear()
            while len(children) < count:
                children.append(subprocess.Popen(['sleep', '120'], start_new_session=True))
            groups = []
            for index, child in enumerate(children[:count]):
                record = None
                for _ in range(100):
                    record = rp._record(child.pid)
                    if record is not None:
                        break
                    time.sleep(0.01)
                if record is None:
                    raise SystemExit('cannot read the process record of a measurement child')
                group = rp.RecordedGroup({'leader': {'pid': child.pid, 'birth': record[2]}}, boot=boot)
                group.parent, group.boot = {'pid': os.getpid(), 'birth': me[2]}, boot
                if index % 2:
                    group._custody_writer = writer(state / ('helper-%d.json' % index))
                rp._owned[id(group)] = group
                groups.append(group)
            rp.set_journal(writer(state / 'custody.json'))
            passes, waits, stop = [], [], threading.Event()

            def competitor():
                while not stop.is_set():
                    started = time.perf_counter()
                    with rp._journal_lock:
                        waits.append(time.perf_counter() - started)
                    time.sleep(0.001)

            thread = threading.Thread(target=competitor, daemon=True)
            thread.start()
            for _ in range(args.iterations):
                started = time.perf_counter()
                table = process_tree.process_table()
                for group in groups:
                    group._adopt(table)
                rp._publish()
                passes.append(time.perf_counter() - started)
            stop.set()
            thread.join()
            results[str(count)] = {'pass_ms_median_max': _ms(passes), 'lock_wait_ms_median_max': _ms(waits),
                                   'lock_waits': len(waits)}
    finally:
        rp.set_journal(None)
        rp._owned.clear()
        for child in children:
            child.kill()
            child.wait()
    worst = max(max(item['pass_ms_median_max'][1], item['lock_wait_ms_median_max'][1]) for item in results.values())
    print(json.dumps({'budget_ms': BUDGET_MS, 'iterations': args.iterations, 'results': results,
                      'within_budget': worst <= BUDGET_MS}, indent=1))
    return 0 if worst <= BUDGET_MS else 1


if __name__ == '__main__':
    sys.exit(main())
