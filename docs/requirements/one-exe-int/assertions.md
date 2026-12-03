# changed assertions (integration)

test_engine_session.EngineUnitTests.test_session_open_and_close_are_served_and_refusals_carry_code_and_action: expected session.open reply keys {version_case, action, release, installed, socket, session_id, token} -> the same plus control_project (coordinator requirement: the engine supplies the authoritative control-project flag).

APPLIED, owner PERM-1 (2026-12-03, "Yes", Proposal B). tests/test_setup_wizard_source.py:
- SUBPROCESS_USERS: {git_commit, run_cmd, call, run_foreground} -> the same plus ("session.py", None, "_ps_sample") and ("session.py", "Session", "_start_core"). Reason: U2c's session.py (ONE-14) reads process identity with `ps` and starts the managed core service; session.py stays scanned by every rule.
- launch_problems: a launch inside those two functions must now be EXACTLY the argv in the new SESSION_LAUNCHES: `ps`: ["/bin/ps", "-ww", "-o", "lstart=", "-o", "command=", "-p", str(pid)]; core start: `command = [self.python, *PYF, str(script), "--records", str(records), "--socket", socket_path, "--project", str(project)]` built in the function and launched as that one name. Any other shape: "launches something other than its exact argv". (Before: any launch in a permitted function had to be a plain `argv` or the git tool's argv.) Negative checks run by hand: a changed ps flag, an extra core argument and a dropped `*PYF` are each refused.
- test_every_python_the_wizard_starts_is_isolated, first-element rule: first element of a launch list in {self.py, self.git} -> the same, plus "/bin/ps" in session.py only.
- Same test: added assertion that session.py's PYF is the isolated flag list (core start is isolated). Nothing removed or loosened elsewhere.
