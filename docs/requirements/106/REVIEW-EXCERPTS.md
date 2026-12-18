# Review excerpts, fix round 2 (D1657), 0.8.106 disabled local package

Exact current source, `file:line` headers, paths relative to the repository root. Branch fix/105-l61.


## jobs_held (new, round 2)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/signature_job_intake.py:399-429`
```python
  399      def jobs_held(self) -> bool:
  400          """Whether a job still holds an admission capture some owner will compare again (D1655, D1657).
  401  
  402          Called from the maintenance thread inside `ledger._held()`. Not held: a cancelled job, a job whose worker
  403          result expired or otherwise did not complete (its owner refuses it and never compares the capture), a
  404          queued/selected plain signature job (no admission capture) and any released job (gone from `_jobs`). Held:
  405          any job that is only reserved (plain signature jobs included: its admission capture may be read at any
  406          moment), and any job with an admission capture otherwise.
  407  
  408          Locking: this intake and its pool are single-owner-thread objects with no lock of their own (`_guard`,
  409          `SignatureWorkerPool._owner`), so there is none to take here. The maintenance thread reads atomic copies
  410          (`dict.copy()` is one C call under the GIL, no Python callback runs: handles are plain `object`s) and then
  411          only reads attributes. Taking no lock also means no lock-order inversion with `ledger._held()`, which the
  412          caller already holds (order: ledger._held() -> nothing). A job reserved after the copy captures only
  413          after the sweep's ledger lock is released, so it reads the post-publication state."""
  414          pool = getattr(self, "_signature_worker_pool", None)
  415          returned = {} if pool is None else pool._returned.copy()
  416          for handle, job in self._jobs.copy().items():
  417              if job.cancel_requested:
  418                  continue
  419              if job.state == "reserved":
  420                  return True
  421              if job.admission is None:
  422                  continue
  423              if job.state == "returned":
  424                  result = returned.get(handle)
  425                  if result is not None and result.reason != "signature_execution_completed":
  426                      continue
  427              return True
  428          return False
  429  
```

## sweep: cap constant and clock
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/attestation_capture.py:134-141`
```python
  134  # D1657 round 2: how long a held admission may defer a supersession publication. Matches the longest a signature
  135  # worker can run (SignatureWorkerLimits.timeout_ns ceiling, 3600 s): a job still held after that is leaked or
  136  # stuck, not in flight. Publishing past the cap is safe, not a weakening: an admission that still holds an older
  137  # capture compares it against the published state, finds the removed rows and is refused (open_preparation_stale
  138  # or probe_conflict), failing closed. It is never admitted with stale inputs.
  139  SUPERSESSION_DEFER_MAX_NS = 3600 * 1_000_000_000
  140  _now_ns = time.monotonic_ns  # replaced by tests: deterministic clock, no sleeps
  141  
```

## sweep: publish section (deferral, age cap)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/attestation_capture.py:216-242`
```python
  216      with ledger._held():
  217          if ledger._readers() or connection.in_transaction:
  218              return 0
  219          # D1655/D1657: publishing a supersession drops the older attestation from every later capture. An open or a
  220          # billing probe whose admission capture is still held would then find its inputs changed by this
  221          # maintenance, and refuse. A job is reserved before its capture, the capture is read under this same ledger
  222          # lock (account_service.capture_admission_inputs), and a job is released only after the owner's own
  223          # freshness comparison, so a held job is a complete test; the publication waits for the next maintenance
  224          # pass. An expired, cancelled or released job is not held (SignatureJobIntake.jobs_held). The hook is a
  225          # declared ledger attribute and is called directly: a missing or renamed hook fails loudly.
  226          intake = ledger._signature_job_intake
  227          if intake is not None and intake.jobs_held():
  228              now = _now_ns()
  229              since = ledger._supersession_deferred_since_ns
  230              if since is None:
  231                  ledger._supersession_deferred_since_ns = now
  232                  return 0
  233              if now - since < SUPERSESSION_DEFER_MAX_NS:
  234                  return 0
  235              # Starvation bound: deferred past the cap by a leaked, stuck or continuously overlapping job. Publish
  236              # (see SUPERSESSION_DEFER_MAX_NS: the held admission then fails closed) and start a new window.
  237          ledger._supersession_deferred_since_ns = None
  238          if not verdicts and connection.execute(
  239                  'SELECT 1 FROM temp.attestation_checks WHERE current=1 AND superseded=1 LIMIT 1'
  240          ).fetchone() is None:
  241              ledger._attestation_due_after = 0
  242              return 0
```

