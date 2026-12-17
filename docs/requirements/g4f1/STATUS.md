# G4 F1 round 1: GL-ID-5 / BLK-9 production-transition evidence

Base `731b59aabe8e4608e44fc329d55dedd4838b6f2b`, branch `fix/113-f1`,
2026-12-17. COCOLO-EXCEPTION builder; runner remains OFF. No commits.
This supersedes the earlier STATUS claim that all branches were already proved.
The round changes tests and their catalogue only; no product change or release
gap was found. Primary native run at 79a326ecf: 190 + 9 OK. Confirmation 235122: Claude and Codex ready-with-corrections (LOWs only): ACCEPTED (D1875).

## Transition coverage and assertion mapping

All names below are in `tests.test_golive_identity.DeniedClaimReleaseTests`.
The existing direct denial test is kept; its admission and writer assertions
are unchanged. The fencing branch already used `_advance`; it is now a separate
method and also reaches fencing through a failed claim reply. No test calls
`_fail` directly or assigns `run.denied`. See [assertions.md](assertions.md)
for old -> new setup/assertion mapping; no assertions were weakened.

| Branch | Test and production route |
| --- | --- |
| Direct denial | `test_denied_claim_without_dispatch_releases_the_login_reservation`: claiming -> closing, account denies; admission absent and OS writer free. |
| Fencing denial | `test_fencing_denied_claim_releases_the_login_reservation`: invalid claim reply -> production `_fail` -> `_fence` -> fencing; account fence says denied -> settling; admission absent and OS writer free. |
| Failed closure | `test_failed_denial_settlement_releases_a_remaining_login_reservation`: claiming -> closing -> settling; history snapshot says failed -> production `_fail`; run failed, admission absent and OS writer free. |
| Undecided retention | `test_undecided_claim_keeps_the_login_reservation_after_claim_failure`: invalid claim reply -> production `_fail` -> fencing; an unanswered fence stays pending; admission present and OS writer busy after each step. |

Failure cleanup normally repeats an already completed direct/fencing release.
To prove that cleanup independently, only the initial direct-denial release is
mocked without a side effect, modeling a residual reservation; the test verifies
it was called and the writer is still held. The real denial sets `denied` and
enters closing. The mock is removed before closing/settling/failure run. Thus the
failure mutation cannot be masked by an earlier release. This is controlled fault
injection, not evidence of a naturally occurring incomplete release. Account
results, request construction and the persistence lane are fixture doubles;
launcher admission removal and login OS writer locking are real. These tests
prove host transition behavior, not live account/engine behavior.

## Independent release mutations (red -> restored green)

Each mutation replaced only its named release with `pass`, ran the identity
module plus lifetime-cap/activation guards through `tools/run-tests.sh`, and
restored the complete source in `finally` before the next mutation. All three
matching failures were assertion failures, not fixture/setup errors.

- **direct**: `packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_driver.py:2528` removed;
  `test_denied_claim_without_dispatch_releases_the_login_reservation` red at
  `packages/codex-agents/tests/test_golive_identity.py:862`:
  `self.assertNotIn(HANDLE, self.launcher._admissions)` failed with
  `AssertionError: <fixture HANDLE> unexpectedly found in <admissions>`.
  Wrapper exit 1; matching failure confirmed.
  Mutated SHA-256 `b9f8fa8ac9b3cb878c371a63f0946ee5a1b0fa8f6df92073d5810f5238f3ed8c`.
  Restored SHA-256 `b12c3f28af0b0e7f99fae63c37d59bdb761b283a4692b33d732c2122120dc2d7`.
- **fencing**: `packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_driver.py:2561` removed;
  `test_fencing_denied_claim_releases_the_login_reservation` red at
  `packages/codex-agents/tests/test_golive_identity.py:879`:
  `self.assertNotIn(HANDLE, self.launcher._admissions)` failed with
  `AssertionError: <fixture HANDLE> unexpectedly found in <admissions>`.
  Wrapper exit 1; matching failure confirmed.
  Mutated SHA-256 `cbc354a6db870519b667b21d2f1f6be54bf6eb56b2335bf1e4c60786d0086eb3`.
  Restored SHA-256 `b12c3f28af0b0e7f99fae63c37d59bdb761b283a4692b33d732c2122120dc2d7`.
