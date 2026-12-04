package main

// Fix round 5 (S33a confirm r4). R5-n numbers (working note not published; see the CoCoLo decisions history).

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// R5-3a (r5b, TERM-34): setup offers the four terminals TERM-34 names, and every one of them
// opens a window (VS Code terminal through macOS Terminal until S33d, and says so).
func TestR5_3a_OfferedTerminalsAllOpen(t *testing.T) {
	m, _, _ := setupModel(t)
	all := screen(m, 130, 44)
	mustContain(t, "terminal step", all, "Terminal (macOS)", "iTerm2", "Ghostty", "VS Code terminal")
	if m.stepLen() != 4 {
		t.Fatalf("%d terminals offered", m.stepLen())
	}
	for _, ta := range terminalApps {
		if _, ok := windowTerminals[ta.name]; !ok {
			t.Fatalf("setup offers %q, which the launcher cannot open", ta.name)
		}
	}
}

// R5-3b: iTerm2 is found by its bundle id wherever it is installed, not only in /Applications.
func TestR5_3b_ITermFoundByBundleID(t *testing.T) {
	oldS, oldD := spotlight, appDirs
	t.Cleanup(func() { spotlight, appDirs = oldS, oldD })
	appDirs = []string{t.TempDir()}
	var asked string
	spotlight = func(q string) (string, error) { asked = q; return "/opt/apps/iTerm.app\n", nil }
	if !appByBundle(itermBundle) {
		t.Fatal("iTerm2 in another folder was not found")
	}
	if !strings.Contains(asked, itermBundle) {
		t.Fatalf("the search did not use the bundle id: %q", asked)
	}
	spotlight = func(string) (string, error) { return "", nil }
	if appByBundle(itermBundle) {
		t.Fatal("found an app that is not installed")
	}
	_ = os.MkdirAll(filepath.Join(appDirs[0], "iTerm.app"), 0o755)
	if !appByBundle(itermBundle) {
		t.Fatal("iTerm2 in the usual folder was not found when Spotlight knows nothing")
	}
	// the launcher addresses iTerm2 by bundle id and checks it is installed by bundle id
	var checked string
	l, _ := fakeLauncher(t, true)
	l.apps = func(id string) bool { checked = id; return true }
	if _, err := l.Show(Project{Name: "app", Path: "/work/one/app"}, "iTerm2"); err != nil || checked != itermBundle {
		t.Fatalf("iTerm2 check by %q: %v", checked, err)
	}
}

// R5-5: going back while a step's save is still running does not leave setup stuck.
func TestR5_5_EscDuringSaveDoesNotStick(t *testing.T) {
	m, _, pf := setupModel(t)
	m = key(m, "enter") // terminal saved; now on the viewer step
	if m.su.step != 1 {
		t.Fatalf("step %d", m.su.step)
	}
	n, cmd := m.Update(keyMsg("enter")) // the viewer save starts
	m = n.(Model)
	m = key(m, "esc") // back to the terminal step before it finished
	if m.su.step != 0 {
		t.Fatalf("step %d after Esc", m.su.step)
	}
	m = settle(m, cmd) // the viewer save finishes now
	if m.su.step != 0 {
		t.Fatalf("a late save moved setup to step %d", m.su.step)
	}
	m = key(m, "enter")
	if m.su.step != 1 {
		t.Fatalf("setup is stuck on step %d (%q)", m.su.step, m.su.msg)
	}
	if rawPrefs(t, pf)["file_opener"] == nil {
		t.Fatal("the viewer choice made before Esc was lost")
	}
}

