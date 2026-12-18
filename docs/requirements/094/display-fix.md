# Legacy public signer display correction (094)

The pre-consent legacy report no longer calls `describe_key`, `fingerprint`,
`ssh` or `ssh-keygen` to describe public keys. Its display-only helper loads
`codex_agents.owner_key_contracts` through the existing `clone_module` trusted
clone loader. It uses `owner_public_key_from_line` for the stored signer and
`checked_public_key` for the adjacent public file. Those pure helpers validate
canonical base64 and SSH wire fields and calculate SHA-256 over the decoded
wire blob. Display retains the exact public type followed by ` SHA256:` and
unpadded base64 of that digest. It does not use a subprocess, executable or
external dependency.

The report still compares explicit `(type, canonical base64 blob)` tuples.
Both sides must finish all display checks before returning a Boolean match or
mismatch. An invalid, unsupported or ambiguous side returns an absent display
and `match: None`, even when both files contain the same rejected bytes. This
comparison describes public bytes only; it grants no trust or signing authority.
The signer approval digest remains SHA-256 of the entire original signer file,
including any bytes that prevent a key display. File reads, usability, creation
date and report shape retain their existing behavior.

## Supported display input

The supported canonical owner-key encodings are `ssh-ed25519`,
`sk-ssh-ed25519@openssh.com`, `ssh-rsa`, `ecdsa-sha2-nistp256` and
`sk-ecdsa-sha2-nistp256@openssh.com`. The stored signer must be exactly the
shared contract's single `codex-agents-owner <type> <blob>\n` record. Signer
options, other principals, comments, extra records and missing final LF are
unknown. No first-record selection or cross-line field joining remains.

The public file accepts one UTF-8 record with optional single-line printable
comment, horizontal space/tab field separation and optional final LF or CRLF.
Comments are discarded, never printed. Embedded line endings, control characters
other than horizontal tabs, malformed UTF-8 and multiple records are unknown.
Canonical key values are checked without rewriting their type or base64 bytes;
padding changes, surplus wire fields, wrong inner types and nonminimal RSA
integers are rejected by the shared checker.

Display-only checks additionally require P-256's uncompressed coordinates to
be positive, below its field prime and on the P-256 curve. Its cofactor is one,
so finite curve membership also establishes subgroup membership. These checks
cover both ordinary and security-key P-256 records. RSA additionally requires
at least 1024 modulus bits, an odd nonsquare modulus, an odd exponent at least
three and below the modulus, and coprime exponent and modulus. These checks run
before either display or tuple comparison. Shared contracts and actual owner
verification are unchanged.

## Compatibility limits and handoff

This preserves the five shared owner-key forms for canonical values meeting
the additional public-parameter checks. It does not establish compatibility
with every format that an installed OpenSSH might previously have displayed.
Other curves, DSA, certificates, authorized-key options and noncanonical signer
text are unsupported here and remain unknown. There is no fallback process.
Security-key application bytes retain the existing shared contract's nonempty
field rule; no device or application identity is authenticated. Ed25519 retains
the shared contract's 32-byte encoding rule, including the existing public-only
serialization fixtures; no possession or private-key usability is proved.
RSA public checks do not prove that the modulus factors into suitable distinct
primes or that a usable matching private key exists. Full equivalence to
OpenSSH's mathematical validation across versions is unproven.

Only `scripts/attest.py` and this document were changed. The actual verification,
signer digest, approval, session/launch/Git guards, ownership, move, signing,
enrollment, key operations and authentication paths were not changed. No real
account data, credentials or owner state were used. No tests, lint, registry
checks, staging, commits, installs, agents, services or activation were run.
Source review confirms that the report's key display now reaches only the pure
clone helpers and local public arithmetic; execution and compatibility remain
unverified. Primary owns the eight `LegacyDisplayTests`, further malformed
public-input coverage, lint, registry checks and commit.