- **failure**: `packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_driver.py:1260` removed;
  `test_failed_denial_settlement_releases_a_remaining_login_reservation` red at
  `packages/codex-agents/tests/test_golive_identity.py:900`:
  `self.assertNotIn(HANDLE, self.launcher._admissions)` failed with
  `AssertionError: <fixture HANDLE> unexpectedly found in <admissions>`.
  Wrapper exit 1; matching failure confirmed.
  Mutated SHA-256 `811d21005f85ceada14693997bc54b6fa30cd84535940bc8143422357c4c7967`.
  Restored SHA-256 `b12c3f28af0b0e7f99fae63c37d59bdb761b283a4692b33d732c2122120dc2d7`.

The original SHA-256 for all three was
`b12c3f28af0b0e7f99fae63c37d59bdb761b283a4692b33d732c2122120dc2d7`;
every restored digest matched it byte-for-byte. Direct mutation also fails the
failure test's assertion that its earlier release was called; fencing and
failure mutations affect only their corresponding identity tests. All mutation
runs additionally reproduce the sandbox activation boot-identity failure.

## Checks

All named runs used the control repository's `tools/run-tests.sh`, this worktree,
`fix/113-f1`, and `COCOLO_SKIP_REAL_PODMAN=1` (set by the wrapper). Every codex
wrapper run included the lifetime-cap and activation guards. No run remains active.

- Baseline after the test changes: 62 tests, 12.073 s maximum lane time;
  identity 37/37 and lifetime cap 7/7 pass; activation 17/18 pass.
- Direct mutation: 62 tests, 14.921 s; matching direct admission assertion red,
  plus the failure-test initial-release-call assertion and activation failure.
- Fencing mutation: 62 tests, 13.026 s; only matching fencing assertion and
  activation failure red.
- Failure cleanup mutation: 62 tests, 12.728 s; only matching failure-cleanup
  assertion and activation failure red.
- Restored required run: `tests.test_project_driver`, `tests.test_golive_identity`,
  `tests.test_lifetime_cap_guard`, `tests.test_golive_activation`,
  `tests.test_review_verdict_required`: 190 tests, 93.801 s maximum lane time.
  Identity 37/37, review verdict 11/11 (combined lane 33.064 s), and lifetime cap
  7/7 (1.173 s) pass. Driver 3/117 pass, 114 setup assertion failures report
  `CollectorError('collector endpoint could not be created')`; activation
  17/18 pass (9.519 s), failure at `test_golive_activation.py:747` asserts
  `custody['boot']` is not None. These reproduce the previously documented
  sandbox constraints; the required run is FAILED, not a native pass.
- Changed-module metadata run: `COCOLO_SKIP_REAL_PODMAN=1
  ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py
  --module codex:tests.test_golive_identity`: exit 0, elapsed 14.3 s,
  job seconds 14.209, `"metadata_errors": []`, `"failed_units": []`.
- Root wrapper: `test_generate_test_metadata` + `tests.test_s1_launch_metadata`:
  9/9 pass, 21.856 s maximum lane time, `"metadata_errors": []`.
  Review-verdict module also printed `"metadata_errors": []`.
- Catalogue regenerated twice, byte-identical SHA-256
  `a7da99f77b9173fbde284f3653cbc17bd321a376af0a7c79da94ceb7ee8ac10d`.
  Only the three new GL-ID-5 methods were added; existing module registration,
  layers/stages/timings and requirement IDs did not change.
- Repository-wide pinned `ruff check .`: passed. `git diff --check`: passed.

