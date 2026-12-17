# U21C2: trusted network owner and public-CA launch integration (H-U21C-2, D1845)

Authority: control project reviews/040-u21c2-design (DECISION.md, brief-u21c2.md, the design review run
040-u21c2-design-run-20261217-063750: worker result.json and verifier vresult.json; the verifier wins).
Containers stay OFF: ACTIVATION_BLOCKERS and SETTINGS are unchanged.

- U21C2-R1 placement: one trusted listener per contained login run, never a container, bound to the run network's
  gateway; run networks are created with an explicit --subnet and --gateway. Traffic is attributed by socket peer equal
  to the INSPECTED workload container address on the run network (not the egress proxy's address, not the gateway);
  cross-run, header and retired peers are refused.
- U21C2-R2 trust material: only the public CA certificate bytes reach the workload, through one new read-only plan row
  (/run/cocolo-trust/ca.pem) that the effective mount read-back matches exactly; no CA key, TLS folder, credential or
  state-root path in any container's mounts, environment or inputs. The launch path refuses empty or incomplete
  workload roots before any trust material is issued.
- U21C2-R3 routing: login runs use a dedicated client spec (HTTPS_PROXY and https_proxy only, to the listener; caller
  proxy variables refused); the listener applies the C3 allowlist and records every attempt in the egress records
  folder in the egress proxy's record format.
- U21C2-R4 credential hook before upstream: a credential hook that refuses (any hook, not only the default) opens no
  upstream connection.
- U21C2-R5 lifecycle owner: one per-run owner, its ownership record written durably before preparation and each
  phase before its effect. Release only after durable child death or proven no-create, in order: retire listener,
  cancel and join forwards, disconnect proxy and remove the owned run network, last-user teardown of the project egress
  proxy and its network (never disturbing another admitted run), remove TLS, unlock, THEN finish login custody. Custody
  is kept on lock timeout, skipped, refused, in_use, unknown effects or failed absence proof; one remaining deadline;
  restart recovery ordered and idempotent; absence proofs check the listener as well as the network. Exceptions from
  transport start, plan construction and client_spec leave no orphans and never remove a network the run does not own.
