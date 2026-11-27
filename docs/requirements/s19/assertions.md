# S19 assertions changed

None. No existing test was edited, removed or weakened. Added only: tests/test_container_machine.py,
tests/test_health_vm.py, tests/test_setup_vm_step.py, and the class `VmDiskTests` appended to
packages/codex-agents/tests/test_health_resources.py.

Behaviour kept for existing callers: `health_resources.problems/refusal` and `ResourceCheck` take a new keyword
`vm=None` (no VM, no row); `ContainerRuntime` takes a new keyword `machine_spec=None` (None, no machine check).

## Round 2

Assertion changed (one, following decided requirement S19-7a, review HIGH-1 "report unknown"):
- packages/codex-agents/tests/test_health_vm.py StartTests.test_a_live_run_that_cannot_be_told_counts_as_live:
  old `[('vm_stopped_runs_live', 'reported')]` -> new `[('vm_stopped_live_unknown', 'reported')]`. Reason: a
  `runs_live` that raises is UNKNOWN, not "a run is live"; the protection is unchanged (`'start' not in verbs` kept).

Fixture and call-site changes (no assertion changed):
- tests/test_container_machine.py `spec()` helper: adds `workspace_base=BASE_DIR` ('/mnt'; S19-1a needs a base, none
  set is refused). `MachineFake`: Podman 6.1 `machine inspect` JSON shape, a Fedora CoreOS `/proc/mounts` with the
  share named by podman's tag (was `a0 <path> virtiofs`), framed answers to MachineHostFiles' ssh read (was unframed
  text), `--connection` prefix stripped into `raw_calls`, the owner's default machine present (unnamed ssh reaches it),
  `machine_inspect_json` (renamed from a clash with FakePodman.inspect_json).
- tests/test_setup_vm_step.py: `BASE = "/mnt"` passed as `workspace_base` at four call sites
  (test_asking_gives_no_plan..., test_every_size_plan_equals..., its MachineSpec, test_an_unsafe_workspace_folder...).
Behaviour kept for callers: `MachineSpec.workspace_base` and `MachineState.mounts` default to None; `vm_plan`'s
`workspace_base` is a new optional argument (None: a size choice is refused, skip/keep/Not now unchanged).

## Round 3

No existing assertion changed or removed. Added: test_container_machine CaseVolumeTests (2), WatchdogBindingTests (5);
test_setup_vm_step VmRootTests.test_vm_plan_never_folds_case_on_a_case_sensitive_volume. Round 2's "every new test
red" was too broad: the positive controls (for example the no-launches-folder test, a realistic root-only machine,
the escaped sibling share, the case-insensitive same-folder test) are green on the old code by design.
