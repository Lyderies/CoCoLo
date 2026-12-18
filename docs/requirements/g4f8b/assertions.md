# F8b assertion changes

D1882 authorizes provenance/inventory updates old -> new. F8 confirmed-good test and owner-command classification additions are ported first as red tests; no release digest is changed. Detailed final pins and fixture corrections follow.

## Behavioral assertions (G4F8-1 / D1882)
- `test_reservation_sweeps_legacy_partial_credential_inside_mount` -> `test_vm_sign_in_sweeps_legacy_partial_credential_inside_mount`: ordinary reserve deletes matching fragments -> only production vm-sign-in deletes them. Added reserve AND start no-scan/no-delete regression under warnings-as-errors.
- `test_reserve_skips_and_reports_foreign_or_nonregular_legacy_names` -> `test_dispatch_reservation_never_scans_or_removes_login_entries`: unsafe-entry warning count >=4 -> no directory scan and all five foreign/unsafe/matching entries retained. Diagnostics are removed from ordinary dispatch entirely.
- Orphan fixture lacking witnesses -> valid own/parent witnesses and mocked ECHILD; independent matching group, session and parent refusals. Complete-view success also explicitly mocks ECHILD.
- Fake provider waits use a fake `_wait_for_exit` seam; native Linux tests restore the real waiter. New waiter tests require WNOHANG|WNOWAIT, no raw reaping and timeout. Observer wait handles retain the same anchor.
- Detached cleanup fake clock [0,2] -> [0,0,0,5] for the propagated four-second deadline; refusal assertion retained.
- Linux replacement cleanup: unconditional potentially blocking original.wait and orphan waitpid -> tested bounded cleanup of original, replacement and orphan, with unconditional subreaper restoration.
- Owner command classification {git-retrust, learning-update-check} -> also vm-sign-in; existing refusal assertions retained.
- Binding module layer/stage unit/unit -> scenario/integration (real fake-provider Linux process fixtures), estimate 0.9 -> 6 seconds; all classes retain explicit rationale.

## Runtime provenance (base -> F8b)

| Entry | Old | New |
|---|---|---|
| `cli.py` | `00df0aade21166ccc093ce87e59039e44c0c07bba701ee9f3016a0945ac786c5` | `3be4715c20cdb2053cf94d139967527fbc83970891bd47f83bf3fca5886e6d19` |
| `cli.py:main:os.execv:0` | `00df0aade21166ccc093ce87e59039e44c0c07bba701ee9f3016a0945ac786c5` | `3be4715c20cdb2053cf94d139967527fbc83970891bd47f83bf3fca5886e6d19` |
| `codex_agents/installed_helpers.py` | `8d73cef9a0c0c7ce3e45eb110546d26b25501fad9ed0f22f256257598a982f91` | `49a67c0c6059b79c3249a26fcbb451110d082f917ec1d23351ea270101933cbb` |
| `codex_agents/login_store.py` | `cf45a31cf2225f0f08bff9ae1d37067ff58d4cb447b69b94dba76acf34e34cb6` | `e033ef11e79e2e6628d74ddf8106bafd8370e4928c484d43f9d3387b6ef34dbc` |
| `codex_agents/owner_vm_login.py` | `absent` | `c57495f3e65b18cefb0b7f4d740523f0899babb5b2f44704f0fbb6bfdec9ff9c` |
| `codex_agents/owner_vm_login.py:ProviderSignIn._login:subprocess.Popen:0` | `absent` | `c57495f3e65b18cefb0b7f4d740523f0899babb5b2f44704f0fbb6bfdec9ff9c` |
| `codex_agents/owner_vm_login.py:ProviderSignIn._observation_popen:subprocess.Popen:0` | `absent` | `c57495f3e65b18cefb0b7f4d740523f0899babb5b2f44704f0fbb6bfdec9ff9c` |
| `codex_agents/runtime_files.py` | `9a788153017aa32bac8ed042e7b08a22b57abf2ceed38f0fa962859c109d80a1` | `c17d3f6b2fc15fb4adeb56bdfe1a51a1a296bd42f31674c97d82020db855670f` |

Helper digest `cli.py`: ca326098489d1b06ef3fb80e657cbbef3e75ed85d519e5b256ffa3a9eef4e771 -> fc246b6e88b1c1bd71d71b8c0c64c646394825ef5302f9ab704d765813bbc799. Previous base digest retained in HELPER_DIGEST_HISTORY; rejected unshipped intermediate F8 digest removed in Fix round 1.
S1 builders: absent -> ProviderSignIn._login, _observation_popen, observe; sinks: absent -> _login:Popen, _observation_popen:Popen, observe:_bounded_output. Both existing inventories retain all previous entries. RUNTIME_FILES adds codex_agents/owner_vm_login.py in sorted order. No release/version digest assertion changes.

## Fix round 1 (G4F8-1, D1849 pre-approved)

- Cleanup budget: fresh four seconds per `_stop_writers` retry -> one transaction deadline across login, observer cleanup, `observe` finally and `close`; expiry permanently retains staging. Inexhaustible fake clocks replace the StopIteration-prone clock. A would-succeed retry must never run after expiry.
- Observer interface: forward all Popen methods -> expose only streams/PID and anchored wait/poll/signals; communicate/context reaping unavailable. Both shared observer cleanup paths delegate to the transaction. Claude observation now requires the resolved executable/digest to equal the sign-in pair.
- Staging cleanup: glob/unbounded rmtree -> incremental scandir/removal with deadline checks. Unsafe owner sweep: owner regular files -> owner single-link regular files; retain the full symlink/directory/FIFO/foreign/hardlink/nonmatching matrix.
- Linux fixture: signal file-derived or already-reaped PID -> WNOWAIT child-ownership check before signalling; no post-reap kill. Replacement setup: subreaper enabled before try -> setup inside restoration try. Cleanup test asserts ownership helper calls instead of raw Popen.kill.
- Detached-group test: ineffective killpg side effect -> valid mocked child/group/session anchor and assert actual `killpg(pid, SIGKILL)` once. Dispatch start login=True only -> both True and False with a model prompt. Protected-copy vm-sign-in refusal now reaches cli.main directly.
- HELPER_DIGEST_HISTORY cli.py: includes `7e7e985cf7fe70113025f89d11b7a1c7cbc575801552af5193ecfa5238c04ae9` -> excludes rejected unshipped digest (deterministic regression test).

