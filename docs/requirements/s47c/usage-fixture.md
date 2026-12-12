# S44A-2 Claude usage fixture

Both Claude usage tests previously called `test_bridge.init_frame()` after selecting a route. The helper reported its fixed `claude-opus-5-5` default. When the selected route used a different model, the bridge rejected the init frame. The subsequent `commit_host_result` call supplied accepted result attempts, which conflicted with the bridged outcome.

Both tests now call `test_bridge.init_frame(model=route["model"])` so the fake child reports the model selected for that run. The reported token counts, the `usage = None` input, and every assertion are preserved. The missing-usage case still requires null token counts and `not_reported` coverage. Explicit model-mismatch fixtures remain intact.
