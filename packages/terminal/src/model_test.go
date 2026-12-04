package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	tea "charm.land/bubbletea/v2"
	"charm.land/lipgloss/v2"
)

func press(m Model, s string) Model {
	var msg tea.KeyPressMsg
	switch s {
	case "enter":
		msg = tea.KeyPressMsg{Code: tea.KeyEnter}
	case "esc":
		msg = tea.KeyPressMsg{Code: tea.KeyEscape}
	case "tab":
		msg = tea.KeyPressMsg{Code: tea.KeyTab}
	case "down":
		msg = tea.KeyPressMsg{Code: tea.KeyDown}
	default:
		msg = tea.KeyPressMsg{Code: rune(s[0]), Text: s}
	}
	return send(m, msg)
}

func advance(m Model, n int) Model {
	for i := 0; i < n; i++ {
		m = send(m, tickMsg{})
	}
	return m
}

func TestPickListWaitsForEmptyInput(t *testing.T) {
	m := seeded(t, true)
	m = press(m, "h")
	m = advance(m, 80) // 20 s, past the 10 s trigger
	if m.modal {
		t.Fatal("pick-list opened over half-typed input")
	}
	if !m.pending {
		t.Fatal("decision should be pending")
	}
	m.input = ""
	m = advance(m, 8)
	if !m.modal {
		t.Fatal("pick-list should open once input is empty and idle")
	}
	m = press(m, "esc")
	if m.modal || !m.pending {
		t.Fatal("Esc should defer, leaving the decision pending")
	}
}

func TestPickListChoose(t *testing.T) {
	m := advance(seeded(t, true), 60)
	if !m.modal {
		t.Fatal("expected modal")
	}
	m = press(m, "down")
	m = press(m, "enter")
	if m.modal || m.pending || m.decided != "Not now" {
		t.Fatalf("bad state: %+v", m.decided)
	}
}

func TestSendAndDetails(t *testing.T) {
	m := seeded(t, true)
	for _, c := range "hi" {
		m = press(m, string(c))
	}
	m = press(m, "enter")
	if m.lines[len(m.lines)-1].Text != "hi" || m.input != "" {
		t.Fatal("owner line not added")
	}
	m = press(m, "tab")
	m = press(m, "enter")
	if m.view != "details" {
		t.Fatal("details not open")
	}
	m = press(m, "esc")
	if m.view != "home" {
		t.Fatal("did not return")
	}
}

func TestLayoutSizes(t *testing.T) {
	for _, nc := range []bool{false, true} {
		for _, sz := range [][2]int{{80, 24}, {120, 40}, {40, 12}} {
			for _, mode := range []string{"home", "details", "modal"} {
				m := seeded(t, nc)
				m.w, m.h = sz[0], sz[1]
				m = advance(m, 5)
				switch mode {
				case "details":
					m.view = "details"
				case "modal":
					m.modal = true
				}
				out := m.Render()
				lines := strings.Split(out, "\n")
				if len(lines) > sz[1] && sz[1] >= 24 {
					t.Errorf("%s %v: %d lines > %d", mode, sz, len(lines), sz[1])
				}
				for _, l := range lines {
					if lipgloss.Width(l) > sz[0] {
						t.Errorf("%s %v: line too wide", mode, sz)
					}
				}
				if !hasWordmark(out) || (sz[0] >= 80 && !strings.Contains(out, "Ctrl+C")) {
					t.Errorf("%s %v: header or key bar missing", mode, sz)
				}
			}
		}
	}
}

func TestNoColourLiteralOutsideTheme(t *testing.T) {
	re := regexp.MustCompile(`#[0-9A-Fa-f]{6}\b|lipgloss\.Color\(|\\x1b\[|\\033\[`)
	files, _ := filepath.Glob("*.go")
	for _, f := range files {
		if f == "theme.go" || strings.HasSuffix(f, "_test.go") {
			continue
		}
		b, _ := os.ReadFile(f)
		if re.Match(b) {
			t.Errorf("colour literal in %s", f)
		}
	}
}

func TestNoColourStateReadable(t *testing.T) {
	m := seeded(t, true)
	m = advance(m, 60)
	m.modal = false
	out := m.Render()
	for _, want := range []string{"waiting for you", "running", "Context", "[", "ok"} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q", want)
		}
	}
	if strings.Contains(out, "\x1b[3") {
		t.Error("colour escape in no-color mode")
	}
}

var ansiRe = regexp.MustCompile("\x1b\\[[0-9;:]*m")

