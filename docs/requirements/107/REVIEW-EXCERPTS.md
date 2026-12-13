# D1667 round 1: source excerpts for the reviewer (file:line, repo-relative, at the round 1 commit)

The excerpts are generated from the committed files; line numbers are those of the file at this commit.


## PODMAN_ENVIRONMENT (the product constant)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_runtime.py:204-209`

```python
  204  # C3: what the podman client reads from its environment to find its machine or service (a process
  205  # started with a bare environment, such as the detached watchdog, is given these and nothing else).
  206  PODMAN_ENVIRONMENT = ("HOME", "USER", "LOGNAME", "TMPDIR", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
  207                        "CONTAINER_HOST", "CONTAINER_CONNECTION", "CONTAINER_SSHKEY", "CONTAINERS_CONF",
  208                        "CONTAINERS_REGISTRIES_CONF", "CONTAINERS_STORAGE_CONF")
  209  _ZERO_CAPS = "0000000000000000"
```

## run_guarded environment handling
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_runtime.py:726-745`

```python
  726  def run_guarded(argv: Sequence[str], timeout: float, *, capture_limit: int | None = None, stdin_data: bytes | None = None,
  727                  environment: Mapping[str, str] | None = None) -> "PodmanResult | PodmanCapture":
  728      """Run one command to the end under the guard: its result, subprocess.TimeoutExpired once `timeout` passed
  729      (counted from this call, setting up and starting included), or ProcessCleanupError. When this returns or
  730      raises, nothing the command started is left running, and the kill and the reap are inside `timeout` plus
  731      at most REAP_SECONDS. With `capture_limit` (S24-4c) the answer is a PodmanCapture of the raw bytes, each
  732      stream read in chunks up to the limit plus one byte, never decoded. With `environment` (D1659) the command's
  733      Podman variables (PODMAN_ENVIRONMENT) are exactly those given, whatever this process holds now."""
  734      end = time.monotonic() + timeout
  735      process_environment = None
  736      if environment is not None:
  737          process_environment = {name: value for name, value in os.environ.items() if name not in PODMAN_ENVIRONMENT}
  738          process_environment.update(environment)
  739      open_fds: set[int] = set()
  740  
  741      def close(descriptor: int) -> None:
  742          if descriptor in open_fds:
  743              open_fds.discard(descriptor)
  744              os.close(descriptor)
  745  
```

## SubprocessPodman constructor, _options and the call paths
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_runtime.py:789-835`

```python
  789  
  790  class SubprocessPodman:
  791      """Runs the podman client at a fixed path, each command under `run_guarded` (nothing it starts outlives
  792      the call); FileNotFoundError when there is none."""
  793  
  794      def __init__(self, podman_path: str | None = None, *, global_args: Sequence[str] = ()):
  795          self.podman_path = podman_path
  796          self.global_args = tuple(global_args)
  797          # D1659: podman finds its machine and API socket from HOME, TMPDIR and the other PODMAN_ENVIRONMENT names. A
  798          # client reads them once, here, so every command it runs (the version query of the deadline check as much
  799          # as create or inspect) sees the same ones even if this process's environment changes between commands
  800          # (real Podman 6.1: `version` alone failed to dial a socket under the changed TMPDIR).
  801          self._environment = {name: os.environ[name] for name in PODMAN_ENVIRONMENT if name in os.environ}
  802  
  803      def _options(self) -> dict:
  804          """run_guarded's `environment` option, only when the process no longer holds the client's environment."""
  805          current = {name: os.environ[name] for name in PODMAN_ENVIRONMENT if name in os.environ}
  806          return {} if current == self._environment else {"environment": self._environment}
  807  
  808      def path(self) -> str:
  809          from .installed_helpers import checked_engine
  810          if self.podman_path is not None:
  811              return checked_engine(self.podman_path, PODMAN_PATHS)
  812          for candidate in PODMAN_PATHS:
  813              if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
  814                  return checked_engine(candidate, PODMAN_PATHS)
  815          raise FileNotFoundError("podman")
  816  
  817      def __call__(self, args: Sequence[str], timeout: float) -> PodmanResult:
  818          path = self.path()
  819          if not os.path.isfile(path) or not os.access(path, os.X_OK):
  820              raise FileNotFoundError(path)
  821          return run_guarded([path, *self.global_args, *args], timeout, **self._options())
  822  
  823      def capture(self, args: Sequence[str], timeout: float, limit: int) -> PodmanCapture:
  824          """S24-4c: the same command with its raw output bytes, bounded while read (see run_guarded)."""
  825          path = self.path()
  826          if not os.path.isfile(path) or not os.access(path, os.X_OK):
  827              raise FileNotFoundError(path)
  828          return run_guarded([path, *self.global_args, *args], timeout, capture_limit=limit, **self._options())
  829  
  830      def write_input(self, args: Sequence[str], timeout: float, raw: bytes) -> PodmanResult:
  831          """Owner 927: the guarded podman exec receives task bytes through stdin only."""
  832          path = self.path()
  833          if not os.path.isfile(path) or not os.access(path, os.X_OK):
  834              raise FileNotFoundError(path)
  835          return run_guarded([path, *self.global_args, *args], timeout, stdin_data=raw, **self._options())
```

