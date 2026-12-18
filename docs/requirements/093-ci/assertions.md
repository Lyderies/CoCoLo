# D126 installer test alignment

In `tests/test_install.py`, `test_deny_rules_cover_every_owner_command_and_no_primary_command`
pins the exact primary command count at 29 (previously 28) and explicitly checks that
`learning-restart-service` is a member. The existing assertions still check the exact
owner-only command set and deny-rule coverage for every owner-only and primary command.
The stale count caused the failure in CI run `48945560273`, job `150540429969`.

Commit `70a851c391` set the previous count after `learning-review` was added.
Commit `b35b63314` added exactly one entry to `PRIMARY_HOST_COMMANDS`,
`learning-restart-service`. [UNF-1b](../../../tests/requirements/unfreeze.json)
records owner decision 1065, which permits the primary session and the owner's
terminal to run the command and requires refusal for review children and unknown
or mismatched host classes. [UNFREEZE round 2](../unfreeze/STATUS.md#round-2-primary-decisions-on-the-round-1-report)
records the primary classification and the child guards.
