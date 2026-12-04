# S47 assertion changes

No existing assertion is removed or changed. New tests only (`test_cr1_reboot_clock`, one test in `test_result_lifetime_b`).

Proposal for the owner (not applied): read-only readers that count slots without a write transaction
(`machine_idle`, `account_slot_health`, `account_capacity` status) still use the older uptime inference until the next
admission or sweep notes the boot. Binding them too needs those readers to read the boot row; it would change their
pinned query-plan and read-budget assertions, so it is left as a proposal.
