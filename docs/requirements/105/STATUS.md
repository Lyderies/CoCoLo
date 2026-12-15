# Local package 0.8.105 (D1653, GL-CON-11 / GL-CON-3c): start check mount order

Defect: `ContainerRuntime._start_checks` compared mounts in order when no git-view extras existed; Podman may report the workspace
and `/dev/null` containment-marker mounts in either order, so a correct container was refused with start_check_failed
(evidence: reviews/040-104-real-container/d1652-mounts.txt, found == wanted as sets).

Fix: one comparison for both branches, `sorted(mounts, key=repr) != sorted(wanted + extra, key=repr)` (multiset: duplicates count).
Messages and other checks unchanged.

Evidence: new test_golive_logins test (red before fix on the reversed pair only; negative controls green before and after).
Disabled local package 0.8.105: runtime digest `456061cf30011ce8c0bc375daacef9bbc42e25863faf38f854bb1b81f296ed8e`; 0.8.104 digest
`ea6968e3...` stays pinned; earlier records kept.
Spawn inventory: see below.
golive_spawn_inventory.json: only `module_ast_sha256` of container_runtime.py changed (module entry plus its two spawn-site entries,
`0763b304...` -> `a288c73c...`); every spawn call string is identical.
