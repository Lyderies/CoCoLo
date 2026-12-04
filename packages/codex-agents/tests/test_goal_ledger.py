"""Goal loop ledger copy (CoCoLo 0.4.0 goal loop part G5, tests written in G0; DESIGN-0.4.0-goal-loop.md section 2
"Ledger" and requirement GL-20). Red until G5 adds the three record types to RECORD_TYPES, the validators and the
ingestion rules. No schema change: ledger schema stays 19 (15 on the source base) (no one-way migration); the types go into the existing
`records` and `record_links` tables.

Record shapes fixed here (closed objects, schema_version 1, ids per ID_PATTERN; no goal text beyond a clipped summary):
  goal           {record_type, record_id, goal_id, state: draft|running|paused|stopped|done, summary (<=300 chars),
                  observed_at_ms}
  goal_evidence  {record_type, record_id, goal_id, check_id, step_id, evidence_kind: test_red|test_green|review|merge|
                  owner_decision|ci_run, source_record_id|None, ref (<=80 chars), observed_at_ms}
  goal_decision  {record_type, record_id, goal_id, question_id, answered_by, effect (<=200 chars), observed_at_ms}
Producer: `lifecycle` (the runner's collector client). Links: goal -> goal_evidence (relation "evidence"),
goal -> goal_decision (relation "decision"), goal_evidence -> source_record_id when that record exists ("derived").
Retention: goal milestones are high weight: expires_at_ms = ingested + 90 days (the 90-day learning window).

S36f: these tests are green and carry normal GL-20 requirement metadata (the S36a pending markers and registry rows
were removed with the G5 build).
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.support import TEMP_ROOT, ORCHESTRATION_ROOT

from codex_agents.learning_contracts import RECORD_TYPES, ContractError, validate_learning_record
from codex_agents.learning_store import (
    LearningLedger, LearningState, LedgerError, authorize_collector_runtime,
)
from codex_agents.collector_contracts import LEDGER_SCHEMA_VERSION
from test_framework import requirements

DAY_MS = 86_400_000
NEW_TYPES = ("goal", "goal_evidence", "goal_decision")


def goal(rid="goal_g1", state="running"):
    return {"schema_version": 1, "record_type": "goal", "record_id": rid, "goal_id": "G-1", "state": state,
            "summary": "Release CoCoLo 0.4.0 inside the cut line", "observed_at_ms": 1000}


def evidence(rid="gev_e31", source=None):
    return {"schema_version": 1, "record_type": "goal_evidence", "record_id": rid, "goal_id": "G-1", "check_id": "C-1",
            "step_id": "S-2", "evidence_kind": "test_green", "source_record_id": source, "ref": "37736f9",
            "observed_at_ms": 1100}


def decision(rid="gdec_q12"):
    return {"schema_version": 1, "record_type": "goal_decision", "record_id": rid, "goal_id": "G-1",
            "question_id": "Q-12", "answered_by": "owner", "effect": "install after CI is green", "observed_at_ms": 1200}


class GoalLedgerContracts(unittest.TestCase):
    @requirements('GL-20', why_not_scenario='Ledger contract and storage rules need no runner, session or collector process.')
    def test_GL20_the_three_goal_record_types_exist_and_validate(self):
        """GL-20 Ledger copy without a schema change: `goal`, `goal_evidence`, `goal_decision` are record types and their
        well-formed records validate (a code change to RECORD_TYPES and the ingestion validator, not a new table)."""
        for kind in NEW_TYPES:
            self.assertIn(kind, RECORD_TYPES)
        for record in (goal(), evidence(), decision()):
            self.assertEqual(record, validate_learning_record(record))

    @requirements('GL-20', why_not_scenario='Ledger contract and storage rules need no runner, session or collector process.')
    def test_GL20_goal_records_are_closed_and_clipped(self):
        """GL-20: a goal record with an unknown field, a bad state or an over-long summary is refused (no transcript text
        or secret can ride along)."""
        self.assertEqual(goal(), validate_learning_record(goal()))  # the well-formed record is accepted first
        bad = [dict(goal(), transcript="SECRET"), dict(goal(), state="exploded"), dict(goal(), summary="x" * 301),
               dict(evidence(), evidence_kind="vibes"), dict(decision(), effect="y" * 201)]
        for record in bad:
            with self.assertRaises(ContractError):
                validate_learning_record(record)


class GoalLedgerStore(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        (base / "project").mkdir()
        self.state = LearningState(base / "state")
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / "cli.py")
        self.ledger = LearningLedger(self.state)
        self.addCleanup(self.ledger.close)
        self.pid = self.ledger.register_project(base / "project", now_ms=1)

    def rows(self, sql, *args):
        return [tuple(r) for r in self.ledger._connection.execute(sql, args).fetchall()]

    @requirements('GL-20', why_not_scenario='Ledger contract and storage rules need no runner, session or collector process.')
    def test_GL20_goal_records_ingest_into_records_with_links_and_schema_stays_15(self):
        """GL-20: goal, goal_evidence, goal_decision ingest into `records` with links (goal -> evidence, goal -> decision,
        evidence -> the unit/review record it came from); the ledger schema stays 19 (15 on the source base)."""
        self.assertEqual(19, LEDGER_SCHEMA_VERSION)
        self.ledger.append(self.pid, goal(), producer="lifecycle", now_ms=2000)
        self.ledger.append(self.pid, evidence(source="goal_g1"), producer="lifecycle", now_ms=2001)
        self.ledger.append(self.pid, decision(), producer="lifecycle", now_ms=2002)
        kinds = {r[0] for r in self.rows("SELECT record_type FROM records WHERE project_id=?", self.pid)}
        self.assertTrue(set(NEW_TYPES) <= kinds)
        links = {(r[0], r[1], r[2]) for r in self.rows(
            "SELECT from_record_id,to_record_id,relation FROM record_links WHERE project_id=?", self.pid)}
        self.assertIn(("goal_g1", "gev_e31", "evidence"), links)
        self.assertIn(("goal_g1", "gdec_q12", "decision"), links)
        self.assertEqual(19, self.rows("PRAGMA user_version")[0][0])

    @requirements('GL-20', why_not_scenario='Ledger contract and storage rules need no runner, session or collector process.')
    def test_GL20_only_the_lifecycle_producer_may_write_goal_records(self):
        """GL-20: a hook, host or evaluator producer cannot write goal records (the runner's collector client does)."""
        self.ledger.append(self.pid, goal("goal_ok"), producer="lifecycle", now_ms=2000)  # allowed
        for producer in ("hook", "app_server", "host", "evaluator", "verifier"):
            with self.assertRaises(LedgerError, msg=producer):
                self.ledger.append(self.pid, goal(), producer=producer, now_ms=2000)

    @requirements('GL-20', why_not_scenario='Ledger contract and storage rules need no runner, session or collector process.')
    def test_GL20_goal_milestones_take_the_90_day_learning_window(self):
        """GL-20 (retention): goal milestones are high weight and keep the 90-day learning window."""
        self.ledger.append(self.pid, goal(), producer="lifecycle", now_ms=5000)
        expires = self.rows("SELECT expires_at_ms FROM records WHERE record_id='goal_g1'")[0][0]
        self.assertEqual(5000 + 90 * DAY_MS, expires)

    @requirements('GL-20', why_not_scenario='Ledger contract and storage rules need no runner, session or collector process.')
    def test_GL20_a_repeated_record_is_stored_once(self):
        """GL-20: the outbox may resend after a restart; the same record twice is stored once, a changed one with the
        same id is refused."""
        self.ledger.append(self.pid, goal(), producer="lifecycle", now_ms=2000)
        again = self.ledger.append(self.pid, goal(), producer="lifecycle", now_ms=2001)
        self.assertTrue(again["duplicate"])
        with self.assertRaises(LedgerError):
            self.ledger.append(self.pid, goal(state="done"), producer="lifecycle", now_ms=2002)


if __name__ == "__main__":
    unittest.main()