## intake registration and single-intake refusal; guard
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/signature_job_intake.py:116-146`
```python
  116      def __init__(self, views: AccountOwnerViews, limits: SignatureIntakeLimits) -> None:
  117          if type(views) is not AccountOwnerViews:
  118              raise SignatureJobError("signature_job_invalid_request")
  119          views._guard()
  120          if type(limits) is not SignatureIntakeLimits:
  121              raise SignatureJobError("signature_job_invalid_limits")
  122          limits.__post_init__()
  123          if getattr(views._ledger, "_signature_job_intake", None) is not None:
  124              raise SignatureJobError("signature_job_unavailable")
  125          self._views = views
  126          self._limits = SignatureIntakeLimits(
  127              limits.max_projects, limits.max_jobs_per_project, limits.rows_per_job,
  128              limits.bytes_per_job, limits.max_selected,
  129          )
  130          self._jobs: dict[object, _Job] = {}
  131          self._project_jobs: dict[str, int] = {}
  132          self._pending: dict[str, deque[object]] = {}
  133          self._rotation: deque[str] = deque()
  134          self._selected_projects: set[str] = set()
  135          views._ledger._signature_job_intake = self
  136  
  137      def _guard(self) -> None:
  138          self._views._guard()
  139          if getattr(self._views._ledger, "_signature_job_intake", None) is not self:
  140              raise SignatureJobError("signature_job_unavailable")
  141  
  142      def _job(self, handle: object) -> _Job:
  143          # Exact object handles have identity equality and no caller callbacks.
  144          if type(handle) is not object or handle not in self._jobs:
  145              raise SignatureJobError("signature_job_invalid_handle")
  146          return self._jobs[handle]
```

## ledger declared hooks
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/learning_store.py:2388-2393`
```python
 2388      _goal_lineage_pending = None
 2389      # D1657: the signature job intake of this ledger (set by SignatureJobIntake), None until one is built.
 2390      _signature_job_intake = None
 2391      # D1657 round 2: monotonic ns when sweep first deferred a supersession for a held job (None: not deferring).
 2392      _supersession_deferred_since_ns = None
 2393  
```

## reservation and release
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/signature_job_intake.py:148-191`
```python
  148      def _reserve(self, project_id: str, provider: str) -> object:
  149          count = self._project_jobs.get(project_id, 0)
  150          if count >= self._limits.max_jobs_per_project:
  151              raise SignatureJobError("signature_job_project_full")
  152          if count == 0 and len(self._project_jobs) >= self._limits.max_projects:
  153              raise SignatureJobError("signature_job_project_limit")
  154          if len(self._jobs) >= self._limits.max_projects * self._limits.max_jobs_per_project:
  155              raise SignatureJobError("signature_job_unavailable")
  156          handle, job = object(), _Job(project_id, provider)
  157          try:
  158              self._jobs[handle] = job
  159              self._project_jobs[project_id] = count + 1
  160          except BaseException:
  161              self._jobs.pop(handle, None)
  162              if count:
  163                  self._project_jobs[project_id] = count
  164              else:
  165                  self._project_jobs.pop(project_id, None)
  166              raise
  167          return handle
  168  
  169      def _release(self, handle: object) -> None:
  170          job = self._job(handle)
  171          if job.state == "selected":
  172              raise SignatureJobError("signature_job_invalid_transition")
  173          # Check the pending index even after a partially completed publication.
  174          pending = self._pending.get(job.project_id)
  175          if pending is not None:
  176              try:
  177                  pending.remove(handle)
  178              except ValueError:
  179                  pass
  180              if not pending:
  181                  del self._pending[job.project_id]
  182                  try:
  183                      self._rotation.remove(job.project_id)
  184                  except ValueError:
  185                      pass
  186          count = self._project_jobs[job.project_id]
  187          if count == 1:
  188              del self._project_jobs[job.project_id]
  189          else:
  190              self._project_jobs[job.project_id] = count - 1
  191          job.inputs = None
