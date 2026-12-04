"""L19 P1-P3: real owner stores and signatures using the scene's installed runtime.

The disposable owner fixtures use replay evidence and never launch providers.
The subprocess pins all product imports to the installed copy and requires the
exact named test to pass with no skips; fixture seams are not installed-service
or provider-execution evidence.
"""
import json
from pathlib import Path
import subprocess
import sys

from e2e_core import check
from e2e_checks_core_api import core_scene

ROOT = Path(__file__).resolve().parents[1]
TESTS = {
    'L19.1': 'test_pipeline_request_bounds_refuse_plainly_without_writes',
    'L19.2': 'test_pipeline_records_each_step_in_dependency_order',
    'L19.3': 'test_p1_p3_end_state_is_recorded_and_routes_from_project',
}


def _installed(phase, requirement):
    scene = core_scene()
    runtime = scene.world.project / '.codex/orchestration'
    name = 'tests.test_s39c_project_routing.CanaryAndGrantTests.' + TESTS[requirement]
    program = '''
import json, pathlib, sys, unittest
sys.path[:0] = sys.argv[1:3]
import tests.support as support
runtime = pathlib.Path(sys.argv[3]).resolve()
support.ORCHESTRATION_ROOT = runtime
support.BUNDLE_ROOT = runtime.parent.parent
sys.path.insert(0, str(runtime))
suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[4])
import cli
from codex_agents import evaluation, learning_store, project_learning_live
for module in (cli, evaluation, learning_store, project_learning_live):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(runtime)
class Evidence(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self.started = getattr(self, 'started', []) + [test.id()]
    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed = getattr(self, 'passed', []) + [test.id()]
result = unittest.TextTestRunner(resultclass=Evidence).run(suite)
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
                 and evidence.get('skipped') == 0,
                 'the named installed project-store pipeline check ran and passed without skips')
    phase.reason('installed_project_store_pipeline')


@check('L19.1', group='core_api')
def l19_1_pipeline_accepts_within_bounds_and_refuses_beyond(phase):
    _installed(phase, 'L19.1')


@check('L19.2', group='core_api')
def l19_2_pipeline_records_steps_in_order(phase):
    _installed(phase, 'L19.2')


@check('L19.3', group='core_api')
def l19_3_project_pipeline_records_and_routes_end_state(phase):
    _installed(phase, 'L19.3')
