# E1 assertion preservation

No existing assertion, test method or fixture changed. AST comparison of every
pre-existing test_ method in test_golive_proxy_transport.py against HEAD found
zero changes. Eleven new regression methods and their helpers were added.

There are no old -> new assertion changes requiring primary approval. The
launcher handler change is product code: except TimeoutError -> except OSError,
required by UAB1; TimeoutError remains handled because it is an OSError subclass.
