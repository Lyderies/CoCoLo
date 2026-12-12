# 0.8.93 older-install bytecode fixture timing

Linux CI job `150546005079` in PR run `48945560273` reported
`Linux/ci:codex:tests.test_upd0888_older_install_bytecode` over the CI limit twice.

Previously, each class setup archived and extracted release `7ef0adf5` once.
Each of the 21 upgrade cases then created a temporary project, initialized Git,
committed the project agents and QA executable, wrote the routing and checks
inputs, and ran the real 0.8.85 installer in a separate Python process. The
historical installer compiled, wrote, and verified the installed bytecode
on every run.

Now the first case in each class setup builds that same project and runs the
same historical installer process once. Its exit status and reported version
still have to pass the existing assertions before the tree becomes the baseline.
Each case copies the entire baseline, including its Git repository, inputs,
installed source, manifests, bytecode, file modes, and symlinks. That replaces
20 historical installer runs and 20 rounds of project setup when all 21 cases
run in one class setup.

Each copy occupies the original absolute path because the historical bytecode
embeds absolute source filenames. The snapshot is kept at a sibling path and
the copies have independent files. Cleanup removes the active copy and its
entries in the in-process compilation memo even if a case fails. The fixture
also clears the setup-run cache setting for the case and restores its prior
value afterward if one was set. The class uses a private temporary directory
unique to its worker and class setup.

Each applicable case still runs the real current installer entry points for
prepare, proof, and update. The proof still starts a separate source-only
installer process and recompiles the bound sources. CI timing for the revised
fixture is pending.