func strip(s string) string { return ansiRe.ReplaceAllString(s, "") }

func hasWordmark(out string) bool {
	s := strip(out)
	return strings.Contains(s, "CoCoLo") || strings.Contains(s, "▄▀▀▀")
}

// Body text uses the neutral Text token, not a brand accent.
func TestBodyTextUsesNeutralToken(t *testing.T) {
	m := seeded(t, false)
	m.w, m.h = 120, 40
	out := m.Render()
	pre := func(s lipgloss.Style) string {
		r := s.Render("Z")
		return r[:strings.Index(r, "Z")]
	}
	want := pre(m.th.Text) + "Understood."
	if !strings.Contains(out, want) {
		t.Fatalf("conversation body is not in the neutral text style")
	}
	for _, accent := range []lipgloss.Style{m.th.Orch, m.th.Model, m.th.Nav, m.th.Attn, m.th.Kea, m.th.Kotare, m.th.Tui} {
		if pre(accent) == pre(m.th.Text) {
			t.Fatal("text token equals a brand accent")
		}
		if strings.Contains(out, pre(accent)+"Understood.") {
			t.Fatal("body text rendered in an accent colour")
		}
	}
}

func TestPanesSeparatedComfortable(t *testing.T) {
	m := seeded(t, true)
	m.w, m.h = 120, 40
	lines := strings.Split(m.Render(), "\n")
	var bottoms int
	for i, l := range lines {
		if strings.HasPrefix(strings.TrimSpace(l), "╰") && i+1 < len(lines) {
			bottoms++
			if strings.TrimSpace(lines[i+1]) != "" && bottoms < 3 { // input box sits above the status bar
				t.Errorf("no blank line after pane ending at row %d", i)
			}
		}
	}
	if bottoms < 3 {
		t.Fatalf("expected 3 panes, saw %d", bottoms)
	}
}

func countUnits(out string) int {
	return strings.Count(out, "▶") + strings.Count(out, "⠋") + strings.Count(out, "⠙") + strings.Count(out, "⠹") + strings.Count(out, "⠸") + strings.Count(out, "⠼") + strings.Count(out, "⠴") + strings.Count(out, "⠦") + strings.Count(out, "⠧") + strings.Count(out, "⠇") + strings.Count(out, "⠏")
}

func TestCompactFitsMoreRows(t *testing.T) {
	cm := seeded(t, true)
	cm.w, cm.h = 80, 18
	co := seeded(t, true)
	co.w, co.h = 80, 18
	cm.compact = true
	if countUnits(cm.Render()) <= countUnits(co.Render()) {
		t.Fatal("compact should show more unit rows")
	}
	// the density key toggles
	m := seeded(t, true)
	m = press(m, "tab")
	m = press(m, "z")
	if !m.compact || !strings.Contains(m.keyBar(), "z density") {
		t.Fatal("z should toggle density and be listed in the key bar")
	}
}

func TestNoColourWordmarkPlain(t *testing.T) {
	th := NewTheme(true, true)
	if got := strip(th.Wordmark(false)[0]); got != "CoCoLo" {
		t.Fatalf("got %q", got)
	}
}

func click(m Model, x, y int) Model {
	n, _ := m.Update(tea.MouseClickMsg{X: x, Y: y, Button: tea.MouseLeft})
	return n.(Model)
}

func wheel(m Model, b tea.MouseButton) Model {
	n, _ := m.Update(tea.MouseWheelMsg{X: 5, Y: 5, Button: b})
	return n.(Model)
}

func TestClickSelectsCoBitRow(t *testing.T) {
	for _, sz := range [][2]int{{80, 24}, {120, 40}} {
		for want := 0; want < 4; want++ {
			m := seeded(t, true)
			m.w, m.h = sz[0], sz[1]
			m.Render()
			var y = -1
			for _, h := range m.st.hits {
				if h.idx == want {
					y = m.st.bodyTop + h.y0
				}
			}
			if y < 0 {
				t.Fatalf("%v: CoBit %d not on screen", sz, want)
			}
			lines := m.plainLines()
			if !strings.Contains(lines[y], strings.Fields(m.units[want].Title)[0]) {
				t.Fatalf("%v: row %d does not show CoBit %d: %q", sz, y, want, lines[y])
			}
			m = click(m, 10, y)
			if m.focus != 1 || m.sel != want || m.view != "home" {
				t.Fatalf("%v: click did not select %d: focus %d sel %d", sz, want, m.focus, m.sel)
			}
			m = click(m, 10, y) // click when already selected opens details
			if m.view != "details" {
				t.Fatalf("%v: second click should open details", sz)
			}
		}
	}
}

