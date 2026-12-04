package main

// ONE-EXE U4: end to end through the real `cocolo` binary in a pty (the design's "Go e2e"). The binary is built here and run from a
// CoCoLo-shaped folder. Most cases use a tiny stand-in setup.sh that speaks the engine protocol (no Python); the real-engine case is
// gated on COCOLO_ENGINE_FOLDER like U3a's. The pty comes from /usr/bin/script, so these run on macOS and Linux with util-linux.

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

var (
	builtOnce sync.Once
	builtPath string
	builtErr  error
)

func cocoloBinary(t *testing.T) string {
	t.Helper()
	builtOnce.Do(func() {
		dir, err := os.MkdirTemp("", "cocolo-e2e-bin-")
		if err != nil {
			builtErr = err
			return
		}
		builtPath = filepath.Join(dir, "cocolo")
		c := exec.Command("go", "build", "-o", builtPath, ".")
		c.Env = append(os.Environ(), "GOPROXY=off", "CGO_ENABLED=0")
		if out, err := c.CombinedOutput(); err != nil {
			builtErr = &exec.ExitError{Stderr: out}
		}
	})
	if builtErr != nil {
		t.Fatalf("go build: %v", builtErr)
	}
	return builtPath
}

const standInEngine = `#!/bin/bash
# a stand-in engine: just enough protocol for the flows (no Python). Its session.open says "control_project":false: it stands
# for an engine WITH a known control-project record naming another folder (F4-ONE). A real engine today has no such record
# and answers null, which the gate refuses (TestF4OneRealEngineNullAnswerRefusesWithThePlainSetupUpdateReason; decision 607).
[ -n "$FAKE_LOG" ] && echo started >> "$FAKE_LOG"
here=$(dirname "$0")
while IFS= read -r line <&3; do
  id=$(printf '%s' "$line" | sed -E 's/.*"id":([^,}]*).*/\1/')
  case "$line" in
  *'"method":"initialize"'*) printf '{"jsonrpc":"2.0","id":%s,"result":{"protocol":1,"release":"%s","engine_pid":1}}\n' "$id" "$(tr -d '\n' < "$here/packages/codex-agents/native-package/VERSION")" >&4;;
  *'"method":"session.open"'*) printf '{"jsonrpc":"2.0","id":%s,"result":{"version_case":"older","action":"x","release":"9.9.9","installed":"0.8.0","control_project":false}}\n' "$id" >&4;;
  *'"method":"update.run"'*) printf '{"jsonrpc":"2.0","method":"log.line","params":{"text":"12:00:00  installer install x: started"}}\n' >&4; exit 7;;
  esac
done
`

