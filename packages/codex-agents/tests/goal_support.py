"""Fixtures for the goal loop runner tests (CoCoLo 0.4.0 goal loop part G0; DESIGN-0.4.0-goal-loop.md sections 2, 3, 7).

The modules under test, `orch_goal` (records and caps, G1) and `orch_goal_engine` (the deterministic iteration, G2/G3),
do not exist yet: they are imported inside prepare_goal (called inside each test body) so each test fails on its own, for the right reason (missing
behaviour), until they are built. The contract these tests fix:

  orch_goal.GoalRefused(Exception)                  .code is a short string (agent_cannot_create, not_on_ask_list, ...)
  orch_goal.GoalStore(root, clock, caps=None)       root = <records>/goal (goal.json, steps.json, units.jsonl, ...)
      .create(text, steps, ask_list=None, ceiling=6, origin="owner", draft=False) -> goal dict {"id": "G-n", "state"}
            steps: [{"title", "checks": [{"text", "kind": check|review|owner|record|live, "command"?}], "recurring"?}]
            origin other than "owner" raises GoalRefused("agent_cannot_create"); a second active goal is refused
            (code "goal_active"); state is "running" unless draft (then "draft")
      .approve(goal_id, by="owner")                 draft -> running
      .update(change, by="owner")                   keys: text, ask_list, ceiling (max 6, else GoalRefused)
      .load() -> {"goal", "steps", "units", "evidence", "failures", "questions", "decisions"}   (plain dicts, all records)
      .set_step_state(step_id, state) / .add_block(step_id, kind, ref) / .add_evidence(check_id, kind, ref, source=None,
            provider=None, commit=None, verdict=None) / .answer(question_id, choice, by="owner") / .log(text, step=None)
      .log_rows() / .files() -> {name: row_count} for every file under root (for cap checks)
      each method is one atomic write (temp file, fsync, rename via os.replace)
  orch_goal_engine.GoalEngine(store, clock=, routing=, windows=, launcher=, session=, checker=, ledger=, collector=None,
                              core=None, events=None, alerts=None)
      .iterate(trigger="event") -> {"n", "picked": [step ids], "launched": [unit ids], "slots_used", "messaged": bool}
      .tick() the idle heartbeat the runner calls every minute: never a session turn by itself
      .propose(dict) -> {"state": "applied"|"owner_question"|"refused", "id"?, "reason"?}; kinds unit|check|step|question|failure
            unit proposals carry {"step", "task_kind", "text"} and may carry {"commit"} (merge) -- never a model
      .ask(kind, text, step, options=None, why="") -> question id; GoalRefused for an off-list kind or a repeated ask
      .report_failure(code, step=None)
      .record_evidence(check_id, kind, ref, source=None, provider=None, commit=None, verdict=None)
      .pause() / .resume() / .stop(reason, by="owner", next=None) / .export() writes GOAL-<id>.md next to the records
      .digest() -> the goal digest text (<= 1.5k tokens) sent to the session; .orchestrator_route() -> route dict
      .import_markdown(text) -> draft goal id
  Fakes below: FakeClock, FakeWindows, FakeRouting, FakeLauncher, FakeSession, FakeChecker, FakeLedger, FakeCollector.
  Events go to `events` (a list, one dict per event with kind and data), alerts to `alerts` (a list of strings).
"""
import importlib
import shutil
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401

NOW = 1_000_000.0


class FakeClock:
    """The fake clock: callable, advance(seconds)."""

    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeWindows:
    """Fake usage windows: provider -> percent of the higher of the 5-hour and weekly window; None = unreadable."""

    def __init__(self, **pct):
        self.pct = {"claude": 20, "codex": 20}
        self.pct.update(pct)

    def set(self, provider, value):
        self.pct[provider] = value

    def read(self):
        return dict(self.pct)


