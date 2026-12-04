package main

import (
	"bufio"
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

// TERM-35.R2.MED1 and TERM-17.R2.CAPTURE: every reply uses an in-memory pipe.
func s33fR2Snapshot(t *testing.T, routing any, failure string) Snapshot {
	t.Helper()
	a, b := net.Pipe()
	c := newClient("", "", "1.0")
	c.conn, c.rd, c.timeout = a, bufio.NewReader(a), time.Second
	if failure == "stall" {
		c.timeout = 40 * time.Millisecond
	}
	defer c.Close()
	defer b.Close()
	go func() {
		rd := bufio.NewReader(b)
		for {
			line, err := rd.ReadBytes('\n')
			if err != nil {
				return
			}
			var req map[string]any
			_ = json.Unmarshal(line, &req)
			if req["method"] == "routing.get" && failure == "stall" {
				return
			}
			result := map[string]any{}
			switch req["method"] {
			case "routing.get":
				result["routing"] = routing
			case "settings.get":
				result["lines"] = []string{"Settings still readable"}
			}
			rep := map[string]any{"jsonrpc": "2.0", "id": req["id"], "result": result}
			if req["method"] == "routing.get" && failure != "" {
				delete(rep, "result")
				rep["error"] = map[string]any{"code": -32000, "message": "failed", "data": map[string]any{"code": failure}}
			}
			out, _ := json.Marshal(rep)
			if _, err = b.Write(append(out, '\n')); err != nil {
				return
			}
		}
	}()
	s, err := c.Snapshot(SnapOpts{Screen: "settings"})
	if err != nil {
		t.Fatalf("routing read lost the rest of F5: %v", err)
	}
	return s
}

func TestS33fR2SavedRoutingReadOnly(t *testing.T) {
	for _, raw := range []any{
		map[string]any{"profile": "Custom", "providers": []string{"PluginBird"}, "rows": []any{map[string]any{"task": "plugin task", "model": "plugin-model", "effort": "high", "fallback": "keep me"}}},
		map[string]any{"future_table": []any{"saved choice", "another row"}},
		[]any{"future shape", "saved choice"},
	} {
		m := s33fModel(t)
		c := &s33fRouter{Core: &stubCore{}}
		m.core = c
		m = m.apply(s33fR2Snapshot(t, raw, ""), nil)
		m = m.openRouting()
		all := screen(m, 180, 60)
		mustContain(t, "saved table retained", all, "CoCoLo could not show this routing table here; it is unchanged", "read-only")
		mustNotContain(t, "no blank replacement", all, "No saved core routing is available", "Choose providers")
		want, _ := json.Marshal(raw)
		for _, s := range []string{"enter", "space", "down", "enter"} {
			m = key(m, s)
		}
		if len(c.calls) != 0 || m.view == "setup" {
			t.Fatal("unsupported saved table became writable")
		}
		mustContain(t, "saved contents", screen(m, 180, 60), strings.TrimSpace(string(want)))
	}
}

func TestS33fR2RoutingCurrentModels(t *testing.T) {
	m := s33fModel(t)
	m.core = &s33fRouter{Core: &stubCore{}}
	m.caps = map[string][]string{"Claude": {"new-haiku", "new-sonnet", "new-opus"}, "Codex": {"new-luna", "new-sol"}}
	rows := profileRows("Recommended")
	for i := range rows {
		if rows[i].Task == "Review" {
			rows[i].Model = "top model there"
			continue
		}
		rows[i].Provider, rows[i].Model, rows[i].Effort, rows[i].Fallback = "Claude", "new-sonnet", "high", "wait"
		if rows[i].Task == "Security review" {
			rows[i].Model = "new-opus"
		}
	}
	raw := map[string]any{"profile": "Custom", "providers": []string{"Claude"}, "rows": rows}
	m = m.apply(s33fR2Snapshot(t, raw, ""), nil).openRouting()
	if m.view != "setup" {
		t.Fatal("current model list ignored")
	}
	m = m.enterStep(4)
	if !reflect.DeepEqual(rows, m.su.rows) {
		t.Fatal("saved custom models were discarded")
	}
	if validProviderModels(map[string][]string{"PluginBird": {"plugin-model"}}) == nil {
		t.Fatal("provider list is fixed")
	}
}

func TestS33fR2RoutingReadFailure(t *testing.T) {
	for _, failure := range []string{"timeout", "forbidden", "method_not_found"} {
		m := s33fModel(t)
		m.core = &s33fRouter{Core: &stubCore{}}
		m = m.apply(s33fR2Snapshot(t, nil, failure), nil)
		mustContain(t, "remaining settings", screen(m, 160, 40), "Settings still readable")
		m = m.openRouting()
		if m.view == "setup" {
			t.Fatal("unknown routing offered blank replacement")
		}
	}
}

// TERM-20.R2.MED2: load never rewrites damaged bytes; explicit UI choice repairs saves.
func TestS33fR2PrefsRecovery(t *testing.T) {
	for _, bad := range []string{`{"file_opener":`, `null`, `[]`, `{"setup_done":"broken"}`} {
		m := s33fModel(t)
		if err := os.WriteFile(m.prefsFile, []byte(bad), 0644); err != nil { // create parent first
			if err := os.MkdirAll(filepath.Dir(m.prefsFile), 0700); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(m.prefsFile, []byte(bad), 0644); err != nil {
				t.Fatal(err)
			}
		}
		p := loadPrefs(m.prefsFile)
		m.st.prefs = &p
		if needsSetup(m.prefsFile) {
			t.Error("damaged preferences reopen setup")
		}
		starter, ok := any(m).(interface{ offerPrefsRecovery() Model })
		if !ok {
			t.Fatal("missing owner recovery choice")
		}
		m = starter.offerPrefsRecovery()
		all := screen(m, 180, 40)
		mustContain(t, "plain recovery", all, "~/.config/cocolo/prefs.json", "Keep defaults now and save", "Open the file")
		mustNotContain(t, "no jargon", all, "JSON", "unmarshal", "unexpected end")
		bytes, _ := os.ReadFile(m.prefsFile)
		if string(bytes) != bad {
			t.Fatal("load destroyed damaged file")
		}
		// Opening is a built-in read-only view; it launches nothing and leaves recovery pending.
		m = key(m, "down")
		m = key(m, "enter")
		if m.view != "reader" {
			t.Fatal("open file choice did not show the file")
		}
		m = key(m, "esc")
		m = key(m, "up")
		m = key(m, "enter")
		files, _ := filepath.Glob(m.prefsFile + ".damaged-*")
		if len(files) != 1 {
			t.Fatalf("missing preserved damaged file: %v", files)
		}
		saved, _ := os.ReadFile(files[0])
		st, _ := os.Stat(files[0])
		if string(saved) != bad || st.Mode().Perm() != 0600 {
			t.Fatal("damaged copy lost bytes/private mode")
		}
		if needsSetup(m.prefsFile) {
			t.Fatal("recovery restarted setup")
		}
		m = s33fSet(t, m, "density", "compact")
		if loadPrefs(m.prefsFile).Density != "compact" {
			t.Fatal("save remains broken after recovery")
		}
	}
}

func TestS33fR2LoadAllowlist(t *testing.T) {
	m := s33fModel(t)
	_ = os.MkdirAll(filepath.Dir(m.prefsFile), 0700)
	_ = os.WriteFile(m.prefsFile, []byte(`{"panes":["Conversation"],"columns":["model","state","state"],"status_items":["unknown"],"terminal_app":"bad","density":"tiny","role_birds":{"builder":"kea","unknown":"kea"},"file_viewers":{"text":"bad","unknown":"builtin"}}`), 0600)
	p := loadPrefs(m.prefsFile)
	if !reflect.DeepEqual(p.Panes, paneNames) || !reflect.DeepEqual(p.Columns, []string{"state"}) || !reflect.DeepEqual(p.StatusItems, statusNames) || p.TerminalApp != "" || p.Density != "" || len(p.RoleBirds) != 1 || len(p.FileViewers) != 0 {
		t.Fatalf("unfiltered preferences: %+v", p)
	}
	for _, k := range []string{"role_birds", "file_viewers"} {
		old, next := map[string]string{"builder": "kea"}, map[string]string{"orch": "tui"}
		if k == "file_viewers" {
			old, next = map[string]string{"text": "builtin"}, map[string]string{"diff": "system"}
		}
		m = s33fSet(t, m, k, old)
		m = s33fSet(t, m, k, next)
		got := m.renderPrefs().RoleBirds
		if k == "file_viewers" {
			got = m.renderPrefs().FileViewers
		}
		if !reflect.DeepEqual(got, next) {
			t.Fatalf("%s cache merged deleted keys: %v", k, got)
		}
	}
}

func TestS33fR2SafeToasts(t *testing.T) {
	unsafe := "before\x1b]2;owned\x07after\nnext"
	if strings.ContainsAny(plainReason(fmt.Errorf("%s", unsafe)), "\x1b\x07\n") {
		t.Error("unsafe plain reason")
	}
	m := s33fModel(t)
	m.toast = unsafe
	for _, view := range []string{"home", "settings", "setup"} {
		m.view = view
		mustNotContain(t, "toast "+view, screen(m, 160, 40), "\x1b]2;owned", "\x07")
	}
}

func TestS33fR2HelpfulPickLists(t *testing.T) {
	m := s33fModel(t)
	m.exists = func(string) bool { return false }
	p := prefs{FileOpener: `open -a "Visual Studio Code"`}
	m.st.prefs = &p
	m.settingsPage = "terminal_app"
	all := screen(m, 220, 60)
	mustContain(t, "terminal guidance", all, "recommended", "nothing to install", "Not installed", "tabs and splits")
	m.settingsPage = "viewer:markdown"
	m = m.selectSavedSetting()
	if m.settingsCur != 0 {
		t.Fatal("setup viewer is not current F5 viewer")
	}
	all = screen(m, 220, 60)
	mustContain(t, "viewer guidance", all, "recommended", "Not installed", "inside CoCoLo", "current")
}

func TestS33fR2ThemeOnlyOnChange(t *testing.T) {
	data, err := os.ReadFile("model.go")
	if err != nil {
		t.Fatal(err)
	}
	render := strings.SplitN(strings.SplitN(string(data), "func (m Model) Render() string {", 2)[1], "\n}", 2)[0]
	if strings.Contains(render, "applyPersonal()") || strings.Contains(render, "NewTheme(") {
		t.Fatal("Render rebuilds theme each frame")
	}
}

func TestS33fR2CompleteCoreCapture(t *testing.T) {
	b, err := os.ReadFile("docs/s33f/round2-core-contract.json")
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Routing struct {
			Rows []RouteRow `json:"rows"`
		} `json:"routing"`
		Outcome string `json:"outcome"`
	}
	if json.Unmarshal(b, &doc) != nil || len(doc.Routing.Rows) != 9 || doc.Outcome != "saved" {
		t.Fatal("missing complete real core capture")
	}
	for _, row := range doc.Routing.Rows {
		if row.Fallback == "" || row.Effort == "" {
			t.Fatal("capture omitted fallback/effort")
		}
	}
}

