# Assertions — S52 install journal, round 1

No assertion from the base commit is changed or removed (old → new: none).
All acceptance assertions are new in `tests/test_install_journal.py` and serve
SW-3 / RS-B-B4t-0 and RS-B-B4t-10.

## Review 0883, fix round 1

Base `6ccc826c`: **no existing assertion changed or removed (old → new: none)**.
The wizard helper now invokes its real `update_refusal` method through an owner
reply port, instead of mocking that method. Existing assertions stay intact.

New witnesses cover the forged uncommitted manifest and marker overwriting a
committed owner edit; a null digest naming a non-obsolete owner-deleted file;
configuration files being exempted by a forged marker; version/Python-specific
recovery text; native and umbrella CLI refusal codes and their validated
vocabulary; and both hints retaining “commit your own files”. The owner-edit
witness asserts refusal and byte-for-byte preservation of the committed edit.

The crash runner adds obsolete source unlink, obsolete bytecode unlink and
obsolete bytecode rmdir. A real predecessor runtime/cache is built for these
cuts. The test uses real `TakeoverJournal`, `read_plan`, and `UpdateTakeover`
transitions from J12 (`account_done`) through J13 (`installed`) to completion;
only the account registry read and final service-effects port are injected.
Every final manifest digest is checked, only one cache version may remain, and
both journals must be gone. Changed recorded cache bytes and a source path
forged into the cleanup inventory must still refuse.

The initial new-test draft called native `main(argv)` although its existing API
is `main()` reading `sys.argv`; that harness call was corrected before the
code-publication red witness. No pre-existing assertion was altered.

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
