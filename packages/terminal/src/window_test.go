package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fakeWindows stands in for the real launcher: tests never open a window.
type fakeWindows struct {
	opened   []string
	terminal string
	raised   bool
	err      error
}

func (f *fakeWindows) Show(p Project, terminal string) (WindowResult, error) {
	f.opened, f.terminal = append(f.opened, p.Path), terminal
	if f.err != nil {
		return 0, f.err
	}
	if f.raised {
		return WindowRaised, nil
	}
	return WindowOpened, nil
}

func pickerWithLauncher(t *testing.T, fw *fakeWindows) (Model, []string, *[]string) {
	root, paths := fixture(t, "alpha", "beta")
	var dialled []string
	m := NewModel(true)
	m.prefsFile = filepath.Join(t.TempDir(), "prefs.json")
	_ = writeFile(m.prefsFile, `{"terminal_app":"iTerm2"}`)
	m.dial = func(p Project) (Core, error) { dialled = append(dialled, p.Path); return nil, os.ErrNotExist }
	m.windows = fw
	m = m.startProject(discoverProjects(root), "", "")
	return m, paths, &dialled
}

// WIN-1: picking a project opens its own window in the chosen terminal; this window stays the picker.
func TestWin1_PickOpensNewWindow(t *testing.T) {
	fw := &fakeWindows{}
	m, paths, dialled := pickerWithLauncher(t, fw)
	m = key(key(m, "down"), "enter")
	if len(fw.opened) != 1 || fw.opened[0] != paths[1] || fw.terminal != "iTerm2" {
		t.Fatalf("opened %v in %q", fw.opened, fw.terminal)
	}
	if len(*dialled) != 0 || m.view != "picker" {
		t.Fatalf("no in-window switch: dialled %v view %q", *dialled, m.view)
	}
	mustContain(t, "toast", screen(m, 120, 40), "Opened a new window for beta")
}

// WIN-2: a project that already has a window gets that window raised, and the owner is told.
func TestWin2_AlreadyOpenRaises(t *testing.T) {
	fw := &fakeWindows{raised: true}
	m, _, _ := pickerWithLauncher(t, fw)
	m = key(m, "enter")
	mustContain(t, "toast", screen(m, 120, 40), "already open", "front")
}

// WIN-2b: a launcher failure is a plain sentence.
func TestWin2b_LaunchFailure(t *testing.T) {
	fw := &fakeWindows{err: os.ErrPermission}
	m, _, _ := pickerWithLauncher(t, fw)
	m = key(m, "enter")
	mustContain(t, "toast", screen(m, 120, 40), "Could not open a window")
}

// WIN-3: the real launcher: osascript, title, --project; a live lock raises, a stale one opens.
func TestWin3_RealLauncherCommands(t *testing.T) {
	dir := t.TempDir()
	var ran [][]string
	p := Project{Name: "alpha", Path: "/work/al pha's"}
	l := &osLauncher{lockDir: dir, exe: "/bin/cocolo-terminal-proto",
		alive: func(pid int) bool { return pid == 4242 }}
	// r4: an open counts once the new window reports back, a raise once the window is found, so
	// the fakes play the new window (pid 4242) and the terminal that finds it
	l.run = func(name string, args ...string) error {
		ran = append(ran, append([]string{name}, args...))
		childStarts(t, l, p, 4242, strings.Join(args, " "))
		return nil
	}
	l.query = func(name string, args ...string) (string, error) {
		ran = append(ran, append([]string{name}, args...))
		return "raised", nil
	}
	res, err := l.Show(p, "Terminal")
	all := strings.Join(ran[0], " ")
	if err != nil || res != WindowOpened || ran[0][0] != "osascript" ||
		!strings.Contains(all, "do script") || !strings.Contains(all, "--project") || !strings.Contains(all, "CoCoLo — alpha") {
		t.Fatalf("open: %v %v %q", res, err, all)
	}
	if strings.Contains(all, "al pha's --project") || !strings.Contains(all, `'/work/al pha'\\''s'`) {
		t.Fatalf("path not shell-quoted: %q", all)
	}
	if err := os.WriteFile(l.lockFile(p), []byte("4242\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	ran = nil
	res, _ = l.Show(p, "Terminal")
	if res != WindowRaised || len(ran) != 1 || strings.Contains(strings.Join(ran[0], " "), "do script") {
		t.Fatalf("live lock should raise: %v %v", res, ran)
	}
	_ = os.WriteFile(l.lockFile(p), []byte("9999\n"), 0o600)
	ran = nil
	if res, _ = l.Show(p, "Terminal"); res != WindowOpened {
		t.Fatalf("stale lock (dead pid) should open a window, got %v", res)
	}
}

// WIN-4: the locked terminal takes the project's lock; a second live holder is refused; stale is taken over.
func TestWin4_LockPerProject(t *testing.T) {
	dir := t.TempDir()
	alive := func(pid int) bool { return pid == 100 }
	p := Project{Name: "a", Path: "/p/a"}
	rel, err := acquireLock(dir, p, 100, alive)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := acquireLock(dir, p, 200, alive); err == nil || !strings.Contains(err.Error(), "already open") {
		t.Fatalf("second holder: %v", err)
	}
	rel()
	if _, err := acquireLock(dir, p, 200, alive); err != nil {
		t.Fatalf("after release: %v", err)
	}
	_ = os.WriteFile(lockFileIn(dir, p), []byte("77\n"), 0o600) // dead pid
	if _, err := acquireLock(dir, p, 300, alive); err != nil {
		t.Fatalf("stale lock must be taken over: %v", err)
	}
}

// WIN-5: a window locked to its project has no project switching.
func TestWin5_LockedHasNoSwitching(t *testing.T) {
	m := seeded(t, true)
	m.locked = true
	m.projects = []Project{{Name: "x", Path: "/x"}}
	m = key(key(key(m, "esc"), "tab"), "tab")
	if m.view == "picker" {
		t.Fatal("F3 must not open the picker in a locked window")
	}
}
