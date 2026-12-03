# Assertions — S52 install journal, round 1

No assertion from the base commit is changed or removed (old → new: none).
All acceptance assertions are new in `tests/test_install_journal.py` and serve
SW-3 / RS-B-B4t-0 and RS-B-B4t-10.

- Before: a killed installer left no durable recovery intent and the next update
  rejected its mixed files. After: five kill points leave target version and new
  digests; real wizard step 2 plus umbrella install finishes, publishes the new
  manifest and every new file digest, removes obsolete files and stale staging,
  and removes the marker. The final bytecode is verified against candidate source.
  Every digest in the pending intent is checked too, including hooks, their local
  record, project configuration and the manifest. A separate crash before the
  package marker exists proves stale `prepare-bytecode` staging is recoverable.
- Preserved safety: without a marker, new-looking and foreign managed-file bytes
  refuse both before and after committing them. With a marker, foreign bytes and
  unrelated project changes still refuse. Corrupt/different-bundle intent refuses
  before any write.
- Before: “Commit or discard them first” implied committing package modifications
  would allow an update. After: save work and restore installed package files from
  the last successful install. The safety witness proves committing cannot repair
  an installer digest conflict.
- Durability: before the first bytecode write, the marker exists and both its file
  and containing directory have been fsynced.
- Existing S13H-U assertion retained verbatim:
  `test_failure_while_writing_new_folder_leaves_no_temporary_output` initially
  caught the extra marker after a handled staging error. The implementation now
  removes a newly started marker when no source was attempted and staging cleanup
  completed; the original before/after tree equality passes unchanged.
