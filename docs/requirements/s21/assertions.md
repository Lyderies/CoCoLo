# Existing assertions changed

None. New tests extend coverage; inherited HM-2a assertions remain unchanged.

New-test fixture correction (no assertion changed): stage the raw CRLF blob before
adding tracked conversion attributes, rather than after. Otherwise fixture Git
normalizes the committed blob and the intended raw-byte oracle is never exercised.
