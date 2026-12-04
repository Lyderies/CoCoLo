"""Run final S37g tests against unmodified base product bytes, without Git writes or sockets."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
import json


def main():
    repo = Path(__file__).resolve().parents[3]
    sys.path[:0] = [str(repo / 'scripts'), str(repo / 'packages/codex-agents')]
    import tests.support as support
    with tempfile.TemporaryDirectory(prefix='s37g-base-', dir='/tmp') as folder:
        base = Path(folder).resolve()
        packed = subprocess.run(['git', '-C', str(repo), 'archive', '9451a734',
            'packages/codex-agents/native-package', 'packages/codex-agents/runtime-releases.json'],
            capture_output=True, check=True)
        subprocess.run(['tar', '-x', '-C', str(base)], input=packed.stdout, check=True)
        support.ORCHESTRATION_ROOT = base / 'packages/codex-agents/native-package/.codex/orchestration'
        sys.path.insert(0, str(support.ORCHESTRATION_ROOT))
        os.environ['COCOLO_SKIP_REAL_PODMAN'] = '1'
        def no_sockets(event, args):
            if event in {'socket.__new__', 'socket.bind', 'socket.connect'}:
                raise AssertionError('S37g baseline may not open sockets')
        sys.addaudithook(no_sockets)
        suite = unittest.defaultTestLoader.loadTestsFromName('tests.test_s37_r8b_close_after_update')
        from codex_agents import client_runtime
        assert str(client_runtime.__file__).startswith(str(base))
        class Result(unittest.TextTestResult):
            def startTest(self, test):
                super().startTest(test)
                self.ids = getattr(test, test._testMethodName).__requirements__
            def addSuccess(self, test):
                super().addSuccess(test)
                for requirement in self.ids:
                    summary.setdefault(requirement, {'red': 0, 'green': 0})['green'] += 1
            def addFailure(self, test, err):
                super().addFailure(test, err)
                for requirement in self.ids:
                    summary.setdefault(requirement, {'red': 0, 'green': 0})['red'] += 1
            addError = addFailure
        summary = {}
        result = unittest.TextTestRunner(verbosity=2, resultclass=Result).run(suite)
        (repo / 'docs/requirements/s37g/baseline-summary.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')
        print('Baseline: unmodified 9451a734 product; failures below are expected feature reds.', flush=True)
        print(json.dumps(summary, sort_keys=True), flush=True)
        return 0 if not result.wasSuccessful() and all(row['red'] for row in summary.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
