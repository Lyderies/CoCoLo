# S38 Usage auto-recovery

Authority: PLAN-0.4.0-v2.md S38 and Q5; OWNER-DECISIONS-0.4.0.md decision 344.

- S38-1: A usage refusal waits as waiting_for_usage, displays the measured reset, and is resent after that reset through fresh routing and authoritative admission.
- S38-2: A run cut off by usage ends usage_exhausted, discards partial work, and permits one fresh resend after confirmed cleanup.
- S38-3: A waiting request stops after two reset opportunities, with a plain line; repeated polls do not count as resets.
- S38-4: Only CoCoLo or the owner resumes; the owner can cancel, and cancelled work is never resent.
- S38-5: Usage is per provider. Fresh routing may switch providers only when the routing row permits; no provider names are embedded in recovery logic.
