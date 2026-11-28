# S38 Usage auto-recovery

Authority: PLAN-0.4.0-v2.md S38 and Q5; OWNER-DECISIONS-0.4.0.md decision 344.

- S38-1: A usage refusal waits as waiting_for_usage, displays the measured reset, and is resent after that reset through fresh routing and authoritative admission.
- S38-2: A run cut off by usage ends usage_exhausted, discards partial work, and permits one fresh resend after confirmed cleanup.
- S38-3: A waiting request stops after two reset opportunities, with a plain line; repeated polls do not count as resets.
- S38-4: Only CoCoLo or the owner resumes; the owner can cancel, and cancelled work is never resent.
- S38-5: Usage is per provider. Fresh routing may switch providers only when the routing row permits; no provider names are embedded in recovery logic.

Decision 691 (Opus review NOT-READY, reviews/040-s38-build/RESULT-opus-review.md; owner decision 344 Q5):

- S38-6: A resend that cannot be sent, or that a failure or a service restart cuts short, never stays resending: if nothing was sent it waits again within its two chances (or stops with a plain line); otherwise it stops with a plain line, asks its replacement run to stop, frees its recovery slot and is never sent twice.
- S38-7: Only a reset time from the account's own provider data starts a resend: a past, near or caller-given reset time cannot use up a chance, and two resends of one request are at least the minimum wait apart.
- S38-8: The wake-up routes again over every provider the routing row allows, each by its own current usage; after a cutoff the provider that ran out is not chosen again until its measured reset has passed, or the minimum wait when no reset is measured.
- S38-9: One long resent run does not hold up another request's resend or reset read.
- S38-10: Only a route the project host runs is handed to it to wait or resend; any other route keeps its refusal, and a resend whose fresh route the host cannot run stops with a plain line before any open.
- S38-11: Status and cancel of a cut-off run reach its usage recovery first, even while the control service still answers for the original run, so a cancel always wins over the pending resend.
- S38-12: A waiting request shows its reset time in local time with about how long remains, in one plain line.
