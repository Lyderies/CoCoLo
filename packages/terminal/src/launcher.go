package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// One terminal window per project (owner decision 2026-11-21). The picker opens a window running
// this terminal locked to the project (--project); a lockfile per project, holding our pid and
// checked live, tells whether the window is already open, and then that window is raised instead.

type WindowResult int

const (
	WindowOpened WindowResult = iota + 1
	WindowRaised
)

// WindowLauncher is behind an interface so tests never open real windows.
type WindowLauncher interface {
	Show(p Project, terminal string) (WindowResult, error)
}

// realProjectPath is the project's identity for locking: the absolute, resolved real path, so
// every name for one folder (relative or absolute, a link, a trailing slash) shares one lock. A
// folder that does not exist yet is resolved through its deepest existing parent.
func realProjectPath(p Project) string {
	abs, err := filepath.Abs(p.Path)
	if err != nil {
		return filepath.Clean(p.Path)
	}
	rest := ""
	for dir := abs; ; dir = filepath.Dir(dir) {
		if r, err := filepath.EvalSymlinks(dir); err == nil {
			return filepath.Join(r, rest)
		}
		if dir == filepath.Dir(dir) {
			return abs
		}
		rest = filepath.Join(filepath.Base(dir), rest)
	}
}

// projectID is a short identity of the project's real path, shown in its window title so two
// projects with the same folder name are told apart.
func projectID(p Project) string {
	h := sha256.Sum256([]byte(realProjectPath(p)))
	return hex.EncodeToString(h[:4])
}

func lockFileIn(dir string, p Project) string {
	h := sha256.Sum256([]byte(realProjectPath(p)))
	return filepath.Join(dir, hex.EncodeToString(h[:8])+".pid")
}

// procStart, when set (tests), replaces ps for a process's start time ("" when unknown); with the
// pid it identifies one process, so a reused pid is not mistaken for the window that held the lock.
var procStart func(pid int) string

// startTime is the process's start time, found by ps under ctx (killed at its deadline); a
// replaced procStart is waited for only until the deadline.
func startTime(ctx context.Context, pid int) string {
	if f := procStart; f != nil {
		done := make(chan string, 1)
		go func() { done <- f(pid) }()
		select {
		case s := <-done:
			return s
		case <-ctx.Done():
			return ""
		}
	}
	c := exec.CommandContext(ctx, "ps", "-o", "lstart=", "-p", strconv.Itoa(pid))
	c.Env = append(os.Environ(), "LC_ALL=C")
	out, err := c.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

// readLockFull reads "pid start-time" from a lock file (the start time may be missing).
func readLockFull(file string) (int, string) {
	b, err := os.ReadFile(file)
	if err != nil {
		return 0, ""
	}
	line := strings.TrimSpace(string(b))
	f := strings.Fields(line)
	if len(f) == 0 {
		return 0, ""
	}
	n, _ := strconv.Atoi(f[0])
	return n, strings.TrimSpace(strings.TrimPrefix(line, f[0]))
}

func readLock(file string) int { n, _ := readLockFull(file); return n }

// holderLive: the recorded process exists AND is the same process (start time matches).
func holderLive(file string, alive func(int) bool) bool {
	return holderLiveCtx(context.Background(), file, alive)
}

// holderLiveCtx is holderLive within ctx: past its deadline the holder does not count.
func holderLiveCtx(ctx context.Context, file string, alive func(int) bool) bool {
	pid, start := readLockFull(file)
	if pid <= 0 || !alive(pid) {
		return false
	}
	return start == "" || (startTime(ctx, pid) == start && ctx.Err() == nil)
}

func pidAlive(pid int) bool {
	if pid <= 0 {
		return false
	}
	err := syscall.Kill(pid, 0)
	return err == nil // EPERM is another user's process: not our window
}

// withGuard runs fn while holding the project's guard lock (flock on a sibling file), so the check
// of the holder and the change of the lock file are one step for every process.
func withGuard(file string, fn func() error) error {
	return withGuardCtx(context.Background(), file, fn)
}

func withGuardCtx(ctx context.Context, file string, fn func() error) error {
	fd, err := syscall.Open(file+".guard", syscall.O_RDWR|syscall.O_CREAT|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0o600)
	if err != nil {
		return err
	}
	defer syscall.Close(fd)
	for {
		if ctx.Err() != nil {
			return fmt.Errorf("the project window lock did not become available before the launch deadline")
		}
		err := syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB)
		if err == nil {
			break
		}
		if err != syscall.EWOULDBLOCK && err != syscall.EINTR {
			return err
		}
		select {
		case <-ctx.Done():
			return fmt.Errorf("the project window lock did not become available before the launch deadline")
		case <-time.After(10 * time.Millisecond):
		}
	}
	defer syscall.Flock(fd, syscall.LOCK_UN)
	return fn()
}

