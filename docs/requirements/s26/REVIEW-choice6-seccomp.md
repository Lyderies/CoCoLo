# Choice 6 seccomp review — U20 / D1294

2026-12-08. Authority: [U20-SECCOMP.md](U20-SECCOMP.md), GL-CON-7a and blocker 5.
The supplied review summary identifies `reviews/040-s26-u20-seccomp1-run-20261208-113741`
as worker + verifier APPROVE-WITH-CHANGES on go-live `e08af2266`. This record uses that
summary; the control repository review was not accessed.

Reviewed old profile SHA-256:
`22047ee988bbd0db3a36e66d954cec520d6d52de4b92980f4eaabdb1eb880346`.

Corrected profile SHA-256 (re-checked and APPROVED, D1306: reviews/040-s26-u20-seccomp2-run-20261208-140234 in the
control project; worker APPROVE, verifier APPROVE-WITH-CORRECTIONS for this record and the comment above the pinned
constant only):
`4aa882768c60cb000c59389a0e229944f65345602dbf5ca48c35951cbd118893`.

The file is `packages/codex-agents/native-package/.codex/orchestration/codex_agents/child-seccomp.json`.
`container_runtime.BUNDLED_SECCOMP_SHA256` now matches it. Tests reference the constant;
there is no second hard-coded test digest.

## Findings and decision

- MEDIUM S1: unrestricted `socket` and `socketpair` exposed unnecessary kernel families.
  Remove both names from the unconditional allow rule. Add exactly five separate ALLOW
  rules: `socket` arg0 EQ 1 (AF_UNIX), arg0 EQ 2 (AF_INET), arg0 EQ 10 (AF_INET6),
  arg0 EQ 16 (AF_NETLINK) AND arg2 EQ 0 (NETLINK_ROUTE); `socketpair` arg0 EQ 1.
  Other families and netlink protocols fall through to EPERM. These are domain filters,
  not destination or egress authorization.
- LOW S2: remove global `sync` from the unconditional allow rule. Preserve `fsync`,
  `fdatasync`, `msync` and `sync_file_range`.
- Preserve all other syscall names, the default ERRNO/EPERM, the clone MASKED_EQ
  rule, clone3 ENOSYS, and both signalfd calls. No architecture or alarm allowance added.
- Decision D1294: apply these exact corrections and statically test them. The earlier
  review does not approve the new bytes in advance. `choice6_seccomp_review` remains in
  `ACTIVATION_BLOCKERS`; SETTINGS remains None. U21 owns gate closure with reviewed evidence.

`tests.test_golive_seccomp` checks the exact allow rules, evaluates every ALLOW rule
for permitted and forbidden socket cases, checks sync removal and preserved defaults,
clone/signalfd behavior, the file hash, and the still-closed activation gate. Static
tests do not establish kernel enforcement or production image acceptance.

## U21 live-probe carry-forward (no live work performed here)

- Prove native-ABI enforcement and unsupported-ABI denial on the target platforms.
- Exercise ordinary CLI, git, Python, init and proxy operation with the corrected profile.
- Observe AF_VSOCK and AF_ALG refusal inside the container; verify permitted socket
  families and NETLINK_ROUTE still work and forbidden netlink protocols/socketpair
  domains are refused.
- Record the concrete nested-Codex sandbox outcome for both read-only and workspace-write
  (GL-CON-7b), including any derived profile and its actual kernel behavior.
- LOW: determine whether Python `signal.alarm` requires `alarm` on x86_64. Add it only
  on demonstrated need through a separately reviewed change; it is absent here.
- LOW-C, proxy trust by label: addressed in U17c code, `run_network.RunNetworks._owned_id`,
  `_read_record`, `_read_back_problems`, and `_proxy_exec`, with
  `tests.test_golive_network` evidence. Reuse requires an owner-only host record, immutable
  container Id and complete hardened read-back. The `s20_low_c` activation gate remains;
  live proxy-read-back and effective seccomp enforcement are still open acceptance work.
- LOW, proxy profile recheck reading the source instead of its private copy: current
  `run_network.RunNetworks._ensure_proxy` creates a private copy and
  `_ensure_proxy_reviewed` checks BOTH `cr.profile_bytes(profile)` and
  `cr.profile_bytes(self.seccomp_profile)` before readiness. The source-only gap is
  already addressed in this base; no proxy code is changed by U20. Inspect omits effective
  seccomp identity (documented by U17c as U19 evidence); carry the actual enforcement and
  profile-identity proof into U21's live acceptance. Do not infer it from a label or file hash.