// e2eFolder builds a CoCoLo-shaped folder around a copy of the binary: setup.sh, VERSION and a catalogue that lists the binary's
// digest (or a wrong one, when tamper is set). The binary sits at <folder>/cocolo while the catalogue keeps the release names.
func e2eFolder(t *testing.T, script string, tamper bool) (folder string, env []string) {
	t.Helper()
	home := t.TempDir()
	folder = filepath.Join(home, "cocolo-folder")
	for _, d := range []string{"packages/terminal", "packages/codex-agents/native-package"} {
		if err := os.MkdirAll(filepath.Join(folder, d), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	body, err := os.ReadFile(cocoloBinary(t))
	if err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(folder, "cocolo"), body, 0o755)
	os.WriteFile(filepath.Join(folder, "setup.sh"), []byte(script), 0o755)
	os.WriteFile(filepath.Join(folder, "packages/codex-agents/native-package/VERSION"), []byte("9.9.9\n"), 0o644)
	sum := sha256.Sum256(body)
	digest := hex.EncodeToString(sum[:])
	if tamper {
		digest = strings.Repeat("0", 64)
	}
	cat, _ := json.Marshal(map[string]any{"binaries": map[string]any{"darwin-arm64": map[string]string{"file": "cocolo-terminal-darwin-arm64", "sha256": digest}}})
	os.WriteFile(filepath.Join(folder, "packages/terminal/catalogue.json"), cat, 0o644)
	os.MkdirAll(filepath.Join(home, ".config", "cocolo"), 0o700)
	os.WriteFile(filepath.Join(home, ".config", "cocolo", "prefs.json"), []byte(`{"setup_done":true}`), 0o600)
	env = append(os.Environ(), "HOME="+home, "XDG_STATE_HOME="+filepath.Join(home, "state"), "TERM=xterm-256color", "NO_COLOR=1",
		"FAKE_LOG="+filepath.Join(home, "engine-started"), "COCOLO_TOKEN=")
	return folder, env
}

type ptyRun struct {
	cmd *exec.Cmd
	in  interface{ Write([]byte) (int, error) }
	mu  sync.Mutex
	out bytes.Buffer
}

func (p *ptyRun) Write(b []byte) (int, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.out.Write(b)
}

var ansi = regexp.MustCompile("\x1b\\[[0-9;?]*[a-zA-Z]|\x1b\\][^\x07]*\x07|\x1b[()][A-Z0-9]")

// text is the screen output with control sequences removed and white space collapsed (wrapping and redraws do not matter).
func (p *ptyRun) text() string {
	p.mu.Lock()
	defer p.mu.Unlock()
	return strings.Join(strings.Fields(ansi.ReplaceAllString(p.out.String(), " ")), " ")
}

func (p *ptyRun) raw() string {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.out.String()
}

func (p *ptyRun) waitFor(t *testing.T, want string, d time.Duration) {
	t.Helper()
	end := time.Now().Add(d)
	for time.Now().Before(end) {
		if strings.Contains(p.text(), want) {
			return
		}
		time.Sleep(100 * time.Millisecond)
	}
	t.Fatalf("never saw %q; screen text:\n%s", want, p.text())
}

func (p *ptyRun) wait(t *testing.T, d time.Duration) {
	t.Helper()
	done := make(chan error, 1)
	go func() { done <- p.cmd.Wait() }()
	select {
	case <-done:
	case <-time.After(d):
		_ = p.cmd.Process.Kill()
		t.Fatal("cocolo did not exit")
	}
}

// runCocolo runs <folder>/cocolo in a pty made by script(1); stdin is a pipe the test types into.
func runCocolo(t *testing.T, folder string, env []string, args ...string) *ptyRun {
	t.Helper()
	if _, err := os.Stat("/usr/bin/script"); err != nil {
		t.Skip("no script(1) to make a pty")
	}
	argv := []string{"-q", "/dev/null", filepath.Join(folder, "cocolo")}
	if runtime.GOOS == "linux" {
		argv = []string{"-qec", filepath.Join(folder, "cocolo") + " " + strings.Join(args, " "), "/dev/null"}
	} else {
		argv = append(argv, args...)
	}
	p := &ptyRun{}
	p.cmd = exec.Command("/usr/bin/script", argv...)
	p.cmd.Env = env
	p.cmd.Stdout, p.cmd.Stderr = p, p
	in, err := p.cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	p.in = in
	if err := p.cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = p.cmd.Process.Kill() })
	return p
}

func (p *ptyRun) type_(s string) { _, _ = p.in.Write([]byte(s)) }

// ---- the cases ----

func TestE2EACatalogueMismatchIsRefusedAndNoEngineStarts(t *testing.T) {
	folder, env := e2eFolder(t, standInEngine, true)
	proj := t.TempDir()
	p := runCocolo(t, folder, env, "--project", proj)
	p.waitFor(t, "not from this CoCoLo folder", 20*time.Second)
	if !strings.Contains(p.text(), "Nothing was changed") || !strings.Contains(p.text(), "matching download") {
		t.Fatalf("the refusal must say what to do: %s", p.text())
	}
	p.type_("\x03")
	p.wait(t, 10*time.Second)
	if _, err := os.Stat(filepath.Join(filepath.Dir(folder), "engine-started")); err == nil {
		t.Fatal("the engine was started for a program that is not from this folder")
	}
}

