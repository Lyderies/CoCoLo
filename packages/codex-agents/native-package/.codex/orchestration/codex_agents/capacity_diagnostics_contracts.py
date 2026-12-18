"""Closed fields and fixed codes for the project service's capacity diagnostics."""
import re

from .history_contracts import HistoryError, matches, valid_integer

# A pass observes at most 256 journal entries. The same bound covers every
# charged result in the service's project capacity and fits the large reply frame.
MAX_DIAGNOSTIC_RUNS = 256
RUN_PREFIX_LENGTH = 16  # hrn_ followed by 12 hex digits
DIGEST_PREFIX_LENGTH = 8
RUN_PREFIX = re.compile(r'hrn_[0-9a-f]{12}')
DIGEST_PREFIX = re.compile(r'[0-9a-f]{8}')
REPORT_FIELDS = frozenset({'admission_room', 'result_blockers', 'recovery_runs'})
RECOVERY_FIELDS = frozenset({'run_handle', 'reason'})
BLOCKER_FIELDS = RECOVERY_FIELDS | {'hold_state', 'request_digest_prefix'}
HOLD_STATES = frozenset({'held', 'releasing', 'released', 'untracked'})
_KNOWN_RECOVERY_CODES = frozenset({
    'settle_failed:arbitrate_publication', 'settle_failed:open_account_settlement',
    'settle_failed:settle_lost_run', 'settle_failed:lost_run_closure', 'settle_failed:record_account_settlement',
    'unverified_skipped', 'workspace_not_removed', 'journal_not_settled', 'stop_failed',
})
RECOVERY_CODES = _KNOWN_RECOVERY_CODES | {'reason_unknown'}
BLOCKER_CODES = _KNOWN_RECOVERY_CODES | {'unverified', 'releasing', 'charged'}


def _closed(value, fields):
    return type(value) is dict and value.keys() == fields


def checked_capacity_diagnostics(value):
    def require(condition):
        if not condition:
            raise HistoryError('history_invalid_response')

    require(_closed(value, REPORT_FIELDS))
    require(valid_integer(value['admission_room'], maximum=1 << 32))
    for name, fields, codes in (('result_blockers', BLOCKER_FIELDS, BLOCKER_CODES),
                                ('recovery_runs', RECOVERY_FIELDS, RECOVERY_CODES)):
        rows = value[name]
        require(type(rows) is list and len(rows) <= MAX_DIAGNOSTIC_RUNS)
        for row in rows:
            require(_closed(row, fields))
            require(matches(row['run_handle'], RUN_PREFIX))
            require(type(row['reason']) is str and row['reason'] in codes)
            if name == 'result_blockers':
                require(type(row['hold_state']) is str and row['hold_state'] in HOLD_STATES)
                prefix = row['request_digest_prefix']
                require(prefix is None or matches(prefix, DIGEST_PREFIX))
    return value
