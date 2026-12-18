# Package 0.8.90 status

State: ASSEMBLED, not reviewed, not installed. Branch package/0890 from 2555b3d08 (installed 0.8.89):
- merge of fix/rt2-review-task (S46r; docs/requirements/s46r) and fix/usage-last-ten-percent (docs/requirements/usage-last10).
  Neither merge had a conflict.
- one version-bump commit (assertions.md here).
- 2026-12-09: merge of fix/s45e-goal-links (S45E-LINK-1; docs/requirements/s45e). Only the end-of-file lines of the three
  test registration files conflicted (both sides added one module); both kept. The 0.8.90 runtime digest was recorded again
  (4e955290... -> 2bc8a152...): 0.8.90 was not installed anywhere, so its entry is not yet a published record.
  Review: reviews/040-s45e-goal-links in the control project. Affected run on 785bff93a against 2555b3d08 through
  tools/heavy-run.sh: 851 units, 0 failed, metadata_errors [], exit 0 (2026-12-09).
Checks on a08854967: version modules (codex 143, claude 36, root 46) OK; metadata_errors []; ruff clean. Affected run through
tools/heavy-run.sh against 2555b3d08: 850 units, 0 failed, metadata_errors [], exit 0 (2026-12-09). This covers the version
gate that each fix failed on its own.
Each fix keeps its own review: reviews/040-s46r-review and reviews/040-usage-last10-build in the control project. A fix found by
either review lands on its own branch and is merged here again. SQUASH before any publish: S46r's first commit held a raw log.
Install is the owner's step, after both reviews accept.

2026-12-12 (owner decisions 1363, 1364: 0.8.90 first, then install and test together): review round 1 of all three fixes
(control project reviews/040-s46r-review-run-20261212-010735, 040-usage-last10-build-run-20261212-011505,
040-s45e-goal-links-run-20261212-012311). Fixes on their own branches (S46r 8057bbe5b, usage-last10 08debf1a4, S45e d20d18b6a),
merged here again without conflict; catalogue regenerated twice (identical, unchanged); 0.8.90 runtime digest recorded again
(2bc8a152... -> 0b8582d3...; still not installed anywhere). Version gate and changed modules: 84 tests OK.

2026-12-12 decisions: after two review rounds each, small acceptance corrections and an independent CoCoLo decision, all three
are ACCEPTED for 0.8.90 (control reviews/040-s46r-decision-run-20261212-020910, 040-usage-last10-decision-run-20261212-021435,
040-s45e-decision-run-20261212-021854; each Codex ACCEPT, Claude ready-with-corrections with LOW/evidence points, recorded
in each STATUS.md). The corrections after round 2 change tests, requirement text and docs only; the runtime digest is unchanged
(test_runtime_release OK). Publish candidate: the package squashed into one commit on 2555b3d08 (S46r's first commit held a
raw log; the squash keeps it off the public history). Final affected run on that exact candidate: below.
