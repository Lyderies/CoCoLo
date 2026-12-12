# Legacy installer ownership component

`tests/test_install.py:LegacyOwnershipComponentTests` adds a macOS-only
component regression for the installer's settings step. All existing tests and
assertions remain unchanged, including strict full-install success requirements.
Production code is unchanged. Direct installer CLI behavior is awaiting an owner
decision and remains outside this component's scope.

The class reuses only `ReadOnlyPreviewTests` fixture and inspection methods; it
does not inherit its tests. That setup supplies a canonical disposable base,
0700 home `B`, `HOME=B`, absolute `XDG_STATE_HOME=B/.local/state`, isolated Git
configuration and identity, fixture TMPDIR, and a minimal child environment
without account configuration, CODEX_HOME or provider/session markers. Fixture
Git preparation runs in a fresh isolated interpreter. The operation runs in
another fresh interpreter with `-I -B -S -X pycache_prefix=/dev/null`, using the
existing trusted-interpreter selection. The class skips off macOS or when that
selection finds no usable interpreter. No hooks are removed or patched.

The fixture creates only the old `Library/Application Support/codex-agents`
location and unrelated retained data, leaving the entire `.local` chain absent.
Before writing, the child checks production `host_paths.default_state_root()`
against the disposable XDG default, `legacy_state_root()` against the old folder,
and both `host_paths.owner_state_root()` and `attest.default_state_root()` against
that old folder. These are real resolver calls, with no trust, owner-resolution
or admission mocks. The child then executes exactly the settings operation used
by production `settings_step` for install:

```python
installer.apply_settings(target, installer.plan_settings(target, "install"))
```

Exit zero, empty stderr and confirmation of continued legacy selection are
required. The resulting project settings must equal the complete expected JSON
object containing exactly `installer.deny_rules()`, in order. The ownership
record must be at the target-derived `claude-settings-<digest>.json` path under
the old folder's `installer` directory, with exactly the expected format,
canonical project, creation flags and deny list. The directory and record must
be real entries, owned by the effective uid, with modes 0700 and 0600.

A before/after snapshot covers the entire disposable base, including the home,
project and `.git`, fixture inputs and temporary storage. Exactly four entries
may be added: the legacy `installer` directory and its ownership record, and the
project `.claude` directory and `settings.json`. No existing entry may disappear.
Every existing entry retains exact contents and metadata except the two parents
receiving a new child directory: the old state root and project root retain
type/mode, uid/gid, device/inode and content, with link count increasing by one;
their size and modification/change times may change. Snapshots include symlink
text and empty directories and exclude access times. The comparison runs even
if the child fails. Failure messages withhold fixture paths and contents.

The complete entry allowlist rules out additional persistent learning records,
registration files, migration outputs, package installations and staging
leftovers anywhere in the fixture. Explicit checks also require `.local` and
both admission witnesses to remain absent, no runner sessions, admission
history, learning database or `installer/setup-projects` at either state root,
no project-local legacy ownership record, and neither package manifest. The
legacy root's identity and retained contents must remain unchanged.

This proves the settings component's ownership placement contract when executed;
it is not evidence of a successful full installation or direct CLI apply. It
does not invoke `operate`, the nested `settings_step` wrapper, package installers,
owner-state preparation, migration, registration, activation, a signer, service
or client. No ledger, owner authorization or admission permission is fabricated.
Persistent absence checks do not instrument calls or detect transient writes
that are completely restored, ACL/extended-attribute changes, or effects outside
the disposable base. Isolation and the selected production component define
that boundary.

Builder validation on 2026-12-12 was source review only. No tests, lint,
installer/owner commands, installs, staging or commits were run. No runtime
success is claimed. The primary owns tests, lint, registry and commit; direct
CLI behavior remains awaiting the owner decision.
