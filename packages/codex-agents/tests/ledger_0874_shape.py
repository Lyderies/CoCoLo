"""The ledger objects S17c round 4 changes, exactly as released 0.8.74 (schema 18) created them.

Extracted by creating a fresh ledger with the code at commit 1173a919 (0.8.74) and reading sqlite_master.
Test data only; the upgrade tests turn a current ledger into this shape and upgrade it.
"""

SQL = {'launch_inputs': 'CREATE TABLE launch_inputs (\n'
                  '    project_id TEXT NOT NULL,\n'
                  '    handle_digest TEXT NOT NULL,\n'
                  '    run_id TEXT NOT NULL,\n'
                  '    runtime_digest TEXT NOT NULL CHECK(length(runtime_digest)=64 AND runtime_digest NOT '
                  "GLOB '*[^0-9a-f]*'),\n"
                  "    provider TEXT NOT NULL CHECK(provider IN ('codex','claude')),\n"
                  "    model TEXT NOT NULL CHECK(typeof(model)='text' AND length(model) BETWEEN 1 AND 160),\n"
                  "    effort TEXT NOT NULL CHECK(typeof(effort)='text' AND length(effort) BETWEEN 1 AND "
                  '32),\n'
                  "    hard_timeout_seconds INTEGER NOT NULL CHECK(typeof(hard_timeout_seconds)='integer' "
                  'AND hard_timeout_seconds>0),\n'
                  '    PRIMARY KEY(project_id,handle_digest),\n'
                  '    UNIQUE(project_id,run_id),\n'
                  '    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE\n'
                  ')',
 'active_run_capacity': 'CREATE TABLE active_run_capacity (\n'
                        '    project_id TEXT NOT NULL,\n'
                        '    handle_digest TEXT NOT NULL,\n'
                        '    run_id TEXT NOT NULL,\n'
                        '    bridge_run_id TEXT,\n'
                        "    kind TEXT NOT NULL CHECK(kind IN ('claimed','legacy_unknown')),\n"
                        "    provider TEXT CHECK(provider IN ('codex','claude')),\n"
                        '    account_fingerprint TEXT CHECK(account_fingerprint IS NULL OR\n'
                        "        (typeof(account_fingerprint)='text' AND length(account_fingerprint)=64\n"
                        "        AND account_fingerprint NOT GLOB '*[^0-9a-f]*')),\n"
                        '    runtime_digest TEXT,\n'
                        '    policy_digest TEXT,\n'
                        "    claimed_at_ms INTEGER NOT NULL CHECK(typeof(claimed_at_ms)='integer' AND "
                        'claimed_at_ms>=0),\n'
                        '    deadline_at_ms INTEGER,\n'
                        '    clock_reference_ns INTEGER,\n'
                        '    execution_deadline_ns INTEGER,\n'
                        '    clock_owner_digest TEXT,\n'
                        '    released_at_ms INTEGER,\n'
                        '    release_digest TEXT,\n'
                        '    PRIMARY KEY(project_id,handle_digest),\n'
                        "    CHECK((kind='claimed' AND provider IS NOT NULL AND bridge_run_id IS NOT NULL\n"
                        "        AND typeof(runtime_digest)='text' AND length(runtime_digest)=64\n"
                        "        AND runtime_digest NOT GLOB '*[^0-9a-f]*'\n"
                        "        AND typeof(policy_digest)='text' AND length(policy_digest)=64\n"
                        "        AND policy_digest NOT GLOB '*[^0-9a-f]*'\n"
                        "        AND typeof(deadline_at_ms)='integer' AND deadline_at_ms>claimed_at_ms\n"
                        "        AND typeof(clock_reference_ns)='integer' AND clock_reference_ns>=0\n"
                        "        AND typeof(execution_deadline_ns)='integer' AND "
                        'execution_deadline_ns>clock_reference_ns\n'
                        '        AND '
                        'execution_deadline_ns-clock_reference_ns=(deadline_at_ms-claimed_at_ms)*1000000\n'
                        "        AND typeof(clock_owner_digest)='text' AND length(clock_owner_digest)=64\n"
                        "        AND clock_owner_digest NOT GLOB '*[^0-9a-f]*')\n"
                        "        OR (kind='legacy_unknown' AND provider IS NULL AND account_fingerprint IS "
                        'NULL\n'
                        '        AND runtime_digest IS NULL AND policy_digest IS NULL AND deadline_at_ms IS '
                        'NULL\n'
                        '        AND clock_reference_ns IS NULL AND execution_deadline_ns IS NULL AND '
                        'clock_owner_digest IS NULL)),\n'
                        '    CHECK((released_at_ms IS NULL AND release_digest IS NULL)\n'
                        "        OR (typeof(released_at_ms)='integer' AND released_at_ms>=claimed_at_ms\n"
                        "        AND typeof(release_digest)='text' AND length(release_digest)=64\n"
                        "        AND release_digest NOT GLOB '*[^0-9a-f]*')),\n"
                        '    FOREIGN KEY(project_id,handle_digest,run_id)\n'
                        '        REFERENCES launch_claims(project_id,handle_digest,run_id),\n'
                        '    FOREIGN KEY(project_id,handle_digest,run_id,bridge_run_id)\n'
                        '        REFERENCES launch_claims(project_id,handle_digest,run_id,bridge_run_id)\n'
                        ')',
 'account_observation_requests': 'CREATE TABLE account_observation_requests(\n'
                                 'project_id TEXT NOT NULL,request_key TEXT NOT NULL,parameters_digest TEXT '
                                 'NOT NULL,\n'
                                 'runtime_digest TEXT NOT NULL,caller_scope TEXT NOT NULL,provider TEXT NOT '
                                 "NULL CHECK(provider IN ('codex','claude')),\n"
                                 'handle_digest TEXT,run_id TEXT,phase TEXT CHECK(phase IN '
                                 "('before','after')),\n"
                                 "observed_at_ms INTEGER NOT NULL CHECK(typeof(observed_at_ms)='integer' AND "
                                 'observed_at_ms>=0),\n'
                                 "deadline_at_ms INTEGER NOT NULL CHECK(typeof(deadline_at_ms)='integer' AND "
                                 'deadline_at_ms>observed_at_ms),\n'
                                 'state TEXT NOT NULL CHECK(state IN '
                                 "('pending','committed')),references_json TEXT,\n"
                                 'state_seal TEXT NOT NULL,\n'
                                 'CHECK((handle_digest IS NULL AND run_id IS NULL AND phase IS NULL)\n'
                                 'OR (handle_digest IS NOT NULL AND run_id IS NOT NULL AND phase IS NOT '
                                 'NULL)),\n'
                                 "CHECK((state='pending' AND references_json IS NULL) OR\n"
                                 "(state='committed' AND references_json IS NOT NULL AND "
                                 'length(references_json) BETWEEN 1 AND 4096)),\n'
                                 'PRIMARY KEY(project_id,request_key),\n'
                                 'FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE '
                                 'CASCADE,\n'
                                 'FOREIGN KEY(project_id,request_key) REFERENCES '
                                 'account_observation_origins(project_id,request_key)\n'
                                 'DEFERRABLE INITIALLY DEFERRED)',
 'admission_evidence': 'CREATE TABLE admission_evidence(\n'
                       'project_id TEXT NOT NULL,record_id TEXT NOT NULL,record_type TEXT NOT NULL,source '
                       'TEXT NOT NULL,\n'
                       'observed_at_ms INTEGER NOT NULL,provider TEXT,account_fingerprint TEXT,live_until_ms '
                       'INTEGER,\n'
                       'claude_pass INTEGER NOT NULL CHECK(claude_pass IN (0,1)),\n'
                       'PRIMARY KEY(project_id,record_id),\n'
                       'FOREIGN KEY(project_id,record_id) REFERENCES records(project_id,record_id) ON DELETE '
                       'CASCADE)',
 'admission_evidence_live': 'CREATE INDEX admission_evidence_live ON admission_evidence(live_until_ms) WHERE '
                            'live_until_ms IS NOT NULL',
 'admission_evidence_claude_pass': 'CREATE INDEX admission_evidence_claude_pass ON '
                                   'admission_evidence(account_fingerprint,observed_at_ms,project_id,record_id) '
                                   'WHERE claude_pass=1',
 'admission_evidence_account': 'CREATE INDEX admission_evidence_account ON '
                               'admission_evidence(provider,source,record_type,account_fingerprint,observed_at_ms) '
                               'WHERE account_fingerprint IS NOT NULL',
 'admission_evidence_insert': 'CREATE TRIGGER admission_evidence_insert AFTER INSERT ON records WHEN '
                              'NEW.record_type IN '
                              "('provider_billing','provider_headroom','admission_decision','probe_admission') "
                              'BEGIN INSERT INTO '
                              'admission_evidence(project_id,record_id,record_type,source,observed_at_ms,provider,account_fingerprint,live_until_ms,claude_pass) '
                              'VALUES(NEW.project_id,NEW.record_id,NEW.record_type,NEW.source,NEW.observed_at_ms,CASE '
                              'WHEN json_valid(CAST(NEW.content AS TEXT)) THEN CASE WHEN '
                              "json_type(CAST(NEW.content AS TEXT),'$.provider')='text' THEN "
                              "json_extract(CAST(NEW.content AS TEXT),'$.provider') END ELSE NULL END,CASE "
                              'WHEN json_valid(CAST(NEW.content AS TEXT)) THEN CASE WHEN '
                              "json_type(CAST(NEW.content AS TEXT),'$.account_fingerprint')='text' THEN "
                              "json_extract(CAST(NEW.content AS TEXT),'$.account_fingerprint') END ELSE NULL "
                              'END,CASE WHEN json_valid(CAST(NEW.content AS TEXT)) THEN CASE WHEN '
                              "json_type(CAST(NEW.content AS TEXT),'$.windows')='array' THEN (SELECT "
                              "MAX(json_extract(w.value,'$.resets_at')) FROM json_each(CAST(NEW.content AS "
                              "TEXT),'$.windows') w WHERE w.type='object' AND "
                              "json_type(w.value,'$.resets_at')='integer') END ELSE NULL END,CASE WHEN "
                              'json_valid(CAST(NEW.content AS TEXT)) THEN CASE WHEN '
                              "json_type(CAST(NEW.content AS TEXT),'$.provider')='text' AND "
                              "json_extract(CAST(NEW.content AS TEXT),'$.provider')='claude' AND "
                              "json_type(CAST(NEW.content AS TEXT),'$.decision')='text' AND "
                              "json_extract(CAST(NEW.content AS TEXT),'$.decision')='pass' AND "
                              "json_type(CAST(NEW.content AS TEXT),'$.account_fingerprint')='text' THEN 1 "
                              'ELSE 0 END ELSE 0 END); END'}
