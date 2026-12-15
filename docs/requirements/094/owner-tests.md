# Direct OwnerState creation tests

`tests/test_install.py:OwnerStateCreationTests` is a standalone
`unittest.TestCase` subclass. Each case uses a fresh canonical temporary base
and the existing `isolate_home` helper for HOME and XDG_STATE_HOME. It calls the
real `installer.OwnerState`; it does not create a Git target, invoke an installer
operation, or start children. A local Popen refusal catches unexpected spawns.
Production imports, existing assertions, and `FreshHomeInstallerTests` are
unchanged.

The real state resolver is wrapped only to reject a returned path whose written
or resolved location is outside the fixture before OwnerState uses it. No state
root or successful validation result is fabricated. Fixture paths and snapshot
walks have the same boundary check. Invalid XDG inputs and symlink destinations
are themselves inside the fixture, so negative tests never target account state.
Snapshots do not follow links and retain empty directories, exact file bytes,
link destinations, modes, uid/gid, device/inode identities, and modification and
change timestamps. Access times are excluded because reads can update them.

The cases require:

- `create=False` on an empty home leaves the entire state chain missing, returns
  no descriptor, and reads a missing record as None without changing the fixture.
- `create=False` with the state root present but the installer child missing
  also leaves the fixture unchanged.
- `create=True` under an explicitly set 022 umask creates `.local`, `state`,
  `codex-agents`, and `installer` as real 0700 directories owned by the effective
  account. Every umask change is restored in `finally`.
- An existing safe 0755 `.local` retains its mode, ownership and device/inode
  identity, while all missing descendants are created 0700. Its directory
  timestamps may change when a child is added.
- Opening existing private state with either create flag and reading existing
  or missing records preserves all captured metadata and bytes.
- Invalid absolute XDG locations and symlinked `.local` or `installer` refuse
  with `InstallRefused` for both create flags and leave the full fixture unchanged.
- On Darwin, real legacy-only selection remains at
  `Library/Application Support/codex-agents`: preview changes nothing; creation
  adds only the private installer child, preserves retained contents and existing
  identities, and leaves the default `.local` chain absent.

Every successfully constructed OwnerState is immediately registered for close
through unittest cleanup, including when a later assertion fails. Record reads
use OwnerState's own descriptor-closing implementation. No descriptors are
opened directly by these fixtures.

No tests, lint, registry operations, installs, activation, staging or commits
were run for this change. The primary owns execution and acceptance. The
existing helper's trusted-interpreter availability skip still applies; module
import retains its pre-existing interpreter probes. The new class adds no
external spawns. Darwin legacy coverage skips on other platforms. No pass or
post-fix behavior is claimed; in particular, the current generic
`mkdir(parents=True)` must satisfy the new intermediate-directory assertions
under 022 when the primary runs them.
