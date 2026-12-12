# S26 go-live U21: live runs and switch-on (GL-LIVE-1/2, GL-CON-9) - build stage A (code and checklist, still switched OFF)
Branch feat/s26-golive-u21 from go-live (U0-U11, U13, U15-U17g, U19, U20 part 1 merged; U12, U14, U18 still in their decisions and
merge in later). U21 is the only unit that may open a gate, and only with reviewed live evidence (GL-ACT-1). Stage A opens NOTHING.
N01 through N40 refer to the cross-unit hand-off audit in the pre-activation checklist.

## Stage A
A1 HIGH (N20, verifier correction; same shape as the U2 -> U18 drop): LoginStore.bind_identity (login_store.py ~852) has NO
   production caller; only test fixtures bind. Without it every login stays unbound and GL-ID-1 can never admit a real run. Find the
   trusted completion of a CoCoLo login sign-in (container_launch.py login_store.start route, the sign-in container) and add the
   production step that, after a successful sign-in, observes the signed-in account from the TRUSTED side (the existing provider
   identity observation that yields account_fingerprint; never a file a child or the sign-in container can write) and calls
   bind_identity. A sign-in whose account cannot be observed binds nothing and says so plainly. Red first: a production-entry test
   (no direct bind_identity call in the test) that a completed sign-in leaves bound_identity == the observed fingerprint; a failed
   or unobservable observation leaves it unbound; a re-sign-in as another account replaces the binding only through this path.
   Cite the production call site (file:line) in STATUS.
A2 MEDIUM (N17): two U9 regressions use --fixture-turn, outside the accepted contained-provider grammar (both raise
   'unknown contained provider option'): tests.test_golive_profiles.RunnerWriteProfileTests.
   test_runner_write_profile_is_the_only_writable_route and tests.test_golive_profiles.SealedLaunchTests.
   test_a_sealed_launch_is_made_only_by_the_launch_module_and_consumed_once_by_start. Correct ONLY the fixture to the accepted
   grammar; keep both assertions and the production grammar validation unchanged; record old -> new and both named outcomes.
A3 (checklist): write docs/requirements/s26/U21-CHECKLIST.md, the pre-activation checklist. One row per received obligation, each
   with a stable ID (H-Nxx from the audit, or the D-number), source file:line, exact obligation, proof class (unit / native / live /
   owner-live / review), receiving unit and stage, and status (open / covered-by <unit stage> / done with evidence / disposition).
   Rows at least: N19 (U12 stage: ContainedTransport only inside Runner.run on an owner-store runner holding runner.lock, release
   waits or refuses; U21 re-checks as an entry condition, D1252); N10, N01, N03(f) (U19 stage F); N25 (U18 next stage); N20 and
   N17 (this stage); N06, N08, N12, N18 (native items: list the exact outstanding test IDs from handoffs.txt; status open until the
   primary's native result is recorded); N04, N05, N23 (primary dispositions: the item to FEATURES-0.5.0 with manual reconciliation
   kept for go-live; record as "disposition: 0.5.0"); U20's carried live items (native-ABI enforcement, filtered sockets incl.
   AF_VSOCK/AF_ALG refused, ordinary tool operation, the nested Codex sandbox outcome, Python alarm on x86_64, proxy reuse by label,
   proxy recheck reading the source path) from U20-SECCOMP.md; U17f's wrapped base64 at any offset; U17a's live boundary
   (STATUS-u17a.md 'Remaining live boundary'); every ACTIVATION_BLOCKERS gate with the evidence that closes it; GL-LIVE-1 and GL-LIVE-2
   steps; owner steps 2, 4, 5 of GO-LIVE-REQUIREMENTS.md. Then every audit note not listed above with its status from the audit.
