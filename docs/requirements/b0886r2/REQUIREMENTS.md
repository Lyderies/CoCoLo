# b0886r2: 0.8.86 fix round 2 (last): S53g switched off, honest claims, crash-durable receipt move-aside

Source: brief reviews/040-batch0886-fix-r2/brief.md (control project); CoCoLo confirm review
reviews/040-batch0886-r1-confirm-run-20261205-104742 (result.json, vresult.json). Independent decision (1037): S53g
REFUSED (G1 find action order, G2 git rm/mv of hooks folders, G6 .codex/hooks.json, case-insensitive APFS paths).
Primary decision D1067: 0.8.86 ships with S53g SWITCHED OFF; it returns to design later (docs/requirements/s53g/R3-INPUT.md).
Base batch/0886 2bb817c0. Every requirement: failing test first; assertion changes in assertions.md.

## B0886R2-OFF1 setup never installs S53g in 0.8.86
Setup/update (scripts/install.py `operate`, through plan_enforcement/apply_enforcement) never installs the S53g guard,
its Claude hooks or the Codex/Claude managed fragments. `scripts/enforce.py install` and `exception-add` refuse with one
plain line: "S53g enforcement is not offered in 0.8.86; see docs/security-model.md". `status` and installer `verify`
still work, read-only; verify's readiness no longer depends on the guard.

## B0886R2-OFF2 an earlier S53g test install is reported, never touched silently
When the project's .claude/settings.local.json holds a guard handler, or the owner's state holds this project's guard
record, setup leaves every file as it is, reports it, and prints the plain rollback command
(`sh <CoCoLo>/scripts/enforce-rollback.sh <project>`, which moves the settings aside and deletes nothing). Setup never
deletes the owner's settings.

## B0886R2-OFF3 the health 'enforcement' check is information only
The collector's always-registered 'enforcement' check reports "not offered in this release" as information (the health
summary), never a finding, an alarm or degraded health, also on a machine with an earlier S53g test install.

## B0886R2-OFF4 honest claims
docs/security-model.md, CONTRIBUTING.md / the publish-hygiene CI note (PG-21) and CHANGELOG say plainly: agent-side
enforcement (S53g) is NOT active in 0.8.86; the publish gate defends against accidental publication only (decision
1040); the temporary project guard (a project's own blocking hook, outside CoCoLo) remains the agent-side measure.
Nothing claims agents are blocked.

## S53g kept dormant
The S53g code and its tests keep passing; tests exercise it directly (the S53g test modules switch the dormant
installer step on for themselves). The refused findings (G1, G2, G6, case-insensitive paths, G3-G5, N2, N3, N4) are the
S53g redesign input in docs/requirements/s53g/R3-INPUT.md.

## B0886R2-N1 receipt move-aside is crash-durable (MED)
Before the source receipt is unlinked, the kept copy and every directory entry on its path are durable: the dated
folder, kept-receipts and the folder holding kept-receipts are fsynced (each newly created directory's parent), then the
source is unlinked and its directory fsynced. A failure of a sync BEFORE the unlink leaves the source in place (no marker,
retried); after the unlink the kept copy is already durable. A retry on a later day may leave a second name (a hard link to the
same file, not a second copy) in another dated folder; nothing is lost (LOW follow-up, confirm review 2026-12-05). Fault-injection test for the directory-sync step.
