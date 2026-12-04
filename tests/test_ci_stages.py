"""CI runs the test stages where the plan says: fast checks on pull requests, everything on main.

Pull requests: unit tests on Ubuntu and macOS, integration tests on Ubuntu.
main, tags and the nightly run: every stage on both systems. Each run uses every core.
"""

import re
import unittest
from pathlib import Path

from test_framework import requirements

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def jobs(text):
    """Job name -> its text, for the top-level jobs of the workflow."""
    body = text.split("\njobs:\n", 1)[1]
    found = {}
    for match in re.finditer(r"^  ([a-z0-9-]+):\n((?:    .*\n|\n)*)", body, re.M):
        found[match.group(1)] = match.group(2)
    return found


class CiStageTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()
        self.jobs = jobs(self.text)

    @requirements('PG-2')
    def test_pg2_publish_hygiene_scans_full_event_range(self):
        job = self.jobs.get('publish-hygiene', '')
        self.assertIn('runs-on: ubuntu-latest', job)
        self.assertIn('fetch-depth: 0', job)
        self.assertIn('github.event.pull_request.base.sha', job)
        self.assertIn('github.event.pull_request.head.sha', job)
        self.assertIn('github.event.before', job)
        self.assertIn('github.event.after', job)
        self.assertIn('github.event_name', job)
        self.assertIn('pull_request)', job)
        self.assertIn('push)', job)
        self.assertIn('python scripts/check_identifiers.py --range "$base..$head"', job)
        self.assertNotIn('merge-base', job)
        self.assertNotIn('continue-on-error', job)
        self.assertNotIn('|| true', job)

    def test_review_m2_tags_feed_performance_and_lifecycle_to_release_gate(self):
        self.assertIn('COCOLO_TEST_RUN_ID: ${{ github.run_id }}-${{ github.run_attempt }}', self.text.split('jobs:', 1)[0])
        evidence = self.jobs.get('release-evidence', '')
        self.assertIn("if: startsWith(github.ref, 'refs/tags/')", evidence)
        self.assertIn('runs-on: macos-latest', evidence)
        self.assertNotIn('continue-on-error:', evidence)
        self.assertNotIn('COCOLO_TEST_RUN_ID:', evidence)
        self.assertIn('pip install --require-hashes -r requirements-test.txt', evidence)
        self.assertIn('--stage performance --jobs 1', evidence)
        self.assertIn('--save-timings "$RUNNER_TEMP/performance.json"', evidence)
        self.assertIn('scripts/e2e_lifecycle.py --all', evidence)
        self.assertIn('--report "$RUNNER_TEMP/release-lifecycle.json"', evidence)
        for artifact, path in [('gate-performance', 'performance.json.run.json'),
                               ('release-lifecycle', 'release-lifecycle.json')]:
            self.assertIn('name: ' + artifact, evidence)
            self.assertIn('path: ${{ runner.temp }}/' + path, evidence)
        gate = self.jobs['requirements']
        self.assertIn('release-evidence', gate.split('steps:', 1)[0])
        for artifact, path in [('gate-performance', 'gate'), ('release-lifecycle', 'lifecycle')]:
            self.assertIn('name: ' + artifact + '\n          path: ' + path, gate)
        self.assertIn('--lifecycle-evidence lifecycle/release-lifecycle.json', gate)
        self.assertIn('--requirement-gate gate/*.run.json', gate)
        self.assertIn('$RELEASE', gate)
        self.assertNotIn('COCOLO_TEST_RUN_ID:', gate)

    def test_nightly_run_is_scheduled(self):
        self.assertRegex(self.text, r"\n  schedule:\n    - cron: ")

    def test_owner_977_performance_is_on_demand_and_nightly(self):
        workflow = WORKFLOW.with_name('performance.yml').read_text()
        self.assertIn('workflow_dispatch:', workflow)
        self.assertIn('schedule:', workflow)
        job = jobs(workflow)['performance']
        self.assertIn("github.event_name == 'schedule'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn('--stage performance', job)
        self.assertIn('--jobs 1', job)
        for name in ('unit', 'integration', 'full', 'pr-e2e'):
            self.assertNotIn('--stage performance', self.jobs[name])

    def test_pull_requests_run_unit_on_both_systems_and_integration_on_ubuntu(self):
        unit = self.jobs["unit"]
        self.assertIn("--stage unit", unit)
        self.assertIn("ubuntu-latest", unit)
        self.assertIn("macos-latest", unit)
        self.assertNotIn("if:", unit.split("steps:")[0])
        integration = self.jobs["integration"]
        self.assertIn("--stage integration", integration)
        self.assertIn("ubuntu-latest", integration)
        self.assertNotIn("macos-latest", integration)
        self.assertNotIn("if:", integration.split("steps:")[0])

    def test_main_tags_and_nightly_run_every_other_stage_on_both_systems(self):
        full = self.jobs["full"]
        self.assertIn("github.event_name != 'pull_request'", full)
        self.assertIn("ubuntu-latest", full)
        self.assertIn("macos-latest", full)
        self.assertIn("--stage e2e", full)
        self.assertRegex(full, r"--stage integration|matrix\.os == 'macos-latest'")

    def test_every_test_job_uses_every_core(self):
        for name in ("unit", "integration", "full"):
            with self.subTest(job=name):
                for line in self.jobs[name].splitlines():
                    if "parallel_tests.py" in line:
                        self.assertIn("--jobs", line)


    def test_integration_runs_in_six_shards_at_half_the_cores(self):
        """PLAN T4b: six shards at half the cores: at one job per core, tests with fixed 10-12 s bounds still
        timed out on GitHub's slower runners, where each test runs several services and children."""
        integration = self.jobs["integration"]
        self.assertRegex(integration, r"shard: \[1, 2, 3, 4, 5, 6\]")
        self.assertIn('--shard "${{ matrix.shard }}/6"', integration)
        self.assertIn('--jobs "$(( ($(getconf _NPROCESSORS_ONLN) + 1) / 2 ))"', integration)


    def test_a_failing_integration_shard_keeps_its_failed_modules_work(self):
        """PLAN T4c: the failed modules run once more with --keep, uploaded for 7 days."""
        integration = self.jobs["integration"]
        self.assertIn("if: failure()", integration)
        self.assertIn("--keep", integration)
        self.assertIn("actions/upload-artifact@v7.0.2", integration)
        self.assertIn("retention-days: 7", integration)
        self.assertIn('kept/original', integration)  # The failing run's own unit logs, not only a rerun.


    def test_every_ci_test_run_enforces_time_budgets(self):
        """Owner 2026-12-03 (PROCESS-0.4.0-builds.md): local budgets are report-only, CI enforces them. Every CI
        invocation that runs or combines tests passes --enforce-budgets; only the requirement gate (no timings)
        and the --keep diagnostic rerun of a failed module (|| true) do not."""
        runs = [line for line in self.text.splitlines() if "scripts/parallel_tests.py" in line]
        self.assertTrue(runs)
        for line in runs:
            if "--requirement-gate" in line or "--keep" in line:
                continue
            with self.subTest(line=line.strip()):
                self.assertIn("--enforce-budgets", line)


    def test_every_ci_stage_run_includes_the_ci_only_modules(self):
        """T-FAST: local runs leave scripts/test-ci-only.json to CI, so every CI stage run must include them."""
        runs = [line for line in self.text.splitlines() if "scripts/parallel_tests.py" in line and "--stage" in line]
        self.assertTrue(runs)
        for line in runs:
            with self.subTest(line=line.strip()):
                self.assertIn("--include-ci-only", line)


    def test_the_requirement_gate_carries_the_two_strike_budget_history_and_weekly_suite_check(self):
        """T-FAST: CI budget limits are judged across consecutive runs in the requirements job: every enforced
        record (both systems, soak too) feeds the history; the previous run's list is fetched failing closed."""
        gate = self.jobs["requirements"]
        self.assertIn("actions: read", gate)
        self.assertIn("pattern: gate-[ue]*\n          path: budget\n", gate)  # unit + e2e (macOS: e2e and integration)
        self.assertIn("python scripts/budget_history.py", gate)
        fetch = [line for line in gate.splitlines() if "budget_history.py" in line and "run:" in line]
        self.assertEqual(1, len(fetch))
        self.assertNotIn("|| true", fetch[0])
        self.assertIn("--budget-records budget/*/*.run.json", gate)
        self.assertIn('--budget-history "$RUNNER_TEMP/previous-budget-history.json"', gate)
        self.assertIn('--budget-history-out "$RUNNER_TEMP/budget-history.json"', gate)
        self.assertIn("name: budget-history", gate)
        self.assertIn("--suite-target", gate)
        soak = self.jobs["release-replay"]
        self.assertIn("budget_history.py --artifact budget-history-soak", soak)
        self.assertIn('--budget-history "$RUNNER_TEMP/previous-budget-history.json"', soak)
        self.assertIn("name: budget-history-soak", soak)


    def test_a_piped_test_run_still_fails_its_job(self):
        """A run piped into tee must keep the runner's exit status: GitHub's default shell has no pipefail,
        and the job passed while test_project_driver timed out (PLAN T4c, 2026-11-19)."""
        for name, job in self.jobs.items():
            for step in re.split(r"\n      - ", job):
                if "parallel_tests.py" in step and "| tee" in step:
                    with self.subTest(job=name):
                        self.assertRegex(step, r"\n        shell: bash\n")


if __name__ == "__main__":
    unittest.main()
