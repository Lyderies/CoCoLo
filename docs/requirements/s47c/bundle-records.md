# Claude bundle records for 0.8.90–0.8.92

CoCoLo 0.8.93 round 2. The third full partition failed
`test_the_last_release_has_its_claude_bundle_recorded`. The guard requires the
second-newest runtime release, 0.8.92, and the catalogue ended at 0.8.89.

## Published sources and bundle identity

| Release | Published ref | Resolved source commit |
|---|---|---|
| 0.8.90 | `publish/0890-final` | `ee4f6e4d8098fbf506527fe13e000697574c3548` |
| 0.8.91 | `publish/0891-final` | `21b4a5c26a9532bdb0f495358347b3672c268b78` |
| 0.8.92 | `publish/0892-final` | `5b4c42467343abb50bcab97cf23592a466085bb0` |

Git resolved each publication ref to a commit and supplied the eight-character
`source_commit` in the catalogue. Each commit is an ancestor of the assigned
0.8.93 revision, and its `packages/codex-agents/native-package/VERSION` matches
the release in the table. For each commit, `git archive` supplied the Claude
package metadata, compiler and native fixtures. That revision's
`claude_agents.packaging.compile_bundle` produced package version `0.0.0`,
nine files and bundle SHA-256
`eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3`. Each
compiled file map matched the 0.8.89 record byte for byte. The compiler output
supplied the new catalogue records, and the existing installer pin covers all
three.

## D126 catalogue bookkeeping

`packages/claude-agents/previous-releases.json` appends the three records in
release order and preserves the first 50 entries byte for byte. The catalogue
grew from 1,396,205 to 1,479,977 bytes, within the existing 2 MiB limit.

In `packages/claude-agents/tests/test_previous_release_catalogue.py`, the
assertion in each of these methods now expects 53 records:

| Assertion | Old | New | Rationale |
|---|---:|---:|---|
| `CatalogueTests.test_the_shipped_catalogue_is_accepted` | 50 | 53 | The shipped catalogue contains the three additional published releases. |
| `CatalogueTests.test_cl1_a_catalogue_up_to_2_mib_is_accepted` | 50 | 53 | At the existing 2 MiB boundary, the padded catalogue must still load every record. |

The shipped-catalogue list comment now ends at 0.8.92 and identifies the last
52 records as sharing one bundle.

## Checks for the primary

Run the native Claude wrapper after the active heavy run finishes, covering
`tests.test_previous_release_recorded` and
`tests.test_previous_release_catalogue`. The builder ran bundle compilation
and catalogue verification only.
