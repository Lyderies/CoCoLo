package main

// ONE-EXE U4 (fix round 1, M4): a Python launch counter that does not depend on the interpreter's path. A PATH wrapper alone misses a
// launch that names the interpreter by absolute path. So every interpreter start goes through a shim that (a) logs itself and (b) rewrites
// every Python launch made from inside it (subprocess, os.exec*, os.posix_spawn*) to run through the shim again, whatever path names the
// interpreter. A start is counted by its own log line; services are excluded by their named entry points.

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// launchShim runs the program given on its command line (the interpreter's own flags, then a script or -c code) after logging the start.
const launchShim = `import os, re, subprocess, sys
LOG, SHIM = %q, os.path.abspath(__file__)
args = sys.argv[1:]
i = 0
while i < len(args) and args[i].startswith("-") and args[i] != "-c":
    i += 2 if args[i] == "-X" else 1
with open(LOG, "a") as handle:
    handle.write("%%d %%s\n" %% (os.getpid(), " ".join(args).replace("\n", " ")))
REAL = os.path.realpath(sys.executable)
SERVICES = ("core_api.py",)
FLAGS = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]
def is_python(exe):
    exe = os.fspath(exe)
    return bool(re.match(r"^python[0-9.]*$", os.path.basename(exe))) or os.path.realpath(exe) == REAL
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish")
def note_shell(argv):
    # Fail closed: a shell launched from CoCoLo code can start an interpreter by any path, out of the shim's sight, so every
    # shell launch is itself an UNKNOWN START that counts.
    with open(LOG, "a") as handle:
        handle.write("%%d SHELL %%s\n" %% (os.getpid(), " ".join(str(a) for a in argv).replace("\n", " ")))
def rewrite(argv):
    argv = [os.fsdecode(a) if isinstance(a, (bytes, os.PathLike)) else a for a in argv]
    if argv and os.path.basename(str(argv[0])) in SHELLS:
        note_shell(argv)
    if argv and is_python(argv[0]) and any(str(a).endswith(SERVICES) for a in argv[1:8]):
        # a named service: seen (logged, then excluded by name) but started unchanged, because its identity check compares its exact argv
        with open(LOG, "a") as handle:
            handle.write("%%d SERVICE %%s\n" %% (os.getpid(), " ".join(str(a) for a in argv).replace("\n", " ")))
        return argv
    if argv and is_python(argv[0]) and SHIM not in argv[:8]:
        return [argv[0]] + FLAGS + [SHIM] + argv[1:]
    return argv
_popen = subprocess.Popen.__init__
def popen(self, args, *a, **k):
    if k.get("shell"):
        note_shell([args] if isinstance(args, (str, bytes, os.PathLike)) else args)
    elif isinstance(args, (list, tuple)):
        args = rewrite(args)
        if k.get("executable") and is_python(k["executable"]):
            k["executable"] = args[0]
    _popen(self, args, *a, **k)
subprocess.Popen.__init__ = popen
_system = os.system
def system(command):
    note_shell(["os.system", command])
    return _system(command)
os.system = system
for name in ("execv", "execve", "execvp", "execvpe"):
    def wrap(function):
        def run(path, argv, *rest):
            argv = rewrite(argv)
            return function(argv[0] if is_python(path) else path, argv, *rest)
        return run
    setattr(os, name, wrap(getattr(os, name)))
for name in ("posix_spawn", "posix_spawnp"):
    def wrap2(function):
        def run(path, argv, env, **k):
            argv = rewrite(argv)
            return function(argv[0] if is_python(path) else path, argv, env, **k)
        return run
    setattr(os, name, wrap2(getattr(os, name)))
if i < len(args) and args[i] == "-c":
    sys.argv = ["-c"] + args[i + 2:]
    exec(compile(args[i + 1], "<string>", "exec"), {"__name__": "__main__"})
else:
    import runpy
    sys.argv = args[i:]
    runpy.run_path(args[i], run_name="__main__")
`

// launchCounter puts a counting python3 first on PATH (inside a hidden folder of the account's own home folder, a place setup.sh trusts for
// python3) and returns the environment, the log of starts, and the starts that are not services (named entry points).
type launchCounter struct {
	Env  []string
	log  string
	real string
}

var serviceEntryPoints = []string{"core_api.py"}

