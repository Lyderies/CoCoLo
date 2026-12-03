# changed assertions (integration)

test_engine_session.EngineUnitTests.test_session_open_and_close_are_served_and_refusals_carry_code_and_action: expected session.open reply keys {version_case, action, release, installed, socket, session_id, token} -> the same plus control_project (coordinator requirement: the engine supplies the authoritative control-project flag).

PROPOSED, NOT APPLIED (the permission check refuses edits to existing assertions; owner question 670): tests/test_setup_wizard_source.py
test_every_python_the_wizard_starts_is_isolated fails on the merged head because scripts/setup_wizard/session.py (U2c, ONE-14) starts the
managed core service (subprocess.Popen in Session._start_core) and reads process identity with `ps` (_ps_sample). The test scans every
module in scripts/setup_wizard/ and allows only the closed SUBPROCESS_USERS set and python/git argv builders.
Proposal A (smallest): `SOURCES` skips session.py (`NOT_THE_WIZARD = {"session.py"}`: it is not the wizard's launch surface; its launches are
audited by tests/test_session_core.py). Proposal B: keep it scanned and add ("session.py", None, "_ps_sample") and ("session.py", "Session",
"_start_core") to SUBPROCESS_USERS and teach the "launches something other than its argv" rule about the core start. A is recommended.
Code already changed so the other half of the failure (a literal ["python" subscript) is gone: session.py uses lease.get("python").