func TestClickInputFocusesAndKeyBar(t *testing.T) {
	m := seeded(t, true)
	m.w, m.h = 100, 30
	m.focus = 1
	m.Render()
	m = click(m, 20, m.st.inputTop+1)
	if m.focus != 0 {
		t.Fatal("click in the input box should focus it")
	}
	m.Render()
	line := m.plainLines()[m.st.keyY]
	m = click(m, strings.Index(line, "Tab CoBits")+1, m.st.keyY)
	if m.focus != 1 {
		t.Fatal("clicking the Tab key-bar item should switch focus")
	}
	line = m.plainLines()[m.st.keyY]
	m = click(m, strings.Index(line, "Enter/d details")+2, m.st.keyY)
	if m.view != "details" {
		t.Fatal("clicking 'details' should open details")
	}
}

func TestClickPickListOption(t *testing.T) {
	for _, sz := range [][2]int{{80, 24}, {120, 40}} {
		m := seeded(t, true)
		m.w, m.h = sz[0], sz[1]
		m.modal = true
		lines := m.plainLines()
		y := -1
		for i, l := range lines {
			if strings.Contains(l, "2  Not now") {
				y = i
			}
		}
		if y < 0 {
			t.Fatal("option not drawn")
		}
		m = click(m, 12, y)
		if m.modal || m.decided != "Not now" {
			t.Fatalf("%v: click should choose option 2, got %q", sz, m.decided)
		}
		// [Esc] later button postpones
		m = seeded(t, true)
		m.w, m.h = sz[0], sz[1]
		m.modal, m.pending = true, true
		lines = m.plainLines()
		for i, l := range lines {
			if c := strings.Index(l, "[Esc] later"); c >= 0 {
				m = click(m, c+2, i)
			}
		}
		if m.modal || !m.pending {
			t.Fatalf("%v: [Esc] later should postpone", sz)
		}
	}
}

func TestWheelScrolls(t *testing.T) {
	m := seeded(t, true)
	m.w, m.h = 80, 24
	for i := 0; i < 12; i++ {
		m.lines = append(m.lines, Line{"orch", "14:10", "Another long line of conversation text to fill the pane and force scrolling."})
	}
	m.Render()
	if m.st.maxScroll == 0 {
		t.Fatal("conversation should be scrollable")
	}
	m = wheel(m, tea.MouseWheelUp)
	if m.scroll == 0 {
		t.Fatal("wheel up should raise the scroll offset")
	}
	if !strings.Contains(m.Render(), "more above") {
		t.Fatal("expected a 'more above' hint")
	}
	m = wheel(m, tea.MouseWheelDown)
	if m.scroll != 0 {
		t.Fatal("wheel down should return to the bottom")
	}
	// CoBits list scrolls when it overflows
	s := seeded(t, true)
	s.w, s.h = 80, 18
	s.compact = false
	s.Render()
	if s.st.maxUnitOff > 0 {
		y := -1
		for i, l := range s.plainLines() {
			if strings.Contains(l, "╭─ CoBits ") {
				y = i + 1
			}
		}
		n, _ := s.Update(tea.MouseWheelMsg{X: 5, Y: y, Button: tea.MouseWheelDown})
		if n.(Model).unitOff != 1 {
			t.Fatal("wheel over the CoBits box should scroll the list")
		}
	}
}

func TestNoMouseDisablesMouse(t *testing.T) {
	_, noMouse := parseFlags([]string{"--no-mouse"}, false)
	if !noMouse {
		t.Fatal("--no-mouse not parsed")
	}
	m := seeded(t, true)
	m.mouse = !noMouse
	if m.View().MouseMode != tea.MouseModeNone {
		t.Fatal("mouse mode should be none")
	}
	m.Render()
	y := m.st.bodyTop + m.st.hits[1].y0
	m = click(m, 10, y)
	m = wheel(m, tea.MouseWheelUp)
	if m.focus != 0 || m.scroll != 0 {
		t.Fatal("mouse events must be ignored")
	}
	m = press(m, "x") // sanity: keys still work
	if seeded(t, true).View().MouseMode != tea.MouseModeCellMotion {
		t.Fatal("mouse on by default")
	}
	n, _ := m.Update(keyMsg("ctrl+o"))
	if !n.(Model).mouse {
		t.Fatal("Ctrl+O should toggle the mouse back on")
	}
}
