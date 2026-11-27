# S19 assertions changed

None. No existing test was edited, removed or weakened. Added only: tests/test_container_machine.py,
tests/test_health_vm.py, tests/test_setup_vm_step.py, and the class `VmDiskTests` appended to
packages/codex-agents/tests/test_health_resources.py.

Behaviour kept for existing callers: `health_resources.problems/refusal` and `ResourceCheck` take a new keyword
`vm=None` (no VM, no row); `ContainerRuntime` takes a new keyword `machine_spec=None` (None, no machine check).