The first catalogue attempt used system Python and failed discovery because
`hypothesis` was absent; rerunning with the required read-only test venv succeeded.
No dependencies were installed.

## Review excerpts (exact current source with line numbers)

These include the missing fencing continuation, all of `_fail`, closing and
settling handling, and the owner-step exception handler around `_advance`.
The exception handler maps raised closure/settlement errors to `_fail`; the
failed-closure regression specifically exercises the explicit failed-settlement
branch at 2545-2547, not that exception branch.

### Failure cleanup and fencing

`packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_driver.py:1245` (through line 1303):

```python
1245:     def _fail(self, run, reason):
1246:         """Stop a run; one that can provably never launch then closes by itself.
1247: 
1248:         A run that took no lease held only its preparation, given back here. A
1249:         run with an armed lease and no admitted claim asks the account to fence
1250:         its claim request (`fencing`): whatever happened to the claim, the
1251:         account either returns the receipt it holds or makes sure it can never
1252:         be admitted, and only its closure frees the lease. A lease that was never
1253:         armed (no claim possible) is released through the history (`withdrawing`).
1254:         A run whose claim was admitted keeps everything. If closing itself fails,
1255:         the run keeps its first reason and everything not proven free; its
1256:         preparation is given back only when no claim of it can ever be admitted.
1257:         """
1258:         if self._containers is not None and (not run.claim_sent or run.denied):
1259:             # GL-ID-5: a denied claim can never dispatch either: its login reservation goes now, not at close.
1260:             self._containers.release_admission(run.key[0])
1261:         if run.state in _CLOSING:
1262:             run.state = 'failed'
1263:             if not run.claim_sent or run.denied:
1264:                 self._give_back(run)
1265:             else:
1266:                 self._fence_later(run)  # Its claim may still be admitted: only the account can say.
1267:             return
1268:         run.state, run.reason = 'failed', reason
1269:         if (not run.claim_sent and run.receipt is None and run.binding is None and run.reporting is not None
1270:                 and run.reporting.state in {'done', 'queued'}):
1271:             # S1-R6: the host open is recorded just before the claim is sent, so this run (most likely)
1272:             # never had one; the store checks its own open rows (R6-10). Reporting only: the closing
1273:             # below is unchanged.
1274:             self._report('failed_before_open', run.key[0], run.key[1],
1275:                          reason if reason in FAILED_BEFORE_OPEN_REASONS else 'run_failed',
1276:                          after=run.reporting)  # sent once its registration commits (round-4 verifier)
1277:         if run.persistence is None:
1278:             self._give_back(run)
1279:             run.closed = run.prepared is None and run.lease is None
1280:         elif run.receipt is not None or run.binding is not None:
1281:             return  # Admitted: local custody stays with what the account holds.
1282:         elif run.claim_sent:
1283:             self._fence(run)
1284:         else:
1285:             run.state = 'withdrawing'
1286: 
1287:     def _fence(self, run):
1288:         """The account settles the claim request for good; retried while it is unreachable."""
1289:         try:
1290:             fence = FenceClaimInput(run.key[0], run.identity_digest, run.claim_request_id,
1291:                                     self._runtime.persistence.lease(run.persistence).lease_digest)
1292:         except Exception:
1293:             run.state = 'failed'
1294:             if run.claim_sent and not run.denied:
1295:                 self._fence_later(run)  # Nothing to fence it with yet: it keeps what it holds.
1296:             else:
1297:                 self._give_back(run)  # No claim of it was ever sent, so none can be admitted.
1298:             return
1299:         self._account_call(run, 'project', 'fence_claim', fence, request_id='fence-' + self._id(run),
1300:                            custody=self._custody(run, storage=run.evidence))
1301:         run.retry_until = math.inf  # Nothing is freed without the account's answer.
1302:         run.state = 'fencing'
1303: 
```

### Owner step and exception handling

`packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_driver.py:2111` (through line 2160):

