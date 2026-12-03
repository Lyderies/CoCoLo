# changed assertions (integration)

test_engine_session.EngineUnitTests.test_session_open_and_close_are_served_and_refusals_carry_code_and_action: expected session.open reply keys {version_case, action, release, installed, socket, session_id, token} -> the same plus control_project (coordinator requirement: the engine supplies the authoritative control-project flag).
