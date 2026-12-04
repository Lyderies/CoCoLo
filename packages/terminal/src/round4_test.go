package main

import (
	"bufio"
	"encoding/json"
	"io"
	"net"
	"strings"
	"testing"

	tea "charm.land/bubbletea/v2"
)

// Decision 583 restores the original view-specific q branches, including
// their fallback destinations, without issuing any core action.
func TestRound4QBack(t *testing.T) {
	for _, tc := range []struct{ view, back, want string }{
		{"details", "runs", "runs"}, {"details", "home", "home"}, {"details", "", "home"},
		{"cobit", "runs", "details"}, {"changes", "runs", "runs"},
		{"changes", "details", "details"}, {"changes", "", "home"}, {"changes", "changes", "home"},
		{"help", "runs", "home"},
	} {
		t.Run(tc.view+"/"+tc.back, func(t *testing.T) {
			m, f := t2Model(t, nil)
			m.view, m.back, m.detailBack, m.selectedID = tc.view, tc.back, tc.back, "U-0151"
			f.ClearCalls()
			n, cmd := m.key(keyMsg("q"))
			got := n.(Model)
			if cmd != nil || got.view != tc.want || len(f.Calls()) != 0 {
				t.Fatalf("q: view=%s want=%s cmd=%v calls=%v", got.view, tc.want, cmd != nil, f.Calls())
			}
			if tc.view == "details" && got.selectedID != "" {
				t.Fatal("leaving details retained selected ID")
			}
		})
	}
}

func TestRound4QuitAndCtrlC(t *testing.T) {
	for _, view := range []string{"home", "runs", "usage", "install", "settings", "picker", "setup", "details", "cobit", "changes", "help"} {
		for _, state := range []string{"normal", "control", "decision", "typing"} {
			m, f := t2Model(t, nil)
			m.view, m.focus = view, 1
			switch state {
			case "control":
				m.control = &controlPrompt{Method: "control.pause", ConfirmID: "fixture"}
			case "decision":
				m.modal = true
			case "typing":
				m.focus, m.input = 0, "draft"
			}
			f.ClearCalls()
			_, cmd := m.key(tea.KeyPressMsg{Code: 'c', Mod: tea.ModCtrl})
			if cmd == nil {
				t.Fatalf("%s/%s: Ctrl+C did not quit", view, state)
			}
			if _, ok := cmd().(tea.QuitMsg); !ok || len(f.Calls()) != 0 {
				t.Fatalf("%s/%s: Ctrl+C did not quit directly", view, state)
			}
		}
	}
	for _, view := range screenViews {
		m, _ := t2Model(t, nil)
		m.view, m.focus = view, 1
		_, cmd := m.key(keyMsg("q"))
		if cmd == nil {
			t.Fatalf("%s: top-level q did not quit", view)
		}
		if _, ok := cmd().(tea.QuitMsg); !ok {
			t.Fatalf("%s: top-level q did not return QuitMsg", view)
		}
	}
}

func TestRound4BackBars(t *testing.T) {
	for _, view := range []string{"details", "cobit", "changes", "help"} {
		for _, width := range []int{80, 120} {
			m, _ := t2Model(t, nil)
			m.view, m.w, m.h = view, width, 40
			bar := strip(m.keyBar())
			mustContain(t, view+" keys", bar, "q back", "Ctrl+C")
			mustNotContain(t, view+" keys", bar, "q quit")
			mustContain(t, view+" other shortcuts", bar, "? help", "Tab pick", "a setup")
			mustContain(t, view+" Changes shortcut", bar, "g changes")
			m.Render()
			x := strings.Index(bar, "q back")
			n, cmd := m.click(x, m.st.keyY)
			want, wantCmd := m.key(keyMsg("q"))
			if cmd != nil || wantCmd != nil || n.(Model).view != want.(Model).view {
				t.Fatalf("%s: clicking q back did not go back", view)
			}
			mustContain(t, view+" screen bar", strip(m.screenBar()), "q back")
		}
	}
}