```python
2111:     def step(self):
2112:         if self._closed:
2113:             return
2114:         try:
2115:             self._step_usage()
2116:         except Exception:
2117:             pass  # A4D-4: usage recovery never stops this step's sweep, settlement and fences
2118:         self._release_identity_registers()
2119:         if self._memory is not None:
2120:             self._release_registers()
2121:             if self._memory_start.state == 'failed':
2122:                 try:
2123:                     self._memory_start = self._runtime.persistence.memory_hold(
2124:                         'recover', self._journal.directory, self._journal.instance)
2125:                 except HistoryError:
2126:                     pass
2127:             self._memory.step()
2128:         self._read_intake()
2129:         self._retire_given_back()
2130:         self._step_removals()
2131:         self._forget_retired()
2132:         self._sweep_lost()
2133:         self._settle_own_ended()
2134:         self._settle_dispatch_failed()
2135:         self._fence_earlier()
2136:         self._expire_results()
2137:         self._send_reports()
2138:         self._withdraw_opens()
2139:         for run in list(self._runs.values()):
2140:             try:
2141:                 self._advance(run)
2142:                 self._retire_unclaimed(run)
2143:             except Exception:
2144:                 if run.state != 'failed':
2145:                     self._fail(run, 'run_failed')
2146:             if run.waiters and (run.state in _AFTER or run.state == 'failed'):
2147:                 for connection, _ in run.waiters:
2148:                     self._reply(connection, self._view(run))
2149:                 run.waiters = []
2150:             if run.state == 'released' and not run.waiters:
2151:                 if self._memory is None:
2152:                     del self._runs[run.key]
2153:                 else:
2154:                     self._memory.drop(run)
2155:             else:
2156:                 now = self._clock()
2157:                 for connection, deadline in [w for w in run.waiters if now >= w[1]]:
2158:                     self._reply(connection, self._view(run))
2159:                 run.waiters = [w for w in run.waiters if now < w[1]]
2160: 
```

### Direct denial, closing/settling, fencing continuation

`packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_driver.py:2513` (through line 2564):

```python
2513:                                request_id=run.claim_request_id, custody=self._custody(run, storage=run.evidence))
2514:             run.state = 'claiming'
2515:         elif run.state == 'claiming':
2516:             receipt = self._result(run)
2517:             if receipt is None:
2518:                 return
2519:             if receipt.get('state') != 'claimed':
2520:                 reason = receipt.get('reason_code')
2521:                 if receipt.get('state') != 'denied' or reason not in CLAIM_DENIAL_CODES:
2522:                     self._fail(run, 'run_failed')
2523:                     return
2524:                 # The account refused it for good: it fences the run against any later
2525:                 # claim and returns the closure that lets the history expire the lease.
2526:                 run.reason, run.denied = reason, True
2527:                 if self._containers is not None:
2528:                     self._containers.release_admission(run.key[0])  # GL-ID-5: it can never dispatch now
2529:                 self._account_call(run, 'project', 'close_denied_attempt',
2530:                     CloseDeniedInput(run.key[0], run.identity_digest, run.claim_request_id, receipt['receipt_digest'],
2531:                                      lane.lease(run.persistence).lease_digest),
2532:                     request_id='close-' + self._id(run), custody=self._custody(run, storage=run.evidence))
2533:                 run.state = 'closing'
2534:                 return
2535:             self._bind_claim(run, receipt)
2536:         elif run.state == 'closing':
2537:             closure = self._result(run)
2538:             if closure is not None:
2539:                 lane.settle_denial(run.persistence, canonical_json(closure))
2540:                 run.state = 'settling'
2541:         elif run.state == 'settling':
2542:             state = lane.snapshot(run.persistence)['state']
2543:             if state == 'denial_settling':
2544:                 return
2545:             if state != 'denied':
2546:                 self._fail(run, run.reason)
2547:                 return
2548:             self._close(run)
2549:         elif run.state == 'fencing':
2550:             reply = self._result(run)
2551:             if reply is None:
2552:                 return
2553:             if reply['receipt']['state'] == 'claimed':
2554:                 # Admitted after all (its reply was lost): it never launched and still holds its
2555:                 # lease and preparation, so it goes on exactly as if that reply had arrived. Its
2556:                 # dispatch is still waiting, and its capacity is then released the normal way.
2557:                 self._bind_claim(run, reply['receipt'])
2558:                 return
2559:             run.denied = True
2560:             if self._containers is not None:
2561:                 self._containers.release_admission(run.key[0])  # GL-ID-5: fenced as denied, it can never dispatch
2562:             lane.settle_denial(run.persistence, canonical_json(reply['closure']))
2563:             run.state = 'settling'
2564:         elif run.state == 'withdrawing':
```

