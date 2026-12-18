# U6c fix round 2 (the LAST round) from confirm review reviews/040-s26-u6c-confirm-run-20261206-234735 (Codex worker and Claude verifier
# both READY WITH CORRECTIONS; no HIGH). D1191. File:line references are to reviews/040-s26-u6c-confirm/src/ in the control repository
# (read-only). Everything stays SWITCHED OFF. Every test run includes tests.test_golive_activation and tests.test_lifetime_cap_guard.
F1 (MEDIUM) runner_store.py::_run_layout byte limit (u6c-fix1.diff:284-286) is not registered: add it to
   packages/codex-agents/tests/lifetime_caps.json with 'ends' and a past-the-limit test (an otherwise-valid oversized journal record
   refuses before reading; the test fails when the size check is removed). Also make malformed records (missing token/project_id/
   bridge keys, wrong types) a plain refusal, never KeyError/TypeError.
F2 (MEDIUM, usability; primary's decision on the layout, within GL-CON-1/M1's intent) The planner inventories the WHOLE owner home on
   every plan and validation (:309-310) and its home-overlap check works both ways (:339), so a real home (large, links, sockets,
   protected macOS folders) will refuse, and NO project under the owner's home can ever be planned. Owners keep projects under their home.
   Change to: (a) refuse a share root that EQUALS the owner home or CONTAINS it (home or an ancestor of home shared); (b) a registered
   project folder INSIDE the home is allowed (only that folder is shared); (c) do NOT scan the whole home: alias protection covers the
   named private locations (state, store, login and helper areas, scratch control parent) as now, plus refusing multi-linked regular
   files inside shared trees; (d) document the layout rule in STATUS. Tests: project under a home holding links, a socket and an
   unreadable folder plans successfully; home or an ancestor as a share root refuses; a hard link from a shared tree to a private file
   refuses.
F3 (LOW) Removal-reds for this round's safeguards: the home-overlap guard (a case not already refused by the duplicate-identity check),
   the home-identity pin in validate_effective (home swapped after planning), and the _run_layout journal checks (token pattern,
   launches directory owner/mode, file type/owner/mode/link count/size, token, lease project, version).
F4 (LOW) Remove compatibility leftovers: the run_token=None default (:319) and the test's hasattr(_run_layout) branch (:556) (assertions
   say no compatibility fallback).
F5 (LOW, process) STATUS regression commands include tests.test_lifetime_cap_guard.
