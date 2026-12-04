# b0886r1: batch 0.8.86 whole-batch review, fix round 1

Source: CoCoLo review reviews/040-batch0886-review-run-20261205-090725 (worker result; independent verifier when present),
brief reviews/040-batch0886-fix-r1/brief.md. Base batch/0886 1263498a. Merge bar: no HIGH open.
Every requirement gets a failing test first, at the real boundary (real hook process, real git, real processes, real files).

## B0886R1-GATE: DROPPED from this round (primary, scope change 2026-12-05)
R1 (HIGH, EN-10 git gate-bypass parsing in the S53g guard) moved to the S53g round-2 builder in another worktree, because the
S53g confirm review found more HIGHs in the same guard code and two builders editing enforce_guard.py would conflict. This
unit does not edit enforce_guard.py, health_enforce.py, scripts/enforce.py or their tests. Probe findings handed over in
STATUS.md (in-process, on 1263498a): `git config --global edit` -> allowed; `git commit -S --no-verify -m x` and
`git commit -S -n` -> allowed (-S takes only an attached optional value but is in the required-value set);
`git config --fixed-value` is treated as a value option (it is a flag); `git config rename-section color core` would be
refused only because `color` is checked, but the target section is never checked (color.* keys are allowed, so a rename
into core.* must be refused on the target too); `git config --global unset user.name` is refused for the wrong reason
(`unset` read as the key: a false positive, fail-closed).

## B0886R1-HOOK-UPGRADE (MED)
An older installed protected pre-commit hook (the design-A format, installed by scripts/install-publish-hook.py at
cc964238, which ran `exec .githooks/pre-commit`) must not loop with the new tracked `.githooks/pre-commit` (which runs
the installed hook). The tracked hook detects re-entry and the legacy installed format and refuses at once with one
plain line naming the exact reinstall command `python3 -I scripts/install-publish-hook.py --set-hooks-path`.
Test: that legacy hook installed (isolated HOME) against the new checkout; a real `git commit` is refused within a few
seconds with that message and never hangs.

## B0886R1-SEAL (MED; A3-USAGE-SEAL)
usage.json and the account generation are published crash-safely: a pending generation is recorded durably before
usage.json is published; after an interruption between any two writes, verification fails closed (or recovery
completes) before any launch is authorised. Restoring the previous lower-usage record, removing the record, or
substituting an unsealed record after the first sealed write all fail verification. Tests inject an interruption
between each write.

## B0886R1-GROUP (MED; A2-P1)
An exited group leader is not completed cleanup while any member of its process group may live: custody (the claim)
and the capacity reservation are held until the group is proven empty; an absent leader never authorises signalling a
group number that may have been reused. Test: a real disposable leader exits leaving a live descendant in its group.

## B0886R1-HOME (MED; P-1)
Home redaction includes the account database's raw home spelling before realpath, so a differing HOME or alias never
survives into stored results. Test with differing HOME and account-home aliases (a symlinked home).

## B0886R1-UPGRADE (MED; upgrade evidence)
A real 0.8.85 (7ef0adf5) preservation journey: data produced by 0.8.85 code (ledger with backup/open, receipts and
published bundles, usage, review history, an outstanding claim) is opened by 0.8.86 and verified and reused, not only
loaded. The A3 legacy receipt fixture keeps a consistent original command and binding key, and is verified and reused
after migration. Budget rules apply (an e2e module within its stage budget).

## Verifier additions (vresult.json, primary message 2026-12-05)
Severity per the verifier: R2 LOW-MED, R3 LOW, R5 LOW (all still fixed); R4 confirmed MEDIUM regression against decision 243.
- V1: CHANGELOG 0.8.86 lists A2-M1, the EN-10/S53g guard, PG-18..21 and this round's fixes, in plain words.
- V2 (amended by the primary: lose nothing, A3X4-2): oversized or non-0600 legacy receipts skipped by `_migrate_locked`
  do not stay in the store unredacted: each is MOVED whole (never deleted) to `<store parent>/kept-receipts/<YYYYMMDD>/`
  (0700 folders, 0600 file, never overwriting an existing name; a numbered name instead) with one plain log line on
  stderr naming where it went; receipt.redacted is written only after every move is confirmed, so a failed move is
  retried on the next save.
- V3: the strict reviews.jsonl rule never locks out review recording on a 0.8.85 history with a malformed or
  unknown-version row without a plain refusal naming an owner repair (a CLI command that moves the bad rows aside,
  never deletes) and a troubleshooting entry.
- V4: the runner seals with its --state-root while `orch record project` takes its own --state-root: a snapshot with
  a different root, or none, can never lock out launches (a snapshot never starts the seal; once sealed, another root
  fails verification and writes no usage).
