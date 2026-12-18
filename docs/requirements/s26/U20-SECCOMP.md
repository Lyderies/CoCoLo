# U20 part 1: apply the Choice 6 seccomp security review (GL-CON-7a, blocker 5; D1294)
Review: reviews/040-s26-u20-seccomp1-run-20261208-113741 in the control project (worker + verifier: APPROVE-WITH-CHANGES) of the bundled
profile packages/codex-agents/native-package/.codex/orchestration/codex_agents/child-seccomp.json at sha256 22047ee9...0346 (go-live
e08af2266). It does NOT approve changed bytes in advance: after these exact edits a short re-check reviews the new digest.
Rules: red first (assertion FAILURE), no assertion weakened, everything stays SWITCHED OFF (the choice6_seccomp_review gate stays in
ACTIVATION_BLOCKERS; U21 closes it), nothing run against real containers (COCOLO_SKIP_REAL_PODMAN=1).
S1 MEDIUM (exact edit): remove "socket" and "socketpair" from the unconditional allow rule. Add separate SCMP_ACT_ALLOW rules:
   socket with args [{index 0, value 1, op SCMP_CMP_EQ}] (AF_UNIX); socket with arg0 EQ 2 (AF_INET); socket with arg0 EQ 10 (AF_INET6);
   socket with arg0 EQ 16 (AF_NETLINK) AND arg2 EQ 0 (NETLINK_ROUTE); socketpair with arg0 EQ 1 (AF_UNIX). Every other domain/protocol
   gets the existing EPERM default. Keep EPERM default, the clone MASKED_EQ rule, clone3 ENOSYS and all other names.
S2 LOW (exact edit): remove "sync" from the unconditional allow rule (fsync, fdatasync, msync, sync_file_range stay).
S3: recompute the file sha256 and update BUNDLED_SECCOMP_SHA256 in container_runtime.py in the same change; every test that pins the
   digest follows the constant (no second hard-coded copy left stale).
S4 tests (static, profile-level; no real kernel): (a) socket and socketpair are not in any unconditional (no-args) allow rule; (b) the
   exact five filtered rules exist and nothing else allows socket/socketpair; (c) AF_ALG 38, AF_VSOCK 40, AF_PACKET 17, AF_NETLINK with
   another protocol, and socketpair AF_INET are NOT allowed by any rule (evaluate the profile's rules with a small matcher in the test);
   (d) sync absent, fsync/fdatasync present; (e) the existing signalfd, clone-mask and clone3 tests still pass; (f) the profile file hash
   equals BUNDLED_SECCOMP_SHA256.
S5 record: docs/requirements/s26/REVIEW-choice6-seccomp.md: the review's findings, the decision, the old and NEW digest, the exact
   edits, and the items carried to U21's live probe (native-ABI enforcement and unsupported-ABI denial; ordinary CLI/git/Python/init/
   proxy operation; filtered socket behaviour: AF_VSOCK and AF_ALG refused in the container; the concrete nested-Codex sandbox outcome;
   LOW: whether Python's signal.alarm needs 'alarm' on x86_64 - add only on demonstrated need; LOW: proxy reuse trusted by label (S20
   LOW-C) and the proxy recheck reading the source path rather than its private copy - name where each is handled or open).
Run tests.test_s20_security, tests.test_s20_image, tests.test_container_runtime, tests.test_container_runtime_2,
tests.test_container_runtime_3, tests.test_container_machine_wiring and the metadata checks. 30-call limit.
