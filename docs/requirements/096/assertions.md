# Current helper record and runtime version

The unchanged GL-STORE-12 helper identity check rejected the earlier CLI digest after the container and routing branches were combined. The helper record is a runtime input. Preserve all versions including local 0.8.95, record a distinct build, and keep all activation gates closed.

- Runtime release, S47D-F2 and UPD-0888-4 advance the current version from 0.8.95 to 0.8.96. The ordered tail extends from three entries to four with 0.8.96 appended. Add a literal check for the 0.8.95 record and require a different current digest. S47D-F2 explicitly matches the new entry to the running runtime. All earlier checks remain.
- RS-B-B4t-3 and RS-B-B4t-9 extend the floor coverage through 0.8.95, with 0.8.96 as the new upper bound. The archived 0.8.69 fixture expects the exact stored and checked floor to advance from 0.8.95 to 0.8.96. The earlier fixture, refusal and ownership requirements remain unchanged.
- The original helper verification, engine registry and all activation checks remain unchanged.