## real_probe snapshot and runner. The hand list in real_probe is the same 13 names in the same order as PODMAN_ENVIRONMENT; real_probe cannot import codex_agents at import time (child processes), so a drift test (test_container_runtime.RealTestClientEnvironmentTests.test_round1_the_test_snapshot_names_exactly_the_product_podman_environment) pins equality
`packages/codex-agents/tests/real_probe.py:47-73`

```python
   47  # D1665: the Podman environment (HOME, TMPDIR, ...) this process had when the test module was imported, before any
   48  # fixture (`pin_helpers` -> ServiceLaunchTests.located) replaced HOME for a test. Plain dict copy, no I/O.
   49  _IMPORT_PODMAN_ENVIRONMENT = {name: os.environ[name] for name in (
   50      "HOME", "USER", "LOGNAME", "TMPDIR", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "CONTAINER_HOST",
   51      "CONTAINER_CONNECTION", "CONTAINER_SSHKEY", "CONTAINERS_CONF", "CONTAINERS_REGISTRIES_CONF",
   52      "CONTAINERS_STORAGE_CONF") if name in os.environ}
   53  
   54  
   55  def runner(path, **kwargs):
   56      """A SubprocessPodman whose every container create names the fixed hostname, and whose every command runs in the
   57      Podman environment the account really has (the one at import), not a fixture's replaced HOME (D1665)."""
   58      from codex_agents.container_runtime import SubprocessPodman
   59  
   60      class PinnedHostname(SubprocessPodman):
   61          def __call__(self, args, timeout):
   62              args = list(args)
   63              if args[:1] == ["create"]:
   64                  args.insert(1, "--hostname=" + HOSTNAME)
   65              return super().__call__(args, timeout)
   66  
   67      client = PinnedHostname(path, **kwargs)
   68      client._environment = dict(_IMPORT_PODMAN_ENVIRONMENT)
   69      return client
   70  
   71  
   72  def recipe_for(plain_runner, image):
   73      rows = json.loads(plain_runner(["image", "inspect", "--format=json", image], 30).stdout)
```

## helper_pins.py:163 (child-process fixture script sets HOME)
`packages/codex-agents/tests/helper_pins.py:158-168`

```python
  158          'sys.argv = sys.argv[1:]\n'
  159          'sys.path.insert(0, entries[entry])\n'
  160          'from codex_agents import host_commands\n'
  161          f'host_commands.account_home = lambda: Path({str(owner.home)!r})\n'
  162          'host_commands.temp_roots = lambda: set()\n'
  163          f'os.environ["HOME"] = {str(owner.home)!r}\n'
  164          'os.environ.pop("CODEX_HOME", None)\n'
  165          'popen, execv = subprocess.Popen, os.execv\n'
  166          'def command(argv):\n'
  167          '    if not isinstance(argv, (list, tuple)) or not argv or argv[0] != sys.executable:\n'
  168          '        return argv\n'
```

## test_dupd1_service_launch.py:35-40 (located replaces HOME for the whole test)
`packages/codex-agents/tests/test_dupd1_service_launch.py:33-41`

