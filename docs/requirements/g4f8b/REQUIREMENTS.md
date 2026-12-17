# F8b — D1882; G4F8-1 / H-U21-B-1 / H-N20

Provide the Linux owner vm-sign-in command for Codex and Claude using fresh private homes, fixed trusted provider launches, opaque metadata-checked credential rename, complete identity writes and the existing selected-writer binder. No credential contents are read, copied or logged by CoCoLo. Inherit no credentials, API keys, owner-home state or workload files. After every writer stops, publish only the selected provider's private regular 0600 credential. Observe identity through the trusted provider client (Codex account/rateLimits/read; Claude auth status --json), never credential or workload output. Failed/unobservable sign-in leaves the login unbound and says so; re-sign-in replaces identity only through this transaction. Installed CLI accepts only default owner state, and protected copies refuse the command. Runner remains OFF.

1. Ordinary LoginStore.reserve/start never scans, removes or diagnoses login-folder entries. Legacy staging cleanup is exclusive to vm-sign-in, bounded and nonthrowing for unsafe entries.
2. Custody becomes uncertain before either Popen. Interrupted registration or ambiguous launch retains staging unless independent kernel/process evidence proves absence.
3. A monotonic deadline bounds process-view enumeration, child draining and cleanup; expiry refuses publication and retains staging.
4. Keep an unreaped leader with WNOHANG|WNOWAIT polling, verify group/session ownership, signal anchored group, then reap. Normal leader exit must still clean surviving same-group helpers.
5. Ignore ProcessLookupError stat races. Orphan tests include both witnesses and mocked ECHILD, separately covering group/session/parent. Linux replacement tests guarantee bounded process cleanup and subreaper restoration even on timeout.

Merge bar: failing tests before implementation; named binding/login/dispatch tests, provenance/inventories and metadata verified. Linux native and owner-live proof remain primary obligations.
