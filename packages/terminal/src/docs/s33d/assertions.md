# S33d round 2 assertion audit
No existing assertion changed or removed. Original Go test bodies keep their
assertions; the process helper adds separate partial-write and nonblocking-probe
modes. Every new launcher test replaces or traps all native tool entry points.