// TERM-17.R2.CAPTURE: export exactly the complete routing.set wire request, never invoke a core/tool.
func TestS33fR2TerminalPayload(t *testing.T) {
	a, b := net.Pipe()
	c := newClient("", "", "1.0")
	c.conn, c.rd, c.timeout = a, bufio.NewReader(a), time.Second
	defer c.Close()
	defer b.Close()
	frames := make(chan map[string]any, 1)
	go func() {
		line, err := bufio.NewReader(b).ReadBytes('\n')
		if err != nil {
			return
		}
		var req map[string]any
		_ = json.Unmarshal(line, &req)
		frames <- req
		reply, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": req["id"], "result": map[string]any{"outcome": "saved"}})
		_, _ = b.Write(append(reply, '\n'))
	}()
	routing := Routing{Profile: "Custom", Providers: []string{"Claude", "Codex"}, Rows: profileRows("Recommended")}
	if _, err := c.RoutingSet(routing, ""); err != nil {
		t.Fatal(err)
	}
	req := <-frames
	if req["method"] != "routing.set" || len(req["params"].(map[string]any)["rows"].([]any)) != 9 {
		t.Fatal("incomplete terminal wire payload")
	}
	if path := os.Getenv("S33F_CAPTURE_PAYLOAD"); path != "" {
		data, err := json.MarshalIndent(req["params"], "", "  ")
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, append(data, '\n'), 0600); err != nil {
			t.Fatal(err)
		}
	}
}

