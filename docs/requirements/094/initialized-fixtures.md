# Initialized installation fixtures

This compatibility correction separates existing installation fixtures from
direct missing-state regressions. It responds to the supplied verifier result
of 46 tests, four failures and 19 errors; those results were not reproduced by
this builder, and no passing result is claimed.

`isolate_initialized_home` first calls the existing `isolate_home` helper and
checks that the selected state root is inside the test-owned home. Only then
does it call the real private `installer._prepare_owner_state()` helper. This
represents an initialized installation, with private default state directories
available before fixture Git runs in a process that may already have a permanent
native-spawn audit hook. It neither replaces nor suppresses the hook or its
guards. The preparation helper creates directories, not installer ownership,
learning, session or admission records; normal operations retain their checks.

The exact fixture scope is:

- `UmbrellaInstallTestsBase.setUp` uses the initialized home before
  `make_target`. This covers `tests/test_install.py:UmbrellaInstallTests` and
  the inherited fixture in `tests/test_install_b.py:UmbrellaInstallTests`.
  As a shared base change, it also applies to existing subclasses in
  `test_install_c.py`, `test_install_d.py`, `test_s53g_enforce.py` and
  `test_s53g_off.py`; their test bodies are not edited or validated here.
- `tests/test_install.py:CodexRuleRemovalTests` explicitly opts into
  initialization through `installed_base(..., initialized=True)`. Both initial
  construction and snapshot restoration isolate the home before preparation.
  Snapshot keys include the initialization choice so an initialized fixture
  cannot be reused for an uninitialized request with the same key.
- Other `installed_base` callers retain the default `initialized=False`.
  `isolate_home` and `make_target` themselves remain unchanged. In particular,
  direct callers do not acquire state preparation implicitly.

The original ownership-selection test is explicitly separate. Its
`make_target` setup uses `base/fixture-home`, initialized only for fixture Git.
Before the test body, HOME and XDG_STATE_HOME are switched to the separate
uninitialized `base/home`. The original resolver mock, assertion text and
requirement that the default state root remain absent are unchanged. No default
state is prepared in that assertion home. Any remaining incompatibility between
the selected old-state fixture and the real runtime checks remains visible to
the primary; this correction does not change legacy selection or manufacture
legacy admission history.

The bad-XDG test retains its original environment patch, error-message
assertions and output checks. An initialized fixture does not validate that
replacement XDG location. `FreshHomeInstallerTests` and
`OwnerStateCreationTests` are unchanged: their empty homes, missing-state
coverage, unsafe-path checks and real legacy-only requirements remain separate
from initialized installation fixtures.

Only `tests/test_install.py` and this document are changed. No production code,
assertion bodies or existing mock behavior is changed. No tests, lint, registry
work, installs, activation, staging, commits, services, credentials or real
account state were touched. The builder inspected source and the diff only;
the primary owns execution and acceptance, including the remaining legacy
boundary. Module imports and fixture initialization were not executed here.
