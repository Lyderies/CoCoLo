"""Synthetic CPU + file I/O load for reproducing load-only test failures (FLAKES.md).

    python3 docs/p6-integration/flake_load.py --cpu 18 --io 4 --seconds 240

Starts --cpu busy-loop processes and --io processes that create, fsync, rename and delete small files in a
private temporary folder (a few MiB at most), then stops them all after --seconds (hard cap 300 s, the
builder-rules phase budget). Ctrl-C or SIGTERM stops everything at once. Writes nothing outside its folder.
"""
import argparse
import multiprocessing
import os
import shutil
import signal
import sys
import tempfile
import time

CAP_SECONDS = 300


def burn(until):
    x = 0
    while time.monotonic() < until:
        for _ in range(100_000):
            x = (x * 31 + 7) % 1_000_003


def churn(folder, until):
    n = 0
    data = os.urandom(64 * 1024)
    while time.monotonic() < until:
        path = os.path.join(folder, f"f{n % 32}")
        with open(path + ".tmp", "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(path + ".tmp", path)
        if n % 4 == 0:
            os.unlink(path)
        n += 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpu", type=int, default=os.cpu_count() or 4)
    parser.add_argument("--io", type=int, default=2)
    parser.add_argument("--seconds", type=float, default=120)
    args = parser.parse_args()
    seconds = min(args.seconds, CAP_SECONDS)
    until = time.monotonic() + seconds
    folder = tempfile.mkdtemp(prefix="flake-load-")
    workers = [multiprocessing.Process(target=burn, args=(until,)) for _ in range(args.cpu)]
    for index in range(args.io):
        own = os.path.join(folder, str(index))
        os.mkdir(own)
        workers.append(multiprocessing.Process(target=churn, args=(own, until)))

    def stop(*_):
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
    signal.signal(signal.SIGTERM, lambda *_: (stop(), sys.exit(1)))
    try:
        for worker in workers:
            worker.start()
        print(f"load: {args.cpu} cpu + {args.io} io workers for {seconds:g} s", flush=True)
        for worker in workers:
            worker.join(max(0.0, until - time.monotonic()) + 5)
    finally:
        stop()
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