// R5-6: one deadline covers the whole open or raise, scripts included.
func TestR5_6_DeadlineCoversScripts(t *testing.T) {
	block := make(chan struct{})
	t.Cleanup(func() { close(block) })
	p := Project{Name: "app", Path: "/work/one/app"}
	timed := func(what string, l *osLauncher) {
		t.Helper()
		done := make(chan error, 1)
		start := time.Now()
		go func() { _, err := l.Show(p, "Terminal"); done <- err }()
		select {
		case err := <-done:
			if err == nil {
				t.Fatalf("%s: a script that never finished was reported as working", what)
			}
			if el := time.Since(start); el > launchReadyWait+500*time.Millisecond {
				t.Fatalf("%s: took %s, past the %s deadline", what, el, launchReadyWait)
			}
		case <-time.After(launchReadyWait + 1500*time.Millisecond):
			t.Fatalf("%s: still waiting on the script past the %s deadline", what, launchReadyWait)
		}
	}
	l, _ := fakeLauncher(t, false)
	l.run = func(string, ...string) error { <-block; return nil }
	timed("open", l)
	r, _ := fakeLauncher(t, false)
	_ = os.WriteFile(r.lockFile(p), []byte("4242\n"), 0o600)
	r.query = func(string, ...string) (string, error) { <-block; return "raised", nil }
	timed("raise", r)
}

// R5-7a (r5b): Ghostty opens project windows: started by bundle id with the command, same launch-id
// readiness and deadline, raised only on a confirmed match; refused plainly only when not installed.
func TestR5_7a_GhosttyOpens(t *testing.T) {
	p := Project{Name: "app", Path: "/work/one/app"}
	l, ran := fakeLauncher(t, true)
	var checked string
	l.apps = func(id string) bool { checked = id; return true }
	if res, err := l.Show(p, "Ghostty"); err != nil || res != WindowOpened {
		t.Fatalf("Ghostty: %v %v", res, err)
	}
	if checked != ghosttyBundle || len(*ran) != 1 || !strings.Contains((*ran)[0], "-nb "+ghosttyBundle+" --args -e /bin/sh -c") ||
		!strings.Contains((*ran)[0], "--project") {
		t.Fatalf("Ghostty launch: checked %q ran %q", checked, *ran)
	}
	var script string
	l.query = func(name string, args ...string) (string, error) {
		script = strings.Join(args, " ")
		return "none", nil
	}
	if res, err := l.Show(p, "Ghostty"); err == nil || res == WindowRaised {
		t.Fatalf("raised without a confirmed match: %v %v", res, err)
	}
	if !strings.Contains(script, ghosttyBundle) || !strings.Contains(script, windowTitle(p)) {
		t.Fatalf("the raise does not look for the window in Ghostty: %q", script)
	}
	l.query = func(string, ...string) (string, error) { return "raised", nil }
	if res, err := l.Show(p, "Ghostty"); err != nil || res != WindowRaised {
		t.Fatalf("confirmed raise in Ghostty: %v %v", res, err)
	}
	n, ran2 := fakeLauncher(t, true)
	n.apps = func(string) bool { return false }
	if _, err := n.Show(p, "Ghostty"); err == nil || len(*ran2) != 0 || !strings.Contains(err.Error(), "not installed") {
		t.Fatalf("Ghostty missing: %v %v", err, *ran2)
	}
}

const vscodeLine = "VS Code terminal windows come in a later update; using macOS Terminal for now"

// R5-7b (r5b): the VS Code terminal stays offered and saved; until S33d windows open in macOS
// Terminal, and setup and the open say so in one plain line.
func TestR5_7b_VSCodeTerminalSaysWhatItUses(t *testing.T) {
	m, _, pf := setupModel(t)
	mustContain(t, "terminal step", squeeze(screen(m, 130, 44)), vscodeLine)
	m = keys(m, "down", "down", "down", "enter")
	if rawPrefs(t, pf)["terminal_app"] != "VS Code terminal" {
		t.Fatalf("terminal_app = %v", rawPrefs(t, pf)["terminal_app"])
	}
	p := Project{Name: "app", Path: "/work/one/app"}
	l, ran := fakeLauncher(t, true)
	if res, err := l.Show(p, "VS Code terminal"); err != nil || res != WindowOpened || len(*ran) != 1 ||
		!strings.Contains((*ran)[0], `application "Terminal"`) {
		t.Fatalf("VS Code terminal: %v %v %q", res, err, *ran)
	}
	fw := &fakeWindows{}
	pm, _, _ := pickerWithLauncher(t, fw)
	_ = writeFile(pm.prefsFile, `{"terminal_app":"VS Code terminal"}`)
	pm = key(pm, "enter")
	if fw.terminal != "VS Code terminal" {
		t.Fatalf("the saved choice was not passed on: %q", fw.terminal)
	}
	mustContain(t, "toast", squeeze(screen(pm, 200, 40)), "Opened a new window for alpha", vscodeLine)
}