```python
   33  
   34      @contextlib.contextmanager
   35      def located(self):
   36          from codex_agents import host_commands
   37          with mock.patch.object(host_commands, 'account_home', lambda: self.home), \
   38                  mock.patch.object(host_commands, 'temp_roots', lambda: set()), \
   39                  mock.patch.dict(os.environ, {'HOME': str(self.home)}):
   40              os.environ.pop('CODEX_HOME', None)
   41              yield
```

## test_container_stop.py:951 (HOME replaced only around watchdog_config)
`packages/codex-agents/tests/test_container_stop.py:947-955`

```python
  947          real = container_launch.ContainerLauncher(cr.ContainerRuntime(CONTAINER_PROJECT, runner=runner),
  948                                                    launcher.journal, launcher.config)
  949          started = container_launch.StartedContainer('lnc_' + '1' * 32, 'cocolo-run-' + '2' * 32, '3' * 64,
  950                                                      '/machine.slice/libpod-3.scope')
  951          with mock.patch.dict(os.environ, {'HOME': '/var/empty/cocolo-home', 'XDG_RUNTIME_DIR': '/run/user/501'}):
  952              config = real.watchdog_config(started)
  953          argument = json.loads(config['argument'])
  954          self.assertEqual({'project': CONTAINER_PROJECT, 'prefix': cr.DEFAULT_NAME_PREFIX,
  955                            'podman': engine, 'global': ['--url', 'unix:///run/x.sock'],
```

## container_launch.py:1188 (production hands the Podman variables to the detached watchdog)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py:1183-1190`

```python
 1183                      'global': list(runner.global_args), 'name': started.name, 'grace': self.config.grace_seconds,
 1184                      'cgroup': started.cgroup_path or None, 'parent': os.getpid(), 'run': started.token,
 1185                      'record': str(record(started.token)) if record is not None else None}
 1186          if machine is not None:
 1187              argument['machine'] = machine  # every podman command and host read of its stop goes to this machine
 1188          environment = {name: os.environ[name] for name in PODMAN_ENVIRONMENT if name in os.environ}
 1189          return {'argument': json.dumps(argument, sort_keys=True, separators=(',', ':')), 'environment': environment}
 1190  
```

## process_tree.py:1158 (watchdog builds ONE SubprocessPodman from the handed environment)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/process_tree.py:1153-1163`

```python
 1153      module = sys.modules.get(spec.name)
 1154      if module is None:
 1155          module = importlib.util.module_from_spec(spec)
 1156          sys.modules[spec.name] = module
 1157          spec.loader.exec_module(module)
 1158      runner = module.SubprocessPodman(config["podman"], global_args=config["global"])
 1159      # S19 round 3: bound to the machine the container runs on (its connection, and `podman machine ssh <name>` for
 1160      # every cgroup read), so "gone" is never proven from the default machine.
 1161      runtime = module.ContainerRuntime(config["project"], name_prefix=config["prefix"], runner=runner,
 1162                                        machine=config.get("machine"))
 1163      labels = {module.PROJECT_LABEL: config["project"], module.RUN_LABEL: config["run"]}
```

## run_network.py: namespace / userns / cgroup rule (round 1)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/run_network.py:113-126`

```python
  113  _CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
  114  # Exact supported inspect representation. Other engine versions fail closed pending U19 evidence.
  115  _NAMESPACE_MODES = {"NetworkMode": "bridge", "PidMode": "private", "IpcMode": "shareable", "UTSMode": "private"}
  116  # D1659/D1667 (Podman 6.1.0 client / 6.1.4 server; real controls d1667-controls). Two namespaces need their own rule:
  117  # - User namespace: the reviewed proxy is created with `--userns=keep-id:uid=..,gid=..`, a user namespace of its own.
  118  #   Podman 6.1 reports it "private" (earlier engines, and a created container, may report ""); once the proxy is running
  119  #   only "private" is accepted. host / container: / ns: and every other value are refused in both states. No rootless
  120  #   engine knowledge is used: "" is never trusted for a started proxy.
  121  # - Cgroup namespace: Podman 6.1 never reports HostConfig.CgroupnsMode. HostConfig.CgroupMode is the faithful report
  122  #   ("host" or "private", checked against the kernel namespace inodes in the D1667 controls) and must be exactly
  123  #   "private". A CgroupnsMode that IS reported must also be "private" (earlier engines).
  124  _USERNS_BEFORE_START = ("", "private")
  125  _USERNS_STARTED = ("private",)
  126  # The capabilities Podman grants a container by default (containers.conf default_capabilities, Podman 6.1). With
```