func TestRound4CoBitsTab(t *testing.T) {
	for _, locked := range []bool{false, true} {
		for _, mouse := range []bool{false, true} {
			m, f := t2Model(t, nil)
			m.locked, m.mouse, m.input, m.sel = locked, mouse, "draft", 1
			f.ClearCalls()
			for _, wantFocus := range []int{1, 0, 1, 0} {
				m = key(m, "tab")
				if m.view != "home" || m.focus != wantFocus || m.input != "draft" || m.sel != 1 || len(f.Calls()) != 0 {
					t.Fatalf("Tab: view=%s focus=%d want=%d input=%s calls=%v", m.view, m.focus, wantFocus, m.input, f.Calls())
				}
				if wantFocus == 1 {
					mustContain(t, "CoBits key bar", strip(m.keyBar()), "Tab type")
					mustNotContain(t, "CoBits key bar", strip(m.keyBar()), "Tab pick")
					mustContain(t, "CoBits other shortcuts", strip(m.keyBar()), "? help", "a setup", "g Goal", "c changes", "q quit")
				}
			}
		}
	}
	// Picker access in other screens keeps its existing meaning.
	for _, view := range []string{"runs", "usage", "install", "settings", "details", "cobit", "changes", "diff", "help"} {
		m, _ := t2Model(t, nil)
		m.view = view
		if got := key(m, "tab"); got.view != "picker" {
			t.Fatalf("%s: Tab no longer opens picker", view)
		}
	}
}

func TestRound4CoBitsTabReturnsToInput(t *testing.T) {
	m, f := t2Model(t, nil)
	m.focus, m.input = 1, "draft"
	f.ClearCalls()
	m = key(m, "tab")
	if m.view != "home" || m.focus != 0 || m.input != "draft" || len(f.Calls()) != 0 {
		t.Fatalf("CoBits Tab: view=%s focus=%d input=%q calls=%v", m.view, m.focus, m.input, f.Calls())
	}
}

// Discard the real FakeCore reply after it has handled the confirmed write.
// This exercises RPCClient's transport uncertainty and the UI together.
type round4LostReplyConn struct {
	net.Conn
	controls []map[string]any
	lose     bool
}

func (c *round4LostReplyConn) Write(b []byte) (int, error) {
	var req struct {
		Method string         `json:"method"`
		Params map[string]any `json:"params"`
	}
	if json.Unmarshal(b, &req) == nil && req.Method == "control.pause" {
		c.controls = append(c.controls, req.Params)
		c.lose = len(c.controls) == 2
	}
	return c.Conn.Write(b)
}

func (c *round4LostReplyConn) Read(b []byte) (int, error) {
	n, err := c.Conn.Read(b)
	if c.lose && n > 0 {
		c.Conn.Close()
		return 0, io.EOF
	}
	return n, err
}

func TestRound4LostConfirmedControlReply(t *testing.T) {
	m, f := t2Model(t, nil)
	c := m.core.(*RPCClient)
	wire := &round4LostReplyConn{Conn: c.conn}
	c.conn, c.rd = wire, bufio.NewReader(wire)
	m.focus = 1
	f.ClearCalls()
	m = key(m, "p")
	if m.control == nil || m.control.ConfirmID == "" || len(wire.controls) != 1 {
		t.Fatal("first call did not return a confirmation")
	}
	token := m.control.ConfirmID
	m = key(m, "enter")
	if len(wire.controls) != 2 || str(wire.controls[1]["confirm_id"]) != token || m.control != nil {
		t.Fatal("confirmed call did not use the matching token exactly once")
	}
	mustContain(t, "lost confirmed reply", screen(m, 120, 40), "reply was lost", "unknown whether this action was requested")
	mustNotContain(t, "lost confirmed reply", m.toast, "Requested; waiting")
	m = key(m, "enter")
	m = advance(m, 4)
	if len(wire.controls) != 2 || strings.Count(strings.Join(f.Calls(), ","), "control.pause") != 2 {
		t.Fatal("lost confirmed control was retried")
	}
}
