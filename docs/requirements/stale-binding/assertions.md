Existing assertions changed: none (old -> new: unchanged).
All requirement coverage is new; no existing test expectation was weakened or removed.

## Batch 0.8.82 merge (primary, decision 670: requirement changed -> test follows; decision 917)
Requirement STALE-BINDING-908: a released run's account binding is consumed (terminal) in the same transaction as the capacity release.
These existing assertions encoded the defect (binding left 'pending' after release); found by the 0.8.82 affected run:
- tests/test_lost_run_settlement.py stopped_in (settled): {('abandoned',1),('pending',1)} -> {('abandoned',1),('terminal',1)}
- tests/test_lost_run_settlement_b.py test_a_run_releasing_when_its_host_stops_is_released_once:
  {('pending',None,1),('abandoned','service_lost',1)} -> {('terminal',None,1),('abandoned','service_lost',1)}
- tests/test_lost_run_settlement_b.py test_a_released_run_leaves_no_launch_evidence_behind: [('pending',None,1)] -> [('terminal',None,1)]
(test_open_withdrawal_successor_b inherits the same tests.) The 'abandoned' outcome and the count of 1 (released once) are unchanged.
