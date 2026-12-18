# Legacy report public-only inputs (094)

`StateRootTests.test_the_legacy_report_shows_the_signer_key_and_whether_it_is_yours`
now prepares its two distinct Ed25519 public inputs directly, following the
serialization fixtures in `test_setup_wizard_steps.LegacyDisplayTests`. Their
32-byte public payloads are `b"x" * 32` and `bytes(range(32))`, respectively.
No subprocess, credential, private-key generation, or external executable is
needed to prepare them. The obsolete ssh-keygen availability skip is removed.

The expected displays are fixed literals independent of the report implementation:

- Owner: `ssh-ed25519 SHA256:lA19YOwnA8sKEBzmWH//YfBfLIamgNX1CzTbbjRJ13M`
- Other: `ssh-ed25519 SHA256:ZkAslGjFiUHdGf/WUL8rQvkib4PTvQatUV0OUQSncCA`

The test explicitly checks that the inputs and expected displays differ. Exact
fingerprint assertions cover the stored signer before a current public file
exists, both displays when that file matches, and both displays when it differs.
The original fingerprint-format assertion remains alongside those expectations.

All original assertions remain in force: absent legacy state, the SHA-256 digest
of the complete signer file, creation-date format, absent current key and unknown
match, matching and mismatching public files, the malformed type-field case,
`none` for a missing signer file, and no report once the destination exists.
The signer file retains its single `codex-agents-owner <type> <blob>\n` record;
the current `.pub` file retains its `<type> <blob>\n` record and is rewritten
between matching and mismatching inputs. The real report is still called.

Only this document and the named test method in `tests/test_attest.py` change.
These are public serialization fixtures; they establish display and comparison
expectations without proving private-key possession or signing usability.
No tests, lint, registry checks, staging, commits, installs, services, or
activation were run. Primary owns validation and commit; runtime behavior remains
unverified by this change's author.
