# G4 A1 assertion changes

Authority: builder brief pre-approves pins; marker-only retention follows
G4A1-LATER and AB12. No assertion was removed without replacement.

- `test_workspace_component_link_or_public_mode_refuses`: the exact export
  exception and zero writes into the link target / public component remain.
  `refuse_at_export` previously required `workspace is None` for both cases ->
  these two cases now require a retained directory, `unknown is True`, the exact
  external marker bytes and a second refused cleanup. Before a complete custody
  record, the durable marker cannot prove whether shared allocation happened.
  All other refusal-matrix calls still require `workspace is None`.
- `test_custody_serialization_failure_cleans_both_locations`: previously
  `(None, preparation_failed_at_workspace, None, False)` plus empty scratch ->
  same absent artifact and exact reason, a retained workspace, `unknown is True`,
  exact marker bytes and refused retry. Empty shared `workspaces` is still
  required. The method name is retained to preserve catalogue identity; the
  decorator now states the marker-only crash requirement.
- New first-error regression fixture was corrected to fail only the shared
  `rename(..., 'tree')`, allowing the earlier private intent rename to succeed.
  It still requires the original exception object and durable detachment intent.
- New bounds are validation of durable quarantine evidence (64 identities), a
  preflight budget (only shared-tree traversal is read-only; private intent/evidence is persisted) and a complete parent-scan precondition. All are
  registered in lifetime_caps.json; no evidence is silently evicted.

Runtime AST pins (pre-approved; no process boundary changes):

- `codex_agents/codex_preparation.py`: `e87d40a54e4fcb25f068e664dac494c1b53f0c9c48a9625c422a259e89a6f6cd` -> `a06ec85f1b6c7be4e72a34ef34be62814b1d6e4c76057fafb30bfea995f50fc5` (G4A1-AB9/AB12/AB13/LATER; no spawn sites added).
- `codex_agents/contained_custody.py`: `cb8e4d9271acf51ee520ee62f713c54126da28a121c9056eebb0516730db733f` -> `8b055687fd4904242b783aa630bd52072213f02f575fc6b15341e0884eb66df1` (G4A1-AB9/AB12/AB13/LATER; no spawn sites added).

## Fix round 1 (D1849)

- `codex_agents/contained_custody.py`: `8b055687fd4904242b783aa630bd52072213f02f575fc6b15341e0884eb66df1` -> `c6252726407f6e8851eac6fca3cf30eb43cc9d75a0738c02ab3fe37fa64228fa` (D1849; G4A1-AB9/AB12/AB13; no spawn-site changes).

Source tests: nonempty detachments -> the exact staging dev/ino key maps to the
sampled original child dev/ino; persistence-failure replacement inode -> same
inode AND exact nonempty content through three retries. Existing assertions are
preserved and strengthened. lifetime_caps.json restores pre-A1 escaping and
indentation; only A1 site additions remain at the end of `sites`.

## Fix round 2 (D1849)

- Reused-identity fixture: DirEntry.stat-only spoof -> one identity transformer
  shared by DirEntry.stat, os.stat and os.fstat, with explicit discovery/opened
  descriptor checks. Real deletion executes if the guard regresses; exact
  replacement content, refused cleanup and no remover call remain required.
- Final phase assertion: cached pre-retry record -> freshly loaded persisted
  custody record must still have `phase == removal_begun` (G4A1-AB12).
- `codex_agents/contained_custody.py`: `c6252726407f6e8851eac6fca3cf30eb43cc9d75a0738c02ab3fe37fa64228fa` -> `27114789d0c7ca5f96484e740f3021fcc24503700ce984713a3a30279b1ffc67`
  (D1849; documentation clarifies private persistence vs read-only shared-tree
  traversal; no product behavior or spawn-site changes).