### ContainedCase, writer_free, driver, register and run_in fixtures

`packages/codex-agents/tests/test_golive_identity.py:57` (through line 156):

```python
57: class ContainedCase(unittest.TestCase):
58:     """The S26 dispatch fixture (injected engines; the shipped gates are closed only inside it)."""
59: 
60:     def setUp(self):
61:         fixture = fake_launcher(self, trusted_tls=getattr(self, 'trusted_tls', False))
62:         state = fixture.runtime.state_root
63:         for directory in (state, state / 'projects', state / 'projects' / PROJECT):
64:             directory.mkdir(mode=0o700, exist_ok=True)
65:         self.journal = LaunchJournal(state / 'projects' / PROJECT / 'launches')
66:         self.addCleanup(self.journal.release)
67:         config = replace(fixture.config, login_names=(('codex', 'reader'), ('claude', 'reader')),
68:                          workspace_base=str(Path(self.workspace).parent))
69:         self.enterContext(mock.patch.object(container_launch, 'SETTINGS', config))
70:         self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
71:         self.enterContext(mock.patch.object(container_launch, 'machine_for', return_value=None))
72:         self.launcher = container_launch.launcher_for(PROJECT, self.journal, runtime_options={
73:             'runner': self.podman, 'host_files': self.host, 'monotonic': self.clock.monotonic,
74:             'sleep': self.clock.sleep, 'platform': 'linux'})
75:         self.addCleanup(self.launcher.close)
76:         self.netpod = FakeNetPodman()
77:         records = Path(self.workspace).parent / 'records'
78:         records.mkdir(mode=0o700)
79:         self.networks = run_network.RunNetworks(self.launcher.runtime.project_id, str(records),
80:             self.launcher.config.image, runner=self.netpod, state_root=str(self.launcher.runtime.state_root))
81:         self.launcher.networks_for = lambda runtime: self.networks
82:         self.state = self.launcher.runtime.state_root
83:         self.store = LoginStore(self.state)
84:         self.token = write_intent(self.launcher)
85:         self.bridge_id = 'brg_' + self.token[4:]
86:         self.journal.admitted(self.token, self.bridge_id, deadline_ms())
87:         original = type(self.podman).__call__
88: 
89:         def call(runner, args, timeout):
90:             if list(args[:2]) == ['network', 'inspect']:
91:                 return self.netpod(args, timeout)
92:             return original(runner, args, timeout)
93:         self.enterContext(mock.patch.object(type(self.podman), '__call__', call))
94: 
95:         self.enterContext(mock.patch.object(login_proxy, 'ListenerProcess', FakeListenerProcess))
96:         inspect = type(self.podman).inspect_json
97:         def inspected(engine, container):
98:             info = inspect(engine, container)
99:             for name, row in info['NetworkSettings']['Networks'].items():
100:                 network = self.netpod.networks.get(name)
101:                 if network is not None:
102:                     row['IPAddress'] = network['subnets'][0]['subnet'].rsplit('.', 1)[0] + '.3'
103:             return info
104:         self.enterContext(mock.patch.object(type(self.podman), 'inspect_json', inspected))
105: 
106:     def bind_identity(self, provider, name, fingerprint, *, selected=None):
107:         from tests.login_identity_support import fixture_bind_identity
108:         # Identity-change fault injection must use the actual admitted/run writer, never bypass custody.
109:         selections = [a.selected for a in self.launcher._admissions.values()]
110:         selections += [row[1] for row in self.launcher._bound.values()]
111:         selected = selected or next((s for s in selections if (s.provider, s.name) == (provider, name)
112:                          and s.writer.active), None)
113:         fixture_bind_identity(self.store, provider, name, fingerprint, selected=selected)
114: 
115:     def writer_free(self, provider='codex', name='reader'):
116:         """True when the login's OS writer lock can be taken now (and gives it straight back)."""
117:         try:
118:             selected = self.store.reserve(provider, name)
119:         except LoginBusy:
120:             return False
121:         selected.writer.finish(gone=True)
122:         return True
123: 
124:     def driver(self):
125:         driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
126:         driver._containers, driver._runs = self.launcher, {}
127:         driver._dispatch = SimpleNamespace(_jobs={})
128:         driver._scope = object()
129:         driver._clock = time.monotonic
130:         return driver
131: 
132:     def register(self, driver, handle=HANDLE):
133:         prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
134:         values = dict.fromkeys(project_driver._REGISTER_FIELDS)
135:         values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
136:         with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
137:                 mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
138:                 mock.patch.object(driver, '_submit_registration') as submit:
139:             driver._register((handle, 1), 'digest', values, 'codex-host-v1',
140:                              account_identity={'codex': {'identity_available': True, 'account_fingerprint': ADMITTED}})
141:         return submit
142: 
143:     def run_in(self, driver, state, handle=HANDLE):
144:         """A registered run of `driver` in `state`, holding its login admission (as `_register` leaves it)."""
145:         prospective = SimpleNamespace(route={'provider': 'codex'}, orchestration_handle='orchestration-1',
146:                                       assignment={'assignment_id': 'assignment-1'}, task={})
147:         run = project_driver._Run((handle, 1), SimpleNamespace(project_id=PROJECT, as_data=lambda: {}),
148:                                   'codex-host-v1', prospective, 'run-1', 'digest', state=state)
149:         run.prepared_inputs = SimpleNamespace(client_identity=CLIENT, workspace=None, worker=None)
150:         driver._runs[run.key] = run
151:         driver._runtime = SimpleNamespace(persistence=mock.Mock())
152:         driver._preparation = mock.Mock()
153:         driver._usage_cancelled = lambda key: False
154:         driver._account_call = mock.Mock()
155:         return run
156: 
```

