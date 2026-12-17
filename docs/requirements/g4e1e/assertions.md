# E1e assertion changes

Existing test assertions remain unchanged. The pre-approved runtime AST pins
in packages/codex-agents/tests/golive_spawn_inventory.json change as follows:

- `codex_agents/container_launch.py`: `046b850702d2c94fe7ffbc0028c0baa33020a91d849db6ae643442878576f389` -> `699ff5b05eacd2f11e0a0667541b590511027c93367dd2ec8a0c7e977776e80f` (E1e requirements 1–4).
- `codex_agents/egress_proxy.py`: `c589195ac559a2e1b8579147a7924710ae36fda62425d6cd701417b1f7288cea` -> `ffee27456ceebf72524e4a851cf722dbaaa82200102d91c0e4d8ab19db62aba2` (E1e requirements 1–4).
- `codex_agents/login_proxy.py`: `f90b646b89de762c900fde368051034449058a19b9ba78d7f74ce1bce6a92c4b` -> `e945667d9a2d5fd1d671e207b968c5eadbded72ebd71a5d9125c68cf43dbade8` (inherited E1d runtime, unchanged in E1e).

The login_proxy digest changes in its module row and three existing spawn rows;
their call expressions stay unchanged. Its pin was stale on the supplied E1d
head. These are whole-module review fences; no process-spawn site was added or
removed. Inventory checks were red before the pin updates. New transport checks
reuse U21C2-R3; catalogue additions register eight new tests. No existing
expectation, lifetime bound, callback capture, retry check or custody check was
weakened. New tests require independent fallback, bounded helper waits and
cross-process same-ID insertion in both destinations.
