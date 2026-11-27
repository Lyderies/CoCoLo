# S17c round 1 assertion and guard record

No existing Python assertion was changed or removed. In particular,
`tests/test_s17c_provider_adapters.py` is byte-for-byte unchanged, including its
AST matcher and every existing offender check. Seven integration tests were added
in `test_s17c_installed_catalogue.py`.

The following guard helper changes strengthen coverage for the new package;
the guard's assertions and matching expression are unchanged:

| Location | Old | New | Reason |
| --- | --- | --- | --- |
| `test_lifetime_cap_guard.py:runtime_sites` | `RUNTIME.glob("*.py")` | `RUNTIME.rglob("*.py")` | Include installed adapter implementations, not just top-level runtime modules. |
| Same helper, site name | `path.name` | `path.relative_to(RUNTIME).as_posix()` | Distinguish nested modules and record their actual runtime path. |
| `lifetime_caps.json` site key | `catalog.py::_claude_agent_candidate` | `adapters/claude.py::_claude_agent_candidate` | The existing implementation moved into its adapter. `checks=1`, `kind=validation`, and its end description are unchanged. |

Requirement metadata correction: the old `scripts/test-requirements.json`
contained eight orphan aggregate rows, `PP-1` through `PP-8`, whose cited
`tests/requirements/s17c.json#PP-n` anchors did not exist. Their test methods
were decorated with the authoritative granular `PP-n.m` ids, so the runner
reported source mismatches and unlinked checks on the original metadata.

| Old metadata rows | New authoritative rows |
| --- | --- |
| `PP-1` | `PP-1.1`, `PP-1.2`, `PP-1.3` |
| `PP-2` | `PP-2.1`, `PP-2.2` |
| `PP-3` | `PP-3.1`, `PP-3.2` |
| `PP-4` | `PP-4.1`, `PP-4.2`, `PP-4.3` |
| `PP-5` | `PP-5.1`, `PP-5.2` |
| `PP-6` | `PP-6.1`, `PP-6.2` |
| `PP-7` | `PP-7.1`, `PP-7.2`, `PP-7.3` |
| `PP-8` | `PP-8.1`, `PP-8.2`, `PP-8.3` |

Only those orphan duplicate rows were removed; every check in each old row was
verified to remain linked under its granular rows. No requirement statement,
check implementation, skip, layer, or stage was weakened. New tests have reciprocal
source checks, and generation was run twice with byte-identical output.

The existing runtime-release equality assertion remains intact and fails until
the primary performs release bookkeeping. VERSION and recorded digests were
explicitly excluded from this round by the owner; neither was edited.
