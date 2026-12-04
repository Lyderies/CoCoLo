# CI 0.8.78 fixes (run 47034712517)

- PY-MIN (owner decision 2026-12-03): CoCoLo requires Python 3.14 or newer. Every pyproject says `requires-python = ">=3.14"`,
  every GitHub workflow job uses `python-version: "3.14"` (CI tests what local runs use), and an older interpreter is refused by
  the setup wizard before anything else loads with: `CoCoLo needs Python 3.14 or newer; this computer has X. Install Python 3.14, then run setup again.`
