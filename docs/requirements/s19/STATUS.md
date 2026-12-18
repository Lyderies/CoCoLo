# S19 status (VM, machine checks, HM-5, VM disk)

Worktree ~/Code/temp/cocolo-s19, branch feat/s19-vm-checks from version/0.4.0 0cfa25cd.
Round 1: ce1d1f94 (S19-1..S19-10). Round 2 (fix of reviews/040-s19/RESULT-codex-review.md): ec35840c.
Round 3 (fix of RESULT-codex-confirm-r2.md, decision 458; S19-1d, S19-3b): this commit.

Done (requirements docs/requirements/s19.md, tests/requirements/s19.json):
- container_runtime.py machine part: MachineSpec (+ workspace_base) / MachineState (+ mounts), machine_workspace_root
  (resolved root, home/above/`/`/outside-base refused), machine_spec_refusal, machine_init_args (builds only),
  inspect_machine (shares read only inside the named machine), machine_refusal (source tag + target over every mount),
  podman_mount_tag, bind_to_machine / MachineBoundPodman (`--connection <name>`), machine_start, machine_disk_usage,
  ContainerRuntime(machine_spec=...) bound to that machine and checking it before it creates anything.
- health_vm.py (HM-5 VmCheck, worker thread, register); liveness is live / none / unknown (unknown never starts).
- health_resources.py: `vm=(name, probe)` third disk (labels `vm`, codes disk_low_vm / disk_unreadable_vm).
- scripts/setup_wizard/steps.py: vm_question (keeps cocolo and cocolo-<suffix>) / vm_plan (resolved root inside the
  base) / vm_workspace_root / VM_SIZES.
- Round 2 IDs: S19-1a (HIGH-3), S19-1b (HIGH-4), S19-1c (MED fixtures), S19-3a (HIGH-2), S19-4a (MED), S19-5a (MED),
  S19-7a (HIGH-1). Each new test was shown red on ce1d1f94 (API-missing red, and a behavioural red with a shim
  dropping the new keyword: the old code planned the real home and launched on foreign/nested shares); see the
  round-2 report reviews/040-s19/RESULT-r2.md in the primary repo.

S19b (DEFERRED by primary decision 448; BLOCKS S26 container enablement). BUILT in S19b (docs/requirements/s19b.md,
docs/requirements/s19b/STATUS.md); the list as it was deferred:
- the collector registering health_vm (learning_store CollectorServer.__init__; test_health_containers wiring names),
- the collector's VM-disk probe and status rows (machine_disk_usage feeding health_resources ResourceCheck(vm=...)),
- the run driver passing the VM probe to health_resources.refusal(vm=...) (VM-disk refusal of a new run),
- the numbered setup flow (flow.py) calling vm_question/vm_plan and running the init command only after the owner's yes,
- a stored machine setting (name, size, workspace root AND workspace base) feeding VmCheck(spec=...) and
  ContainerRuntime(machine_spec=...),
- passing the stored machine name to the binding that round 3 built: health_containers.ContainerCheck(machine=),
  RunNetworks(machine=), ContainerRuntime(machine_spec=) in container_launch (the watchdog then follows by itself:
  its argument carries `machine` and its rebuilt runtime is bound).
Also outstanding (owner): real-machine validation and measured sizing (minimum 3 GiB / 2 CPUs / 20 GiB is the research
ESTIMATE; measuring needs a second VM and the owner's OK).

Real-machine risks found in round 2 (read-only `podman machine inspect` / `machine list` on the owner's default 6.1.0
machine and its machine config; nothing changed):
- podman 6.1's default machine ALSO shares `~/.config/containers` at `/etc/containers` (virtiofs). If `machine init`
  adds that share by itself, S19-1b refuses every real CoCoLo machine (correctly: it would expose the owner's podman
  config, possibly registry logins); S19b must check on a real machine and find how init leaves it out.
- The virtiofs tag rule (sha256 of the host path, 36 hex) was confirmed on the default machine's config (/Users,
  /private, /var/folders); 9p or other providers have no such tag and are refused (fail safe).
- `--connection <name>` is assumed to win over CONTAINER_HOST / CONTAINER_CONNECTION (podman docs); unverified live.
- The local filesystem list (_LOCAL_FS_TYPES) is from a Fedora CoreOS mount table; a type not on it counts as a share
  and refuses (fail safe), so a real machine may need the list extended.

Round 3: ContainerRuntime(machine=) binds alone; the watchdog argument carries `machine` exactly when bound and
process_tree.container_watcher rebuilds a bound runtime (cgroup reads `machine ssh <name>`); health_containers and
run_network take `machine=`; folders are compared by identity on disk (`_identity` / `_vm_identity`), never by
folding case.

WARNING for reruns: test_container_runtime, test_container_stop and test_run_network run REAL podman tests whenever a
podman machine is running and python:3.12-slim is present. Rounds 2 and 3 ran them against the owner's default machine
(temporary cocolo-test containers and networks, removed by the tests; afterwards a read-only check found no
container, no volume and only the `podman` network). Rerun those modules only with COCOLO_SKIP_REAL_PODMAN=1 while the
owner is away.

Rerun: cd packages/codex-agents; PYTHONPATH=../../scripts TMPDIR=<scratch> $PY -B -m unittest tests.test_container_machine tests.test_health_vm tests.test_health_resources; cd ../..; $PY -B -m unittest tests.test_setup_vm_step
Proof: $PY -B scripts/parallel_tests.py --module codex:tests.test_container_machine --module codex:tests.test_health_vm --module codex:tests.test_health_resources --module root:test_setup_vm_step

## Raw evidence removed (decision 1017)

1 raw evidence file(s) were kept in this folder (2026-12-04): red-r2.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