### Underlying fake_launcher fixture

`packages/codex-agents/tests/test_container_launch_journal.py:165` (through line 211):

```python
165: def fake_launcher(test, *, journal=None, attach=None, grace_seconds=1, trusted_tls=False):
166:     """A launcher over the fake podman, with its journal, podman and clock on the test."""
167:     from tests.helper_pins import pin_helpers
168:     pin_helpers(test)
169:     root = private_folder(test)
170:     # The fake host has its own trusted scratch base. Keep protected_roots and
171:     # effective-mount validation real, including in a clean sandbox environment.
172:     from codex_agents import host_paths
173:     test.enterContext(mock.patch.object(host_paths, 'host_scratch_base', return_value=root))
174:     test.workspace = os.path.join(root, 'workspace')
175:     os.mkdir(test.workspace)
176:     test.seccomp = os.path.join(root, 'seccomp.json')
177:     Path(test.seccomp).write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())
178:     test.host = FakeHostFiles()
179:     test.podman = TimeoutPodman(test.host)
180:     trusted_network_doubles(test, test.podman, trusted_tls=trusted_tls)
181:     test.clock = FakeClock()
182:     test.fake_recipe = {'output_image': 'python@sha256:' + 'a' * 64,
183:                         'environment': {'PATH': '/usr/bin:/bin'}}
184:     review = mock.patch.object(cr, 'reviewed_recipe', return_value=test.fake_recipe)
185:     review.start()
186:     test.addCleanup(review.stop)
187:     runtime = cr.ContainerRuntime(CONTAINER_PROJECT, runner=test.podman, host_files=test.host, platform='linux',
188:                                   workspace_base=root, state_root=Path(getattr(test, 'root', root)) / 'state',
189:                                   monotonic=test.clock.monotonic, sleep=test.clock.sleep)
190:     if journal is None:
191:         journal = LaunchJournal(Path(root) / 'launches')
192:         test.addCleanup(journal.release)
193:     test.journal = journal
194:     config = container_launch.ContainerLaunchConfig(image='python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', seccomp_profile=test.seccomp,
195:                                                     grace_seconds=grace_seconds,
196:                                                     login_names=(('codex', 'reader'), ('claude', 'reader')))
197:     launcher = container_launch.ContainerLauncher(runtime, journal, config, attach=attach)
198:     start_runner = launcher.start_runner
199:     def host_start_runner(*args, **kwargs):
200:         from codex_agents.git_admission import admission_authority
201:         with admission_authority(runtime.state_root):
202:             return start_runner(*args, **kwargs)
203:     launcher.start_runner = host_start_runner
204:     return launcher
205: 
206: 
207: def write_intent(launcher, **changes):
208:     values = dict(run_handle=HANDLE, attempt=1, host_client='codex-host-v1', lease=lease_dict(),
209:                   identity_digest=IDENTITY, claim_request_id=CLAIM, storage_evidence=EVIDENCE, workspace=None)
210:     values.update(changes)
211:     return launcher.intent(**values)
```

