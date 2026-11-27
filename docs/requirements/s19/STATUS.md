# S19 status (VM, machine checks, HM-5, VM disk)

Worktree ~/Code/temp/cocolo-s19, branch feat/s19-vm-checks from version/0.4.0 0cfa25cd.

Done (requirements docs/requirements/s19.md, tests/requirements/s19.json, S19-1..S19-10):
- container_runtime.py machine part: MachineSpec/MachineState, machine_spec_refusal, machine_init_args (builds only),
  inspect_machine, machine_refusal, machine_start, machine_disk_usage, ContainerRuntime(machine_spec=...) launch check.
- health_vm.py (HM-5 VmCheck, worker thread, register); runtime_files.py entry.
- health_resources.py: `vm=(name, probe)` third disk (labels `vm`, codes disk_low_vm / disk_unreadable_vm).
- scripts/setup_wizard/steps.py: vm_question / vm_plan / VM_SIZES (pick-list that asks; returns the init command as data).
- Tests: test_container_machine (17), test_health_vm (16), test_health_resources VmDiskTests (6), root test_setup_vm_step (7).
  Registered in test-layers/stages/timings; scripts/test-requirements.json regenerated twice, identical; metadata_errors [].

Not done (primary wiring, deferred like S8/S9; each touches things other tests pin):
- the collector registering health_vm (learning_store CollectorServer.__init__; test_health_containers wiring names),
- the run driver passing the VM probe (`machine_disk_usage`) to health_resources.refusal(vm=...),
- calling vm_question/vm_plan from the numbered setup flow (flow.py) and running the init command after the owner's yes,
- a setting that holds the chosen machine size (spec source for VmCheck and ContainerRuntime(machine_spec=...)).
- The minimum size (3 GiB / 2 CPUs / 20 GiB) is the research ESTIMATE; measuring needs the owner's OK (second VM).
- Unverified against a real machine (the owner is away, no real podman machine was touched): `podman machine inspect <name>`
  shape was checked read-only on the owner's default machine (Resources.Memory MiB, DiskSize GiB, State); the shares read
  from `/proc/mounts` (virtiofs) and the `df -P -B1 /var` probe through `podman machine ssh` follow from podman docs.

Rerun: cd packages/codex-agents; PYTHONPATH=../../scripts TMPDIR=/tmp/claude-501/s19 $PY -B -m unittest tests.test_container_machine tests.test_health_vm tests.test_health_resources; cd ../..; $PY -B -m unittest tests.test_setup_vm_step
Proof: $PY -B scripts/parallel_tests.py --module codex:tests.test_container_machine --module codex:tests.test_health_vm --module codex:tests.test_health_resources --module root:test_setup_vm_step
