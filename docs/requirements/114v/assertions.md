# 114v assertion changes

The 114v builder brief sets the batch version to 0.8.114. D1849 approves requirement-driven assertion changes.

- In `test_runtime_release`, `test_upd0888_older_install_bytecode`, and `test_s47d_claude`, the current version changes from `0.8.113` to `0.8.114`. Each release list changes from `[-21:]` ending in `0.8.113` to `[-22:]` ending in `0.8.114`. In `test_s47d_claude.VersionRecordTests`, the key for `COLLECTOR_RUNTIME_DIGEST` also changes from `0.8.113` to `0.8.114`.
- In those three modules, the current digest comparison for 0.8.113 becomes a historical pin to `2f5d52fd6eb95e5121bb0398e5f9be93fa9dc019172c00fbc0c92eba6a40da4b` from published merge `4b927880` (PR #18). Each module also checks that this historical digest differs from the current one.
- In `test_b4t_native_p69`, the stored floor and the version accepted at that floor change from `0.8.113` to `0.8.114`. The docstring, scenario annotation, and refusal comment follow the same change.
- In `test_b4t_takeover_store`, the runtime floor changes from `0.8.113` to `0.8.114` so the loop checks every recorded release below the new floor.
- In Claude's `test_previous_release_catalogue`, both expected counts change from `59` to `60`, and the comment listing accepted records adds `0.8.113`. The new record uses published merge `4b927880`, Claude package version `0.0.0`, and the published bundle digest `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3`.
- The sorted `RUNTIME_FILES` manifest changes the 0.8.114 digest from `a2865f638d232de459e73fe598c5d6a1c7b256d13805e20e911616e5760b5422` to `1305cc196e639ab21056e6016488c384bb1e81b662a7239f01e6fde28856c216` in `runtime-releases.json`. The runtime release assertions still compare the recorded digest with the digest computed from the current tree.
- In `golive_spawn_inventory.json`, the reordered manifest changes the `runtime_files.py` AST hash from `f9b2d3f022dfbb97dfd249f7bee78fd2d8a2a41fd5dda1f70a64f3e38f5a8d0d` to `0a9224971bd05478b5f6298e6f165621732953646128c6edd6fb658a3e244e8e`.
- For GL-STORE-12, the `cli.py` helper pin changes from `fc246b6e88b1c1bd71d71b8c0c64c646394825ef5302f9ab704d765813bbc799` to `2fdc2521e40509bbee56a0130ade09f320357a92c0ed3f9d7d7b9fe1f289f23c`. The previous pin joins the recorded history alongside the 0.8.96 digest.
- The helper pin update changes the 0.8.114 runtime digest from `1305cc196e639ab21056e6016488c384bb1e81b662a7239f01e6fde28856c216` to `31b65eb9837d4f1be24977f44a2b4c75904f5ccada9824f742c045e616bfe1b8` in `runtime-releases.json`.
- For GL-STORE-9, the `installed_helpers.py` AST hash in `golive_spawn_inventory.json` changes from `585bd08be99dbc74b1a1de5a298336fe5becab2615964ea24f73d898dcf1f92d` to `8cd155a31619b14a3fbff7091c32db9ee645ba1018a66c4fe407679863eb9972`.

The RSV-P5 batch review correction changes the 0.8.114 runtime digest in `runtime-releases.json` from `31b65eb9837d4f1be24977f44a2b4c75904f5ccada9824f742c045e616bfe1b8` to `afdd1d85e0b2e66dae010940221df6aa0a96f8ae4245b386e167d2872aadfa1b`. The GL-STORE-9 spawn inventory pin for `review_runner.py` changes from `4ee8bbbf49d460daf62f858553913d135af7e739479c8a9c2b31cdd7951ff141` to `45d02a352c808795875adb7007d0313c0d6f5382ba3d85506ffd8b22f9f09498`.

The CI correction edits the standalone ownership audit, test fixtures and the
S1-2 sink inventory. Recomputing from `RUNTIME_FILES` gives
`afdd1d85e0b2e66dae010940221df6aa0a96f8ae4245b386e167d2872aadfa1b`,
matching the existing 0.8.114 release record. The runtime spawn and helper
inventory digest checks cover the same installed files.
