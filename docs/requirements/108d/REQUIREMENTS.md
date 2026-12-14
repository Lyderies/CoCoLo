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
