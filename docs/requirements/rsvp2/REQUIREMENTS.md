# RSV-P2, RSV-P5 and RSV-P7

Accepted in D1911. Scope is reporting only. Preserve settlement, custody, reservation retirement, admission and retry behavior.

- **RSV-P2** — For each pending lost run observed by the service, learning-status reports its run handle and a fixed recovery reason when known. Distinguish settlement failures by step, unverified skips, workspace cleanup that did not complete, and journal settlement that did not complete. Never expose exception text or credentials.
- **RSV-P5** — Learning-status reports admission room using the result admission calculation, including reservations and kept-result bytes. Report blocking run handles, hold states, request digest prefixes and applicable releasing, unverified or stop-failure reasons in status and the busy refusal. Count retiring rows with NULL bodies in the same charged category as admission.
- **RSV-P7** — The restart result reports remaining settlement and in-flight result counts. When a stopped service released zero holds and reservations remain, say the reservation stays charged until the fresh service completes settlement.