## run_network.py: read-back of namespaces and tmpfs (round 1)
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/run_network.py:655-693`

```python
  655          # known, otherwise any path under this project's own container-profiles folder. Any other option or path refuses.
  656          options = host.get("SecurityOpt")
  657          seccomp = [value for value in options if isinstance(value, str) and value.startswith("seccomp=")] \
  658              if isinstance(options, list) else []
  659          if (not isinstance(options, list) or len(options) != 2 or options.count("no-new-privileges") != 1
  660                  or len(seccomp) != 1 or not (seccomp[0] == "seccomp=" + profile if profile is not None
  661                                               else self._private_profile_path(seccomp[0][len("seccomp="):]))):
  662              problems.append("the proxy security options differ from the reviewed options")
  663          limits = {"PidsLimit": PROXY_PIDS, "Memory": PROXY_MEMORY_BYTES, "MemorySwap": PROXY_MEMORY_BYTES,
  664                    "CpuPeriod": CPU_PERIOD_US, "CpuQuota": CPU_PERIOD_US}
  665          if any(type(host.get(name)) is not int or host.get(name) != value for name, value in limits.items()):
  666              problems.append("the proxy pids, memory, swap or cpu limits differ from the reviewed proxy")
  667          tmpfs = host.get("Tmpfs")
  668          scratch = tmpfs.get("/tmp") if isinstance(tmpfs, dict) else None
  669          if isinstance(scratch, str):
  670              scratch = scratch.split(",")
  671          # Podman 6.1 reports the options as one string without "rw": a tmpfs is writable unless "ro" is given, so a
  672          # missing "rw" means the same and "ro" (not in the set) still refuses. Podman 5 listed "rw" explicitly.
  673          expected_tmpfs = {f"size={PROXY_TMPFS_BYTES}", "rprivate", "nosuid", "nodev", "tmpcopyup"}
  674          if (not isinstance(scratch, list) or set(tmpfs) != {"/tmp"}
  675                  or any(not isinstance(part, str) for part in scratch)
  676                  or len(set(scratch)) != len(scratch) or set(scratch) - {"rw"} != expected_tmpfs):
  677              problems.append("the proxy /tmp tmpfs differs from the reviewed proxy")
  678          mounts = info.get("Mounts")
  679          if not isinstance(mounts, list) or [
  680                  (mount.get("Source"), mount.get("Destination"), mount.get("RW") is True,
  681                   mount.get("Type"), mount.get("Propagation")) if isinstance(mount, dict) else None
  682                  for mount in mounts] != [(self.records_dir, egress_proxy.RECORDS_TARGET, True, "bind", "rprivate")]:
  683              problems.append("the proxy mounts differ from its records folder")
  684          if host.get("PortBindings") != {} or host.get("Devices") != []:
  685              problems.append("the proxy publishes a port or holds a device")
  686          userns = host.get("UsernsMode")
  687          if (any(host.get(name) != value for name, value in _NAMESPACE_MODES.items())
  688                  or not (type(userns) is str and userns in (_USERNS_BEFORE_START if before_start else _USERNS_STARTED))
  689                  or host.get("CgroupMode") != "private"
  690                  or ("CgroupnsMode" in host and host["CgroupnsMode"] != "private")):
  691              problems.append("the proxy namespace modes differ from the reviewed proxy")
  692          try:
  693              networks = self._networks_of(info, allow_unassigned=before_start)
