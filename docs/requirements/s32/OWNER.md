# Owner proof — pending, no live run performed by builder

Phase 6 run-ahead remains unmerged. Primary first reviews this diff, runs the
socket and installed lifecycle checks, and handles VERSION/catalogue refresh at
the approved phase gate. Builder changed neither VERSION nor runtime-releases.

On a reviewed installed runtime, the owner selects an enabled provider and model
from the installed registry/catalogue and starts the runner through the product:

```
python3 -I -B -S -X pycache_prefix=/dev/null <project>/.codex/orchestration/cli.py orch run --project <project> --state-root <state> --host-client <enrolled-host> --model <installed-model-id> --effort <supported-effort> --message-file <task-file>
```

Record a real-provider stretch with two automatic handoffs, three distinct
provider sessions, zero owner handoff/resume steps, context at the 200k phase /
250k safe-point triggers, sealed predecessor/successor links, and old reports
still readable. Running children must not be terminated to achieve rollover.
Rebuild the packet after a controlled runner kill without relying on an exported
handoff file; verify pending owner questions and decisions survive. Confirm an
independent core restart does not stop the runner.

Keep content-free evidence here: installed version/digest, provider/client
versions, session identifiers, event timestamps, trigger/context values, handoff
versions/links and command counts. No prompts, credentials or private task text.
Also record the accepted real-day RT-18 metrics: median context <150k, no response
>300k, handback p95 <400 tokens, <40 responses/hour during work, primary tool input
<25% of context growth, routine-day planning-model share <40%, and the handoff
report's thresholds. Fake-agent checks prove control flow, not these measurements.
