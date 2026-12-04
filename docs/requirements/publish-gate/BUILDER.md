# Builder evidence guidance

Keep raw evidence outside the repo, for example `~/.local/state/cocolo-evidence/publish-gate/`
or a private temporary directory. This includes timings, `.run.json` records, logs and
red/green/run transcripts. The checked native runner is
`~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh`; redirect its output externally.
For the parallel runner, give `--save-timings` an external path (CI uses `$RUNNER_TEMP`).
Commit only short scrubbed summaries: requirement, test name, red-to-green result and seconds.
Replace the home path with `~`; omit machine temp paths, account details and private terms.

Legacy raw files are inventoried in `scripts/publish-policy.json` under `known_exceptions`.
They remain untouched in this unit. The owner must schedule their cleanup; re-adding one is blocked.
Before acceptance the primary arranges independent other-provider and security reviews through CoCoLo.
The owner makes `publish-hygiene` required (general patterns only; CI holds no secret, decision 1034),
installs the protected pre-push gate once from a reviewed checkout with
`python3 -I scripts/install-publish-hook.py --set-hooks-path` (private terms are enforced only there),
and authorizes publication only from the cleaned history.
