"""Ledger schema step 18 -> 19 (S17c PP-8.4, PP-8.5, PP-8.7): a third provider in stored records.

Schema 18 (released 0.8.74) named `codex` and `claude` in three CHECK constraints and indexed admission
evidence by a Claude-only `claude_pass` column. Schema 19 checks only provider-id syntax (providers are
validated against the installed catalogue in code) and indexes a provider-neutral `bootstrap_pass`.

The step runs in the caller's owner transaction, after the owner's consented upgrade. The three checks are
loosened in place with SQLite's documented `writable_schema` procedure for dropping constraints (no row is
read, copied or moved; every stored row already satisfies the looser check). The admission index is derived
data: it is rebuilt from the records, and every earlier `claude_pass` row must be a `bootstrap_pass` row of
provider `claude` (checked before the old table is dropped).

`LEGACY_PROVIDER_CHECK` is the schema-18 text; a ledger below 19 may still carry it and validators accept
either text there. No I/O at import.
"""
import sqlite3

from .stored_providers import PROVIDER_SQL_CHECK

LEGACY_PROVIDER_CHECK = "provider IN ('codex','claude')"
# table -> (schema-18 fragment, schema-19 fragment)
PROVIDER_CHECK_FRAGMENTS = {
    "launch_inputs": ("provider TEXT NOT NULL CHECK(" + LEGACY_PROVIDER_CHECK + ")",
                      "provider TEXT NOT NULL CHECK(" + PROVIDER_SQL_CHECK + ")"),
    "active_run_capacity": ("provider TEXT CHECK(" + LEGACY_PROVIDER_CHECK + ")",
                            "provider TEXT CHECK(provider IS NULL OR (" + PROVIDER_SQL_CHECK + "))"),
    "account_observation_requests": ("provider TEXT NOT NULL CHECK(" + LEGACY_PROVIDER_CHECK + ")",
                                     "provider TEXT NOT NULL CHECK(" + PROVIDER_SQL_CHECK + ")"),
}


def legacy_variant(table, sql):
    """The schema-18 text of a table's current CREATE statement."""
    old, new = PROVIDER_CHECK_FRAGMENTS[table]
    return sql.replace(new, old)


def accepts_legacy(connection):
    return int(connection.execute("PRAGMA user_version").fetchone()[0]) < 19


def _normalized(sql):
    return " ".join(sql.replace("IF NOT EXISTS ", "").strip().rstrip(";").split())


def matches_layout(connection, table, current_sql, *, exact=False):
    """True when the table's stored SQL is the current text, or (below schema 19, unless `exact`) the schema-18 text."""
    row = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if row is None or type(row[0]) is not str:
        return False
    stored = _normalized(row[0])
    if stored == _normalized(current_sql):
        return True
    return (not exact and accepts_legacy(connection)
            and stored == _normalized(legacy_variant(table, current_sql)))


def upgrade_18_to_19(connection):
    """Convert a schema-18 layout in place; the caller owns the transaction and sets the version afterwards."""
    if not connection.in_transaction:
        raise ValueError("provider schema step requires an owner transaction")
    try:
        _convert(connection)
    except sqlite3.Error as error:  # e.g. a defensive build refusing the schema edit: the normal refusal, ledger untouched
        raise ValueError("provider schema step: the database refused it") from error


def _convert(connection):
    from .active_run_capacity import CAPACITY_SCHEMA
    from .account_observation_schema import OBSERVATION_SCHEMA
    from .admission_evidence_schema import rebuild_admission_evidence
    from .learning_store import _LAUNCH_INPUTS_SCHEMA
    current = {"launch_inputs": _LAUNCH_INPUTS_SCHEMA, "active_run_capacity": CAPACITY_SCHEMA,
               "account_observation_requests": OBSERVATION_SCHEMA}
    pending = []
    for table, expected in current.items():
        row = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if row is None or type(row[0]) is not str:
            raise ValueError("provider schema step: table is missing")
        stored = _normalized(row[0])
        if stored == _normalized(expected):
            continue
        old, new = PROVIDER_CHECK_FRAGMENTS[table]
        if stored != _normalized(legacy_variant(table, expected)) or row[0].count(old) != 1:
            raise ValueError("provider schema step: table layout is not the released one")
        pending.append((table, row[0].replace(old, new)))
    if pending:
        version = int(connection.execute("PRAGMA schema_version").fetchone()[0])
        connection.execute("PRAGMA writable_schema=ON")
        try:
            for table, sql in pending:
                connection.execute("UPDATE sqlite_master SET sql=? WHERE type='table' AND name=?", (sql, table))
            connection.execute(f"PRAGMA schema_version={version + 1}")
        finally:
            connection.execute("PRAGMA writable_schema=OFF")
    for table, expected in current.items():
        if not matches_layout(connection, table, expected, exact=True):
            raise ValueError("provider schema step: converted layout is not the current one")
    rebuild_admission_evidence(connection)
    if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ValueError("provider schema step: the database does not pass quick_check")
