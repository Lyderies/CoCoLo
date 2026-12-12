# Identity of the disabled 0.8.95 build

The original 0.8.94 assembly passed its release checks. Additional integration changed the runtime. The collector requires one distinct digest per version. Preserve the complete recorded history, including the local 0.8.94 entry, before testing the combined package.

- Runtime release, S47D-F2 and UPD-0888-4 now require 0.8.95 instead of 0.8.94 as the current version. The last two records 0.8.93 and 0.8.94 become the last three with 0.8.95 appended. Each test pins the old 0.8.94 digest and requires a different current digest. S47D-F2 compares the running code with the new entry. Every prior digest check remains.
- In the takeover store floor test, the upper example advances from 0.8.94 to 0.8.95 so the current floor is covered. For the native takeover test, both the exact stored floor and its validation advance from 0.8.94 to 0.8.95. The archived 0.8.69 build and the expected refusal remain unchanged.

For the new last-holder tests only, an experimental uncommitted check that the network still exists exactly at journal expiry was replaced by checks of no early release attempts, a matching release after proof, journal retention at the boundary and network absence after pruning. No existing committed assertion was dropped. The overlap fixture uses project egress records where the monitor looks for them. Other fixtures keep their original path.
