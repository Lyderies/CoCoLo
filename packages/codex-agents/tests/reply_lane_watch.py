"""Own one disposable test process group until completion or loss of the coordinator."""
import os
import selectors
import signal
import subprocess
import sys
import time


def supervise(argv, deadline):
    # Only the coordinator holds the write end of our stdin. The lane cannot inherit it.
    with selectors.DefaultSelector() as monitor:
        monitor.register(sys.stdin, selectors.EVENT_READ)
        child = subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE)
        try:
            os.write(1, f'{child.pid}\n'.encode())
            monitor.register(child.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                for key, _ in monitor.select(0.1):
                    if key.fileobj is sys.stdin:
                        return 124
                    chunk = os.read(child.stdout.fileno(), 65536)
                    if chunk:
                        while chunk:
                            chunk = chunk[os.write(1, chunk):]
                    else:
                        monitor.unregister(child.stdout)
                if child.poll() is not None and len(monitor.get_map()) == 1:
                    return child.returncode
            return 124
        except BrokenPipeError:
            return 125
        finally:
            # This session is created above and belongs only to this test invocation.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=3)
            child.stdout.close()


if __name__ == '__main__':
    raise SystemExit(supervise(sys.argv[2:], float(sys.argv[1])))