```

## capture_admission (reserve first, capture under the ledger lock)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/signature_job_intake.py:343-385`
```python
  343      def capture_admission(self, project_id, provider, work_limits, anchor_ms=None):
  344          """Reserve the combined raw admission/signature field share first.
  345  
  346          All candidates are captured before provider filtering. Signature rows
  347          are a conservative local billing subset; filtering/JSON parsing belongs
  348          to the actual fixed worker. No caller supplies a snapshot or parser.
  349          """
  350          self._guard()
  351          if (not matches(project_id, _PROJECT) or type(provider) is not str or provider not in CatalogueSet('providers')
  352                  or type(work_limits) is not SQLReadLimits):
  353              raise SignatureJobError("signature_job_invalid_request")
  354          work_limits.__post_init__()
  355          handle = self._reserve(project_id, provider)
  356          try:
  357              limits = self._limits
  358              policy = self._views._claim_policy(provider)
  359              admission = self._views.capture_admission_inputs(
  360                  project_id, provider, policy, AdmissionCaptureLimits(limits.rows_per_job, limits.bytes_per_job), work_limits,
  361                  anchor_ms,
  362              )
  363              if (type(admission) is not AdmissionInputSnapshot
  364                      or admission.origin is not self._views._admission_capture_origin):
  365                  raise SignatureJobError("signature_job_capture_incompatible")
  366              rows = admission_signature_rows(admission)
  367              size = signature_input_size(project_id, provider, admission.owner, admission.signer, rows)
  368              if (len(rows) + len(admission.rows) > limits.rows_per_job
  369                      or size + admission.retained_bytes > limits.bytes_per_job):
  370                  # The history admission needs does not fit one job: waiting for a free
  371                  # job would not help, so say what does not fit.
  372                  raise AdmissionCaptureError("admission_capture_limit")
  373              inputs = SignatureInputSnapshot(self._views._ledger._attestation_origin, project_id, provider,
  374                                              admission.owner, admission.signer, rows, size)
  375              self._validate_inputs(inputs, project_id, provider)
  376              job = self._job(handle)
  377              job.admission = admission
  378              job.work_limits = SQLReadLimits(work_limits.max_callbacks, work_limits.max_duration_ms,
  379                                               work_limits.max_value_bytes)
  380              self._publish(handle, inputs)
  381              return handle
  382          except BaseException:
  383              self._release(handle)
  384              raise
  385  
```

## discard_returned
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/signature_job_intake.py:393-398`
```python
  393      def discard_returned(self, handle: object) -> None:
  394          self._guard()
  395          if self._job(handle).state != "returned":
  396              raise SignatureJobError("signature_job_invalid_transition")
  397          self._release(handle)
  398  
```

## pool discard
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/signature_worker_pool.py:550-556`
```python
  550      def discard(self, handle):
  551          self._owner()
  552          if type(handle) is not object or handle not in self._returned:
  553              raise SignatureWorkerError('signature_pool_invalid_handle')
  554          self._intake.discard_returned(handle)
  555          del self._returned[handle]
  556  
```

## capture takes the ledger lock
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_service.py:378-384`
```python
  378          try:
  379              work_limits.__post_init__()
  380              with self._ledger._held():
  381                  connection = self._ledger._connection
  382                  connection._read_owner()
  383                  unavailable = connection._sql_scope is not None or connection._sql_foreign_progress
  384                  try:
```

## open: submit_open capture
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_claim_jobs.py:282-288`
```python
  282                  job.result, job.state = known, 'ready'
  283              else:
  284                  from .account_original_open import _provider
  285                  job.signature_handle = self._intake.capture_admission(project_id, _provider(captured), self._work_limits)
  286                  self._signatures[job.signature_handle] = ticket
  287                  job.state = 'pending'
  288              self._publish_health()  # S1-H1a C5
```

## open owner release: drive after finish_open_from_signature_job
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_claim_jobs.py:340-349`
```python
  340                      job.reason = 'open_cancelled' if job.kind == 'open' else "claim_cancelled"
  341                  else:
  342                      try:
  343                          if job.kind == 'open':
  344                              from .account_original_open import finish_open_from_signature_job
  345                              job.result = finish_open_from_signature_job(self._views._ledger, job.context,
  346                                  self._pool, notice.handle, before_commit=job.before_commit)
  347                          else:
  348                              job.result = self._views._claim_from_signature_job(job.context, self._pool, notice.handle)
  349                      except OpenError as error:
```

## open owner release: discard after the reply is published
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_claim_jobs.py:380-386`
```python
  380                      continue
  381                  # Publish the bounded reply before releasing returned inputs.
  382                  # Any interruption/fault fences the coordinator without replay.
  383                  job.state = "ready"
  384                  self._pool.discard(notice.handle)
  385                  del self._signatures[notice.handle]
  386                  job.signature_handle = None
```

## open comparison (_fresh_admission)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_original_open.py:550-580`
```python
  550  def _fresh_admission(ledger, request, intake, snapshot, work_limits, *, appended=None):
  551      from .admission_capture_content import pack_content
  552      from .admission_inputs import AdmissionCaptureLimits
  553      from .claim_admission import same_admission_inputs
  554      signer = ledger._current_signer_bytes()
  555      policy = intake._views._claim_policy(_provider(request))
  556      limits = intake._limits
  557      current = ledger._connection.transaction_read_call(work_limits, lambda: intake._views._capture_admission_rows_locked(
  558          request.project_id, _provider(request), policy, AdmissionCaptureLimits(limits.rows_per_job, limits.bytes_per_job), signer, snapshot.anchor_ms))
  559      expected = snapshot
  560      if appended is not None:
  561          originals = [row for row in snapshot.rows if row[1] == request.project_id and row[2] == appended['record_id']]
  562          rows = [row for row in current.rows if row[1] == request.project_id and row[2] == appended['record_id']]
  563          packed = pack_content(appended['record_type'], canonical_json(appended),
  564                                appended['record_id'], appended['observed_at_ms'])
  565          if (len(rows) != 1 or rows[0][4] != 'admission_decision' or rows[0][5] != packed
  566                  or rows[0][6] != content_digest(appended) or rows[0][7] != 'lifecycle'
  567                  or (originals and originals != rows)):
  568              raise OpenError('open_preparation_stale')
  569          if not originals:
  570              expected = replace(snapshot, rows=tuple(sorted((*snapshot.rows, rows[0]), key=lambda row: row[0])))
  571      if not same_admission_inputs(expected, current):
  572          raise OpenError('open_preparation_stale')
  573      now = current.captured_at_ms
  574      if (not valid_integer(now, minimum=request.opened_at_ms)
  575              or now >= request.observation_deadline_at_ms
  576              or (request.execution.worker_expires_at_ms is not None and now >= request.execution.worker_expires_at_ms)):
  577          raise OpenError('open_preparation_stale')
  578      return now
  579  
  580  
```

## open: call site of the comparison
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_original_open.py:630-634`
```python
  630                      or journal['opened_at_ms'] != request.opened_at_ms
  631                      or journal['observation_deadline_at_ms'] != request.observation_deadline_at_ms):
  632                  raise OpenError('open_state_inconsistent')
  633              now = _fresh_admission(ledger, request, intake, snapshot, work_limits)
  634              # Only presence markers are copied. The daemon environment is an