RECOMMENDED = {
    "code": ("codex", "gpt-6.1-sol", "medium", None, ("claude", "sonnet", "high")),
    "mechanical": ("codex", "gpt-6-luna", "low", None, ("claude", "haiku", "low")),
    "research": ("claude", "sonnet", "medium", None, ("codex", "gpt-6.1-sol", "medium")),
    "planning": ("claude", "sonnet", "high", None, ("codex", "gpt-6.1-sol", "high")),
    "recurring_bug": ("claude", "opus", "high", "recurring", ("codex", "gpt-6.1-sol", "high")),
    "security_review": ("claude", "opus", "high", "security", ("codex", "gpt-6.1-sol", "high")),
}
ECONOMY = {
    "code": ("codex", "gpt-6-luna", "medium", None, ("claude", "sonnet", "medium")),
    "mechanical": ("codex", "gpt-6-luna", "low", None, ("claude", "haiku", "low")),
    "research": ("claude", "haiku", "medium", None, ("codex", "gpt-6-luna", "medium")),
    "planning": ("claude", "sonnet", "medium", None, ("codex", "gpt-6.1-sol", "medium")),
    "recurring_bug": ("claude", "sonnet", "high", None, ("codex", "gpt-6.1-sol", "high")),
    "security_review": ("claude", "opus", "medium", "security", ("codex", "gpt-6.1-sol", "high")),
}
REVIEW = {"claude": ("sonnet", "medium"), "codex": ("gpt-6.1-sol", "medium")}


class FakeRouting:
    """The fake routing table from DRAFT-0.4.0-routing-profiles.md (Recommended and Economy rows).

    .get(task_kind) -> {"provider", "model", "effort", "reason", "fallback": {...}}; the review row has provider "other"
    and `models` per provider (the engine picks a provider other than the author). .set_profile(name) swaps the table."""

    def __init__(self, profile="recommended"):
        self.set_profile(profile)

    def set_profile(self, name):
        self.profile = name
        self.rows = RECOMMENDED if name == "recommended" else ECONOMY

    def get(self, kind):
        if kind == "review":
            return {"provider": "other", "models": {p: {"model": m, "effort": e} for p, (m, e) in REVIEW.items()},
                    "reason": None, "fallback": None}
        p, m, e, reason, fb = self.rows[kind]
        return {"provider": p, "model": m, "effort": e, "reason": reason,
                "fallback": {"provider": fb[0], "model": fb[1], "effort": fb[2]}}

    def kinds(self):
        return sorted(set(self.rows) | {"review"})


class FakeLauncher:
    """Starts CoCoLo children and native agents. .launch(unit) is called by the engine; the test drives the rest.

    auto_open=False keeps a child "opening" until .opened(unit_id), to prove the engine opens one at a time.
    .refuse_next(code) makes the next launches fail (code None = a refusal without a reason code).
    .finish(unit_id, ok=True, commit=None, verdict=None, findings=0, failure_class=None) is read by .poll().
    .kill_engine_after_launch() raises SimulatedCrash after the child exists but before the engine records it.
    Children survive an engine restart (CoCoLo children keep running); native agents die with the session (.session_died())."""

    class SimulatedCrash(Exception):
        pass

    def __init__(self, auto_open=True):
        self.auto_open = auto_open
        self.launches = []          # every launch call, in order: {"unit", "route", "ok"}
        self.children = {}          # unit id -> {"state": opening|running, "native": bool}
        self.native_extra = 0       # native agents running in the session that the runner did not start
        self._results = []
        self._refusals = []
        self.crash_next = False
        self.max_opening = 0

    def refuse_next(self, code, times=1):
        self._refusals += [code] * times

    def launch(self, unit):
        if self._refusals:
            code = self._refusals.pop(0)
            self.launches.append({"unit": unit["id"], "route": unit.get("route"), "ok": False})
            return {"ok": False, "code": code}
        self.launches.append({"unit": unit["id"], "route": unit.get("route"), "ok": True})
        native = bool(unit.get("native"))
        self.children[unit["id"]] = {"state": "running" if self.auto_open else "opening", "native": native}
        self.max_opening = max(self.max_opening, sum(1 for c in self.children.values() if c["state"] == "opening"))
        if self.crash_next:
            self.crash_next = False
            raise self.SimulatedCrash()
        return {"ok": True, "orchestration_id": "orch-" + unit["id"]}

    def opened(self, unit_id):
        self.children[unit_id]["state"] = "running"

    def opening(self):
        return [u for u, c in self.children.items() if c["state"] == "opening"]

    def running(self):
        return sorted(self.children)

    def native_count(self):
        return self.native_extra + sum(1 for c in self.children.values() if c["native"])

    def alive(self, orchestration_id):
        return orchestration_id.startswith("orch-") and orchestration_id[5:] in self.children

    def finish(self, unit_id, ok=True, commit=None, verdict=None, findings=0, failure_class=None, provider=None, **extra):
        # **extra (S45e): further result fields a live launcher returns, e.g. outcome_record_id.
        self.children.pop(unit_id, None)
        self._results.append({"unit_id": unit_id, "ok": ok, "commit": commit, "verdict": verdict, "findings": findings,
                              "failure_class": failure_class, "provider": provider, **extra})

    def poll(self):
        out, self._results = self._results, []
        return out

    def session_died(self):
        for u in [u for u, c in self.children.items() if c["native"]]:
            del self.children[u]

    def launched_ids(self):
        return [row["unit"] for row in self.launches if row["ok"]]


