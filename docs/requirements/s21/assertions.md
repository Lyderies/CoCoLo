# Existing assertions changed

None. New tests extend coverage; inherited HM-2a assertions remain unchanged.

New-test fixture correction (no assertion changed): stage the raw CRLF blob before
adding tracked conversion attributes, rather than after. Otherwise fixture Git
normalizes the committed blob and the intended raw-byte oracle is never exercised.

Round 2: no assertions present at base 9ce498f0 changed or removed.
New regression oracle corrections during development:
- Newly added mount sentinel expectation `contents` -> `data`, matching Case.folder's actual fixture bytes.
- Newly added git-add expectation `staged == b''` -> no staged path under `.cocolo/staging/`; tracked raw CRLF plus the fixture's committed conversion attributes can independently renormalize ignored.txt during add. The required no-staging oracle remains strict.
- Newly added Finding accessor `.reason` -> `.reason_code`, the existing Finding contract.
