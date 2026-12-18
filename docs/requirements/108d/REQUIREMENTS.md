# 108d requirements (fix/108-ll-owner-state, D1726)

## LL-1: the linux-limits probe has its own private owner state
`scripts/linux_limits_check.py` runs outside the test worker, so on a CI runner (no owner state folder) the probe copy's
spawn guard refused with NativeLaunchRefused "cannot rule out a session" (PR #12 run 2, after the D1707 digest fix).
The probe now runs `main` inside `private_owner_state()`: a temporary HOME with a private 0700
`.local/state/codex-agents` (the same pattern as `own_owner_state` in tests/test_install.py), HOME and XDG_STATE_HOME
pointed at it for the run and restored afterwards. Never the real owner's state; no product change; no environment bypass
of a product check (the guard itself runs unchanged and finds a real private root).

Evidence (registered under S29a-8): `test_linux_limits_check.RealEnvLogicTests.test_LL_1_probe_runs_with_its_own_private_owner_state_not_the_absent_real_one`
(no podman). RED before the change (guard answer "cannot rule out a session: the owner state root is unsafe or
unreadable"), GREEN after. The probe's real Linux run happens only in CI.

## LL-3: podman keeps the account's own image store and configuration (D1756)
CI run 4: `podman pull <reviewed digest>` ran as the runner user, but the check then failed "image ... is not present".
Rootless podman derives its image store and config from XDG_DATA_HOME and XDG_CONFIG_HOME (defaulting to
$HOME/.local/share and $HOME/.config), and LL-1 replaced HOME for the whole run, so the product's ContainerRuntime (which
passes HOME, XDG_CONFIG_HOME, XDG_DATA_HOME through) looked in an empty store.
While the probe runs with its private owner state, XDG_DATA_HOME and XDG_CONFIG_HOME are pinned to the values the account
had before the swap (their existing values, or <original HOME>/.local/share and <original HOME>/.config when unset), never
inside the temporary home. Owner state (HOME, XDG_STATE_HOME, CODEX_HOME) stays private as LL-1 requires; the environment
is restored afterwards. No product change; no check of the product bypassed.
The probe therefore uses (and its containers may write to) the account's own podman store and configuration, as the CI
job's own `podman pull` does; the check is meant for the Linux CI runner, not an owner account.

Evidence (registered under S29a-8): `test_linux_limits_check.RealEnvLogicTests.test_LL_3_probe_keeps_the_accounts_podman_image_store_and_config`.

## LL-4 (CI run 5, job 151881192055): the probe's reviewed environment names what the product launcher really produces

The linux-limits probe must reach the memory, pids and disk cap checks through the unchanged product launcher on real
Linux rootless podman. The product's create names `--hostname=cocolo-contained` after any earlier hostname option, and
podman keeps the last one, so the container's HOSTNAME is `cocolo-contained`. The probe recipe pinned `cocolo-s29a`
and the probe prepended its own `--hostname`, which the product's later one overrode: the effective-start check
correctly reported a differing environment and refused every probe. The probe recipe (`images/ci-limits/recipe.json`)
and `PROBE_HOSTNAME` now name `cocolo-contained`, and the probe adds a hostname to a create only when the create has
none (the guard matches only the `--hostname=X` form, which is the product's form). No product code is changed and no product check is weakened or bypassed; a real user's create and check agree.

Evidence (registered under S29a-8): also `test_LL_4_probe_adds_exactly_one_product_hostname_to_a_create_without_one` and `test_LL_4_probe_keeps_a_hostname_the_create_already_carries_and_adds_no_second`; and `test_linux_limits_check.RealEnvLogicTests.test_LL_4_effective_hostname_of_the_product_create_matches_the_reviewed_probe_environment`.

## LL-5 (CI run 6, job 151974681127): memory and pids results are attributed through the product's init

After LL-4 the probes start and disk is `enforced`, but memory and pids were `unknown (fails closed)`: "the host's first
process (NSpid 1) is not the probe that reported pid 2". Cause: the product's `reviewed_start_arguments`
(container_runtime.py, `--init` in every create, and the effective-start check refuses a missing init) makes podman's
first process (State.Pid) the init, NSpid 1, and the probe its child, pid 2; `_identity` required the first process to be
the probe. The product is right; the probe's attribution was too narrow.

The probe attributes memory/pids results to the cap only when the host process whose innermost NSpid equals the probe's
reported pid is (a) inside the container: a descendant of podman's first process, or a member of the container's cgroup C
or of C's only child, and in the same pid namespace as the first process (`/proc/<pid>/ns/pid`); and (b) the first process
is the product's init (NSpid 1), read in C or in the probe's cgroup, when the probe is not itself NSpid 1. Exactly one
such host process must exist. The probe's cgroup P is then read from that host process. The init is counted where the host
read it: P's members must be exactly the probe and its children plus the init when the init is in P; C's own processes
must be exactly the init when it sits in C beside P; the init takes one of the pids cap's tasks. Fail-closed: an unrelated
process, another pid namespace, an unreadable namespace, no match or an ambiguous match, or a first process that is
neither the probe nor NSpid 1 stays `unknown`. The direct case (the probe is NSpid 1) is unchanged. No product code
changed, no product check weakened, no existing assertion changed.

Evidence (registered under S29a-1/S29a-2): `test_linux_limits_check.LL5InitAttributionTests` (init pid 1 + probe pid 2
attributed, also with the init in C; another pid namespace not attributed; NSpid match outside the container, none or
ambiguous not attributed; direct case still attributed) and `RealEnvLogicTests.test_LL_5_real_env_*` (fake /proc with the
host's kthreadd as an outside pid-2 decoy). RED before the change (7 errors: the evidence could not name the probe's host
process), GREEN after. Real proof: CI run 7, linux-limits job.

## LL-6 (CI run 7, job 152010293918): the cap may sit on the container cgroup's only child

After LL-5 the attribution through the product's init passes, disk is `enforced` and both refusal controls pass, but
memory and pids were `unknown (fails closed)`: the probe's cgroup `<C>/container` "has its own memory.max 67108864 at the
baseline: the cap must be on <C> alone", and "pids.max of <C> is 16666 at the baseline, not the cap 32". Cause: with
`--init` under the systemd cgroup manager (Ubuntu rootless podman), crun places the container's processes in C's child
`container` (K) and writes the limits there; C (the libpod scope) has no memory limit and systemd's own, higher pids limit
(16666). `_identity` required the cap on C and only C.

Product check (the truth): `container_runtime.py` (the effective start check, `_tightest` and the block reading
`/proc/<State.Pid>/cgroup`) reads `pids.max`, `memory.max`, `memory.swap.max` and `cpu.max` on every level from C
(State.CgroupPath) down to the cgroup the first process sits in, and requires the tightest value to equal the cap. It
therefore verifies the cap where the processes are, including on C's child: the product is right and was not changed; the
probe's attribution was too narrow.

The probe attributes memory/pids results to the cap only when the cap is on exactly one cgroup that contains every
container process: either C (its child, if any, has no limit of its own: `max`) or C's only child K when C holds no process
of its own, has no other child, and imposes no lower competing limit (C's value is `max` or higher than the cap). The same
cgroup must carry the cap at the baseline and at the hold. Events and counters are read from the cgroup that carries the
cap: `memory.events.local oom`, `pids.current`, `pids.events.local max` (a kernel without `pids.events.local` counts the
refused fork in the forking cgroup, the probe's `pids.events max`), and the memory usage (`memory.peak` reset or
`memory.current` sampled) is measured there; usage measured anywhere else is `unknown`. Fail-closed: the cap on both (equal
or different values), a lower limit on the other cgroup, the cap on neither or on a sibling, a process of C's own beside K
(the init included), a second child, a missing or unreadable file stays `unknown`. No product code changed, no product
check weakened, no existing assertion changed.

Evidence (registered under S29a-1/S29a-2): `test_linux_limits_check.LL6CapOnTheContainersChildTests` (cap on K with C
uncapped or capped higher attributed, also CI run 7's exact layout with the init and the probe in K, and on an older kernel
without pids.events.local; cap on C still attributed; cap on both, a lower competing limit, a process of C's own, a second
child, events or usage from the uncapped cgroup, unreadable files all `unknown`) and
`RealEnvLogicTests.test_LL_6_real_env_{memory,pids}_cap_on_the_containers_child_is_read_there` (the watch reads K's own
counters and samples K's usage). RED before the change (3: the judgement returned `unknown` for the cap on K; the watch
measured usage on C and did not read K's pids.events.local), GREEN after. Real proof: the next CI linux-limits run.

## LL-7 (CI run 8, job 152021781962): the same memory cap on the container cgroup and its only child

After LL-6, pids and disk are `enforced` and both refusal controls pass, but memory stayed `unknown`: "memory.max of <C>
is 67108864 and of the probe's cgroup <C>/container is 67108864 at the baseline". Cause: under the systemd cgroup manager
crun writes the memory cap on both the libpod scope C and its leaf K; LL-6 accepted the cap on exactly one of them.

The probe also attributes a memory result when the cap is EQUAL on C and K, only when K is C's only child and C holds no
process of its own (the init included), so C and K bound exactly the container's processes and usage(C) == usage(K). The
out-of-memory kill may then be counted at either level: the `oom` and the `oom_kill` rises are each the sum of C's and K's
own `memory.events.local` counters; both sums must be above 0, all four counters readable, none going down. Usage is
measured on K (`memory.peak` reset on K, else reset on C when K has none, else K's `memory.current` sampled) and the
existing peak-near-cap rule applies. Still `unknown`: different values on C and K (except C `max` or higher with the cap on
K, the LL-6 rule, which is kept, as is the cap on C with K `max`), a lower limit on either, C with processes of its own, a
second child, missing or unreadable files. Equal pids caps are not part of LL-7 and stay `unknown`.

Subset of the product's rule: the product (container_runtime.py effective start check) requires the tightest value from C
down to the first process's cgroup to equal the cap. Each accepted layout (C = cap and K = max; K = cap and C = max or
higher; C = K = cap) has tightest value = the cap, so the probe never attributes a layout the product would refuse. No
product code changed.

Evidence (S29a-1): `test_linux_limits_check.LL7EqualCapOnTheContainerAndItsChildTests` (equal caps attributed, also with
CI run 8's init + probe in K and with usage measured on C; the oom counted only in C attributed; C with its own process or
the init, a second child, different or lower values, a missing kill, unreadable or missing counters, usage elsewhere or
below the cap all `unknown`) and `RealEnvLogicTests.test_LL_7_real_env_*` (the watch reads C's and K's oom_kill; usage on
K, on C when only C has memory.peak). RED before the change (4), GREEN after. Real proof: the next CI linux-limits run.
