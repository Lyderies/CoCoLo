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

Helper digest `cli.py`: ca326098489d1b06ef3fb80e657cbbef3e75ed85d519e5b256ffa3a9eef4e771 -> fc246b6e88b1c1bd71d71b8c0c64c646394825ef5302f9ab704d765813bbc799. Previous base and intermediate F8 digest retained in HELPER_DIGEST_HISTORY.
S1 builders: absent -> ProviderSignIn._login, _observation_popen, observe; sinks: absent -> _login:Popen, _observation_popen:Popen, observe:_bounded_output. Both existing inventories retain all previous entries. RUNTIME_FILES adds codex_agents/owner_vm_login.py in sorted order. No release/version digest assertion changes.
