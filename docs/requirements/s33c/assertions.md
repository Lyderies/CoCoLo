# Assertion audit

No assertion, fixture expectation or test source from the baseline changed.
One newly authored assertion was retargeted during API design:
schema.methods[capacity.get].scope == read -> schema.methods[health.get].scope == read.
Reason: expose the missing read through health.get {include_capacity:true}, preserving the baseline's exact
method-set assertion. New test invocations use that extension; every other new assertion/expected value is intact.
The initial red records the absent project binding. No primary permission exception is required.
