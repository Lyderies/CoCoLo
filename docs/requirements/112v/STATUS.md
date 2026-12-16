# b-112i conformance test fix

- STD-24 and L20.1 failed on `b300e4bf6` (2 tests, 17.312 s). After the S40-LEAK-1 relocation recorded in [assertions.md](assertions.md), both passed along with `test_s40_standard` and `test_review_verdict_required` (55 tests, 30.992 s).
- The catalogue matched byte for byte across two generations. The scoped parallel runner and the root metadata checks reported zero metadata errors. The root checks passed all 9 tests in 17.301 s.
