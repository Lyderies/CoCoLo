"""Deterministic G2 goal iteration; all persistence goes through GoalStore.

Dependencies are explicit adapters. Nothing opens a session, executes a command,
reads usage, or touches records until an engine method is called. The runner (G3)
provides event delivery and proposal/command draining; ledger delivery is G5.
"""
import copy

from .installed_catalogue import installed_context
from .orch_goal import BLOCKS_MAX, GoalRefused, QUESTIONS_MAX, WINDOW_SECONDS
from .routing import escalate_goal_route

ACTIVE = ('running', 'opening')
COLLECTOR_REF = 'collector-digest'
COLLECTOR_STALE_ALERT = 'Health: collector runs older code than the merged build; a restart needs your install.'
ANALYSIS_RETRY_SECONDS = 60
ANALYSIS_RETRIES_MAX = 3


class GoalEngine:
    def __init__(self, store, *, clock, routing, windows, launcher, session, checker,
                 ledger, collector=None, core=None, events=None, alerts=None):
        self.store, self.clock, self.routing, self.windows = store, clock, routing, windows
        self.launcher, self.session, self.checker, self.ledger = launcher, session, checker, ledger
        self.collector, self.core = collector, core
        self.events = events if events is not None else []
        self.alerts = alerts if alerts is not None else []
        self._judgement = False

    def _event(self, kind, **data):
        self.events.append({'kind': kind, **data})

    @staticmethod
    def _goal(data, goal_id=None):
        goal = data['goal']
        if not goal or (goal_id is not None and goal['id'] != goal_id):
            raise GoalRefused('goal_not_found')
        return goal

    @staticmethod
    def _named_route(value):
        if isinstance(value, dict):
            return any(str(k).lower() in ('model', 'provider', 'effort', 'route', 'routing')
                       or GoalEngine._named_route(v) for k, v in value.items())
        return isinstance(value, list) and any(GoalEngine._named_route(v) for v in value)

    def _unit(self, data, step, kind, text, **extra):
        row = {'id': self.store._id(data, 'U'), 'step': step, 'task_kind': kind,
               'text': str(text)[:4000], 'state': 'queued', 'result': None,
               'failure_class': None, **extra}
        data['units'].append(row)
        return row

    @staticmethod
    def _cross_review(data, step, commit):
        authors = {u.get('author_provider') for u in data['units']
                   if u.get('step') == step and u.get('commit') == commit
                   and u.get('task_kind') in ('code', 'fix') and u.get('state') == 'done'} - {None}
        check_ids = set(next(s for s in data['steps'] if s['id'] == step)['checks'])
        if not commit or len(authors) != 1:
            return False
        providers = installed_context()[1].provider_policy
        reviews = [e for e in data['evidence'] if e.get('check') in check_ids
                   and e.get('kind') == 'review' and e.get('commit') == commit
                   and e.get('provider') not in authors and e.get('provider') in providers]
        return bool(reviews and reviews[-1].get('verdict') == 'ready')

    def propose(self, proposal):
        """Apply an in-step unit only. G3 owns owner-change proposal handling."""
        try:
            if self._named_route(proposal):
                raise GoalRefused('model_named')
            if proposal.get('kind') != 'unit':
                raise GoalRefused('proposal_requires_runner')
            kind = proposal.get('task_kind')
            if kind not in self.routing.kinds():
                raise GoalRefused('unknown_task_kind')
            with self.store.transaction() as data:
                if self._goal(data)['state'] != 'running':
                    raise GoalRefused('goal_not_running')
                step = self.store._step(data, proposal.get('step'))
                if proposal.get('merge') and not self._cross_review(data, step['id'], proposal.get('commit')):
                    raise GoalRefused('no_cross_review')
                extras = {k: copy.deepcopy(proposal[k]) for k in
                          ('native', 'commit', 'merge', 'requirements', 'test_first_plan', 'branch', 'heavy') if k in proposal}
                row = self._unit(data, step['id'], kind, proposal.get('text', ''), **extras)
                uid = row['id']
            return {'state': 'applied', 'id': uid}
        except GoalRefused as exc:
            return {'state': 'refused', 'reason': exc.code}

    def ask(self, kind, text, step, options=None, why=''):
        text = str(text)[:500]
        with self.store.transaction() as data:
            goal = self._goal(data)
            if kind not in goal['ask_list']:
                raise GoalRefused('not_on_ask_list')
            questions = data['questions'] + [d['question'] for d in data['decisions']]
            if any(q['kind'] == kind and q['text'] == text and q['step'] == step for q in questions):
                raise GoalRefused('already_asked')
            row = self.store._step(data, step)
            qid = self.store._id(data, 'Q')
            data['questions'].append({'id': qid, 'kind': kind, 'text': str(text)[:500], 'step': step,
                                      'options': list(options or [])[:10], 'why': str(why)[:500],
                                      'state': 'open', 'ts': self.clock()})
            row['blocks'].append({'id': self.store._id(data, 'B'), 'kind': 'owner', 'ref': qid, 'since': self.clock()})
            row['state'] = 'BLOCKED'
        return qid

    def report_failure(self, code, step=None):
        self.store.record_failure(code, step)

    def record_evidence(self, check_id, kind, ref, source=None, provider=None, commit=None, verdict=None):
        eid = self.store.add_evidence(check_id, kind, ref, source, provider, commit, verdict)
        self._judgement = True
        return eid

    def pause(self, goal_id=None):
        with self.store.transaction() as data:
            goal = self._goal(data, goal_id)
            if goal['state'] != 'running':
                raise GoalRefused('goal_not_running')
            goal['state'] = 'paused'

    def resume(self, goal_id=None):
        with self.store.transaction() as data:
            goal = self._goal(data, goal_id)
            if goal['state'] != 'paused' or goal.get('stop_requested'):
                raise GoalRefused('goal_not_paused')
            goal['state'] = 'running'

    def stop(self, reason, by='owner', next=None, goal_id=None):
        self.store._owner(by)
        if not isinstance(reason, str) or not reason.strip():
            raise GoalRefused('stop_reason_required')
        with self.store.transaction() as data:
            goal = self._goal(data, goal_id)
            if goal['state'] in ('done', 'stopped'):
                return
            # Paused is the draining state: no new work, results still recorded.
            goal.update(state='paused', stop_requested=True)
            self.store._log(data, 'goal stopped: ' + reason)
            if self.core:
                self.core.stop('goal_stopped', reason, by, next)
        self._finish_stop()

    def _finish_stop(self):
        data = self.store.load()
        if data['goal'] and data['goal'].get('stop_requested') and not any(u.get('state') in ACTIVE for u in data['units']):
            self.store.finish('stopped')

    def import_markdown(self, text):
        return self.store.import_markdown(text)

    def export(self):
        return self.store.export()

    def digest(self):
        data = self.store.load()
        goal = data['goal']
        if not goal:
            return ''
        lines = ['Goal %s: %s' % (goal['id'], goal['text'][:300])]
        lines += ['%s %s: %s' % (s['id'], s['state'], s['title'][:120]) for s in data['steps'][:40]]
        # A UTF-8 byte bound is conservative for the 1.5k-token limit.
        return '\n'.join(lines).encode()[:1500].decode('utf-8', errors='ignore')

    def orchestrator_route(self):
        row = copy.deepcopy(self.routing.get('planning'))
        usage = self.windows.read().get(row['provider'])
        if usage is not None and usage >= 95:
            row = row['fallback']
        return row

    def _collector_digests(self):
        """(running, merged) or None when unknown (no collector, unreadable, or an empty digest)."""
        if self.collector is None:
            return None
        try:
            running, merged = self.collector.digests()
        except Exception:
            return None
        if not running or not merged:
            return None
        return running, merged

    def _stale_collector(self, data, digests):
        """GL-21. A collector that runs older code than the merged build cannot answer a live check: each unfinished step
        with a live check gets an external block, the owner is told once per merged digest, and the install question is
        asked once per merged digest as soon as the open-question cap leaves room (S36F-ASK-LATER). A collector once seen
        stale stays stale until its digest is seen EQUAL to the merged one: unknown digests never clear it
        (S36F-STALE-KEEP); unknown digests on a collector never seen stale never block work. Other steps go on."""
        meta = data['meta']
        if digests is not None and digests[0] == digests[1]:
            known = meta.pop('collector_stale', None)
            meta.pop('collector_notified', None)
            meta.pop('collector_asked', None)
            if known is not None:
                for question in data['questions']:
                    if question.get('collector') and question.get('state', 'open') == 'open':
                        question['state'] = 'answered'
                self.store._log(data, 'collector runs the merged code again')
            return False
        if digests is None:
            merged = meta.get('collector_stale')
            if merged is None:
                return False
        else:
            merged = meta['collector_stale'] = digests[1]
        blocked = []
        live = {c['id'] for c in data['goal']['checks'] if c['kind'] == 'live'}
        for step in data['steps']:
            if step['state'] == 'DONE' or not live.intersection(step['checks']):
                continue
            if not any(b['kind'] == 'external' and b['ref'] == COLLECTOR_REF for b in step['blocks']):
                if len(step['blocks']) >= self.store._cap('blocks', BLOCKS_MAX):
                    continue
                step['blocks'].append({'id': self.store._id(data, 'B'), 'kind': 'external', 'ref': COLLECTOR_REF,
                                       'since': self.clock()})
                step['state'] = 'BLOCKED'
            blocked.append(step['id'])
        if not blocked:
            return True
        if meta.get('collector_notified') != merged:
            meta['collector_notified'] = merged
            self._alert(data, COLLECTOR_STALE_ALERT, blocked[0])
        if (meta.get('collector_asked') != merged and 'install' in data['goal']['ask_list']
                and sum(q.get('state', 'open') == 'open' for q in data['questions']) < QUESTIONS_MAX):
            meta['collector_asked'] = merged
            data['questions'].append({
                'id': self.store._id(data, 'Q'), 'kind': 'install', 'step': blocked[0], 'collector': True,
                'text': 'The collector runs older code than the merged build. Install the new version so live checks can run?',
                'options': ['Install now', 'Later'], 'why': 'live checks need the collector on the merged code',
                'state': 'open', 'ts': self.clock()})
        return True

    def _blocks(self, data, stale=False):
        done = {s['id'] for s in data['steps'] if s['state'] == 'DONE'}
        answered = {d['id'] for d in data['decisions']}
        for step in data['steps']:
            remaining = []
            for block in step['blocks']:
                kind, ref = block['kind'], block['ref']
                clear = ((kind == 'owner' and ref in answered) or (kind == 'step' and ref in done)
                         or (kind == 'external' and ref == COLLECTOR_REF and not stale)
                         or (kind == 'external' and ref != COLLECTOR_REF and self.checker.run(ref, timeout_s=60)))
                if not clear:
                    remaining.append(block)
                else:
                    self.store._log(data, 'unblocked ' + block['id'], step['id'])
            if step['blocks'] and not remaining:
                step['state'] = 'TODO'
            step['blocks'] = remaining

    def _recurring(self, data):
        now = self.clock()
        for step in data['steps']:
            due = step.get('analysis_retry_at')
            if step['state'] != 'DONE' and due is not None and now >= due:
                self._unit(data, step['id'], 'recurring_bug', 'Retry recurring analysis: ' + step['failure_class'])
                step.pop('analysis_retry_at')
                step['analysis_retries'] = step.get('analysis_retries', 0) + 1
        for code, failure in list(data['failures'].items()):
            count = sum(b['count'] for b in failure['seen'] if now - b['ts'] <= WINDOW_SECONDS)
            signature = [failure['last'], count]
            if count < 2 or any(s['recurring'] and s.get('failure_class') == code
                                and (s['state'] != 'DONE' or s.get('failure_signature') == signature)
                                for s in data['steps']):
                continue
            sid = self.store._id(data, 'S')
            cid = self.store._id(data, 'C')
            data['goal']['checks'].append({'id': cid, 'text': 'Resolution recorded for recurring ' + code,
                                           'kind': 'record', 'status': 'open', 'evidence': []})
            row = {'id': sid, 'order': 0, 'title': 'RECURRING ' + code, 'state': 'TODO', 'pct': 0,
                   'checks': [cid], 'blocks': [], 'tags': [], 'recurring': True, 'failure_class': code,
                   'failure_signature': signature}
            data['steps'].insert(0, row)
            self._unit(data, sid, 'recurring_bug', 'Analyse recurring failure: ' + code)
            self._event('goal.recurring', failure_class=code, step_id=sid)

    def _collect(self, data, results):
        for result in results:
            unit = next((u for u in data['units'] if u.get('id') == result['unit_id']), None)
            if not unit or unit.get('state') not in ACTIVE:
                continue
            expected_commit = unit.get('commit')
            unit.update(state='done' if result['ok'] else 'failed', result=copy.deepcopy(result),
                        commit=result.get('commit'), author_provider=result.get('provider') or unit['route']['provider'],
                        failure_class=result.get('failure_class'))
            self._judgement = True
            if result.get('failure_class'):
                self.store._record_failure(data, result['failure_class'], unit['step'])
            if unit['task_kind'] == 'recurring_bug' and not result['ok']:
                step = self.store._step(data, unit['step'])
                retries = step.get('analysis_retries', 0)
                if retries < ANALYSIS_RETRIES_MAX:
                    step['analysis_retry_at'] = self.clock() + ANALYSIS_RETRY_SECONDS * 2 ** retries
                if not result.get('failure_class'):
                    self.store._record_failure(data, step['failure_class'], unit['step'])
            if unit['task_kind'] in ('code', 'fix') and result['ok'] and result.get('commit'):
                self._unit(data, unit['step'], 'review', 'Review exact commit ' + result['commit'],
                           commit=result['commit'], author_provider=unit['author_provider'])
            elif (unit['task_kind'] == 'review' and result['ok'] and result.get('commit')
                  and result.get('verdict') in ('ready', 'findings')
                  and (not expected_commit or expected_commit == result['commit'])):
                self._review_evidence(data, unit, result)
            elif unit['task_kind'] == 'review':
                self._alert(data, 'Review needs attention: ' + unit['id'] + ' did not return a usable verdict for its commit.', unit['step'])

    def _alert(self, data, text, step=None):
        self.store._log(data, text, step)
        data['meta'].setdefault('pending_alerts', []).append(text)

    def _deliver(self):
        """Deliver committed work only; interruption leaves the outbox replayable (GL-20).

        Rows leave the outbox once the ledger accepted them, in one commit after the batch. A crash or a refusal in
        between leaves the delivered rows queued: the ledger stores a repeated record_id once, so a resend is harmless.
        A receipt whose state is `rejected` is a record the ledger will never take; it is dropped with a log line so one
        bad row cannot hold the rest.
        """
        snapshot = self.store._snapshot()
        delivered, rejected = set(), []
        try:
            for record in snapshot['ledger-outbox']:
                try:
                    receipt = self.ledger.write(copy.deepcopy(record))
                except Exception:
                    # Adapter refusal/outage: keep the committed record queued.
                    break
                if isinstance(receipt, dict) and receipt.get('state') == 'rejected':
                    rejected.append(record['record_id'])
                elif receipt is False or (isinstance(receipt, dict) and
                                          (receipt.get('ok') is False or receipt.get('state') == 'refused')):
                    break
                delivered.add(record['record_id'])
        finally:
            if delivered:
                with self.store.transaction() as data:
                    data['ledger-outbox'] = [r for r in data['ledger-outbox'] if r['record_id'] not in delivered]
                    for record_id in rejected:
                        self.store._log(data, 'ledger copy rejected, dropped: ' + str(record_id)[:80])
        for alert in snapshot['meta'].get('pending_alerts', []):
            self.alerts.append(alert['text'] if isinstance(alert, dict) else alert)
            with self.store.transaction() as data:
                data['meta']['pending_alerts'].remove(alert)

    def _review_evidence(self, data, unit, result):
        step = self.store._step(data, unit['step'])
        if not step['checks']:
            return
        cid = step['checks'][0]
        eid = self.store._id(data, 'E')
        data['evidence'].append({'id': eid, 'check': cid, 'kind': 'review', 'ref': unit['id'],
                                 'source': unit['id'], 'provider': unit['author_provider'],
                                 'commit': result['commit'], 'verdict': result.get('verdict'), 'ts': self.clock()})
        check = next(c for c in data['goal']['checks'] if c['id'] == cid)
        check['evidence'].append(eid)
        check['status'] = 'evidence'

    def _gates(self, data):
        for evidence in data['evidence']:
            if evidence.get('kind') != 'review':
                continue
            step = next((s for s in data['steps'] if evidence['check'] in s['checks']), None)
            if not step:
                continue
            if evidence.get('verdict') == 'findings' and not any(
                    u.get('fixes_evidence') == evidence['id'] for u in data['units']):
                self._unit(data, step['id'], 'fix', 'Write failing tests, then fix review findings',
                           fixes_evidence=evidence['id'], test_first_plan='reproduce findings red before fixing')
            commit = evidence.get('commit')
            if (evidence.get('verdict') == 'ready' and self._cross_review(data, step['id'], commit)
                    and not any(u.get('merge') and u.get('step') == step['id'] and u.get('commit') == commit
                                for u in data['units'])):
                self._unit(data, step['id'], 'mechanical', 'Merge reviewed commit ' + commit, merge=True, commit=commit)

    @staticmethod
    def _has_evidence(data, check):
        kinds = {'check': {'test_green'}, 'live': {'test_green', 'live'}, 'review': {'review'},
                 'owner': {'owner', 'owner_decision'}, 'record': {'record', 'merge', 'merge_commit'}}
        return any(e['id'] in check['evidence'] and e['check'] == check['id']
                   and e['kind'] in kinds.get(check['kind'], set())
                   and (check['kind'] != 'review' or e.get('verdict') == 'ready') for e in data['evidence'])

    def _done(self, data):
        if any(u.get('state') in (*ACTIVE, 'queued') and u['task_kind'] == 'review' for u in data['units']):
            return
        checks = {c['id']: c for c in data['goal']['checks']}
        for step in data['steps']:
            if step['state'] != 'RUNNING' or not step['checks']:
                continue
            if not all(cid in checks and self._has_evidence(data, checks[cid]) for cid in step['checks']):
                continue
            passed = True
            for cid in step['checks']:
                check = checks[cid]
                if check['kind'] != 'check':
                    continue
                evidence = next(e['id'] for e in reversed(data['evidence'])
                                if e['id'] in check['evidence'] and e['check'] == cid and e['kind'] == 'test_green')
                if check.get('rerun', {}).get('evidence') != evidence:
                    check['rerun'] = {'evidence': evidence, 'ok': bool(self.checker.run(check.get('command', ''), timeout_s=300)),
                                      'ts': self.clock()}
                    self._judgement = True
                if not check['rerun']['ok']:
                    passed = False
                    if not check.get('escalated'):
                        check['escalated'] = True
                        self._unit(data, step['id'], 'fix', 'Fix failed executable check: ' + check['text'],
                                   escalated_check=cid, escalation_reason='after a failed attempt')
                        self.store._log(data, 'check failed; escalated once: ' + cid, step['id'])
            if passed:
                step.update(state='DONE', pct=100)
                # GL-11/GL-20: DONE writes the ledger copy of the evidence that proved it, in this same commit.
                for cid in step['checks']:
                    proof = next(e for e in reversed(data['evidence']) if e['id'] in checks[cid]['evidence']
                                 and e['check'] == cid and self._has_evidence(data, {**checks[cid], 'evidence': [e['id']]}))
                    self.store._copy_evidence(data, proof)

    def _route(self, unit, usage):
        kind = 'code' if unit['task_kind'] == 'fix' else unit['task_kind']
        row = copy.deepcopy(self.routing.get(kind))
        if row['provider'] == 'other':
            author = unit.get('author_provider')
            choices = [p for p in row['models'] if p != author]
            if not choices:
                return None
            provider = choices[0]
            row = {'provider': provider, **row['models'][provider], 'reason': row.get('reason')}
        provider = row['provider']
        if usage.get(provider) is not None and usage[provider] >= 80:
            row = row.get('fallback')
            if not row or (usage.get(row['provider']) is not None and usage[row['provider']] >= 80):
                return None
        if unit.get('escalated_check'):
            row = escalate_goal_route(row, unit['escalation_reason'])
        if unit['task_kind'] == 'review' and row['provider'] == unit.get('author_provider'):
            return None
        return {k: v for k, v in row.items() if k not in ('fallback', 'models')}

    def _launch(self, data, result):
        usage = self.windows.read()
        if usage and all(value is not None and value < 80 for value in usage.values()):  # every known provider under the reserve; no provider names in code
            data['goal']['reserve_alerted'] = False
        ordered = sorted(data['steps'], key=lambda s: (not s['recurring'], s['order']))
        def active():
            return [u for u in data['units'] if u.get('state') in ACTIVE]
        def used():
            # native_count includes our native children, already counted in active.
            return max(len(active()), len(self.launcher.running())) + max(
                0, self.launcher.native_count() - sum(bool(u.get('native')) for u in active()))
        for step in ordered:
            if step['state'] in ('DONE', 'BLOCKED'):
                continue
            waiting_analysis = step['recurring'] and not any(
                u.get('step') == step['id'] and u.get('task_kind') == 'recurring_bug'
                and u.get('state') in (*ACTIVE, 'done', 'failed') for u in data['units'])
            for unit in data['units'][:]:
                if unit.get('step') != step['id'] or unit.get('state') != 'queued':
                    continue
                if used() >= data['goal']['ceiling'] or self.launcher.opening():
                    break
                if unit.get('merge') and not self._cross_review(data, step['id'], unit.get('commit')):
                    continue
                route = self._route(unit, usage)
                if route is None:
                    unit['reserve_waiting'] = True
                    if not data['goal'].get('reserve_alerted'):
                        self._alert(data, 'Children waiting: provider reserve reached.')
                        data['goal']['reserve_alerted'] = True
                    continue
                provider = route['provider']
                on_provider = [u for u in active() if u.get('route', {}).get('provider') == provider]
                limit = installed_context()[1].provider_policy[provider].get('children_per_account')
                if ((limit is not None and len(on_provider) >= limit)
                        or (usage.get(provider) is None and len(on_provider) >= 2)):
                    continue
                if unit.get('heavy') and any(u['task_kind'] == 'review' for u in active()):
                    continue
                unit['route'] = route
                unit['extra'] = {'route': copy.deepcopy(route)}
                opened = self.launcher.launch(copy.deepcopy(unit))
                if not opened.get('ok'):
                    # Retry/backoff is the G3 refusal lane; leave queued here.
                    self.store._log(data, 'launch refused: ' + str(opened.get('code')), step['id'])
                    break
                unit.update(state='opening' if unit['id'] in self.launcher.opening() else 'running',
                            orchestration_id=opened.get('orchestration_id'))
                if unit.pop('reserve_waiting', False):
                    data['goal']['reserve_alerted'] = False
                step['state'] = 'RUNNING'
                if step['id'] not in result['picked']:
                    result['picked'].append(step['id'])
                result['launched'].append(unit['id'])
                self.store._log(data, 'launched ' + unit['id'], step['id'])
            if waiting_analysis:
                break
        if not result['picked']:
            # GL-3: with nothing to launch the iteration still works on the first step that is neither DONE nor
            # BLOCKED (recurring first); a step that is already RUNNING counts as pickable.
            waiting = next((s['id'] for s in ordered if s['state'] not in ('DONE', 'BLOCKED')), None)
            if waiting is not None:
                result['picked'].append(waiting)
        result['slots_used'] = used()

    def iterate(self, trigger='event'):
        result = {'n': 0, 'picked': [], 'launched': [], 'slots_used': 0, 'messaged': False}
        snapshot = self.store.load()
        if not snapshot['goal'] or snapshot['goal']['state'] == 'draft':
            return result
        results = self.launcher.poll()
        digests = self._collector_digests()
        with self.store.transaction() as data:
            goal = data['goal']
            self._collect(data, results)
            if goal['state'] == 'running':
                stale = self._stale_collector(data, digests)
                self._blocks(data, stale)
                self._recurring(data)
                self._gates(data)
                self._done(data)
                self.store._bounds(data)
                self._launch(data, result)
                goal['iteration'] += 1
                result['n'] = goal['iteration']
                self.store._log(data, 'iteration %d' % result['n'])
        self._deliver()
        self._finish_stop()
        # G3 sends judgement digests on its event path; G2 returns readiness.
        result['messaged'] = self._judgement and data['goal']['state'] == 'running'
        self._judgement = False
        self.export()
        self._event('goal.iteration', n=result['n'], slots_used=result['slots_used'], picked=result['picked'])
        return result
