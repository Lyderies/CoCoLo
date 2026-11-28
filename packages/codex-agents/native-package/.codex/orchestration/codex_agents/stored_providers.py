"""Provider ids in stored records (S17c PP-8.4): one syntax, validated against the installed catalogue in code.

The ledger schema checks only the syntax of a stored provider id, so a provider added to the installed
configuration can be stored without a schema change. These writers check a new row's provider against the
installed catalogue first and write nothing when it is unknown; rows already stored are never re-checked.
No I/O at import.
"""
import re

PROVIDER_ID_PATTERN = r"[a-z][a-z0-9_-]{0,31}"
_PROVIDER_ID = re.compile(PROVIDER_ID_PATTERN)
# The schema side of the same rule, for a column named `provider`.
# `instr(provider,char(0))=0`: SQLite's length and GLOB stop at an embedded NUL, so 'a\0b' would otherwise pass.
PROVIDER_SQL_CHECK = ("typeof(provider)='text' AND length(provider) BETWEEN 1 AND 32 "
                      "AND provider GLOB '[a-z]*' AND provider NOT GLOB '*[^a-z0-9_-]*' AND instr(provider,char(0))=0")


class StoredProviderError(ValueError):
    def __init__(self, reason_code="stored_provider_unknown"):
        self.reason_code = reason_code
        super().__init__(reason_code)


def valid_provider_id(value):
    return type(value) is str and _PROVIDER_ID.fullmatch(value) is not None


def checked_provider(value):
    """The provider id of a new stored row; it must be in the installed catalogue."""
    if not valid_provider_id(value):
        raise StoredProviderError()
    from .installed_catalogue import installed_context
    entry = installed_context()[0].providers.get(value)
    if entry is None or not entry['enabled']:
        raise StoredProviderError()
    return value


def insert_launch_inputs(connection, values):
    """One launch_inputs row; values are the table's eight columns in order (provider fifth)."""
    checked_provider(values[4])
    connection.execute('INSERT INTO launch_inputs VALUES(?,?,?,?,?,?,?,?)', values)