func TestE2EAnEngineKilledMidRunGivesTheHonestTextAndRestoresTheScreen(t *testing.T) {
	folder, env := e2eFolder(t, standInEngine, false)
	proj := t.TempDir()
	p := runCocolo(t, folder, env, "--project", proj)
	p.waitFor(t, "Update available", 30*time.Second) // an older install: the first screen offers the update and waits
	p.waitFor(t, "Nothing changes until you press Enter", 5*time.Second)
	p.type_("\r") // the owner's OK
	p.waitFor(t, "Some changes may have completed; check this project before continuing", 20*time.Second)
	p.type_("\x03")
	p.wait(t, 10*time.Second)
	if !strings.Contains(p.raw(), "\x1b[?1049l") {
		t.Fatal("the screen was not restored (the alternate screen was never left)")
	}
}

func TestE2EOnlyTheEngineClientNamesBashAndSetupSh(t *testing.T) {
	files, _ := filepath.Glob("*.go")
	quoted := regexp.MustCompile(`"[^"]*(setup\.sh|python)[^"]*"`)
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") || f == "engine_client.go" {
			continue
		}
		body, _ := os.ReadFile(f)
		for i, line := range strings.Split(string(body), "\n") {
			code := strings.TrimSpace(line)
			if strings.HasPrefix(code, "//") {
				continue
			}
			// owner-facing sentences may say "./setup.sh"; a program or path string may not
			for _, m := range quoted.FindAllString(code, -1) {
				if !strings.Contains(m, " ") && !strings.Contains(m, "./setup.sh") {
					t.Errorf("%s:%d names setup.sh or python outside the engine client: %s", f, i+1, m)
				}
			}
		}
	}
}

func TestE2ERealEngineStartsAndReachesTheSessionStep(t *testing.T) {
	real := os.Getenv("COCOLO_ENGINE_FOLDER")
	if real == "" {
		t.Skip("set COCOLO_ENGINE_FOLDER to a CoCoLo folder with setup.sh --engine")
	}
	// A folder of our own around the real one: its scripts and packages by link, our catalogue for this binary.
	folder, env := e2eFolder(t, "", false)
	os.Remove(filepath.Join(folder, "setup.sh"))
	script, _ := os.ReadFile(filepath.Join(real, "setup.sh"))
	os.WriteFile(filepath.Join(folder, "setup.sh"), script, 0o755)
	_ = os.Symlink(filepath.Join(real, "scripts"), filepath.Join(folder, "scripts"))
	os.RemoveAll(filepath.Join(folder, "packages", "codex-agents"))
	for _, n := range []string{"codex-agents", "claude-agents"} {
		_ = os.Symlink(filepath.Join(real, "packages", n), filepath.Join(folder, "packages", n))
	}
	proj := t.TempDir()
	run := func(args ...string) *ptyRun { return runCocolo(t, folder, env, args...) }
	p := run("--project", proj)
	// An engine that is ready but cannot serve session.open yet (U2c is wired after U2 merges) leaves the window "core not reachable";
	// once it does serve it, an empty folder is a version case with its action. A gate would show a refusal instead.
	reached := func() bool {
		return strings.Contains(p.text(), "core not reachable") || strings.Contains(p.text(), "Check this project")
	}
	end := time.Now().Add(60 * time.Second)
	for time.Now().Before(end) && !reached() {
		time.Sleep(200 * time.Millisecond)
	}
	if !reached() {
		t.Fatalf("the real engine never reached the session step:\n%s", p.text())
	}
	p.type_("\x03")
	p.wait(t, 15*time.Second)
}