func newLaunchCounter(t *testing.T, env []string, logDir string) *launchCounter {
	t.Helper()
	py, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("no python3")
	}
	py, _ = filepath.EvalSymlinks(py)
	realHome, _ := os.UserHomeDir()
	hidden, err := os.MkdirTemp(realHome, ".cocolo-e2e-")
	if err != nil {
		t.Skip("cannot make a hidden folder in the home folder")
	}
	t.Cleanup(func() { os.RemoveAll(hidden) })
	bin := filepath.Join(hidden, "bin")
	os.MkdirAll(bin, 0o755)
	lc := &launchCounter{log: filepath.Join(logDir, "starts.log"), real: py}
	shim := filepath.Join(hidden, "launch_shim.py")
	body := strings.Replace(launchShim, "LOG, SHIM = %q,", "LOG, SHIM = "+quote(lc.log)+",", 1)
	body = strings.ReplaceAll(body, "%%", "%")
	os.WriteFile(shim, []byte(body), 0o644)
	os.WriteFile(filepath.Join(bin, "python3"), []byte("#!/bin/bash\n"+
		// a named service is seen (logged, then excluded by name) but started unchanged: its identity check compares its exact argv
		"for a in \"$@\"; do case \"$a\" in *core_api.py) echo \"$$ SERVICE $*\" >> "+quote(lc.log)+"; exec -a \"$0\" '"+py+"' \"$@\";; esac; done\n"+
		"exec '"+py+"' -I -B -S -X pycache_prefix=/dev/null '"+shim+"' \"$@\"\n"), 0o755)
	lc.Env = append(append([]string{}, env...), "PATH="+bin+":"+os.Getenv("PATH"))
	return lc
}

func quote(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }

// Starts are the logged interpreter starts that are not named services.
func (c *launchCounter) Starts() []string {
	b, _ := os.ReadFile(c.log)
	var out []string
	for _, l := range strings.Split(strings.TrimSpace(string(b)), "\n") {
		service := false
		for _, name := range serviceEntryPoints {
			service = service || strings.Contains(l, name)
		}
		if l != "" && !service {
			out = append(out, l)
		}
	}
	return out
}

// The counter counts launches by any interpreter path, through any generation, and leaves named services out.
func TestE2ELaunchCounterCountsAbsoluteInterpreterLaunchesInEveryGeneration(t *testing.T) {
	dir := t.TempDir()
	lc := newLaunchCounter(t, os.Environ(), dir)
	g3 := filepath.Join(dir, "g3.py")
	os.WriteFile(g3, []byte("pass\n"), 0o644)
	os.WriteFile(filepath.Join(dir, "core_api.py"), []byte("pass\n"), 0o644) // a service: excluded by its entry point
	g2 := filepath.Join(dir, "g2.py")
	os.WriteFile(g2, []byte("import os, subprocess, sys\nsubprocess.run(["+pyq(lc.real)+", '-I', '"+g3+"'], check=True)\nos.execv("+pyq(lc.real)+", ["+pyq(lc.real)+", '-I', '"+g3+"'])\n"), 0o644)
	g1 := filepath.Join(dir, "g1.py")
	os.WriteFile(g1, []byte("import os, subprocess, sys\nsubprocess.run([sys.executable, '-I', '"+g2+"'], check=True)\nsubprocess.run(["+pyq(lc.real)+", '"+filepath.Join(dir, "core_api.py")+"'], check=True)\n"+
		"subprocess.run(['/bin/sh', '-c', "+pyq(lc.real+" "+g3)+"], check=True)\nsubprocess.run("+pyq(lc.real+" "+g3)+", shell=True, check=True)\nos.system("+pyq(lc.real+" "+g3)+")\n"), 0o644)
	c := exec.Command("/bin/bash", "-c", "python3 '"+g1+"'")
	c.Env = lc.Env
	if out, err := c.CombinedOutput(); err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	// g1 (by the PATH wrapper), g2 (sys.executable), g3 twice (an absolute interpreter and an exec); core_api.py is a service
	// plus three shell launches (sh -c, shell=True, os.system), each an unknown start: a shell can start any interpreter out of sight
	got := lc.Starts()
	shells := 0
	for _, l := range got {
		if strings.Contains(l, " SHELL ") {
			shells++
		}
	}
	if len(got) != 7 || shells != 3 {
		t.Fatalf("want 7 counted launches (4 python + 3 shell), got %d (%d shell):\n%s", len(got), shells, strings.Join(got, "\n"))
	}
	b, _ := os.ReadFile(lc.log)
	if !strings.Contains(string(b), "core_api.py") {
		t.Fatal("the service launch was not seen at all (it must be seen and then excluded by name)")
	}
}

func pyq(s string) string { return "'" + s + "'" }
