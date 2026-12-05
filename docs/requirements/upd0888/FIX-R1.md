# UPD-0888 fix round 1 (fresh fixer). Source: CoCoLo security review reviews/040-upd0888-security-run-20261206-120052 (Codex worker, NOT READY;
# verifier not run). The core older-install digest fix was judged sound. Fix these two MEDIUMs; keep everything else.

M1 Partial absence bypasses proof and cleanup. ENOENT at ANY path component (including the current interpreter's child directory)
currently enables absent-is-proven, and the fallback excludes the whole installed digest directory from inspection. Attack: delete the
current-interpreter child but keep another interpreter directory with planted bytecode under the same digest: verification succeeds
without inspecting those bytes and verify_bytecode removes nothing. Required: only a missing .cocolo-bytecode folder or a missing
installed digest folder counts as absent; when the digest folder exists, everything beneath it is inspected (or refused and removed).
M2 Sibling digests and the prepared candidate are only inspected when the installed folder is absent. Required: inspect every sibling
digest folder and verify any prepared candidate (this release's) even when the installed folder verifies successfully; anything not
proven is refused and removed.
Tests: add real-entry-point refusal/removal regressions (installer prepare-bytecode / verify-bytecode subprocess / install, as the
existing tests do) for both layouts: (a) digest folder present, current-interpreter child missing, planted other-interpreter child;
(b) installed folder verifies AND an unproven sibling digest / tampered prepared candidate exists. Show each red on be1399f2 first.
LOW (do NOT fix, already recorded): the protected launch copy coverage gap (pre-existing).
Same rules as BRIEF.md and BUILDER-RULES; no assertion weakened; update STATUS.md; commit on fix/0888-update-bytecode; report <10 lines.
