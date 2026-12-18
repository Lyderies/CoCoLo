# F4e assertion changes (GL-CON-5; D1849, D1894)

No existing test assertion is edited, removed or weakened. The new module is
`packages/codex-agents/tests/test_g4_f4e_scrub.py`. Incoming obligations:

| Incoming ID | Old -> required assertion / disposition |
| --- | --- |
| D1894-1 | Protected raw `[removed]` survives when replacement is identical -> refuse on detected raw spans, for ids, keys, nested usage/list values and surrounding prose, whole and streamed; refusal latches. Ordinary text remains redactable. |
| D1894-2 | Existing shape budget observes zero work and branches on `pattern.endswith('$')` -> parsed-regex execution counts every input-character probe, checks search spans against the real engine, and charges the production backward scan. Work must be nonzero and below 20 times source length. A direct hostile-source search also discriminates the historical regex independently of the newer call site's prefilter. |
| D1894-3 | Existing active-key budget watches only carry/left/base64 dictionaries -> instrument all six added maps, nested sets, point operations, iteration and transient set construction. At 40 and 160 identities, operations plus construction < 500 per identity, peak retained entries < 20 per identity, cumulative retained entries over six rounds < 100 times identity-count squared. Each map must become active; instrumentation remains attached; exact output and finish cleanup are required. |
| H-G4F4D-1 | F4d's sandbox custody-boot failure still needs the primary's native run; not closed by a sandbox pass or by this product correction. See STATUS.md outgoing handoff H-G4F4E-1. |

Inherited H-G4F4-1..5 remain closed by F4d's original-text, incremental carry,
encoded-context, batched-replacement and reverse-overlap regressions; this unit
changes none of their assertions. All result modules are included in validation.

The two performance obligations address test-quality defects, not a demonstrated
quadratic product defect on this batch base. The stronger tests pass that base;
their RED evidence is explicit negative controls: only 515050d80's regex restored
(32,175 probes versus 6,180), and repeated traversal/copying of the six maps
(66,885 operations/constructions versus 20,000). Both mutations are restored.
The marker-collision test is directly RED on unmodified batch base 5f96502b8.

Pre-approved D1849 pin changes (only this unit's entries):

- `golive_spawn_inventory.json`, `codex_agents/result_scrubbing.py` AST hash:
  `22245a3004dbe385838ee21b6e6da306ebb9ca3a03706a94477eead6fcccfbbd` ->
  `bee148aab1b119ce2affefe56c8c00b028061eac55bdb073ce7bd4a2a712b41d`.
- `scripts/test-requirements.json` SHA-256:
  `ef5e9ced1012eb8b731695a2b2099fb6da10764265f2f48a4aef3bcbcebefdde` ->
  `eea2c9b45c73ecffbdef0d7e64d4f3cfa7dbe2f4afa8e26647a3ef89acf0ca76`,
  adding the three checks above to GL-CON-5. Generated twice byte-identically.
- No lifetime cap, functional assertion, requirement, or unrelated inventory row
  changes. Layer/stage/timing registration is left to the primary under the
  explicit file-scope restriction; exact proposed entries are in STATUS.md.
