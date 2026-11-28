# S33d round 2 assertion audit
No existing assertion changed or removed. The original installer fixture now injects
its fake catalogue through the fixed reviewed-tree reader and calls the installer
without a caller-supplied catalogue. The original entry refusal fixture explicitly
requests installation, keeping it on the binary path now that non-TTY entry streams.
The scenario rationale now describes the registered offline scenario accurately;
the metadata framework requires this field even for the scenario layer.