// acquireLock records pid as the window of project p. The check and the write happen under the
// guard lock, so two windows starting together cannot both win; a holder counts only while its pid
// is alive with the recorded start time.
func acquireLock(dir string, p Project, pid int, alive func(int) bool) (release func(), err error) {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, err
	}
	f := lockFileIn(dir, p)
	err = withGuard(f, func() error {
		if h := readLock(f); h != 0 && h != pid && holderLive(f, alive) {
			return fmt.Errorf("%s is already open in another window", p.Name)
		}
		_ = os.Remove(f + ".window")
		_ = os.Remove(f + ".window-launch")
		_ = os.Remove(f + ".term")
		_ = os.Remove(f + ".ready") // a new holder: whatever was reported before is gone
		return writeFileAtomic(f, []byte(strconv.Itoa(pid)+" "+startTime(context.Background(), pid)+"\n"))
	})
	if err != nil {
		return nil, err
	}
	return func() {
		_ = withGuard(f, func() error {
			if readLock(f) == pid {
				_ = os.Remove(f)
				_ = os.Remove(f + ".ready")
				_ = os.Remove(f + ".window")
				_ = os.Remove(f + ".window-launch")
				_ = os.Remove(f + ".term")
			}
			return nil
		})
	}, nil
}

var launchIDOK = regexp.MustCompile(`^[0-9a-f]{16,64}$`)

// reportReady is the new window's answer to the launcher that started it: once this process holds
// the project's lock, it writes the launch id it was given next to the lock.
func reportReady(dir string, p Project, id string) error {
	if !launchIDOK.MatchString(id) {
		return fmt.Errorf("the launch id is not valid")
	}
	return writeFileAtomic(lockFileIn(dir, p)+".ready", []byte(id+"\n"))
}

func newLaunchID() string {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return strconv.FormatInt(time.Now().UnixNano(), 16) + "0000000000000000"
	}
	return hex.EncodeToString(b)
}

func lockDir() string {
	if p := prefsPath(); p != "" {
		return filepath.Join(filepath.Dir(p), "locks")
	}
	return ""
}

type osLauncher struct {
	lockDir, exe string
	openWindow   func(context.Context, string, ...string) (string, error) // native window id from the opening script
	run          func(name string, args ...string) error
	alive        func(int) bool
	forward      []string                                                               // --socket / --token-file the new window must be started with
	query        func(name string, args ...string) (string, error)                      // runs a script and returns its output
	runIn        func(ctx context.Context, name string, args ...string) error           // the real run, under Show's deadline (used when run is nil)
	queryIn      func(ctx context.Context, name string, args ...string) (string, error) // the real query, under Show's deadline (used when query is nil)
	apps         func(bundleID string) bool                                             // is the app with this bundle id installed?
	token        string                                                                 // a token that came only from the environment: handed off privately
}

// launchReadyWait is the deadline for a whole open or raise: the terminal's script and, for an
// open, the new window reporting that it started.
var launchReadyWait = 10 * time.Second

// handoffTTL is how long a token hand-off file may wait for the new window to read it.
var handoffTTL = 30 * time.Second

// tokenEnvOnly is set by dialFor when the token came from COCOLO_TOKEN (or a hand-off) and no
// --token-file was given; handoffToken is that token, kept in memory to hand to new windows.
var (
	tokenEnvOnly bool
	handoffToken string
)

