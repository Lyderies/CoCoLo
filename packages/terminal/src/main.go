// CoCoLo terminal: every screen reads the core API (unix-socket JSON-RPC) through the Core interface.
// The project picker reads the setup wizard's list. Flags: --project, --socket, --token-file, --no-mouse, --no-color
// (and --launch-id and --token-handoff, which the picker passes to a window it opens: the id the window
// reports back, and a one-shot private file holding a token that came only from the environment).
// The core does not yet define where its socket lives or how the terminal gets its token (see the T1 report);
// until it does, --socket (or COCOLO_CORE_SOCKET) and COCOLO_TOKEN / --token-file name them.
package main

import (
	"fmt"
	"io"
	"os"
	"runtime"
	"strings"
	"syscall"
	"time"

	tea "charm.land/bubbletea/v2"
)

func main() { os.Exit(run()) }

// lockForStart takes the project's window lock when this window is bound to one project: the one
// named by --project, or the only project found. With several projects (the picker) there is
// nothing to lock yet. The lock is keyed on the project's real path.
func lockForStart(dir string, args []string, list []Project, pid int, alive func(int) bool) (release func(), locked bool, err error) {
	var p Project
	switch flag := flagValue(args, "--project"); {
	case flag != "":
		p = newProject(flag)
	case len(list) == 1:
		p = list[0]
	default:
		return func() {}, false, nil
	}
	rel, err := acquireLock(dir, p, pid, alive)
	if err != nil {
		return nil, false, err
	}
	if id := flagValue(args, "--launch-id"); id != "" {
		_ = reportReady(dir, p, id) // the launcher that opened this window waits for it
	}
	return rel, true, nil
}

func run() int {
	exe, err := os.Executable()
	if err != nil {
		fmt.Fprintln(os.Stderr, "The terminal executable could not be located.")
		return 1
	}
	releaseCopy, err := holdLaunchCopy(exe, os.TempDir())
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		return 1
	}
	defer releaseCopy()
	args := os.Args[1:]
	noColor, noMouse := parseFlags(args, os.Getenv("NO_COLOR") != "")
	m := NewModel(noColor)
	m.wizard = &wizardLauncher{script: flagValue(args, "--setup-script")}
	m.mouse = !noMouse
	m.forceNoMouse = noMouse
	m.prefsFile = prefsPath()
	loaded := loadPrefs(m.prefsFile) // read here, before the UI starts; the UI works from this copy
	m.st.prefs = &loaded
	m = m.applyPersonal()
	if noMouse {
		m.mouse = false
	}
	m.now = time.Now
	m.dial = dialFor(args)
	if folder := engineFolder(args, exe); folder != "" { // ONE-2: one engine per window; the token comes from it, in memory
		m.fl = newFlow(folder, exe)
		m.dial = m.fl.dial
		defer m.fl.close()
	}
	m.routing = coreRouting{}
	m.discover = func() []Project { return discoverProjects(stateRoot()) }
	list := m.discover()
	rel, locked, err := lockForStart(lockDir(), args, list, os.Getpid(), pidAlive)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		return 1
	}
	defer rel()
	m.locked = locked
	if !locked && runtime.GOOS == "darwin" {
		m.windows = newOSLauncher()
	}
	m = m.startProject(list, flagValue(args, "--project"), loaded.LastProject)
	if !loaded.SetupDone && !loaded.damaged && !loaded.SetupDeferred && m.prefsFile != "" {
		m = m.openSetup()
	}
	m = m.offerPrefsRecovery()
	p := tea.NewProgram(m)
	final, err := p.Run()
	if fm, ok := final.(Model); ok && fm.core != nil {
		_ = fm.core.Close() // leave no connection behind
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		return 1
	}
	return 0
}

// flagValue returns the value after name ("--project /x" or "--project=/x"), or "".
func flagValue(args []string, name string) string {
	for i, a := range args {
		if a == name && i+1 < len(args) {
			return args[i+1]
		}
		if v, ok := strings.CutPrefix(a, name+"="); ok {
			return v
		}
	}
	return ""
}

func parseFlags(args []string, noColor bool) (bool, bool) {
	noMouse := false
	for _, a := range args {
		switch a {
		case "--no-color":
			noColor = true
		case "--no-mouse":
			noMouse = true
		}
	}
	return noColor, noMouse
}

// defaultSocketRel is an assumption: the core API defines no default socket path yet.
const defaultSocketRel = ".codex/orchestration/core.sock"

// dialFor returns the function that connects to a project's core.
func dialFor(args []string) func(Project) (Core, error) {
	// the token is read once and removed from the environment, so nothing we start inherits it
	envToken := os.Getenv("COCOLO_TOKEN")
	_ = os.Unsetenv("COCOLO_TOKEN")
	// a window opened by the picker gets the token through a one-shot hand-off file, taken (read and
	// deleted) at once
	var handoffErr error
	if f := flagValue(args, "--token-handoff"); f != "" {
		if t, err := takeHandoff(f, os.Getuid(), time.Now()); err != nil {
			handoffErr = err
		} else {
			envToken = t
		}
	}
	// a token that came only from the environment (or a hand-off) is handed to new windows the same
	// private way; see osLauncher.Show
	tokenEnvOnly = envToken != "" && flagValue(args, "--token-file") == ""
	handoffToken = ""
	if tokenEnvOnly {
		handoffToken = envToken
	}
	return func(p Project) (Core, error) {
		sock := flagValue(args, "--socket")
		if sock == "" {
			sock = os.Getenv("COCOLO_CORE_SOCKET")
		}
		if sock == "" {
			sock = p.Path + "/" + defaultSocketRel
		}
		token := envToken
		if handoffErr != nil && flagValue(args, "--token-file") == "" {
			return nil, handoffErr
		}
		if f := flagValue(args, "--token-file"); f != "" {
			t, err := readTokenFile(f, os.Getuid())
			if err != nil {
				return nil, err
			}
			token = t
		}
		return DialCore(sock, token)
	}
}

// readTokenFile reads the token from a regular file owned by uid that nobody else can read, opened
// without following a link, and checked on the opened descriptor.
func readTokenFile(path string, uid int) (string, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return "", fmt.Errorf("the token file cannot be read")
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() {
		return "", fmt.Errorf("the token file is not a regular file, so it was not used")
	}
	if sys, ok := st.Sys().(*syscall.Stat_t); ok && int(sys.Uid) != uid {
		return "", fmt.Errorf("the token file belongs to another user, so it was not used")
	}
	if st.Mode().Perm()&0o077 != 0 {
		return "", fmt.Errorf("the token file can be read by other users, so it was not used (make it owner-only)")
	}
	b, err := io.ReadAll(io.LimitReader(f, 4096))
	if err != nil {
		return "", fmt.Errorf("the token file cannot be read")
	}
	return strings.TrimSpace(string(b)), nil
}
