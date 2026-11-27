"""Installed read-only evidence retention SQL; preserves historical indexed plans."""
from ..learning_contracts import MAX_RECORD_BYTES

_ADMISSION_EVIDENCE = "SELECT 1 FROM admission_evidence e WHERE e.project_id=r.project_id AND e.record_id=r.record_id"
# The providers whose passing decisions and latest older readings admission keeps are the installed adapters that
# declare `billing_bootstrap` (S17c PP-8.5). The constants below are the historical, frozen two-provider-era set
# (Claude), kept for compatibility callers; installed callers build the query for their actual set.
HISTORICAL_BOOTSTRAP = ("claude",)


def _in_list(providers):
    from ..stored_providers import valid_provider_id
    if not all(valid_provider_id(provider) for provider in providers):
        raise ValueError("bootstrap provider id is invalid")
    return ",".join(f"'{provider}'" for provider in providers)


def _provider_seeds(providers, alias="prov"):
    _in_list(providers)
    if not providers:
        return f"SELECT NULL AS {alias} WHERE 0"
    return " UNION ALL ".join(f"SELECT '{provider}'" + (f" AS {alias}" if number == 0 else "")
                              for number, provider in enumerate(providers))


def admission_input_scope(providers):
    members = _in_list(providers)
    return (
        "((r.project_id=:p AND r.record_type='provider_identity' AND r.observed_at_ms>=:a-1800000)"
        " OR (r.project_id=:p AND r.record_type='billing_attestation')"
        " OR (r.project_id=:p AND r.record_type='admission_decision' AND r.source<>'lifecycle')"
        " OR (r.source='lifecycle' AND r.record_type IN ('admission_decision','probe_admission')"
        " AND (r.observed_at_ms>=:a-18000000 OR EXISTS(" + _ADMISSION_EVIDENCE + " AND e.bootstrap_pass=1"
        " AND e.provider IN (" + members + ")"
        # The first passing decision of its provider and account, in a fixed order.
        " AND NOT EXISTS(SELECT 1 FROM admission_evidence f WHERE f.bootstrap_pass=1 AND f.source='lifecycle'"
        " AND f.provider=e.provider AND f.account_fingerprint=e.account_fingerprint"
        " AND (f.observed_at_ms,f.project_id,f.record_id)<(e.observed_at_ms,e.project_id,e.record_id)))))"
        " OR (r.source='provider' AND r.record_type IN ('provider_billing','provider_headroom')"
        " AND (r.observed_at_ms>=:a-86400000"
        " OR (r.record_type='provider_headroom' AND EXISTS(" + _ADMISSION_EVIDENCE + " AND e.live_until_ms>:a))"
        # A bootstrap provider's latest older billing or headroom per account, every tie kept.
        " OR EXISTS(" + _ADMISSION_EVIDENCE + " AND e.provider IN (" + members + ")"
        " AND e.account_fingerprint IS NOT NULL"
        " AND NOT EXISTS(SELECT 1 FROM admission_evidence f WHERE f.provider=e.provider AND f.source='provider'"
        " AND f.record_type=e.record_type AND f.account_fingerprint=e.account_fingerprint"
        " AND f.observed_at_ms>e.observed_at_ms AND f.observed_at_ms<:a-86400000)))))"
    )