Runtime AST inventory pins (2947443a4 -> Fix round 1; source changes above, no new process sinks):

| Entry | Old | New |
|---|---|---|
| `codex_agents/adapters/app_server.py` | `2bc788d53a074a3c261e94eae8b05092b37948f9cb67fe40f725c84d21e968ae` | `db3a968693c3aa338bcba374e169c62b338bb9af737900d3d30b65ffa872f0e3` |
| `codex_agents/installed_helpers.py` | `49a67c0c6059b79c3249a26fcbb451110d082f917ec1d23351ea270101933cbb` | `585bd08be99dbc74b1a1de5a298336fe5becab2615964ea24f73d898dcf1f92d` |
| `codex_agents/owner_vm_login.py` | `c57495f3e65b18cefb0b7f4d740523f0899babb5b2f44704f0fbb6bfdec9ff9c` | `eccb47164066f5e8a3a9756d57aab95d65aa77168a78b8cea96dbdf9b0f83153` |
| `codex_agents/owner_vm_login.py:ProviderSignIn._login:subprocess.Popen:0` | `c57495f3e65b18cefb0b7f4d740523f0899babb5b2f44704f0fbb6bfdec9ff9c` | `eccb47164066f5e8a3a9756d57aab95d65aa77168a78b8cea96dbdf9b0f83153` |
| `codex_agents/owner_vm_login.py:ProviderSignIn._observation_popen:subprocess.Popen:0` | `c57495f3e65b18cefb0b7f4d740523f0899babb5b2f44704f0fbb6bfdec9ff9c` | `eccb47164066f5e8a3a9756d57aab95d65aa77168a78b8cea96dbdf9b0f83153` |
| `codex_agents/providers.py` | `add01669b82fea92294c69246a42ed3c1f10d3047b17b6c913584076237fbcb9` | `2e3af70fe5c83dc4dc6a2b4061da7211d25fa5fb0211557d32a1ec60c2aace87` |

## Fix round 2 (G4F8-1, D1849 pre-approved)

- One deadline continuously consuming time through observation -> one cleanup allowance, started on first cleanup, suspended only during active observation and resumed with its unused time. Expiry still bars publication/retries, but cannot suppress the first ownership-checked termination attempt for any registered group. New slow-success (>4s fake time), live timeout and already-expired multiple-group tests assert actual killpg arguments.
- `test_observe_expiry_is_terminal_through_finally_and_close`: clock expires while observation runs -> clock advances inside the cleanup helper after observation. The no-publication, no-retry and retained-staging assertions are unchanged; the new slow-success test requires observation time to be excluded.
- Close false after binding still returns success / generic uncertain custody -> nonzero exit with completed binding reported separately, distinguishing known-stopped writers plus incomplete removal from uncertain custody. Mid-walk expiry preserves known custody; final successful root rmdir counts as complete rather than false retention. Production owner-entry coverage reaches real publication, binding and mid-removal expiry.
- Pathname recursion -> no-follow directory opens, pinned root identity and descriptor-relative recursion, unlink and rmdir; substituted root symlink, replaced root directory (including retry) and swapped child preserve fake external sentinels.
- Unsafe-entry matrix real monotonic clock -> frozen monotonic clock; unsafe retention and valid removal assertions unchanged. Separate 100 ms cutoff and `_remove_staging` own mid-walk expiry tests are added (the latter was already green before runtime changes; no false red claim).
- Linux normal leader exit: ECHILD only (Fix round 1 omitted this weakening from its record) -> ECHILD AND disappearance of the helper's captured PID/starttime identity. This restores the original process-disappearance requirement without signalling reaped PIDs; Linux execution remains a native hand-off.

Runtime AST inventory pins (f761ba1b1 -> Fix round 2; no process sinks added):

| Entry | Old | New |
|---|---|---|
| `codex_agents/owner_vm_login.py` | `eccb47164066f5e8a3a9756d57aab95d65aa77168a78b8cea96dbdf9b0f83153` | `b4fa9df5595e0bd9aed9bc75d79175eee906264618346816295878fd70551240` |
| `codex_agents/owner_vm_login.py:ProviderSignIn._login:subprocess.Popen:0` | `eccb47164066f5e8a3a9756d57aab95d65aa77168a78b8cea96dbdf9b0f83153` | `b4fa9df5595e0bd9aed9bc75d79175eee906264618346816295878fd70551240` |
| `codex_agents/owner_vm_login.py:ProviderSignIn._observation_popen:subprocess.Popen:0` | `eccb47164066f5e8a3a9756d57aab95d65aa77168a78b8cea96dbdf9b0f83153` | `b4fa9df5595e0bd9aed9bc75d79175eee906264618346816295878fd70551240` |

## 0.8.114 CI fixture

G4F8-1's Linux replacement fixture from `b267d5460` changes the
`CollectorPaths` argument from raw `sys.argv[2]` to `Path(sys.argv[2])`, as
the owner CLI supplies. The replacement, retained fake credential and
subreaper cleanup assertions still apply.
