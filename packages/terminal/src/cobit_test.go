package main

import (
	"os"
	"os/exec"
	"strings"
	"testing"

	tea "charm.land/bubbletea/v2"
)

func sized(t *testing.T, w, h int) Model {
	m := seeded(t, true)
	m.w, m.h = w, h
	return m
}

// Test helpers run the commands Update returns, as Bubble Tea would, and feed their results back
// (core reads, dials, actions). Ticks and the app opener are inert here: ticks are driven by hand
// and no real app may start.
func init() {
	tick = func() tea.Cmd { return func() tea.Msg { return nil } }
	startCmd = func(*exec.Cmd) error { return nil }
}

func settle(m Model, cmd tea.Cmd) Model {
	for round := 0; round < 20 && cmd != nil; round++ {
		var next []tea.Cmd
		var run func(c tea.Cmd)
		run = func(c tea.Cmd) {
			if c == nil {
				return
			}
			switch r := c().(type) {
			case tea.BatchMsg:
				for _, x := range r {
					run(x)
				}
			case snapMsg, workMsg, connMsg, openedMsg:
				n, nc := m.Update(r)
				m = n.(Model)
				next = append(next, nc)
			}
		}
		run(cmd)
		cmd = tea.Batch(next...)
	}
	return m
}

func send(m Model, msg tea.Msg) Model {
	n, cmd := m.Update(msg)
	return settle(n.(Model), cmd)
}

func key(m Model, s string) Model { return send(m, keyMsg(s)) }

func enterCoBit(m Model, idx int) Model {
	m.focus, m.sel = 1, idx
	m = key(m, "d")
	return key(m, "enter")
}

func checkFits(t *testing.T, m Model, w, h int, want ...string) string {
	t.Helper()
	lines := m.plainLines()
	if len(lines) != h {
		t.Fatalf("%dx%d: %d lines", w, h, len(lines))
	}
	for i, l := range lines {
		if n := len([]rune(l)); n > w+8 { // runewidth of ūī etc. is 1; allow nothing wide
			t.Fatalf("%dx%d line %d too wide (%d)", w, h, i, n)
		}
	}
	all := strings.Join(lines, "\n")
	for _, s := range want {
		if !strings.Contains(all, s) {
			t.Fatalf("%dx%d missing %q in:\n%s", w, h, s, all)
		}
	}
	return all
}

func TestCoBitViewRenders(t *testing.T) {
	for _, sz := range [][2]int{{80, 24}, {120, 40}} {
		m := enterCoBit(sized(t, sz[0], sz[1]), 0)
		if m.view != "cobit" {
			t.Fatalf("view = %q", m.view)
		}
		checkFits(t, m, sz[0], sz[1], "◆ Kōtare (builder)", "Activity (live)", "Output (tail)", "Usage", "Result", "RUNNING", "[m] Message this CoBit", "Esc back")
	}
	m := key(enterCoBit(sized(t, 80, 24), 0), "esc")
	if m.view != "details" {
		t.Fatal("Esc should go back to details")
	}
}

func TestMessageDisabledForChild(t *testing.T) {
	m := enterCoBit(sized(t, 100, 30), 1) // U-0151, a CoCoLo child
	if ok, why := canMessage(m.units[1]); ok || !strings.Contains(why, "sealed read-only runs") {
		t.Fatalf("child message should be off with the reason, got %v %q", ok, why)
	}
	all := checkFits(t, m, 100, 30, "Message (not available)", "steering comes later")
	if strings.Contains(all, "Message this CoBit") {
		t.Fatal("child must not offer Message")
	}
	m = key(m, "m")
	if !strings.Contains(m.toast, "sealed read-only runs") {
		t.Fatalf("toast = %q", m.toast)
	}
	if ok, _ := canMessage(sized(t, 80, 24).units[0]); !ok {
		t.Fatal("native agent should allow Message")
	}
}