func newOSLauncher() *osLauncher {
	exe, _ := os.Executable()
	cmd := func(ctx context.Context, name string, args ...string) *exec.Cmd {
		c := exec.CommandContext(ctx, name, args...)
		c.Env = envWithoutToken()
		return c
	}
	tok := ""
	if tokenEnvOnly {
		tok = handoffToken
	}
	return &osLauncher{lockDir: lockDir(), exe: exe, alive: pidAlive, forward: forwardFlags(os.Args[1:]),
		token: tok, apps: appByBundle,
		openWindow: func(ctx context.Context, name string, args ...string) (string, error) {
			out, err := cmd(ctx, name, args...).Output()
			return strings.TrimSpace(string(out)), err
		},
		runIn: func(ctx context.Context, name string, args ...string) error { return cmd(ctx, name, args...).Run() },
		queryIn: func(ctx context.Context, name string, args ...string) (string, error) {
			out, err := cmd(ctx, name, args...).Output()
			return string(out), err
		}}
}

func (l *osLauncher) lockFile(p Project) string { return lockFileIn(l.lockDir, p) }

func shQuote(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }

func asQuote(s string) string {
	return `"` + strings.NewReplacer(`\`, `\\`, `"`, `\"`).Replace(s) + `"`
}

// windowTitle names a project's window; the bracketed id keeps two same-named projects apart.
func windowTitle(p Project) string { return "CoCoLo — " + p.Name + " [" + projectID(p) + "]" }

// terminalApp is how CoCoLo opens project windows in a terminal: how AppleScript addresses it,
// its bundle id ("" = part of macOS), and, for a terminal whose own launcher comes later, the one
// plain line saying what is used meanwhile. Setup offers exactly these (TERM-34).
type terminalApp struct{ tell, bundle, note string }

const (
	itermBundle   = "com.googlecode.iterm2"
	ghosttyBundle = "com.mitchellh.ghostty"
)

// vscodeTerminalNote is shown in setup and on every window opened for the VS Code terminal choice.
const vscodeTerminalNote = "VS Code terminal windows come in a later update; using macOS Terminal for now."

var windowTerminals = map[string]terminalApp{
	"":                 {`application "Terminal"`, "", ""}, // nothing chosen yet: the recommended one
	"Terminal":         {`application "Terminal"`, "", ""},
	"iTerm2":           {`application id "` + itermBundle + `"`, itermBundle, ""},
	"Ghostty":          {`application id "` + ghosttyBundle + `"`, ghosttyBundle, "Opened; raise not supported for Ghostty yet."},
	"VS Code terminal": {`application "Terminal"`, "", vscodeTerminalNote}, // S33d adds its own launcher
}

// windowApp is the terminal that really holds the window for a choice.
func windowApp(choice string) string {
	if choice == "" || choice == "VS Code terminal" {
		return "Terminal"
	}
	return choice
}

func openScript(name, cmd string) string {
	t := windowTerminals[name]
	if t.bundle == itermBundle {
		return `tell ` + t.tell + `
activate
set w to (create window with default profile)
tell current session of w to write text ` + asQuote(cmd) + `
return id of w
end tell`
	}
	return `tell ` + t.tell + `
activate
set t to do script ` + asQuote(cmd) + `
return id of (first window whose tabs contains t)
end tell`
}

// raiseScript brings the window whose title holds title to the front and says whether it found one.
// Ghostty has no window scripting of its own, so its windows are found through System Events.
func raiseScript(name, title string) string {
	t, front := windowTerminals[name], "set index of w to 1"
	if t.bundle == ghosttyBundle {
		return `tell application "System Events"
repeat with p in (processes whose bundle identifier is "` + ghosttyBundle + `")
repeat with w in windows of p
if (name of w) contains ` + asQuote(title) + ` then
perform action "AXRaise" of w
set frontmost of p to true
return "raised"
end if
end repeat
end repeat
end tell
return "none"`
	}
	if t.bundle == itermBundle {
		front = "select w"
	}
	return `tell ` + t.tell + `
repeat with w in windows
if (name of w) contains ` + asQuote(title) + ` then
` + front + `
activate
return "raised"
end if
end repeat
end tell
return "none"`
}

// byDeadline runs f within ctx: it is not started once the deadline has passed, and is given up
// at the deadline (the real scripts run under ctx, so they are killed then).
func byDeadline[T any](ctx context.Context, f func() (T, error)) (T, error) {
	var zero T
	late := fmt.Errorf("the terminal app did not answer within %s; it may be busy or waiting for a permission", launchReadyWait.Round(time.Second/10))
	if ctx.Err() != nil {
		return zero, late
	}
	type res struct {
		v   T
		err error
	}
	done := make(chan res, 1)
	go func() { v, err := f(); done <- res{v, err} }()
	select {
	case r := <-done:
		return r.v, r.err
	case <-ctx.Done():
		return zero, late
	}
}

func (l *osLauncher) script(ctx context.Context, name string, args ...string) error {
	_, err := byDeadline(ctx, func() (struct{}, error) {
		switch {
		case l.run != nil: // a replaced run (tests) always wins over the real one
			return struct{}{}, l.run(name, args...)
		case l.runIn != nil:
			return struct{}{}, l.runIn(ctx, name, args...)
		}
		return struct{}{}, fmt.Errorf("CoCoLo cannot start a terminal window here")
	})
	return err
}

func (l *osLauncher) ask(ctx context.Context, name string, args ...string) (string, error) {
	return byDeadline(ctx, func() (string, error) {
		switch {
		case l.query != nil: // a replaced query (tests) always wins over the real one
			return l.query(name, args...)
		case l.queryIn != nil:
			return l.queryIn(ctx, name, args...)
		}
		return "", fmt.Errorf("CoCoLo cannot check which window to bring to the front")
	})
}

// Show raises the project's window when one holds its lock, and otherwise opens a new one in the
// chosen terminal. Neither counts until it is confirmed: a raise only when the terminal found the
// window with its saved native identifier, an open only when the new window has taken the
// project's lock and reported the launch id it was given. One deadline covers the whole operation.
func (l *osLauncher) Show(p Project, terminal string) (WindowResult, error) {
	deadline := time.Now().Add(launchReadyWait)
	ctx, cancel := context.WithDeadline(context.Background(), deadline) // the one budget for everything below
	defer cancel()
	title, lf := windowTitle(p), l.lockFile(p)
	if holderLiveCtx(ctx, lf, l.alive) {
		name := "Terminal"
		if b, err := os.ReadFile(lf + ".term"); err == nil {
			if n := strings.TrimSpace(string(b)); n != "" {
				if _, ok := windowTerminals[n]; ok {
					name = n
				}
			}
		}
		if l.run == nil && l.query == nil {
			if name == "Ghostty" {
				return 0, fmt.Errorf("%s is opened; raise not supported for Ghostty yet", p.Name)
			}
			saved, _ := os.ReadFile(lf + ".window-launch")
			ready, _ := os.ReadFile(lf + ".ready")
			if len(saved) == 0 || strings.TrimSpace(string(saved)) != strings.TrimSpace(string(ready)) {
				return 0, fmt.Errorf("%s is open, but its terminal has no saved stable window identifier for this launch; select its window in %s", p.Name, name)
			}
		}
		script := raiseScript(name, title) // legacy fake fixtures; real sessions never raise by title
		if b, err := os.ReadFile(lf + ".window"); err == nil && nativeWindowID.MatchString(strings.TrimSpace(string(b))) {
			script = raiseWindowScript(name, strings.TrimSpace(string(b)))
		} else if l.run == nil && l.query == nil {
			return 0, fmt.Errorf("%s is open, but its terminal has no saved stable window identifier; select its window in %s", p.Name, name)
		}
		out, err := l.ask(ctx, "osascript", "-e", script)
		if err != nil {
			return 0, err
		}
		if strings.TrimSpace(out) != "raised" {
			return 0, fmt.Errorf("%s is open in another window, but %s did not find that window to bring it to the front", p.Name, name)
		}
		return WindowRaised, nil
	}
	t, ok := windowTerminals[terminal]
	if !ok {
		return 0, fmt.Errorf("CoCoLo cannot open project windows in %s; choose another terminal in setup (a outside the input)", terminal)
	}
	if terminal == "" {
		terminal = "Terminal"
	}
	if t.bundle != "" && (l.apps == nil || !l.apps(t.bundle)) {
		return 0, fmt.Errorf("%s is not installed on this Mac; install it or choose Terminal in setup (a outside the input)", terminal)
	}
	id := newLaunchID()
	cmd := "printf '\\033]0;%s\\007' " + shQuote(title) + "; exec " + shQuote(l.exe) + " --project " + shQuote(p.Path) +
		" --launch-id " + shQuote(id)
	for _, a := range l.forward {
		cmd += " " + shQuote(a)
	}
	if l.token != "" { // the token goes in a private one-shot file; only its path is on the command line
		hp, err := makeHandoff(filepath.Join(l.lockDir, "handoff"), l.token, handoffTTL)
		if err != nil {
			return 0, fmt.Errorf("could not hand the access token to the new window: %w", err)
		}
		defer os.Remove(hp) // read and deleted by the new window; gone in every other case too
		cmd += " --token-handoff " + shQuote(hp)
	}
	app := windowApp(terminal)
	var err error
	windowID := ""
	if app == "Ghostty" { // a new Ghostty instance running the command (Ghostty's -e)
		err = l.script(ctx, "open", "-nb", ghosttyBundle, "--args", "-e", "/bin/sh", "-c", cmd)
	} else if l.openWindow != nil && l.run == nil {
		windowID, err = byDeadline(ctx, func() (string, error) {
			return l.openWindow(ctx, "osascript", "-e", openScript(app, cmd))
		})
		windowID = strings.TrimSpace(windowID)
		if err == nil && !nativeWindowID.MatchString(windowID) {
			err = fmt.Errorf("%s did not return a stable window identifier", app)
		}
	} else {
		err = l.script(ctx, "osascript", "-e", openScript(app, cmd))
	}
	if err != nil {
		return 0, err
	}
	for ; ; time.Sleep(25 * time.Millisecond) {
		confirmed := false
		err := withGuardCtx(ctx, lf, func() error {
			b, err := os.ReadFile(lf + ".ready")
			if err != nil || strings.TrimSpace(string(b)) != id || !holderLiveCtx(ctx, lf, l.alive) {
				return nil
			}
			if err := writeFileAtomic(lf+".term", []byte(app+"\n")); err != nil {
				return err
			}
			if windowID != "" {
				if err := writeFileAtomic(lf+".window", []byte(windowID+"\n")); err != nil {
					return err
				}
				if err := writeFileAtomic(lf+".window-launch", []byte(id+"\n")); err != nil {
					return err
				}
			}
			confirmed = true
			return nil
		})
		if err != nil {
			return 0, err
		}
		if confirmed {
			return WindowOpened, nil
		}

		if time.Now().After(deadline) {
			return 0, fmt.Errorf("the new window for %s did not report back within %s, so it may not have started; look in %s or try again",
				p.Name, launchReadyWait.Round(time.Second/10), app)
		}
	}
}

// forwardFlags are the connection flags a new window needs: where the core socket is and where the
// token file is (never the token itself). The socket may come from the environment.
func forwardFlags(args []string) []string {
	var out []string
	if script := flagValue(args, "--setup-script"); script != "" {
		out = append(out, "--setup-script", script)
	}
	sock := flagValue(args, "--socket")
	if sock == "" {
		sock = os.Getenv("COCOLO_CORE_SOCKET")
	}
	if sock != "" {
		out = append(out, "--socket", sock)
	}
	if f := flagValue(args, "--token-file"); f != "" {
		out = append(out, "--token-file", f)
	}
	return out
}

// ---- finding apps ----

// spotlight runs a Spotlight query (mdfind) and returns its output; replaceable in tests.
var spotlight = func(query string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, "mdfind", query).Output()
	return string(out), err
}

// appDirs are the folders searched for an app before asking Spotlight.
var appDirs = func() []string {
	d := []string{"/Applications"}
	if h, err := os.UserHomeDir(); err == nil {
		d = append(d, filepath.Join(h, "Applications"))
	}
	return d
}()

// appFiles are the usual bundle names of the apps CoCoLo looks for.
var appFiles = map[string]string{itermBundle: "iTerm.app", ghosttyBundle: "Ghostty.app"}

// appByBundle says whether the app with this bundle id is installed: in a usual folder, or
// anywhere Spotlight knows it by its bundle id.
func appByBundle(id string) bool {
	if f := appFiles[id]; f != "" {
		for _, d := range appDirs {
			if st, err := os.Stat(filepath.Join(d, f)); err == nil && st.IsDir() {
				return true
			}
		}
	}
	out, err := spotlight(`kMDItemCFBundleIdentifier == "` + id + `"`)
	if err != nil {
		return false
	}
	for _, l := range strings.Split(out, "\n") {
		if strings.HasSuffix(strings.TrimSpace(l), ".app") {
			return true
		}
	}
	return false
}

// ---- token hand-off ----
//
// A token that came only from the environment cannot reach a new window through the environment
// (the terminal starts a fresh shell) and must not be on its command line. It is written to a
// one-shot file: owner-only (0600) in an owner-only folder (0700), with an expiry; the new window
// is given only the file's path, reads it at start and deletes it. A file with the wrong owner or
// mode, or past its expiry, is refused.

func makeHandoff(dir, token string, ttl time.Duration) (string, error) {
	real, _, err := prepareDir(dir)
	if err != nil {
		return "", err
	}
	if st, err := os.Lstat(real); err != nil || st.Mode().Perm() != 0o700 {
		if err := os.Chmod(real, 0o700); err != nil {
			return "", err
		}
	}
	sweepHandoffs(real)
	path := filepath.Join(real, newLaunchID()+".tok")
	fd, err := syscall.Open(path, syscall.O_WRONLY|syscall.O_CREAT|syscall.O_EXCL|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0o600)
	if err != nil {
		return "", err
	}
	f := os.NewFile(uintptr(fd), path)
	_, werr := fmt.Fprintf(f, "expires %d\n%s\n", time.Now().Add(ttl).Unix(), token)
	if cerr := f.Close(); werr == nil {
		werr = cerr
	}
	if werr != nil {
		os.Remove(path)
		return "", werr
	}
	return path, nil
}

// sweepHandoffs removes hand-off files left behind (a crash) once they are past any expiry.
func sweepHandoffs(dir string) {
	es, _ := os.ReadDir(dir)
	for _, e := range es {
		if info, err := e.Info(); err == nil && strings.HasSuffix(e.Name(), ".tok") && time.Since(info.ModTime()) > handoffTTL {
			os.Remove(filepath.Join(dir, e.Name()))
		}
	}
}

func takeHandoff(path string, uid int, now time.Time) (string, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return "", fmt.Errorf("the token hand-off cannot be read (it may have been used already)")
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || ownerOf(st) != uid || st.Mode().Perm()&0o077 != 0 {
		return "", fmt.Errorf("the token hand-off is not an owner-only file, so it was not used")
	}
	if ds, err := os.Lstat(filepath.Dir(path)); err != nil || !ds.IsDir() || ownerOf(ds) != uid || ds.Mode().Perm()&0o077 != 0 {
		return "", fmt.Errorf("the token hand-off is not in an owner-only folder, so it was not used")
	}
	b, err := io.ReadAll(io.LimitReader(f, 8192))
	os.Remove(path) // one shot
	if err != nil {
		return "", fmt.Errorf("the token hand-off cannot be read")
	}
	head, tok, _ := strings.Cut(string(b), "\n")
	exp, err := strconv.ParseInt(strings.TrimPrefix(head, "expires "), 10, 64)
	if err != nil || !strings.HasPrefix(head, "expires ") {
		return "", fmt.Errorf("the token hand-off is not valid")
	}
	if now.Unix() > exp {
		return "", fmt.Errorf("the token hand-off has expired; open the project again from the picker")
	}
	return strings.TrimSpace(tok), nil
}

// Native app window IDs survive title changes. Never interpolate unvalidated script text.
var nativeWindowID = regexp.MustCompile(`^[0-9]{1,20}$`)

func raiseWindowScript(name, id string) string {
	t := windowTerminals[name]
	if !nativeWindowID.MatchString(id) || (name != "Terminal" && name != "iTerm2") {
		return `return "none"`
	}
	front := "set index of w to 1"
	if name == "iTerm2" {
		front = "select w"
	}
	return "tell " + t.tell + "\nrepeat with w in windows\nif (id of w) as text is " + asQuote(id) + " then\n" + front + "\nactivate\nreturn \"raised\"\nend if\nend repeat\nend tell\nreturn \"none\""
}