```

## probe: capture at prepare
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_billing_admission.py:393-396`
```python
  393              raise ProbeAdmissionError('probe_conflict')
  394          if reservation not in self._signatures:
  395              self._signatures[reservation] = self._intake.capture_admission(reservation.project, billing_probe_provider(), self._limits)
  396          return self._signatures[reservation]
```

## probe: comparison inside the transaction
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_billing_admission.py:515-525`
```python
  515          prepared = open_admission_inputs(result.prepared, verified)
  516          guard = {n: 'present' for n in API_KEY_VARIABLES if os.environ.get(n)}
  517          repeat_reply = None
  518          # Decision 47 (M3): the signer turn is taken last inside the transaction (ledger lock, then turn) and held
  519          # until the transaction has committed.
  520          with ExitStack() as signer_turn, self._ledger._account_transaction():
  521              row = self._original(reservation, False)
  522              if row['state'] != ('committed' if repeat else 'reserved'):
  523                  raise ProbeAdmissionError('probe_conflict')
  524              now = self._fresh(reservation, snapshot)
  525              identities = prepared['identities']
```

## probe: discard after the judgment
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_billing_admission.py:672-678`
```python
  672                  raise ProbeAdmissionError('probe_conflict')
  673              identity_at = None if identity is None else identity['observed_at_ms']
  674              reuse_at = None if latest is None or yes_kind != 'reply' else latest['observed_at_ms']
  675              _yes = self._gate(reservation, snapshot, guard, final, kind=yes_kind, identity_at=identity_at,
  676                               reuse_at=reuse_at, appended=appended, stack=signer_turn)
  677          self._pool.discard(handle)
  678          self._signatures.pop(reservation)
```

## Results (wrapper run outputs, `codex` suite unless marked; the wrapper prints seconds per lane, not per test)
| test | result | seconds (run) |
|---|---|---|
| p9b `test_deferral_is_bounded_and_publishing_past_the_cap_fails_the_held_admission_closed` (new) | red before (AttributeError: no cap, no clock), green after | module 24 tests 3.7 |
| p9b `test_deferral_window_resets_when_the_job_is_released` (new) | red before, green after | same run |
| p9b `test_a_second_intake_on_the_same_ledger_is_refused_and_the_first_stays_consulted` (new) | green (refusal already existed at signature_job_intake.py:123; test added) | same run |
| p9b `test_jobs_held_is_safe_while_the_owner_thread_reserves_and_releases` (new) | green (regression guard, not red before) | same run |
| p9b `test_supersession_waits_for_an_in_flight_admission_and_resumes_when_idle`, `test_a_genuinely_changed_input_is_still_refused_while_supersession_waits`, `test_the_open_comparison_runs_while_its_job_is_still_held`, `test_an_expired_or_cancelled_job_does_not_hold_supersession_back`, `test_sweep_does_not_guess_when_the_intake_hook_is_missing` (round 1) | pass | same run |
| account_original_open `test_D1657_a_real_open_holds_its_job_from_capture_to_comparison_and_supersession_waits` (new, real claim-job path) | pass | 12.2 (both real-open tests, parallel lanes) |
| account_original_open `test_D1657_negative_control_without_the_deferral_the_real_open_is_refused_fail_closed` (new; jobs_held forced False = deferral disabled) | pass: open refused open_preparation_stale | 12.2 |
| account_billing_admission `test_D1657_maintenance_supersession_does_not_change_a_probe_in_flight` | pass | 9 selected tests: 12.4 total |
| full list (16 modules incl. lifetime_cap_guard) | 448 pass; lifetime_cap_guard failed once (3 limit checks, 2 listed), registry updated, then guard, s15_owner_caps, golive_git_inventory 71 tests pass | 98.3 / 42.1 |
| root `test_generate_test_metadata` | 8 pass | 12.7 |