func TestS33fR2RoutingDeadlineKeepsSettings(t *testing.T) {
	s := s33fR2Snapshot(t, nil, "stall")
	if s.Settings == nil || !s.Settings.Available {
		t.Fatal("routing timeout discarded settings")
	}
}

func TestS33fR2ReadonlyIgnoresSetupShortcut(t *testing.T) {
	m := s33fModel(t)
	m.core = &s33fRouter{Core: &stubCore{}}
	m = m.apply(s33fR2Snapshot(t, map[string]any{"future_table": "retained"}, ""), nil).openRouting()
	m = key(m, "a")
	if m.view == "setup" {
		t.Fatal("read-only saved routing opened a blank setup via shortcut")
	}
}

func TestS33fR2RecoveryCannotSaveBeforeChoice(t *testing.T) {
	m := s33fModel(t)
	_ = os.MkdirAll(filepath.Dir(m.prefsFile), 0700)
	original := `{"setup_done":"damaged but still an object"}`
	_ = os.WriteFile(m.prefsFile, []byte(original), 0600)
	p := loadPrefs(m.prefsFile)
	m.st.prefs = &p
	m = s33fSet(t, m, "density", "compact")
	b, _ := os.ReadFile(m.prefsFile)
	if string(b) != original {
		t.Fatal("saved over damaged preferences before recovery choice")
	}
}

