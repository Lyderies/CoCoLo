# ONE-EXE U2c requirements

Authority: DESIGN-0.4.0-one-executable.md sections 1, 6, 7 (ONE-13, ONE-13a, ONE-13b, ONE-14) and owner decision ONE-C.
Built in scripts/setup_wizard/session.py (`Session.open/close/begin_update/finish_update`); tests/test_session_core.py.
Wiring into the engine's `session.open` / `session.close` / update lifecycle follows once U2's engine is merged (see STATUS.md).
