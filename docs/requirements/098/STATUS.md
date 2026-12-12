# Direct state-read compatibility

The 0.8.97 correction passed all 26 initial measures but replaced the original direct load exception. Preserve that exception while retaining the startup hold, plain retry and non-writing shutdown behavior. Keep the rejected version's record and extend the version tests first. No activation or changes to original behavioral checks.
