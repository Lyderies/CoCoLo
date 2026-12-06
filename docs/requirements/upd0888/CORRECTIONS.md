# UPD-0888-7 acceptance corrections (after the last fix round; then an independent decision). Source:
# reviews/040-upd0888-stop-r2-confirm-run-20261206-140237 (Codex + Claude NOT READY, no HIGH; C1/C2 closed, C3 product correct).
K1 (MEDIUM-1) One real recovery/undo test: the collector REALLY paused/stopped as in production (no stubbed collector, authorize or undo),
   a counted child, the hand-over undone (child_run_started) -> collector restarted on next use -> the child finishes -> the update rerun
   completes. Red first if it exposes a defect; if it exposes one, fix only that.
K2 (MEDIUM-2) service_still_finishing and the docs must say exactly what happens: held counted work may wait (up to its deadline) while the
   hand-over keeps the collector paused; or restart the collector on that path. Pick the smaller correct change; test the message.
K3 (LOW-MEDIUM-3) A serve-loop test: a waiting if_idle grant + newly held work -> no stop (proves the act-point wiring of update_stop_due).
K4 (LOWs) Docs/messages: describe consent as a NUMBER of runs (a replacement child within the shown count can end), not identity; make
   "that run keeps running" after undo conditional on the collector restarting; integration tests derive busy/stop_op via read_plan;
   the census-None path fails closed (defensive).
Rules: BUILDER-RULES; only ~/Code/temp/cocolo-0888upd (fix/0888-update-bytecode, head 3a91b1d9); refresh the 0.8.88 digest if runtime files
change (never installed); no assertion weakened; ruff; commit; STATUS.md; report <10 lines.
