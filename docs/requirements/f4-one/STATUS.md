# F4-ONE STATUS (decision 825; engine half; branch merge/batch-0880 from ca0eb929)

Defect: the terminal's F4 rule refused update.run at the 'older' gate because only a core install read could name the control
project, and no core is connected there. Fix (decided): the engine's own control-project answer decides when there is no core read;
the engine also enforces F4 itself on update.run.

Engine (this repo):
- session.open already carries `control_project` (bool) on every version case, older included, since one/int 60412ea4
  (Engine.control -> terminal_actions.is_control; the reviewed adapter's report; False without an adapter; never a client value).
  Covered by test_session_open_reports_an_authoritative_control_project_flag. Unchanged here.
- NEW: terminal_actions.control_answer(project, inspect) -> True/False/None (None = adapter present but its report unreadable or
  naming no control project); is_control = control_answer(...) is True (same results as before).
- NEW: Engine.update_refusal + check at the top of Engine.execute for update.run: the control project (True) or an unknown answer
  (None) is refused before begin_update/the wizard: status failed, changed none, a plain summary. No adapter -> allowed.
- Test (red -> green): test_engine_session.EngineUnitTests.test_update_run_is_refused_by_the_engine_for_the_control_project_and_an_unreadable_control_read (ONE-15).
- runtime-releases.json 0.8.80 re-recorded 67f15ff0... (the change comes from M11's project_driver.py; this unit touches no runtime file).
- Terminal half: ~/Code/temp/cocolo-term-0880 docs/requirements/f4-one/.

## Review round 1 fix (decision 834; last fix round, confirm next)
- HIGH fixed: no adapter (every real engine: Engine(3, 4) has no reviewed adapter) is UNKNOWN, not False (decision 607).
  terminal_actions.control_answer -> None without an adapter; is_control removed (Engine.control now returns
  control_answer's True/False/None); session.open sends control_project null when unknown; Engine.update_refusal refuses
  update.run on unknown before anything starts, with the plain way: `./setup.sh --update <project>` from the CoCoLo folder
  (steps.update_command), the control project only through a reviewed install. No control-project record built (607 follow-up).
- Finding 4 (setup.run bypass): it COULD replace the runtime. setup.run on an installed project shows "Update this project
  (recommended)" / "Update the install and walk through every step" (flow.py:866-888, mode "full"), then previews and
  installs (flow.py:929 run_installer install) with no engine check; Engine.update_refusal ran only for update.run
  (engine.py execute). Fixed: EngineWizard.update_refusal puts the engine's refusal first; flow calls it for every existing
  install in mode "full" before the preview (flow.py:908) and again right before the first write (flow.py:1141).
  Verify/attest/passphrase/replace modes install nothing and return before it (flow.py:893-898). Plain ./setup.sh runs
  flow.Wizard, not EngineWizard, so the owner's own `./setup.sh --update` is unchanged.
- Tests (red -> green): test_engine_session EngineUnitTests: test_session_open_reports_an_authoritative_control_project_flag
  (changed cases), test_update_run_is_refused_by_the_engine_for_the_control_project_and_an_unreadable_control_read (changed
  case), NEW test_update_run_without_a_trusted_control_record_is_refused_with_the_setup_update_command, NEW
  test_setup_run_on_an_installed_project_meets_the_same_control_refusal_before_the_installer; real-engine
  test_a_set_up_over_the_protocol_... now expects the refused update. All changes listed in assertions.md.
- runtime-releases.json: scripts/setup_wizard is not in the runtime file set (runtime_files: the package's orchestration
  files), so the 0.8.80 digest stays 67f15ff0...; test_runtime_release passes unchanged.
- Affected run (`--affected 4814d198`, 709 units, 11 min 54 s, load): metadata_errors [], failed units
  root:test_identifiers_parity (known environmental) and root:test_engine_session#2 (requirement ONE-7): the real-engine test's
  SIGTERM to setup.run (id 14) landed during the Git probe and was swallowed: effects.git_executable (effects.py:528-531,
  S5 b8e130bc) catches `except Exception`, and terminal.Stop is an Exception, so the cancel became "No trusted Git found" and
  the run waited on the Checks menu (60 s timeout). Pre-existing (the same race applied to the cancelled update.run id 12
  before this round); the module passes alone 4/4. NOT fixed here (outside F4-ONE; effects.py has 13 such `except Exception`
  sites): follow-up for the primary (re-raise Stop in effects' probes, ONE-9a class).
