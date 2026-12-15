# Real early wizard move coverage

`RealWizardMoveTests` in `tests/test_setup_wizard_effects.py` invokes the real
`Wizard.settle_legacy_state`, `Wizard.owner_tool`, `inproc.execute`, guarded
`inproc._owner_main`, and runtime `migrate_legacy_state`. The observer returns
`None` for the reviewed move, so it supplies no replacement result or copy
algorithm. Unexpected operations fail. Existing tests are unchanged.

The four cases assert a successful copy, refusal after signer bytes change
following review, refusal when the separate schema upgrade is declined, and
successful movement after both approvals. The last case also asserts that the
early move leaves schema 6 unchanged: actual upgrade remains registration's
responsibility. A valid, closed synthetic SQLite database contains an empty
`projects` table and one binary fixture row. SQLite backup and quick checks are
real. This is a copy fixture, not a complete historical CoCoLo schema and not
evidence that a schema-6 ledger can be opened or upgraded by LearningLedger.

Each test creates a short, canonical, private temporary base under `/tmp`, with
disposable HOME and absolute hidden XDG state directories. The environment is
cleared before the CLI loads. No account home, state resolver, runtime identity,
admission, policy, signature, history, path check, lock, migration helper or
staged validation is substituted. The source CLI validates this checkout's
actual packaged runtime; no installation or activation is performed. Bytecode
writes are disabled while loading fixture dependencies.

The established `effects.legacy_report` seam supplies only an offline report
with the digest of an empty disposable signer file and no key fingerprints.
The production report also reads the system account's `.ssh` directory, so
calling that report would violate this task's credential isolation. Its
fingerprint presentation and account-key comparison are outside this coverage.
The runtime recomputes the signer digest and validates the copied files for
real. No SSH key is read, generated or installed. The required digest file
contains fixed public test bytes, never a real secret.

Platform discovery remains real. These tests explicitly skip outside macOS,
where `legacy_state_root()` returns `None`. They do not change `sys.platform`
or force a legacy path. They exercise the early settlement entry directly;
the existing `EarlyOwnerStateTests` retain responsibility for ordering it
within `run_steps` and for later collector-step consent reuse.

The fixture never creates a socket or collector. Real maintenance checks the
missing disposable socket and acquires the actual maintenance and writer
locks. A shutdown guard raises if any collector stop is requested, and a
`Popen` guard raises if any process is requested. No health, transport,
maintenance or restart function returns fake success. The original folder is
retained by the runtime's rename, with its original file inodes and bytes;
the destination must contain fresh file inodes, identical non-database bytes,
the same SQLite schema and rows, and owner-only modes. Only the runtime's two
lock files may be added to the retained original. Both databases must have
zero project rows and the project snapshot must remain identical. Neither
location may contain a collector socket.

Refusal snapshots include the complete disposable home, file and directory
identities, modes, ownership, link counts, sizes, modification/change times,
bytes and symlink targets, excluding access times. The digest-change case
takes its preservation baseline immediately after the deliberate fixture edit.
The destination's entire hidden parent chain must stay absent. These tests
do not cover a live collector stop, running writer contention, concurrent
mutation during copying, rollback after publication, crash recovery, project
registration, schema upgrades, protected installed-runtime session admission,
or authenticated history migration. Those paths are not stubbed or claimed.

Builder validation is limited to source/diff review. No tests, lint, registry
commands, installs, services, activation, staging or commits were run. The
primary owns execution, lint, registry updates and acceptance; no passing
result is claimed.

## Suite boundary

Four unchanged real migration cases moved to the existing integration-stage
wizard effects module. The wizard steps module is a unit suite with a permanent
process and socket guard. Its two positive move cases stopped at the real
collector check when that guard was active. The display-only unit cases keep
their no-process and no-socket requirements. No tests or assertions were dropped.