func TestS33fR2NineRowUnsupportedModelsRetained(t *testing.T) {
	m := s33fModel(t)
	m.core = &s33fRouter{Core: &stubCore{}}
	rows := profileRows("Recommended")
	rows[0].Model = "future-custom-model"
	raw := map[string]any{"profile": "Custom", "providers": []string{"Claude", "Codex"}, "rows": rows}
	m = m.apply(s33fR2Snapshot(t, raw, ""), nil).openRouting()
	if m.view == "setup" {
		t.Fatal("unsupported nine-row table became an editable default")
	}
	all := ""
	for i := 0; i < 80; i++ {
		all += screen(m, 100, 24)
		m = key(m, "down")
	}
	mustContain(t, "unsupported saved model remains readable", all, "future-custom-model")
}

func TestS33fR2PluginTableAndProvenance(t *testing.T) {
	m := s33fModel(t)
	m.core = &s33fRouter{Core: &stubCore{}}
	p := prefs{ProviderModels: map[string][]string{"PluginBird": {"plugin-light", "plugin-strong"}}}
	m.st.prefs = &p
	rows := profileRows("Recommended")
	for i := range rows {
		rows[i].Provider, rows[i].Model, rows[i].Effort, rows[i].Fallback = "PluginBird", "plugin-strong", "high", "wait"
		if rows[i].Task == "Review" {
			rows[i].Provider, rows[i].Model = otherProvider, "top model there"
		}
	}
	raw := map[string]any{"profile": "Custom", "providers": []string{"PluginBird"}, "rows": rows, "set_by": "owner", "ts": float64(123)}
	m = m.apply(s33fR2Snapshot(t, raw, ""), nil).openRouting()
	if m.view != "setup" {
		t.Fatal("registered plugin/provenance rejected")
	}
	m = m.enterStep(4)
	if !reflect.DeepEqual(rows, m.su.rows) || !reflect.DeepEqual(m.providersOn(), []string{"PluginBird"}) {
		t.Fatal("plugin table changed on opening")
	}
}

func TestS33fR2PickReasonsAt80Columns(t *testing.T) {
	m := s33fModel(t)
	m.exists = func(string) bool { return false }
	m.settingsPage, m.settingsCur = "terminal_app", 1
	mustContain(t, "80-column terminal guidance", screen(m, 80, 24), "Not installed on this Mac.")
	m.settingsPage, m.settingsCur = "viewer:text", 0
	mustContain(t, "80-column viewer guidance", screen(m, 80, 24), "Not installed on this Mac.")
}

func TestS33fR2DamageDuringSessionRecovery(t *testing.T) {
	m := s33fModel(t)
	_ = os.MkdirAll(filepath.Dir(m.prefsFile), 0700)
	_ = os.WriteFile(m.prefsFile, []byte(`{"density":`), 0600)
	m = s33fSet(t, m, "density", "compact")
	if m.view != "prefs_recovery" {
		t.Fatal("damage during the session has no recovery choice")
	}
}
