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
