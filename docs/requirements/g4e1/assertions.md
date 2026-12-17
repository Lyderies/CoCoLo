# E1 fix-round assertion changes

UAB3/H2 changes capture_records: lifecycle mutex owned == True -> False during completion callback, because file I/O must occur outside the lifecycle mutex to preserve bounded retirement. Completion decision still runs under that mutex.

M3 strengthens blocked_send_outcome: close releases send -> close leaves send pending for caller timeout; assert worker remains pending before caller evidence, then release explicitly and assert exactly one completion after worker exit. Paused-caller resume wait: two seconds -> explicit event; background assertRaises -> main-thread results assertion. Thread exceptions are captured and asserted by cleanup for the module.

No assertion was removed without replacement; all other existing assertions remain.

Round 2, explicitly required by the final-fix brief item 2: in
blocked_completion(stop=False), [ProxyResponse(200, b'{}')] -> ['refused'] after
the clock crosses the caller deadline. Replacement assertions retain successful
provider evaluation == True and exactly one allow completion row. This preserves
the timely-provider evidence while enforcing the caller deadline.
blocked_send_outcome now joins the tracked completion helper (bounded, asserted)
before checking the same exactly-one error row; a caller at expiry may return
before persistence finishes, but the helper must retain custody and the row.
All bare event waits now have asserted timeouts; no completion assertion removed.
