# 113ci-1 assertion record (D1849)

The existing equality assertion `self.assertEqual(stored.spec(), container_launch.machine_for(self.state, system="darwin"))` is preserved verbatim inside the inspection patch. The test now also asserts that the resolver inspects the stored spec exactly once.
