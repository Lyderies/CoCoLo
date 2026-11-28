"""S32: lifecycle checks execute fake-only scenarios against the installed runtime.

No hand-written runner output is substituted. API-1 kills a real core process;
the others exercise the installed Runner, its real S3 service and fake providers.
The runtime selector below belongs to the test subprocess only.
"""
import json
from pathlib import Path
import subprocess
import sys

from e2e_core import check
from e2e_checks_core_api import core_scene

ROOT = Path(__file__).resolve().parents[1]


def _installed(phase, name):
    scene = core_scene()
    runtime = scene.world.project / '.codex/orchestration'
    program = '''
import os, sys, unittest
sys.path[:0] = sys.argv[1:3]
import tests.support
sys.path.insert(0, sys.argv[3])
os.environ['COCOLO_TEST_S32_RUNTIME'] = sys.argv[3]
import codex_agents.runner
assert codex_agents.runner.__file__.startswith(sys.argv[3] + '/')
suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[4])
class Evidence(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self.started = getattr(self, 'started', []) + [test.id()]
    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed = getattr(self, 'passed', []) + [test.id()]
result = unittest.TextTestRunner(resultclass=Evidence).run(suite)
import json
print(json.dumps({'named': sys.argv[4], 'ran': getattr(result, 'started', []),
                  'passed': getattr(result, 'passed', []), 'skipped': len(result.skipped)}))
sys.exit(not result.wasSuccessful())
'''
    done = subprocess.run([sys.executable, '-I', '-B', '-c', program,
                          str(ROOT / 'packages/codex-agents'), str(ROOT / 'scripts'), str(runtime), name],
                         cwd=scene.world.project, env=scene.world.env, capture_output=True, timeout=40)
    try:
        evidence = json.loads(done.stdout.decode().splitlines()[-1])
    except (ValueError, IndexError):
        evidence = {}
    phase.expect(done.returncode == 0 and evidence.get('named') == name
                 and evidence.get('ran') == [name] and evidence.get('passed') == [name]
                 and evidence.get('skipped') == 0, 'named installed fake runner check ran and passed without skips')
    phase.reason('installed_runner_fake_provider')


@check('API-1', group='core_api')
def api1_runner_survives_core_death_and_file_commands(phase):
    _installed(phase, 'tests.test_s32_runner_socket.RunnerSocketTests.test_core_death_does_not_own_runner')


@check('API-16', 'API-17', group='core_api')
def api16_api17_runner_delivers_queries_and_untrusted_pushes(phase):
    _installed(phase, 'tests.test_s32_runner_lifetime.RunnerLifetimeTests.test_query_delivery_real_fake_session')


@check('TERM-6', group='core_api')
def term6_runner_counts_match_orchestration_report(phase):
    _installed(phase, 'tests.test_s32_runner_lifetime.RunnerLifetimeTests.test_query_delivery_real_fake_session')


@check('TERM-7', group='core_api')
def term7_runner_usage_matches_window_report_and_unknown(phase):
    _installed(phase, 'tests.test_s32_runner_usage.RunnerUsageTests.test_usage_projection_matches_same_since_until_command_report')