### Driver claim fixture and four transition regressions

`packages/codex-agents/tests/test_golive_identity.py:834` (through line 924):

```python
834: class DeniedClaimReleaseTests(ContainedCase):
835:     __why_not_scenario__ = 'The actual run-driver steps over a fake account and the real launcher admission.'
836: 
837:     def claim_sent(self):
838:         self.bind_identity('codex', 'reader', ADMITTED)
839:         driver = self.driver()
840:         driver._custody = mock.Mock(return_value='{}')  # the account calls are mocked
841:         self.register(driver)
842:         self.launcher.bind_observation(HANDLE, ADMITTED)
843:         run = self.run_in(driver, 'claiming')
844:         run.claim_sent, run.claim_request_id, run.identity_digest = True, 'claim-1', 'e' * 64
845:         run.persistence = 'persistence'
846:         self.assertFalse(self.writer_free())
847:         return driver, run
848: 
849:     def deny_claim(self, driver, run):
850:         reason = sorted(project_driver.CLAIM_DENIAL_CODES)[0]
851:         with mock.patch.object(driver, '_result', return_value={'state': 'denied', 'reason_code': reason,
852:                                                                   'receipt_digest': 'f' * 64}), \
853:                 mock.patch.object(project_driver, 'CloseDeniedInput'):
854:             driver._advance(run)
855:         self.assertEqual('closing', run.state)
856:         self.assertTrue(run.denied)
857: 
858:     @requirements('GL-ID-5')
859:     def test_denied_claim_without_dispatch_releases_the_login_reservation(self):
860:         driver, run = self.claim_sent()
861:         self.deny_claim(driver, run)
862:         self.assertNotIn(HANDLE, self.launcher._admissions)
863:         self.assertTrue(self.writer_free())
864: 
865:     @requirements('GL-ID-5')
866:     def test_fencing_denied_claim_releases_the_login_reservation(self):
867:         driver, run = self.claim_sent()
868:         # A lost/invalid claim reply takes the production failure -> fence transition.
869:         with mock.patch.object(driver, '_result', return_value={'state': 'unknown'}), \
870:                 mock.patch.object(project_driver, 'FenceClaimInput'):
871:             driver._advance(run)
872:         self.assertEqual('fencing', run.state)
873:         self.assertFalse(run.denied)
874:         self.assertIn(HANDLE, self.launcher._admissions)
875:         with mock.patch.object(driver, '_result', return_value={'receipt': {'state': 'denied'}, 'closure': {}}):
876:             driver._advance(run)
877:         self.assertEqual('settling', run.state)
878:         self.assertTrue(run.denied)
879:         self.assertNotIn(HANDLE, self.launcher._admissions)
880:         self.assertTrue(self.writer_free())
881: 
882:     @requirements('GL-ID-5')
883:     def test_failed_denial_settlement_releases_a_remaining_login_reservation(self):
884:         driver, run = self.claim_sent()
885:         # Model an incomplete earlier release so that _fail's independent cleanup
886:         # cannot be masked by the direct-denial release. The real claim transition
887:         # still establishes run.denied and enters closing; no flag is assigned here.
888:         with mock.patch.object(self.launcher, 'release_admission') as earlier_release:
889:             self.deny_claim(driver, run)
890:         earlier_release.assert_called_once_with(HANDLE)
891:         self.assertIn(HANDLE, self.launcher._admissions)
892:         self.assertFalse(self.writer_free())
893:         with mock.patch.object(driver, '_result', return_value={'closure': 'denied'}):
894:             driver._advance(run)
895:         self.assertEqual('settling', run.state)
896:         driver._runtime.persistence.snapshot.return_value = {'state': 'failed'}
897:         driver._advance(run)  # settling -> _fail, using the real failure caller
898:         self.assertEqual('failed', run.state)
899:         self.assertTrue(run.denied)
900:         self.assertNotIn(HANDLE, self.launcher._admissions)
901:         self.assertTrue(self.writer_free())
902: 
903:     @requirements('GL-ID-5')
904:     def test_undecided_claim_keeps_the_login_reservation_after_claim_failure(self):
905:         driver, run = self.claim_sent()
906:         with mock.patch.object(driver, '_result', return_value={'state': 'unknown'}), \
907:                 mock.patch.object(project_driver, 'FenceClaimInput'):
908:             driver._advance(run)
909:         self.assertEqual('fencing', run.state)
910:         self.assertFalse(run.denied)
911:         # The failed claim has not established denial; an unanswered fence
912:         # leaves the account free to admit it, so both steps retain the writer.
913:         self.assertIn(HANDLE, self.launcher._admissions)
914:         self.assertFalse(self.writer_free())
915:         with mock.patch.object(driver, '_result', return_value=None):
916:             driver._advance(run)
917:         self.assertEqual('fencing', run.state)
918:         self.assertFalse(run.denied)
919:         self.assertIn(HANDLE, self.launcher._admissions)
920:         self.assertFalse(self.writer_free())
921: 
922: 
923: if __name__ == '__main__':
924:     unittest.main()
```

## Retained evidence and primary follow-up

Private raw logs: `/private/tmp/g4f1-fix1-baseline.log`,
`/private/tmp/g4f1-fix1-mutation-{direct,fencing,failure}.log`,
`/private/tmp/g4f1-fix1-restored.log`, `/private/tmp/g4f1-fix1-metadata.log`,
`/private/tmp/g4f1-fix1-root.log`. Mutation runner/digests:
`/private/tmp/g4f1-fix1-mutations.py`, `/private/tmp/g4f1-fix1-mutations.json`.
These temporary artifacts are retained for owner cleanup; the scrubbed evidence
and all required review excerpts are embedded above for durable review.

Native escalation of the complete named codex run was attempted and rejected:
`Rejected("approval request failed")`. No native success is claimed. Primary
must run the exact named command below outside the sandbox before accepting
driver/activation validation:

```sh
tools/run-tests.sh ~/Code/temp/g4f1 fix/113-f1 codex tests.test_project_driver tests.test_golive_identity tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required
```

Red-test file for the primary's red/green custody:
`packages/codex-agents/tests/test_golive_identity.py`. The checked-in implementation
already satisfies these assertions; the red states are the three temporary,
separate release mutations documented above. No production patch remains.