# U3: seek each non-attestation rule's candidates before applying the unchanged
# scope. The recursive MIN seeks visit each provider's accounts once, skipping their
# historical rows. P9's projected attestation membership remains the source for
# attestations (its own bounded branch below). CTE names avoid an `r` prefix so
# a plan's `SCAN <cte>` line never reads as a records scan (P9b-2 plan check).
def admission_candidates(providers):
    seeds = _provider_seeds(providers)
    return (
        "WITH RECURSIVE pass(prov,fp) AS ("
        "SELECT k.prov,(SELECT MIN(account_fingerprint) FROM admission_evidence WHERE bootstrap_pass=1"
        " AND provider=k.prov) FROM (" + seeds + ") k"
        " UNION ALL SELECT pass.prov,(SELECT MIN(account_fingerprint) FROM admission_evidence"
        " WHERE bootstrap_pass=1 AND provider=pass.prov AND account_fingerprint>pass.fp)"
        " FROM pass WHERE pass.fp IS NOT NULL),"
        " older(prov,t,fp) AS ("
        "SELECT k.prov,k.t,(SELECT MIN(account_fingerprint) FROM admission_evidence WHERE provider=k.prov"
        " AND source='provider' AND record_type=k.t AND account_fingerprint IS NOT NULL)"
        " FROM (SELECT p.prov,q.t FROM (" + seeds + ") p CROSS JOIN"
        " (SELECT 'provider_billing' AS t UNION ALL SELECT 'provider_headroom') q) k"
        " UNION ALL SELECT older.prov,older.t,(SELECT MIN(account_fingerprint) FROM admission_evidence"
        " WHERE provider=older.prov AND source='provider' AND record_type=older.t"
        " AND account_fingerprint>older.fp)"
        " FROM older WHERE older.fp IS NOT NULL)"
        " SELECT rowid AS id FROM records INDEXED BY records_type_observed WHERE record_type='provider_identity'"
        " AND observed_at_ms>=:a-1800000 AND project_id=:p"
        " UNION SELECT rowid FROM records INDEXED BY records_foreign_admissions WHERE project_id=:p"
        " AND record_type='admission_decision' AND source<>'lifecycle'"
        " UNION SELECT rowid FROM records INDEXED BY records_type_observed"
        " WHERE record_type IN ('admission_decision','probe_admission') AND observed_at_ms>=:a-18000000"
        " UNION SELECT (SELECT x.rowid FROM admission_evidence f JOIN records x"
        " ON x.project_id=f.project_id AND x.record_id=f.record_id WHERE f.bootstrap_pass=1"
        " AND f.account_fingerprint=pass.fp AND f.source='lifecycle' AND f.provider=pass.prov"
        " ORDER BY f.observed_at_ms,f.project_id,f.record_id LIMIT 1) FROM pass WHERE pass.fp IS NOT NULL"
        " UNION SELECT rowid FROM records INDEXED BY records_type_observed"
        " WHERE record_type IN ('provider_billing','provider_headroom') AND observed_at_ms>=:a-86400000"
        " UNION SELECT x.rowid FROM admission_evidence e JOIN records x"
        " ON x.project_id=e.project_id AND x.record_id=e.record_id WHERE e.live_until_ms>:a"
        " UNION SELECT x.rowid FROM older CROSS JOIN admission_evidence g JOIN records x"
        " ON x.project_id=g.project_id AND x.record_id=g.record_id WHERE older.fp IS NOT NULL"
        " AND g.provider=older.prov AND g.source='provider' AND g.record_type=older.t"
        " AND g.account_fingerprint=older.fp AND g.observed_at_ms=(SELECT MAX(h.observed_at_ms)"
        " FROM admission_evidence h WHERE h.provider=older.prov AND h.source='provider'"
        " AND h.record_type=older.t AND h.account_fingerprint=older.fp AND h.observed_at_ms<:a-86400000)"
    )


def admission_input_join(providers):
    return (
        # P9b-2: attestations start from bounded projected membership; other
        # admission evidence from U3's indexed candidate seeks, keeping its original
        # scope. Each branch's first :limit rows contain every possible row in the
        # global first :limit, so both are bounded before the final sort and the
        # record/signature joins.
        " FROM (SELECT record_rowid FROM (SELECT record_rowid FROM temp.capture_candidates "
        "WHERE consumer=:provider AND project_id=:p ORDER BY record_rowid LIMIT :limit) "
        "UNION ALL SELECT record_rowid FROM (SELECT r.rowid AS record_rowid FROM ("
        + admission_candidates(providers) + ") k "
        "CROSS JOIN records r ON r.rowid=k.id WHERE r.record_type IN "
        "('provider_identity','admission_decision','probe_admission','provider_billing','provider_headroom') "
        "AND " + admission_input_scope(providers) + " ORDER BY r.rowid LIMIT :limit)) c CROSS JOIN records r "
        "LEFT JOIN owner_attestations a ON a.project_id=r.project_id AND a.subject_record_id=r.record_id "
        "WHERE r.rowid=c.record_rowid ORDER BY c.record_rowid LIMIT :limit"
    )


_ADMISSION_INPUT_SCOPE = admission_input_scope(HISTORICAL_BOOTSTRAP)
_ADMISSION_CANDIDATES = admission_candidates(HISTORICAL_BOOTSTRAP)
_ADMISSION_INPUT_JOIN = admission_input_join(HISTORICAL_BOOTSTRAP)


# Guard the streaming packing query even though headers have already
# validated these lengths inside this same read snapshot.
_ADMISSION_CONTENT = (
    f"CASE WHEN typeof(r.content)='blob' AND length(r.content) BETWEEN 1 AND {MAX_RECORD_BYTES} "
    "AND typeof(r.record_id)='text' AND length(CAST(r.record_id AS BLOB)) BETWEEN 1 AND 640 "
    "AND typeof(r.observed_at_ms)='integer' AND r.observed_at_ms>=0 "
    "THEN admission_capture_content(r.record_type,r.content,r.record_id,r.observed_at_ms) ELSE NULL END"
)