// realEngineHome builds a folder around the real engine (COCOLO_ENGINE_FOLDER) and an account of its own, with every Python start counted
// by the interpreter-path-independent counter (e2e_launch_test.go). The account is CLEAN: no preferences are written.
func realEngineHome(t *testing.T) (folder string, lc *launchCounter, project string) {
	t.Helper()
	real, installed := os.Getenv("COCOLO_ENGINE_FOLDER"), os.Getenv("COCOLO_ENGINE_PROJECT")
	if real == "" {
		real = filepath.Join(os.Getenv("HOME"), "Code", "temp", "cocolo-one-int") // the integrated engine (current head of its branch)
	}
	if _, err := os.Stat(filepath.Join(real, "setup.sh")); err != nil {
		t.Fatalf("no engine folder at %s (set COCOLO_ENGINE_FOLDER)", real)
	}
	if installed == "" { // prepare a set-up throwaway project under a short /tmp path, the way the engine's own test does
		py := os.Getenv("COCOLO_TEST_PYTHON")
		if py == "" {
			py = filepath.Join(os.Getenv("HOME"), "Code", "temp", "cocolo-tfvenv", "bin", "python")
		}
		out := filepath.Join(t.TempDir(), "project.txt")
		cmd := exec.Command(py, "-B", "testdata/prepare_engine_project.py", real, out)
		if b, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("could not prepare the engine project: %v\n%s", err, b)
		}
		b, _ := os.ReadFile(out)
		installed = string(b)
		t.Cleanup(func() { os.RemoveAll(filepath.Dir(installed)) })
	}
	folder, env := e2eFolder(t, "", false)
	home := filepath.Dir(folder)
	os.RemoveAll(filepath.Join(home, ".config")) // a clean account
	script, _ := os.ReadFile(filepath.Join(real, "setup.sh"))
	os.WriteFile(filepath.Join(folder, "setup.sh"), script, 0o755)
	_ = os.Symlink(filepath.Join(real, "scripts"), filepath.Join(folder, "scripts"))
	os.RemoveAll(filepath.Join(folder, "packages", "codex-agents"))
	for _, n := range []string{"codex-agents", "claude-agents"} {
		_ = os.Symlink(filepath.Join(real, "packages", n), filepath.Join(folder, "packages", n))
	}
	lc = newLaunchCounter(t, env, home)
	t.Cleanup(func() {
		if b, err := os.ReadFile(filepath.Join(installed, ".orch", "records", "core.lease")); err == nil {
			var l struct {
				PID int `json:"pid"`
			}
			if json.Unmarshal(b, &l) == nil && l.PID > 1 {
				_ = syscall.Kill(l.PID, syscall.SIGTERM)
			}
		}
	})
	return folder, lc, installed // in place: the install holds paths of its own folder
}

// startToAuthenticatedHome runs one start and leaves it: Home shows the core's health line (the output is the whole history, so only
// the newest frames count for "not reachable").
func startToAuthenticatedHome(t *testing.T, folder string, lc *launchCounter, project string, acceptPreferences bool) {
	t.Helper()
	p := runCocolo(t, folder, lc.Env, "--project", project)
	tail := func() string { x := p.text(); return x[max(len(x)-1500, 0):] }
	end := time.Now().Add(90 * time.Second)
	for time.Now().Before(end) && !strings.Contains(p.text(), "Health:") {
		if acceptPreferences {
			p.type_("\r") // a clean account's first start: accept each first-run preference as offered
		}
		time.Sleep(400 * time.Millisecond)
	}
	if !strings.Contains(p.text(), "Health:") || strings.Contains(tail(), "core not reachable") {
		t.Fatalf("Home was not reached authenticated:\n%s\nSTARTS:%v", tail(), lc.Starts())
	}
	p.type_("\x03")
	p.wait(t, 20*time.Second)
}

// With an installed project of this folder's release, a clean account's FIRST start reaches an AUTHENTICATED Home through session.open
// with at most 2 Python launches, and the SECOND start is exactly 1 (the engine); the core service is excluded by its entry point, and
// launches by any interpreter path are counted (ONE-1, ONE-3, ONE-14, ONE-C).
func TestE2ERealEngineFirstStartAtMostTwoLaunchesSecondStartExactlyOne(t *testing.T) {
	folder, lc, project := realEngineHome(t)
	startToAuthenticatedHome(t, folder, lc, project, true)
	first := lc.Starts()
	if len(first) < 1 || len(first) > 2 {
		t.Fatalf("a first start must be at most 2 Python launches, got %d:\n%s", len(first), strings.Join(first, "\n"))
	}
	os.Remove(lc.log)
	startToAuthenticatedHome(t, folder, lc, project, false)
	if second := lc.Starts(); len(second) != 1 {
		t.Fatalf("a second start must be exactly one Python launch, got %d:\n%s", len(second), strings.Join(second, "\n"))
	}
}
