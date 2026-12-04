package main

import (
	"bufio"
	tea "charm.land/bubbletea/v2"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

type s33fUserSetter interface{ userSetting(string, any) Model }

func s33fSet(t *testing.T, m Model, k string, v any) Model {
	t.Helper()
	s, ok := any(m).(s33fUserSetter)
	if !ok {
		t.Fatal("TERM-20: no allowlisted user-setting entry point")
	}
	n := s.userSetting(k, v)
	return settle(n, n.drain())
}
func s33fModel(t *testing.T) Model {
	t.Helper()
	m := NewModel(false)
	m.prefsFile = filepath.Join(t.TempDir(), "prefs", "prefs.json")
	p := loadPrefs(m.prefsFile)
	m.st.prefs = &p
	m.view = "settings"
	return m
}

func TestS33fAllowlist(t *testing.T) {
	m := s33fModel(t)
	for _, k := range []string{"unknown", "routing_profile", "limits", "budgets", "owner_ask", "last_project"} {
		m = s33fSet(t, m, k, "bad")
		if !strings.Contains(m.toast, "not a personal setting") {
			t.Errorf("%s not refused: %q", k, m.toast)
		}
		if _, err := os.Stat(m.prefsFile); !os.IsNotExist(err) {
			t.Fatalf("refused %s wrote preferences", k)
		}
	}
	for k, v := range map[string]any{"density": "tiny", "panes": []string{"unknown"}, "columns": []string{"model"}, "status_items": []string{"model"}, "role_birds": map[string]string{"builder": "unknown"}, "mouse": "yes"} {
		m = s33fSet(t, m, k, v)
		if !strings.Contains(m.toast, "not saved") {
			t.Errorf("invalid %s accepted: %s", k, m.toast)
		}
		if _, err := os.Stat(m.prefsFile); !os.IsNotExist(err) {
			t.Fatalf("invalid %s wrote preferences", k)
		}
	}
}
func TestS33fBrokenPrefsPreserved(t *testing.T) {
	pf := filepath.Join(t.TempDir(), "prefs.json")
	original := []byte(`{"file_opener":`)
	if err := os.WriteFile(pf, original, 0600); err != nil {
		t.Fatal(err)
	}
	err := updatePrefs(pf, func(r map[string]any) { r["density"] = "compact" })
	if err == nil {
		t.Fatal("TERM-20: malformed preferences replaced instead of refusing")
	}
	got, _ := os.ReadFile(pf)
	if string(got) != string(original) {
		t.Fatal("original bytes changed")
	}
}
func TestS33fCustomisationsRoundTrip(t *testing.T) {
	m := s33fModel(t)
	changes := map[string]any{"panes": []string{"cobits"}, "columns": []string{"state"}, "status_items": []string{"tokens"}, "density": "compact", "colour": false, "mouse": false, "role_birds": map[string]string{"builder": "kea"}, "terminal_app": "Ghostty", "file_viewers": map[string]string{"text": "builtin", "markdown": "vscode", "diff": "system"}}
	for k, v := range changes {
		m = s33fSet(t, m, k, v)
	}
	raw := rawPrefs(t, m.prefsFile)
	for k, v := range changes {
		b, _ := json.Marshal(v)
		a, _ := json.Marshal(raw[k])
		if string(a) != string(b) {
			t.Errorf("%s did not round-trip: %s != %s", k, a, b)
		}
	}
	// Restart using exactly the saved bytes, then inspect the actual Home rendering.
	n := NewModel(false)
	n.prefsFile = m.prefsFile
	p := loadPrefs(n.prefsFile)
	n.st.prefs = &p
	n.units = []Unit{{ID: "U-1", Title: "chosen task", State: "running", Kind: "child", Role: "builder"}}
	n.view = "home"
	n.w = 160
	n.h = 40
	s := screen(n, 160, 40)
	mustNotContain(t, "hidden pane", s, "╭─ Conversation")
	rows := strings.Join(n.unitRows(0, n.units[0], 150, true), "\n")
	mustContain(t, "visible state", rows, "running")
	mustNotContain(t, "hidden kind", rows, "child")
	mustNotContain(t, "hidden status", n.statusBar(), "session unknown", "Context", "windows unknown")
	// Every empty selection is meaningful and persists, rather than restoring defaults.
	for _, k := range []string{"panes", "columns", "status_items"} {
		m = s33fSet(t, m, k, []string{})
		if len(rawPrefs(t, m.prefsFile)[k].([]any)) != 0 {
			t.Fatal(k)
		}
	}
	st, _ := os.Stat(m.prefsFile)
	dir, _ := os.Stat(filepath.Dir(m.prefsFile))
	if st.Mode().Perm() != 0600 || dir.Mode().Perm() != 0700 {
		t.Fatal("private modes lost")
	}
}
func TestS33fSettingsPickLists(t *testing.T) {
	m := s33fModel(t)
	m.settings = &ScreenInfo{Available: false}
	all := ""
	for i := 0; i < 45; i++ {
		all += screen(m, 80, 24)
		m = key(m, "down")
	}
	mustContain(t, "F5 choices", all, "Personal preferences", "Terminal app", "File viewer", "Mouse", "Density", "Colour", "Panes", "Columns", "Status bar", "Bird", "Models / effort per phase", "Limits and bottleneck", "Owner-ask rules", "Budgets", "does not report settings yet")
	// Choose density with the real keyboard flow; rendering itself never writes.
	m = s33fModel(t)
	for i := 0; i < 45; i++ {
		if strings.Contains(screen(m, 100, 30), "> Density") {
			break
		}
		m = key(m, "down")
	}
	m = key(m, "enter")
	m = key(m, "down")
	m = key(m, "enter")
	if rawPrefs(t, m.prefsFile)["density"] != "compact" {
		t.Fatal("keyboard selection not saved")
	}
}
func TestS33fRoutingWireContract(t *testing.T) {
	c := newClient("", "", "1.0")
	a, b := net.Pipe()
	c.conn = a
	c.rd = bufio.NewReader(a)
	c.timeout = time.Second
	defer c.Close()
	defer b.Close()
	type router interface {
		RoutingSet(Routing, string) (ControlReply, error)
	}
	r, ok := any(c).(router)
	if !ok {
		t.Fatal("TERM-17: routing.set not connected")
	}
	want := Routing{Profile: "Economy", Providers: []string{"Claude"}, Rows: profileRows("Economy")}
	frames := make(chan map[string]any, 2)
	go func() {
		defer b.Close()
		rd := bufio.NewReader(b)
		for i := 0; i < 2; i++ {
			line, e := rd.ReadBytes('\n')
			if e != nil {
				return
			}
			var req map[string]any
			_ = json.Unmarshal(line, &req)
			frames <- req
			rep := map[string]any{"jsonrpc": "2.0", "id": req["id"], "result": map[string]any{"outcome": "saved"}}
			if i == 0 {
				delete(rep, "result")
				rep["error"] = map[string]any{"code": "confirm_required", "message": "confirm", "data": map[string]any{"code": "confirm_required", "confirm_id": "owner-proof"}}
			}
			out, _ := json.Marshal(rep)
			_, _ = b.Write(append(out, '\n'))
		}
	}()
	reply, err := r.RoutingSet(want, "")
	if err != nil || reply.ConfirmID != "owner-proof" {
		t.Fatalf("confirm: %+v %v", reply, err)
	}
	if _, err = r.RoutingSet(want, reply.ConfirmID); err != nil {
		t.Fatal(err)
	}
	first, second := <-frames, <-frames
	if first["method"] != "routing.set" || second["method"] != "routing.set" {
		t.Fatal("wrong method")
	}
	p1 := first["params"].(map[string]any)
	p2 := second["params"].(map[string]any)
	if p2["confirm_id"] != "owner-proof" {
		t.Fatal("confirmation missing")
	}
	delete(p2, "confirm_id")
	if !reflect.DeepEqual(p1, p2) || len(p1["rows"].([]any)) != 9 {
		t.Fatal("confirmed payload changed")
	}
}

// TERM-34: a chosen per-type viewer is actually used, including the built-in reader.
func TestS33fViewerDispatch(t *testing.T) {
	m := s33fModel(t)
	root := t.TempDir()
	m.project = &Project{Path: root}
	if err := os.WriteFile(filepath.Join(root, "note.md"), []byte("# A safe note\nhello\x1b[31m gpt-6.1-sol"), 0600); err != nil {
		t.Fatal(err)
	}
	m = s33fSet(t, m, "file_viewers", map[string]string{"markdown": "builtin"})
	type opener interface {
		openFile(string) (tea.Model, tea.Cmd)
	}
	o, ok := any(m).(opener)
	if !ok {
		t.Fatal("TERM-34: selected file viewer is not wired to file actions")
	}
	n, cmd := o.openFile("note.md")
	m = settle(n.(Model), cmd)
	if m.view != "reader" {
		t.Fatalf("built-in selection opened %s", m.view)
	}
	mustContain(t, "reader", screen(m, 100, 30), "A safe note", "hello")
	mustNotContain(t, "reader controls/models", screen(m, 100, 30), "gpt-6.1-sol", "\x1b[31m")
	m = key(m, "esc")
	if m.view != "settings" {
		t.Fatalf("reader back: %s", m.view)
	}
}

// TERM-30/34: existing quick toggles are preferences, not transient render changes.
func TestS33fQuickTogglesPersist(t *testing.T) {
	m := s33fModel(t)
	m.view = "home"
	m = key(m, "ctrl+o")
	m = key(m, "ctrl+t")
	raw := rawPrefs(t, m.prefsFile)
	if raw["mouse"] != false || raw["density"] != "compact" {
		t.Fatalf("quick toggles were not saved: %v", raw)
	}
	m.Render()
	if m.mouse || !m.compact {
		t.Fatal("render undid saved choices")
	}
}

type s33fRouter struct {
	Core
	calls    []Routing
	confirms []string
	fail     error
}

func (s *s33fRouter) RoutingSet(r Routing, id string) (ControlReply, error) {
	s.calls = append(s.calls, r)
	s.confirms = append(s.confirms, id)
	if s.fail != nil {
		return ControlReply{}, s.fail
	}
	if id == "" {
		return ControlReply{ConfirmID: "proof"}, nil
	}
	return ControlReply{}, nil
}
func TestS33fRoutingEditorCoreOnly(t *testing.T) {
	m := s33fModel(t)
	r := Routing{Profile: "Recommended", Providers: []string{"Claude", "Codex"}, Rows: profileRows("Recommended")}
	snap := Snapshot{Settings: &ScreenInfo{Available: false}, Routing: &r}
	c := &s33fRouter{Core: &stubCore{snap: snap}}
	m.core = c
	m = m.apply(snap, nil)
	// The editor uses the saved core state, with no provider CLI or disk fallback.
	for i := 0; i < 9; i++ {
		m = key(m, "down")
	}
	m = key(m, "enter")
	if m.view != "setup" {
		t.Fatal("routing editor not opened from F5")
	}
	m = key(m, "down")
	m = key(m, "enter") // Economy, core confirmation
	if len(c.calls) != 1 || m.control == nil {
		t.Fatal("save bypassed core confirmation")
	}
	if _, e := os.Stat(m.prefsFile); !os.IsNotExist(e) {
		t.Fatal("core routing leaked into terminal preferences")
	}
	m = key(m, "enter")
	if len(c.calls) != 2 || c.confirms[1] != "proof" || !reflect.DeepEqual(c.calls[0], c.calls[1]) {
		t.Fatal("confirmed table changed")
	}
	c.fail = &UncertainError{Err: fmt.Errorf("lost")}
	m = key(m, "enter")
	m = key(m, "enter")
	before := len(c.calls)
	m = key(m, "enter")
	if len(c.calls) != before {
		t.Fatal("uncertain write retried")
	}
}

// The atomic writer already existed: readers must only see complete old or new documents.
func TestS33fAtomicReadersAndFailure(t *testing.T) {
	pf := filepath.Join(t.TempDir(), "private", "prefs.json")
	if e := updatePrefs(pf, func(r map[string]any) { r["legacy_key"] = "keep" }); e != nil {
		t.Fatal(e)
	}
	done := make(chan struct{})
	bad := make(chan error, 1)
	go func() {
		for {
			select {
			case <-done:
				return
			default:
			}
			b, e := os.ReadFile(pf)
			if e == nil {
				var raw map[string]any
				e = json.Unmarshal(b, &raw)
				if e == nil && raw["legacy_key"] != "keep" {
					e = fmt.Errorf("unrelated key lost")
				}
			}
			if e != nil {
				select {
				case bad <- e:
				default:
				}
				return
			}
		}
	}()
	for i := 0; i < 30; i++ {
		if e := updatePrefs(pf, func(r map[string]any) { r["payload"] = strings.Repeat("x", 8192) }); e != nil {
			t.Fatal(e)
		}
	}
	close(done)
	select {
	case e := <-bad:
		t.Fatal(e)
	default:
	}
	before, _ := os.ReadFile(pf)
	if e := updatePrefs(pf, func(r map[string]any) { r["bad"] = make(chan int) }); e == nil {
		t.Fatal("unserializable update accepted")
	}
	after, _ := os.ReadFile(pf)
	if string(before) != string(after) {
		t.Fatal("failed save changed original")
	}
	leftovers, _ := filepath.Glob(filepath.Join(filepath.Dir(pf), ".prefs-*"))
	if len(leftovers) > 0 {
		t.Fatalf("temp files left: %v", leftovers)
	}
}

func TestS33fQueuedCustomisationsKeepEveryChoice(t *testing.T) {
	m := s33fModel(t)
	m.settingsPage = "panes"
	n, first := m.Update(keyMsg("enter"))
	m = n.(Model) // remove Conversation, held in flight
	m.settingsCur = 1
	n, later := m.Update(keyMsg("enter"))
	m = n.(Model)
	m = settle(m, first)
	m = settle(m, later)
	raw := rawPrefs(t, m.prefsFile)
	if len(raw["panes"].([]any)) != 0 {
		t.Fatalf("queued pane edit lost: %v", raw["panes"])
	}
	m.settingsPage = "bird:builder"
	m.settingsCur = 0
	n, first = m.Update(keyMsg("enter"))
	m = n.(Model)
	m.settingsPage = "bird:verifier"
	m.settingsCur = 2
	n, later = m.Update(keyMsg("enter"))
	m = n.(Model)
	m = settle(m, first)
	m = settle(m, later)
	birds := rawPrefs(t, m.prefsFile)["role_birds"].(map[string]any)
	if birds["builder"] != "kea" || birds["verifier"] != "tui" {
		t.Fatalf("queued bird edit lost: %v", birds)
	}
}

func TestS33fAllCustomisationChoicesAffectRendering(t *testing.T) {
	m := s33fModel(t)
	m.view = "home"
	m.units = []Unit{{ID: "U", Title: "Work title", Kind: "child", Role: "builder", State: "running", Last: "unique activity", Started: time.Now().Add(-time.Minute)}}
	for _, column := range columnNames {
		n := s33fSet(t, m, "columns", []string{column})
		rows := strings.Join(n.unitRows(0, n.units[0], 150, true), "\n")
		switch column {
		case "kind":
			mustContain(t, column, rows, "child")
		case "state":
			mustContain(t, column, rows, "running")
		case "role":
			mustContain(t, column, rows, "builder")
		case "last":
			mustContain(t, column, rows, "unique activity")
		case "elapsed":
			mustContain(t, column, rows, "m")
		}
	}
	m = s33fSet(t, m, "role_birds", map[string]string{"orch": "kea", "builder": "tui"})
	mustContain(t, "role bird", m.badge(m.roleBird("builder"), "builder"), "Tūī")
	mustContain(t, "header bird", screen(m, 100, 30), "Kea")
	for _, terminal := range terminalApps {
		m = s33fSet(t, m, "terminal_app", terminal.name)
		if loadPrefs(m.prefsFile).TerminalApp != terminal.name {
			t.Fatal(terminal.name)
		}
	}
	for _, view := range []string{"home", "details", "cobit"} {
		m.view = view
		mustNotContain(t, view, screen(m, 100, 30), "gpt-6.1-sol", "Sonnet", "Opus")
	}
}

func TestS33fRuntimeSetupRoutingUsesCore(t *testing.T) {
	m := s33fModel(t)
	m.view = "setup"
	m.routing = coreRouting{}
	m.su.on = map[string]bool{"Claude": true, "Codex": true}
	m.su.prev = "home"
	c := &s33fRouter{Core: &stubCore{snap: Snapshot{}}}
	m.core = c
	n, cmd := m.finish("Recommended", profileRows("Recommended"))
	m = settle(n.(Model), cmd)
	if len(c.calls) != 1 || m.control == nil {
		t.Fatal("runtime setup routing did not use owner confirmation")
	}
	if _, e := os.Stat(m.prefsFile); !os.IsNotExist(e) {
		t.Fatal("unconfirmed routing wrote local preferences")
	}
	m = key(m, "enter")
	raw := rawPrefs(t, m.prefsFile)
	if _, ok := raw["routing_profile"]; ok {
		t.Fatal("runtime routing written by terminal")
	}
	if raw["setup_done"] != true {
		t.Fatal("personal setup not completed")
	}
}

func TestS33fFirstRunPersonalPreferences(t *testing.T) {
	m := s33fModel(t)
	m.view = "setup"
	m.su.step = 0
	m = send(m, tea.KeyPressMsg{Code: tea.KeyF5})
	if m.view != "settings" {
		t.Fatal("first run cannot choose mouse, density, colour and per-type viewer")
	}
	m = key(m, "esc")
	if m.view != "setup" || m.su.step != 0 {
		t.Fatal("personal settings lost setup position")
	}
}
func TestS33fNewRoutingCanBeConfigured(t *testing.T) {
	m := s33fModel(t)
	m.core = &s33fRouter{Core: &stubCore{}}
	m.haveCLI = func(string) bool { return true }
	m.exists = func(string) bool { return true }
	m.settingsCur = 9
	m = key(m, "enter")
	if m.view != "setup" {
		t.Fatal("an empty core routing record permanently blocks initial configuration")
	}
}

func TestS33fLimitsReadThroughCore(t *testing.T) {
	m := s33cModel(t, "reports", "reports-pending", false)
	m.prefsFile = filepath.Join(t.TempDir(), "prefs.json")
	m.view = "settings"
	m = m.reload()
	m.settingsPage = "limits"
	mustContain(t, "F5 live capacity", screen(m, 120, 40), "orchestrations: 1/4", "Bottleneck", "run slots")
}