func TestChangesAndDiff(t *testing.T) {
	m := key(key(sized(t, 100, 30), "tab"), "c")
	if m.view != "changes" {
		t.Fatalf("view = %q", m.view)
	}
	checkFits(t, m, 100, 30, "Changes", "Tūī", "model.go", "edited", "written", "orch/orch_runner.py")
	mustNotContain(t, "no git view", screen(m, 100, 30), "+88", "Recent commits", "fix/035-open-requests", "worktrees")
	m = key(m, "down")
	if m.chSel != 1 {
		t.Fatal("down should select the next file")
	}
	m = key(m, "up")
	m = key(m, "enter")
	if m.view != "changes" {
		t.Fatalf("Enter must stay on the list, view = %q", m.view)
	}
	checkFits(t, m, 100, 30, "Line-by-line changes are not available yet in this version.")
	m = key(m, "esc")
	if m.view != "home" {
		t.Fatalf("Esc should return home, got %q", m.view)
	}
	// 80x24 still renders, and the list scrolls to keep the selection visible
	m = key(key(sized(t, 80, 24), "tab"), "c")
	m.chSel = 4
	checkFits(t, m, 80, 24, "Changes")
}
func TestChangesClick(t *testing.T) {
	m := key(key(sized(t, 100, 30), "tab"), "c")
	m.Render()
	var row region
	for _, r := range m.st.regions {
		if r.key == "row" && r.idx == 2 {
			row = r
		}
	}
	if row.x1 == 0 {
		t.Fatal("no clickable row recorded")
	}
	n, _ := m.click(row.x0+40, row.y)
	m = n.(Model)
	if m.chSel != 2 {
		t.Fatalf("click should select, chSel=%d", m.chSel)
	}
	m.Render()
	n, cmd := m.click(row.x0+2, row.y) // on the path: opens, does not leave the list
	if cmd == nil || n.(Model).view != "changes" {
		t.Fatal("click on a path should return an open command")
	}
}

func TestBadgeReplacesSmallSprites(t *testing.T) {
	m := sized(t, 120, 40)
	all := strings.Join(m.plainLines(), "\n")
	if !strings.Contains(all, "◆ Tūī (orch)") {
		t.Fatalf("badge missing:\n%s", all)
	}
}

func TestOpenerCommand(t *testing.T) {
	no := func(string) bool { return false }
	yes := func(string) bool { return true }
	name, args, label := openerCommand(prefs{}, "darwin", yes, "/x/a.go")
	if name != "open" || strings.Join(args, "|") != "-a|Visual Studio Code|/x/a.go" || label != "Opened in VS Code" {
		t.Fatalf("default: %s %v %q", name, args, label)
	}
	name, args, label = openerCommand(prefs{}, "darwin", no, "/x/a.go")
	if name != "open" || strings.Join(args, "|") != "/x/a.go" || !strings.Contains(label, "default app") {
		t.Fatalf("fallback: %s %v %q", name, args, label)
	}
	name, args, label = openerCommand(prefs{FileOpener: `code -g`}, "darwin", yes, "/x/a.go")
	if name != "code" || strings.Join(args, "|") != "-g|/x/a.go" || label != "Opened with code" {
		t.Fatalf("prefs: %s %v %q", name, args, label)
	}
	name, args, _ = openerCommand(prefs{FileOpener: `open -a "Sublime Text" {path}`}, "darwin", no, "/x/a b.go")
	if name != "open" || strings.Join(args, "|") != "-a|Sublime Text|/x/a b.go" {
		t.Fatalf("quoted: %s %v", name, args)
	}
}

func TestLoadPrefs(t *testing.T) {
	dir := t.TempDir()
	p := dir + "/prefs.json"
	if got := loadPrefs(p); got.FileOpener != "" {
		t.Fatal("missing file should give empty prefs")
	}
	if err := writeFile(p, `{"file_opener":"code -g"}`); err != nil {
		t.Fatal(err)
	}
	if got := loadPrefs(p); got.FileOpener != "code -g" {
		t.Fatalf("got %q", got.FileOpener)
	}
}

func TestOpenedToast(t *testing.T) {
	m := send(sized(t, 80, 24), openedMsg{text: "Opened in VS Code"})
	if !strings.Contains(strings.Join(m.plainLines(), "\n"), "Opened in VS Code") {
		t.Fatal("toast not shown")
	}
}

func writeFile(p, s string) error { return os.WriteFile(p, []byte(s), 0o644) }