```

## test_golive_network_fix1.py: ProxyFixTests namespace and tmpfs loops (not in the earlier diff)
`packages/codex-agents/tests/test_golive_network_fix1.py:150-184`

```python
  150      def test_missing_fields_namespace_and_tmpfs_drift_refuse(self):
  151          self.ready()
  152          view = self.podman._inspect_view(self.proxy())
  153          _, digest = self.networks._proxy_arguments()
  154          for group in (None, 'HostConfig', 'Config', 'State', 'NetworkSettings'):
  155              for field in (view if group is None else view[group]):
  156                  with self.subTest(missing=(group, field)):
  157                      row = copy.deepcopy(view)
  158                      del (row if group is None else row[group])[field]
  159                      self.assertTrue(self.networks._proxy_problems(row, digest, view['Id']),
  160                                      f'missing {group}.{field} passed read-back')
  161          for field in ('NetworkMode', 'PidMode', 'IpcMode', 'UTSMode', 'UsernsMode', 'CgroupMode', 'CgroupnsMode'):
  162              for value in (None, '', 'host', 'surprise', 'container:foreign', 'ns:/foreign'):
  163                  with self.subTest(namespace=field, value=value):
  164                      row = copy.deepcopy(view)
  165                      row['HostConfig'][field] = value
  166                      self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))
  167          for value in ({'/tmp': f'size={rn.PROXY_TMPFS_BYTES},exec'},
  168                        {'/tmp': view['HostConfig']['Tmpfs']['/tmp'], '/extra': 'rw'},
  169                        {'/tmp': view['HostConfig']['Tmpfs']['/tmp'] + ',size=999'}):
  170              with self.subTest(tmpfs=value):
  171                  row = copy.deepcopy(view)
  172                  row['HostConfig']['Tmpfs'] = value
  173                  self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))
  174  
  175          for field in view['Mounts'][0]:
  176              with self.subTest(missing_mount_field=field):
  177                  row = copy.deepcopy(view)
  178                  del row['Mounts'][0][field]
  179                  self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))
  180          with self.subTest(missing_network_address=True):
  181              row = copy.deepcopy(view)
  182              row['NetworkSettings']['Networks'][self.networks.egress_name] = {}
  183              self.assertTrue(self.networks._read_back_problems(row, digest, row['Id']))
  184  
```

## test_golive_network_fix1.py: real-shape refusal cases and tmpfs forms
`packages/codex-agents/tests/test_golive_network_fix1.py:332-372`

```python
  332      def test_real_shape_refusals_keep_their_security_meaning(self):
  333          dropped = self.observed()['HostConfig']['CapDrop']
  334          seccomp = self.observed()['HostConfig']['SecurityOpt'][1]
  335          cases = {
  336              'capability added': dict(CapAdd=['CAP_NET_RAW']),
  337              'privileged': dict(Privileged=True),
  338              'default capability missing from CapDrop': dict(CapDrop=[c for c in dropped if c != 'CAP_SETUID']),
  339              'CapDrop emptied': dict(CapDrop=[]),
  340              'CapDrop is junk': dict(CapDrop=['ALL', 7]),
  341              'extra security option': dict(SecurityOpt=['no-new-privileges', seccomp, 'label=disable']),
  342              'other seccomp path': dict(SecurityOpt=['no-new-privileges', 'seccomp=/etc/other/seccomp.json']),
  343              'seccomp unconfined': dict(SecurityOpt=['no-new-privileges', 'seccomp=unconfined']),
  344              'seccomp missing': dict(SecurityOpt=['no-new-privileges']),
  345              'no-new-privileges missing': dict(SecurityOpt=[seccomp, 'label=disable']),
  346              'two seccomp options': dict(SecurityOpt=[seccomp, seccomp]),
  347              'host user namespace': dict(UsernsMode='host'),
  348              'foreign user namespace': dict(UsernsMode='ns:/proc/1/ns/user'),
  349              'host cgroup namespace': dict(CgroupnsMode='host'),
  350              'null cgroup namespace': dict(CgroupnsMode=None),
  351              'tmpfs read-only': dict(Tmpfs={'/tmp': 'size=16777216,ro,rprivate,nosuid,nodev,tmpcopyup'}),
  352              'tmpfs nodev missing': dict(Tmpfs={'/tmp': 'size=16777216,rprivate,nosuid,tmpcopyup'}),
  353              'tmpfs nosuid missing': dict(Tmpfs={'/tmp': 'size=16777216,rprivate,nodev,tmpcopyup'}),
  354              'tmpfs exec added': dict(Tmpfs={'/tmp': 'size=16777216,rprivate,nosuid,nodev,tmpcopyup,exec'}),
  355              'tmpfs noexec added (not the reviewed set)': dict(
  356                  Tmpfs={'/tmp': 'size=16777216,rprivate,nosuid,nodev,tmpcopyup,noexec'}),
  357              'tmpfs resized': dict(Tmpfs={'/tmp': 'size=999,rprivate,nosuid,nodev,tmpcopyup'}),
  358              'tmpfs duplicated option': dict(Tmpfs={'/tmp': 'size=16777216,rw,rw,rprivate,nosuid,nodev,tmpcopyup'}),
  359          }
  360          for label, change in cases.items():
  361              with self.subTest(label):
  362                  self.assertTrue(self.problems(self.created_view(**change), before_start=True), label)
  363  
  364      @requirements('GL-CON-2')
  365      def test_tmpfs_options_may_be_a_list_or_carry_rw_explicitly(self):
  366          for value in ('size=16777216,rw,rprivate,nosuid,nodev,tmpcopyup',
  367                        ['size=16777216', 'rprivate', 'nosuid', 'nodev', 'tmpcopyup']):
  368              with self.subTest(value=value):
  369                  self.assertEqual([], self.problems(self.created_view(Tmpfs={'/tmp': value}), before_start=True))
  370  
  371      @requirements('GL-CON-2')
  372      def test_unreported_capability_sets_mean_none_held_in_both_states_but_held_ones_refuse(self):
