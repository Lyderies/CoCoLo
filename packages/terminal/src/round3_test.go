package main

import (
	"fmt"
	"strings"
	"testing"

	tea "charm.land/bubbletea/v2"
)

// Keep even legacy process/app discovery off the host tools. Launcher tests
// install their own run/query fakes; the shared opener fake is in cobit_test.go.
func init() {
	procStart = func(int) string { return "" }
	spotlight = func(string) (string, error) { return "", fmt.Errorf("test: no apps") }
}

func TestRound3KeysWithoutMouse(t *testing.T) {
	for _, view := range []string{"home", "runs", "usage", "install", "settings", "details", "cobit", "changes", "diff", "help"} {
		for _, tc := range []struct{ key, want string }{{"?", "help"}, {"tab", "picker"}, {"g", "changes"}, {"a", "setup"}, {"q", "quit"}} {
			if view == "diff" && tc.key == "g" { // g already means top in a diff.
				continue
			}
			if view == "home" && tc.key == "g" {
				tc.want = "goal" // decision 623
			}
			t.Run(view+"/"+tc.key, func(t *testing.T) {
				if (view == "home" && tc.key == "tab") || (tc.key == "q" && (view == "details" || view == "cobit" || view == "changes" || view == "diff" || view == "help")) {
					t.Skip("Decision 583 supersedes this round-3 expectation; covered by TestRound4QBack and TestRound4CoBitsTab")
				}
				m, f := t2Model(t, nil)
				_, noMouse := parseFlags([]string{"--no-mouse"}, false)
				m.mouse, m.focus, m.view = !noMouse, 1, view
				f.ClearCalls()
				n, cmd := m.key(keyMsg(tc.key))
				got := n.(Model)
				if tc.want == "quit" {
					if cmd == nil {
						t.Fatal("q did not quit")
					}
					if _, ok := cmd().(tea.QuitMsg); !ok {
						t.Fatal("q did not return QuitMsg")
					}
				} else if got.view != tc.want {
					t.Fatalf("%s: got %s want %s", tc.key, got.view, tc.want)
				}
				if got.mouse || len(f.Calls()) != 0 {
					t.Fatalf("shortcut enabled mouse or called core: %v", f.Calls())
				}
			})
		}
	}
}

func TestRound3TypingOwnsShortcuts(t *testing.T) {
	for _, s := range []string{"?", "q", "g", "a", "c", "p", "r", "h", "s"} {
		t.Run(s, func(t *testing.T) {
			m, f := t2Model(t, nil)
			m.mouse, m.input = false, "draft"
			f.ClearCalls()
			n, cmd := m.Update(keyMsg(s))
			got := n.(Model)
			if cmd != nil || got.view != "home" || got.input != "draft"+s || got.focus != 0 || got.control != nil || got.modal || len(f.Calls()) != 0 {
				t.Fatalf("typing %q fired shortcut: view=%s input=%q calls=%v", s, got.view, got.input, f.Calls())
			}
		})
	}
	m, _ := t2Model(t, nil)
	m.input = "draft"
	m = key(m, "tab")
	if m.view != "home" || m.focus != 1 || m.input != "draft" {
		t.Fatal("Tab while typing must only leave input")
	}
	t.Run("round3-second-tab", func(t *testing.T) {
		t.Skip("Decision 583 restores Tab to input; covered by TestRound4CoBitsTab")
		m = key(m, "tab")
		if m.view != "picker" || m.input != "draft" {
			t.Fatal("Tab without text focus must pick a project and preserve draft")
		}
	})
}

func TestRound3UnsafeControlKeys(t *testing.T) {
	for _, view := range []string{"home", "runs", "help", "picker", "setup"} {
		for _, focus := range []int{0, 1} {
			for _, r := range "hijmqs" {
				t.Run(fmt.Sprintf("%s/%d/Ctrl+%c", view, focus, r), func(t *testing.T) {
					m, f := t2Model(t, nil)
					m.view, m.focus, m.input, m.mouse = view, focus, "draft", false
					f.ClearCalls()
					n, cmd := m.Update(tea.KeyPressMsg{Code: r, Mod: tea.ModCtrl})
					got := n.(Model)
					if cmd != nil || got.view != view || got.input != "draft" || got.focus != focus || got.control != nil || got.modal || got.mouse || len(f.Calls()) != 0 {
						t.Fatalf("Ctrl+%c caused an action: view=%s calls=%v", r, got.view, f.Calls())
					}
				})
			}
		}
	}
}

func TestRound3ShortcutBarsAndGuards(t *testing.T) {
	m, _ := t2Model(t, nil)
	mustContain(t, "plan help/quit bar", m.screenBar(), "? help", "q quit")
	for _, view := range []string{"home", "runs", "usage", "install", "settings", "details", "cobit", "changes", "help"} {
		m.view, m.focus, m.w = view, 1, 120
		labels := ""
		for _, k := range m.keyItems() {
			labels += k.label + " "
			if strings.Contains(k.key, "ctrl+") && strings.Contains("hijmqs", strings.TrimPrefix(k.key, "ctrl+")) {
				t.Fatalf("unsafe key advertised: %+v", k)
			}
		}
		t.Run(view+"/round3-bar", func(t *testing.T) {
			if view == "home" || view == "details" || view == "cobit" || view == "changes" || view == "help" {
				t.Skip("Decision 583 changes q/Tab labels; covered by TestRound4BackBars and TestRound4CoBitsTab")
			}
			mustContain(t, view+" shortcuts", labels, "? help", "q quit", "Tab pick", "c changes", "a setup")
			mustContain(t, view+" visible shortcuts", strip(m.keyBar()), "? help", "q quit", "Tab pick", "c changes", "a setup")
		})
	}
	m.view, m.focus, m.locked = "home", 1, true
	if got := key(m, "tab"); got.view != "home" {
		t.Fatal("locked window opened picker")
	}
	m.locked, m.modal = false, true
	m.dec = &Decision{ID: "D-guard", Options: []Option{{Text: "Later"}}}
	for _, s := range []string{"tab", "g", "a"} {
		if got := key(m, s); got.view != "home" || !got.modal {
			t.Fatalf("%s escaped decision modal", s)
		}
	}
	for _, view := range []string{"home", "runs", "details", "cobit"} {
		m, _ := t2Model(t, nil)
		m.view, m.focus, m.sel = view, 1, 1
		got := key(m, "c")
		if view == "home" || view == "runs" {
			if got.view != "changes" || got.control != nil {
				t.Fatalf("%s c must mean Changes", view)
			}
		} else if got.view != view || got.control == nil || got.control.Method != "unit.cancel" {
			t.Fatalf("%s c must mean cancel", view)
		}
	}
}

func TestRound3PlanBarHelpQuitClicks(t *testing.T) {
	for i, s := range []string{"? help", "q quit"} {
		m, _ := t2Model(t, nil)
		m.w, m.h, m.input = 120, 40, "draft"
		m.Render()
		x := strings.Index(strip(m.screenBar()), s)
		if x < 0 {
			t.Fatalf("plan bar omits %s", s)
		}
		n, cmd := m.click(x, m.st.navY)
		got := n.(Model)
		if got.input != "draft" {
			t.Fatal("explicit bar click changed draft")
		}
		if i == 0 && got.view != "help" {
			t.Fatal("help bar click did not open help")
		}
		if i == 1 {
			if cmd == nil {
				t.Fatal("quit bar click did not quit")
			}
			if _, ok := cmd().(tea.QuitMsg); !ok {
				t.Fatal("quit bar click did not return QuitMsg")
			}
		}
	}
}
