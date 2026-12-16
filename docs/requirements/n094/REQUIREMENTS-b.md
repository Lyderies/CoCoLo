# N094B: structural runner-off custody boundary

Authority: D1849, routed n094b brief, and decision3 verifier (not-ready wins).

- **N094B-R1:** Contained custody can only be created while containers are on. `bridge.contained_export` and every `contained=True` preparation refuse before creating any file, record, private workspace or shared folder when `runner.runner_refused()` is true. Use the existing GL-ACT-3 gate, with no new switch. Prove both SETTINGS=None and nonempty ACTIVATION_BLOCKERS through the helper and actual lane.
- **N094B-R2:** While containers are off, cleanup with existing custody returns False, retains private workspace and record, touches no shared path and explains why in one plain line. No-record behavior stays unchanged. Prove both paths.
- **N094B-R3:** A nested replacement rejected during detach survives later retries with its contents. Carry rejected identity durably and refuse recursive deletion of it. Strengthen the existing nested test by removing its manual replacement deletion.
- **N094B-R4:** An absent private workspace returns True exactly as before for host runs (PREPCLEAN-4). It returns False and retains custody when external evidence identifies a contained run. Persist that evidence outside the private workspace before any shared allocation. Test host absence, surviving shared data after private loss, and a crash before shared allocation.

Merge bar: red before code for each requirement, green focused tests, named affected modules plus lifetime/activation and metadata gates; no commits or inventory re-pins in this sandbox. Native acceptance belongs to primary. AB12 tracks staging leaks and masked remove_created errors before activation.