```

## test_golive_network_fix1.py: round 1 cgroup, userns, list-tmpfs, state and cap controls
`packages/codex-agents/tests/test_golive_network_fix1.py:445-545`

```python
  445      @requirements('GL-CON-2')
  446      def test_round1_a_private_cgroup_namespace_must_be_reported_by_cgroupmode(self):
  447          """D1667 round 1: Podman 6.1 never reports CgroupnsMode; CgroupMode is the faithful report ('host' or 'private')."""
  448          self.assertEqual([], self.problems(self.created_view(CgroupMode='private'), before_start=True))
  449          for value in ('host', '', None, 'container:foreign', 'ns:/proc/1/ns/cgroup', 'surprise', 7):
  450              with self.subTest(CgroupMode=value):
  451                  self.assertTrue(self.problems(self.created_view(CgroupMode=value), before_start=True))
  452          missing = self.created_view()
  453          del missing['HostConfig']['CgroupMode']
  454          self.assertTrue(self.problems(missing, before_start=True), 'an unreported cgroup namespace passed')
  455          running = self.started_view()
  456          self.assertEqual([], self.problems(running, profile=None))
  457          running['HostConfig']['CgroupMode'] = 'host'
  458          self.assertTrue(self.problems(running, profile=None))
  459          # A CgroupnsMode that IS reported must still be private, next to a private CgroupMode.
  460          self.assertEqual([], self.problems(self.created_view(CgroupnsMode='private'), before_start=True))
  461          for value in ('host', None, '', 'surprise'):
  462              with self.subTest(CgroupnsMode=value):
  463                  self.assertTrue(self.problems(self.created_view(CgroupnsMode=value), before_start=True))
  464  
  465      @requirements('GL-CON-2')
  466      def test_round1_the_proxy_user_namespace_is_private_once_running(self):
  467          """D1667 round 1: the proxy is created with --userns=keep-id:..., a user namespace of its own. Created: '' or
  468          'private'; started: exactly 'private'. Rootless knowledge is not needed (and not used)."""
  469          args, _ = self.networks._proxy_arguments()
  470          self.assertTrue(any(arg.startswith('--userns=keep-id:') for arg in args))
  471          for value in ('', 'private'):
  472              with self.subTest(before_start=value):
  473                  self.assertEqual([], self.problems(self.created_view(UsernsMode=value), before_start=True))
  474          self.assertEqual([], self.problems(self.started_view(), profile=None))
  475          for value in ('', 'host', 'container:foreign', 'ns:/proc/1/ns/user', 'private ', None, 7):
  476              with self.subTest(started=value):
  477                  view = self.started_view()
  478                  view['HostConfig']['UsernsMode'] = value
  479                  self.assertTrue(self.problems(view, profile=None), 'a started proxy outside a private userns passed')
  480          for value in ('host', 'container:foreign', 'ns:/proc/1/ns/user', None, 7):
  481              with self.subTest(created=value):
  482                  self.assertTrue(self.problems(self.created_view(UsernsMode=value), before_start=True))
  483          view = self.started_view()
  484          del view['HostConfig']['UsernsMode']
  485          self.assertTrue(self.problems(view, profile=None))
  486  
  487      @requirements('GL-CON-2')
  488      def test_round1_list_form_tmpfs_malformations_refuse(self):
  489          good = ['size=16777216', 'rprivate', 'nosuid', 'nodev', 'tmpcopyup']
  490          cases = {
  491              'ro present': good + ['ro'],
  492              'duplicate option': good + ['nosuid'],
  493              'duplicate rw': good + ['rw', 'rw'],
  494              'non-string entry': good + [7],
  495              'None entry': good + [None],
  496              'nodev missing': [part for part in good if part != 'nodev'],
  497              'nosuid missing': [part for part in good if part != 'nosuid'],
  498              'rprivate missing': [part for part in good if part != 'rprivate'],
  499              'tmpcopyup missing': [part for part in good if part != 'tmpcopyup'],
  500              'size missing': good[1:],
  501              'size changed': ['size=999'] + good[1:],
  502              'exec added': good + ['exec'],
  503              'noexec added (not the reviewed set)': good + ['noexec'],
  504              'empty list': [],
  505              'dict form': {'size': 16777216},
  506              'number': 7,
  507              'None': None,
  508          }
  509          for label, value in cases.items():
  510              with self.subTest(label):
  511                  self.assertTrue(self.problems(self.created_view(Tmpfs={'/tmp': value}), before_start=True), label)
  512          self.assertEqual([], self.problems(self.created_view(Tmpfs={'/tmp': good + ['rw']}), before_start=True))
  513  
  514      @requirements('GL-CON-2')
  515      def test_round1_only_the_state_differs_for_a_proxy_in_the_wrong_lifecycle_state(self):
  516          """Isolated state controls: address, profile, caps and everything else are valid for the state read."""
  517          running = self.started_view()
  518          self.assertEqual([], self.problems(running, profile=None))
  519          created_as_running = copy.deepcopy(running)
  520          created_as_running['State'] = {'Status': 'created', 'Running': False}
  521          self.assertTrue(self.problems(created_as_running, profile=None))
  522          self.assertTrue(self.problems(created_as_running, profile=None, before_start=False))
  523          for state in ({'Status': 'running', 'Running': False}, {'Status': 'created', 'Running': True},
  524                        {'Status': 'exited', 'Running': False}, {'Status': 'running', 'Running': 1}):
  525              with self.subTest(state=state):
  526                  view = copy.deepcopy(running)
  527                  view['State'] = state
  528                  self.assertTrue(self.problems(view, profile=None))
  529          # A running proxy read as created (valid address only because it is running) must refuse on state alone.
  530          self.assertTrue(self.problems(running, before_start=True, profile=self.profile()))
  531  
  532      @requirements('GL-CON-2')
  533      def test_round1_null_caps_do_not_excuse_an_incomplete_capdrop_after_start(self):
  534          running = self.started_view()
  535          running['EffectiveCaps'], running['BoundingCaps'] = None, None
  536          self.assertEqual([], self.problems(running, profile=None))
  537          dropped = self.observed()['HostConfig']['CapDrop']
  538          for missing in dropped:
  539              with self.subTest(missing=missing):
  540                  view = copy.deepcopy(running)
  541                  view['HostConfig']['CapDrop'] = [c for c in dropped if c != missing]
  542                  self.assertTrue(self.problems(view, profile=None), 'null caps hid a missing default drop')
  543  
  544      @requirements('GL-CON-2')
  545      def test_the_private_profile_folder_rule_refuses_look_alike_paths(self):
```