Everything stays OFF (no gate opened, SETTINGS None, no container/runner enabled, no live call, no image, no sign-in, never touch the
owner's podman machine: COCOLO_SKIP_REAL_PODMAN=1). Run the modules you change plus tests.test_golive_activation,
tests.test_lifetime_cap_guard and the metadata checks.

## Design decision (D1325): reviews/040-s26-u21-wiring1-run-20261208-172720, worker NEEDS-LIVE-FACTS, verifier agrees with corrections
Removing the gates would NOT give an authenticated contained run: the trusted sign-in completion, the selected-login identity source,
the proxy transport (listener, TLS, refresh) and each provider's proxy-auth compatibility are missing or unproven. Provider facts
(identity source, persistence, auth scheme and headers, refresh, placeholder credential, TLS trust) need the owner's VM sign-ins and
a bounded live investigation (U21 stage 0, with GL-LIVE). Provider-INDEPENDENT pieces are built now, switched off, red first:

## Stage B (identity binding; branch feat/s26-golive-u21, this worktree)
B1 (verifier LOW-MEDIUM): LoginStore.bind_identity(provider, name, fingerprint) checks no writer and always unlinks the hold marker
   (login_store.py ~852-862), so any caller could clear a mismatch hold. Change it to require the selected login's ACTIVE writer
   lease (pass the Login / lease, verify it is the current writer of exactly that provider/name); a bind without it is refused and
   changes nothing. Red first: bind without the writer -> refused, marker kept; with a stale or other login's lease -> refused.
B2 (verifier MEDIUM, call site): sign-in completes in a TRUSTED VM-side controller (D-U0 logins section; STATUS-u17a live boundary),
   NOT in start_provider(login=True) (that container route takes no reservation, writes the legacy b'active' marker that needs owner
   reconciliation, has no network and persists nothing). Add the controller's completion step: while holding the selected writer
   (B1), it asks a trusted identity source for the signed-in account and binds through B1; an unobservable or failed observation
   binds nothing and says so plainly; a re-sign-in as another account replaces the binding only through this step; a crash between
   committing the credential and binding leaves the login unbound (never bound to a guess). The identity source is an interface with
   NO provider implementation yet (each provider's source is a live blocker): the production default returns "unobservable".
   Make start_provider(login=True) refuse plainly ("CoCoLo sign-in happens in the VM controller"), recording old -> new for any test.
   Red first through the controller's production entry with a fake trusted source (no direct bind_identity call in tests): success,
   unobservable, failure, re-sign-in, crash ordering, stale completion. Cite the production call site in STATUS-u21.md.
Run tests.test_golive_logins, tests.test_golive_identity, tests.test_golive_identity_markers, tests.test_container_launch (or the
launch module's tests you touch), tests.test_golive_activation, tests.test_lifetime_cap_guard, tests.test_golive_git_inventory
(regenerate review pins of changed runtime modules with the spawn inventory generator;
record old -> new) and the metadata checks.

## Stage C (proxy transport; branch feat/s26-golive-u21c, from this commit)
Build login_proxy.py's provider-independent transport around the existing LoginProxy seam, still unused by production launches:
C1 listener and lifecycle: a proxy process/acceptor owned by the trusted side, started and stopped with the run's network, readiness,
   recovery and cleanup ownership (no proxy, volume or network left; one owner, as U19's no-volume-network-proxy-left expects).
C2 connection-to-run binding: every accepted connection is attributed to exactly one admitted run (by the run's own network/peer,
   never by a header the workload sends); cross-run use, header impersonation and a connection after the run's retirement are refused.
C3 request policy: CONNECT only to the run's allowed provider hosts; an exact method/path allowlist as DATA per provider (left empty =
   refuse everything, since the real routes are a live fact); redirects not followed across hosts; admin/credential paths unreachable
   from the workload (U19's proxy-admin-unreachable).
C4 TLS: interception limited to provider hosts listed as data (empty by default); a CA whose private key is generated and kept only
   on the trusted side (never in any container mount or environment), its certificate distributed into the workload's trust store
   by the launch plan; upstream certificates verified against the system store (invalid upstream -> refused, never passed through).
C5 injection hook: where the trusted side would add the selected login's authorization to a request, call an interface with NO
   provider implementation (live blocker); the default injects nothing and refuses the request.
Red first for each: cross-run, header impersonation, unapproved host/method/path, cross-host redirect, invalid upstream certificate,
workload reaching admin/credential paths or the CA key, stale connection after retirement, leftovers after stop. Everything stays OFF
(no real podman: COCOLO_SKIP_REAL_PODMAN=1; tests use local sockets and generated test certificates only). Run tests.test_golive_logins
(proxy cases), the egress/proxy modules you touch, tests.test_golive_activation, tests.test_lifetime_cap_guard,
tests.test_golive_git_inventory (regen pins; record old -> new) and the metadata checks. Write STATUS-u21c.md.

## Stage C2 (after stage C decision 1 REJECT, D1330; reviews/040-s26-u21-stageC-run-20261208-175951, worker and verifier agree)
The openssl CA sink is accepted as is (both). One MEDIUM blocks:
C2-1 MEDIUM: ProxyTransport.forward holds _mutex for the whole upstream TLS connect, send and response read (login_proxy.py
   ~438-451, via LoginProxy.forward and VerifiedUpstream), and stop() needs the same mutex before it can mark itself inactive or close
   any socket (~496-509): retirement waits behind upstream I/O, ready stays True, and the join bound is not reached. Fix: retirement
   must be able to cancel in-flight upstream I/O WITHOUT taking the request mutex (mark inactive and close/shut down the upstream and
   client sockets from stop; forward checks the state under a short lock only), and every forward has a total deadline (connect +
   send + read). Red first: a concurrent stop while an upstream response is being read finishes within its bound, leaves nothing
   behind, ready False immediately, and the forward returns a refusal (never a partial response).
C2-2 LOWs (each smallest): STATUS-u21c.md brought up to date with what was natively run; launch_plan without workload_roots (refuse
   or document the intended input); the outbound connection made under the default (refusing) credential hook (make no upstream
   connection when injection refuses, if that is the current behaviour, add the test); name tests.test_golive_network in the native
   list if it covers the proxy network.
Run tests.test_golive_proxy_transport, tests.test_golive_logins, tests.test_golive_activation, tests.test_lifetime_cap_guard,
tests.test_golive_git_inventory (regen pins; record old -> new), tests.test_s1_launch_inventory and the metadata checks.

## Stage C3 (acceptance corrections after the stage C2 check, D1335; both fix rounds are used)
Review: reviews/040-s26-u21-stageC2-run-20261208-182029 (worker and verifier REJECT). Fixed and confirmed: forward no longer holds
the lifecycle lock during upstream I/O; no partial or late response; no injection after cancellation; LOW items done. Open:
C3-1 MEDIUM: stop cannot cancel the CONNECT phase (DNS lookup, TCP connect, TLS handshake; login_proxy.py ~255-268, 295-301,
   624-628), so stop returns False and keeps custody instead of retiring. Fix: publish a cancellable socket BEFORE connect and the
   handshake (stop shuts it down and closes it); resolve the name with its own short bound (or from the trusted policy's addresses)
   so a slow lookup cannot hold retirement; every phase counts against the one total forward deadline.
C3-2 MEDIUM: two concurrent closers: stop can return True before the upstream socket is physically closed (~290-301, 624-641).
   Fix: a close in progress stays recorded until the physical close finishes, and stop waits (bounded) for it before reporting
   retired.
C3-3 MEDIUM: stop blocks for the whole of start's certificate and network setup (~455-482, 612). Fix: retirement is published
   without the lifecycle lock; start checks it between steps and does its I/O (openssl, binds) outside the lock; stop during start
   ends within its bound and start then refuses and cleans up.
C3-4 LOW: STATUS-u21c.md matches the latest native record (the primary ran the socket tests natively: all pass except the expected
   version digest).
Red first for C3-1..C3-3 (stop during a blocked connect, during a blocked handshake, two concurrent stops, stop during start), each
finishing within its bound with nothing left open. Same run list and pin/catalogue rules as stage C2.

## Stage C4 (acceptance corrections after the independent decision, D1338)
Decision: reviews/040-s26-u21-stageC-decision-run-20261208-184452 (worker and verifier REJECT; both reproduced it). The three C3
liveness corrections are confirmed. Open:
C4-1 MEDIUM (recovery/start race): start publishes _starting and releases the lifecycle mutex before acquiring ownership
   (login_proxy.py ~553-562); recover ignores _starting, can take and release ownership, set _retired=True and return True
   (~763-776); the admitted start then checks only _retirement and activates (~508-510, 584-603): recovered=True followed by a live
   proxy. Fix: under the lifecycle mutex, recover refuses (returns False, nothing touched) while a start is admitted or an owner is
   present; start checks _retired as well as _retirement at each step and refuses after a terminal recovery. Regression: the exact
   interleaving (start paused after _starting, recover, resume start) never ends with recovered=True and ready=True.
C4-2 MEDIUM (failed close is final): an exception in the upstream closer exits without setting completion or resetting _closing
   (~348-369), so later closes never retry, cleanup never completes, replacement requests are refused and stop cannot reach the
   network/TLS/ownership cleanup (~421-424, 645-646, 740-758). Fix: a failed close stays retryable; the raw socket close is attempted
   even when the TLS/connection close fails; completion reflects the real outcome. Regression: one transient connection.close
   OSError, then a retry closes both and stop completes.
C4-3 LOW: STATUS-u21c.md reconciled with the native record (the primary runs natively; keep the version-digest failure).
The primary will also run tests.test_run_network and tests.test_s14g_hold_queries natively (named in STATUS).
Same run list, pins and catalogue rules as stage C3.
