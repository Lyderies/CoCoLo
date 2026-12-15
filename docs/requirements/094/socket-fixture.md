# Socket fixture pathname scope

`ProjectRuntimeTests.test_the_cores_own_socket_is_allowed_and_nothing_that_only_looks_like_it`
uses a short private temporary base for its project copy. The base is created with
`tempfile.mkdtemp(prefix="as-", dir=Path("/tmp").resolve())`, given mode `0700`,
and registered for recursive cleanup immediately. Resolving `/tmp` uses the real
system temporary path (`/private/tmp` on macOS) without inheriting a potentially
long wrapper-controlled temporary root. The project is copied into the short
child name `p`, keeping both `core.sock` and `other.sock` within the macOS Unix
socket pathname limit independently of the wrapper directory length.

This change is confined to that test method. Its bundle fixture, shared setup,
helper behavior, other scenarios, and code under test are unchanged. All existing
cleanup remains, including the original fixture cleanup, socket close callbacks,
and explicit socket unlink operations; the short base has its own cleanup.

The test still binds real Unix sockets and checks that the private `core.sock`
is accepted, a world-accessible `core.sock` is refused, another socket is refused,
and a regular file or symbolic link named `core.sock` is refused. No assertions
are removed or weakened, and no skip is added.

The fixture requires an available, writable system `/tmp` whose resolved path is
short enough for Unix sockets. It does not address arbitrary relocation of that
system path, pathname limits in other fixtures, or production socket placement.
No installed runtime, real state, credentials, services, or activation is changed.
No validation commands were run for this change; tests, lint, registry work, and
commit are left to the primary agent.
