# D1185 bridge boundary correction

The Codex bridge process sink and result-byte cap remain in the public
`CodexAdapter.bridge_run_codex` method, whose runner-session refusal executes
before bridge preparation or process creation. S47e personal-instructions
refusals retain their specific exception handler and structured report, including
`outcome` and `launch_refusal`. The native refusal remains outside that handler.
All existing launch checks, command and result limits, and activation behavior
are preserved.

The S1 launch fixture changes only the Codex bridge sink owner from
`CodexAdapter._bridge_run_codex:run_child` to
`CodexAdapter.bridge_run_codex:run_child`. This restores agreement with the
existing lifetime-cap entry, profile-sink inventory, native-path driver and probe
mutation target; those inventories and all original assertions are unchanged.

Validation is reserved for the primary agent. No tests, lint, registry checks,
staging or commits were run in this builder checkout.