// R5-9 (5c): every folder on the way to a link of the person's own is checked as strictly as the
// folders it leads to: a link inside a folder others can change is refused even when it points at
// a private dotfiles folder; a private ~/.config -> ~/dotfiles/config setup is still accepted.
func TestR5_9_LinkSourceAncestorsChecked(t *testing.T) {
	base := t.TempDir()
	dot := filepath.Join(base, "dotfiles")
	_ = os.Mkdir(dot, 0o700)
	for _, mode := range []os.FileMode{0o777, 0o775} {
		parent := filepath.Join(base, "open"+mode.String()[7:])
		_ = os.Mkdir(parent, 0o700)
		_ = os.Chmod(parent, mode)
		link := filepath.Join(parent, "cfg")
		if err := os.Symlink(dot, link); err != nil {
			t.Fatal(err)
		}
		if err := writeFileAtomic(filepath.Join(link, "cocolo", "prefs.json"), []byte("{}")); err == nil {
			t.Fatalf("accepted a link inside a folder with mode %v, which others can change", mode)
		}
		if es, _ := os.ReadDir(dot); len(es) != 0 {
			t.Fatalf("files appeared in the dotfiles folder: %v", es)
		}
	}
	home := filepath.Join(base, "home")
	_ = os.MkdirAll(filepath.Join(home, "dotfiles", "config"), 0o755)
	_ = os.Symlink(filepath.Join(home, "dotfiles", "config"), filepath.Join(home, ".config"))
	if err := updatePrefs(filepath.Join(home, ".config", "cocolo", "prefs.json"), func(r map[string]any) { r["ok"] = true }); err != nil {
		t.Fatalf("a private ~/.config -> ~/dotfiles/config link was refused: %v", err)
	}
	if rawPrefs(t, filepath.Join(home, "dotfiles", "config", "cocolo", "prefs.json"))["ok"] != true {
		t.Fatal("the save did not land in the dotfiles folder")
	}
}

// R5-10 (5c): one deadline covers the whole Show, checks of the lock holder included: when the
// holder check (ps) uses up the time, no script is started afterwards.
func TestR5_10_PreflightCountsAgainstTheDeadline(t *testing.T) {
	old := procStart
	t.Cleanup(func() { procStart = old })
	p := Project{Name: "app", Path: "/work/one/app"}
	for _, same := range []bool{false, true} { // the holder turns out gone (open) / alive (raise)
		procStart = func(int) string {
			time.Sleep(launchReadyWait + 200*time.Millisecond)
			if same {
				return "Mon Nov 17 10:00:00 2026"
			}
			return "Fri Nov 21 09:00:00 2026"
		}
		l, ran := fakeLauncher(t, true)
		queried := 0
		l.query = func(string, ...string) (string, error) { queried++; return "raised", nil }
		_ = os.WriteFile(l.lockFile(p), []byte("4242 Mon Nov 17 10:00:00 2026\n"), 0o600)
		start := time.Now()
		_, err := l.Show(p, "Terminal")
		if err == nil || len(*ran) != 0 || queried != 0 {
			t.Fatalf("holder alive %v: a script started after the deadline: err %v ran %d queried %d", same, err, len(*ran), queried)
		}
		if el := time.Since(start); el > launchReadyWait+150*time.Millisecond {
			t.Fatalf("holder alive %v: Show took %s, past its %s deadline", same, el, launchReadyWait)
		}
	}
}
