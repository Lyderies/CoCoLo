#!/bin/sh
# S40 C3: primary native handoff; only this worktree, no real provider or podman.
set -eu
if [ "${COCOLO_S40_C3_CLEAN:-}" != 1 ]; then
    exec env -i PATH="$PATH" HOME="$HOME" COCOLO_S40_C3_CLEAN=1 /bin/sh "$0"
fi
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
PY=~/Code/temp/cocolo-tfvenv/bin/python
export COCOLO_SKIP_REAL_PODMAN=1
export PYTHONDONTWRITEBYTECODE=1
export TMPDIR=/tmp/cocolo-s40-c3
mkdir -p "$TMPDIR"
export PYTHONPATH="$ROOT/scripts"
cd "$ROOT"
# Every new/affected module and the accepted schema/legacy-read evidence.
"$PY" -B scripts/parallel_tests.py --jobs 1 --module codex:tests.test_s40_conformance --module root:test_e2e_requirements --module root:test_e2e_strictness --module root:test_generate_test_metadata
# Full socket/process modules used by reference fixtures; primary runs these natively.
cd "$ROOT/packages/codex-agents"
for module in tests.test_s40_standard tests.test_control_api tests.test_project_monitor tests.test_core_api_transport tests.test_core_api_hardening tests.test_core_api_talk_control tests.test_core_api_reads tests.test_core_api_events tests.test_core_api_goal tests.test_s38_usage_recovery tests.test_project_host_result tests.test_project_worker_result tests.test_project_operational_qa tests.test_project_qa_commit; do
    "$PY" -B -m unittest "$module"
done
cd "$ROOT"
"$PY" -B scripts/cocolo_conformance.py
"$PY" -B scripts/cocolo_conformance.py --verify-seeded-faults
# Each bounded half runs every check for every seed: own FAIL required, no ERROR anywhere.
"$PY" -B scripts/cocolo_conformance.py --verify-seeded-faults --whole-suite --fault-half 1
"$PY" -B scripts/cocolo_conformance.py --verify-seeded-faults --whole-suite --fault-half 2
# The lenient request decoder violates STD-17 only; unrelated checks must pass.
if output=$("$PY" -B scripts/cocolo_conformance.py --seeded-fault lenient_decoder --std STD-17); then
    echo "ERROR: lenient decoder unexpectedly conformed to STD-17" >&2
    exit 1
fi
printf '%s\n' "$output"
case "$output" in
    "FAIL STD-17: invalid host request effect"*) ;;
    *) echo "ERROR: lenient decoder did not produce its labelled FAIL" >&2; exit 1 ;;
esac
"$PY" -B scripts/cocolo_conformance.py --seeded-fault lenient_decoder --std STD-19 --std STD-25 --std STD-30 --std STD-32
# Explicit seeded CLI failure; success here would break the handoff.
if "$PY" -B scripts/cocolo_conformance.py --seeded-fault stop_flag; then
    echo 'ERROR: seeded stop_flag target unexpectedly conformed' >&2
    exit 1
fi
# The actual registered L20.1 check, without unrelated lifecycle scenes.
"$PY" -B -c 'import sys; from pathlib import Path; sys.path.insert(0, "scripts"); from e2e_core import Phase; from e2e_checks_conformance import l20_1_cocolo_conformance; l20_1_cocolo_conformance(Phase("l20_1_cocolo_conformance", Path("/nonexistent"))); print("PASS L20.1")'
~/Code/temp/cocolo-lintvenv/bin/ruff check .
