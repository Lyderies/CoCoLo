"""G1 rerun for S47e (S47C-2 live probes a-e, Codex only) on the launch that turns project instructions off.

  python -B -I gate_checks.py VERSION PROBE OUT_JSON        (PROBE: a, b, c, d or e; one probe per run)

Runs docs/requirements/s47c/live_checks.py unchanged (its probes, production run path, scrubbing and cleanup) with two
paths changed: the private builds of this unit (build/s47e/clis/, sha256 still checked against the S47c record) and
the disposable sign-in root supplied in S47E_LIVE_HOMES (with its codex child folder), which S47c's
probes d and e plant markers into and remove (checked absent beforehand: config.toml, rules/, the probe skill).
"""
import contextlib
import importlib.util
import os
from pathlib import Path
import sys

W = Path(__file__).resolve().parents[3]


@contextlib.contextmanager
def protected_fixture():
    """Run the probe's production bridge from a verified protected runtime copy (GL-STORE-12).

    A source tree is not a bound protected copy, so the bridge's watchdog would refuse (watchdog_unavailable) before any
    client turn. This selects the test suite's fixture copy (tests/helper_pins.py, a disposable owner home under the
    temp root, real manifest, binding and digest checks; no sign-in) for the duration of the run, then restores.
    """
    import unittest
    sys.path.insert(0, str(W / 'packages/codex-agents'))
    from tests import support  # noqa: F401 -- bootstraps the native package import path
    from tests.helper_pins import pin_helper_processes
    case = unittest.TestCase()
    try:
        pin_helper_processes(case)
        yield
    finally:
        case.doCleanups()


def main():
    if sys.argv[1:2] == ['claude'] or len(sys.argv) != 4:
        raise SystemExit('usage: gate_checks.py VERSION PROBE OUT_JSON (Codex only)')
    live_home = os.environ.get('S47E_LIVE_HOMES')
    if not live_home:
        raise SystemExit('refused: set S47E_LIVE_HOMES to the disposable sign-in location')
    if not Path(live_home).is_absolute():
        raise SystemExit('refused: S47E_LIVE_HOMES must be an absolute path')
    spec = importlib.util.spec_from_file_location('s47c_live_checks', W / 'docs/requirements/s47c/live_checks.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.EXECUTABLES = {'codex': 'build/s47e/clis/codex-{v}/node_modules/@openai/codex-darwin-arm64/vendor/'
                                   'aarch64-apple-darwin/bin/codex'}
    module.LIVE = Path(live_home)
    sys.argv = [sys.argv[0], 'codex', *sys.argv[1:]]
    with protected_fixture():
        module.main()


if __name__ == '__main__':
    main()
