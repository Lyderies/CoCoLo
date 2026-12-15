# 0.9.4 runner store assertions

The U20 integration added `runner_check_authority.py` to the sources scanned by
the `GL-STORE-1` inventory census. The scanner split two directory arguments
into `.codex` and `orchestration` and reported them as uncovered record names.

- `host_commands.runtime_binding(runtime / '.codex/orchestration')` passes the
  orchestration directory of the protected runtime copy after
  `runtime_copy_problem` verifies the copy. The reader resolves and reads the
  binding separately.
- `_open_verified_directory(account_home() / '.codex')` opens the account's
  existing `.codex` directory through a verified descriptor walk. The authority
  code opens its `runner-check-authorities` subdirectory separately and uses
  per-PID JSON files there as receipts.

The test scanner skips only the path joins in those two calls in
`runner_check_authority.py`. The regression checks that the same calls in
another module, a separate join using the same directory names in the authority
module, and a new JSON record name in that module all remain visible to the
scanner. The regression is registered under `GL-STORE-1` in the test catalogue.
The census requires an exact full-path inventory and an empty uncovered-name
report.