class FakeSession:
    """The orchestrator session (Claude or Codex adapter, peers). .send(text) records what the engine says to it."""

    def __init__(self, adapter="claude"):
        self.adapter = adapter
        self.messages = []
        self.context_tokens = 50_000

    def send(self, text):
        self.messages.append(text)


class FakeChecker:
    """Runs a done-when check command for the engine. .results[command] = True/False; records calls with their limit."""

    def __init__(self):
        self.results = {}
        self.calls = []
        self.review_running = lambda: False
        self.ran_while_review = []

    def run(self, command, timeout_s):
        self.calls.append((command, timeout_s))
        if self.review_running():
            self.ran_while_review.append(command)
        return bool(self.results.get(command, True))


class FakeLedger:
    """The ledger copy. accept=False makes every write fail (outage); records holds what was accepted."""

    def __init__(self):
        self.accept = True
        self.records = []

    def write(self, record):
        if not self.accept:
            raise ConnectionError("ledger refused")
        self.records.append(record)

    def types(self):
        return [r["record_type"] for r in self.records]


class FakeCollector:
    """The running collector's runtime digest versus the merged one (stale-collector check)."""

    def __init__(self):
        self.running_digest = "d-new"
        self.merged_digest = "d-new"

    def digests(self):
        return self.running_digest, self.merged_digest


def step(title, *checks, **kw):
    cs = [dict(c) if isinstance(c, dict) else {"text": c, "kind": "check", "command": "true"} for c in checks]
    return {"title": title, "checks": cs or [{"text": title + " done", "kind": "check", "command": "true"}], **kw}


class GoalBase(unittest.TestCase):
    """A fresh goal store, engine and fakes per test. Missing modules fail the test with a plain message."""

    ask_list = ["install", "publish", "design_choice"]

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="goaltest-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def prepare_goal(self, *, engine=True):
        """Inside the expected-failure body: setup/import failures must remain visible otherwise."""
        try:
            self.goal_mod = importlib.import_module("codex_agents.orch_goal")
            if engine:
                self.engine_mod = importlib.import_module("codex_agents.orch_goal_engine")
        except ImportError as exc:
            self.fail("missing behaviour (goal loop G1/G2 not built): %s" % exc)
        self.clock = FakeClock()
        self.windows = FakeWindows()
        self.routing = FakeRouting()
        self.launcher = FakeLauncher()
        self.session = FakeSession()
        self.checker = FakeChecker()
        self.ledger = FakeLedger()
        self.collector = FakeCollector()
        self.events, self.alerts = [], []
        self.root = self.tmp / "records" / "goal"
        self.store = self.goal_mod.GoalStore(self.root, self.clock)
        if engine:
            self.engine = self.make_engine()

    def make_engine(self, store=None, **over):
        kw = dict(clock=self.clock, routing=self.routing, windows=self.windows, launcher=self.launcher, session=self.session,
                  checker=self.checker, ledger=self.ledger, collector=self.collector, events=self.events, alerts=self.alerts)
        kw.update(over)
        return self.engine_mod.GoalEngine(store or self.store, **kw)

    # ---- helpers ----
    def new_goal(self, *steps, **kw):
        steps = list(steps) or [step("One"), step("Two"), step("Three")]
        return self.store.create("Ship the thing", steps, ask_list=kw.pop("ask_list", self.ask_list), origin="owner", **kw)

    def queue(self, step_id, task_kind, n=1, **extra):
        ids = []
        for i in range(n):
            out = self.engine.propose({"kind": "unit", "step": step_id, "task_kind": task_kind, "text": "%s %d" % (task_kind, i), **extra})
            self.assertEqual("applied", out["state"], out)
            ids.append(out["id"])
        return ids

    def data(self):
        return self.store.load()

    def step_state(self, step_id):
        return next(s for s in self.data()["steps"] if s["id"] == step_id)["state"]

    def unit(self, unit_id):
        return next(u for u in self.data()["units"] if u["id"] == unit_id)

    def refused(self, fn, *a, **kw):
        with self.assertRaises(self.goal_mod.GoalRefused) as cm:
            fn(*a, **kw)
        return cm.exception.code
