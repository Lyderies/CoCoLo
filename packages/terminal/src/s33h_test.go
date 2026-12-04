package main

import (
	"bufio"
	"encoding/json"
	"net"
	"reflect"
	"strings"
	"testing"
	"time"
)

// TERM-20 / S33H-UI: real snapshot/parser/view through an in-memory pipe, no sockets.
func s33hSnapshot(t *testing.T, settings map[string]any, methods *[]string) Snapshot {
	t.Helper()
	a, b := net.Pipe()
	c := newClient("", "", "1.0")
	c.conn, c.rd, c.timeout = a, bufio.NewReader(a), time.Second
	defer c.Close()
	defer b.Close()
	go func() {
		scanner := bufio.NewScanner(b)
		for scanner.Scan() {
			var req map[string]any
			_ = json.Unmarshal(scanner.Bytes(), &req)
			method, _ := req["method"].(string)
			*methods = append(*methods, method)
			result := map[string]any{}
			if method == "settings.get" {
				result = settings
			}
			out, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": req["id"], "result": result})
			if _, err := b.Write(append(out, '\n')); err != nil {
				return
			}
		}
	}()
	s, err := c.Snapshot(SnapOpts{Screen: "settings"})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestS33hReadOnlyCoreSettings(t *testing.T) {
	var captured map[string]any
	for _, c := range coreContract(t) {
		if c.Method == "settings.get" && c.Variant == "settings-populated" {
			captured = c.Result
		}
	}
	if captured == nil {
		t.Fatal("S33H-UI requires fresh settings.get capture from the S33h core")
	}
	var methods []string
	s := s33hSnapshot(t, captured, &methods)
	m := s33fModel(t)
	m = s33fSet(t, m, "density", "comfortable")
	m.settings = s.Settings
	m.settingsPage = "owner_ask"
	ask := screen(m, 80, 24)
	mustContain(t, "owner rules", ask, "install", "publish", "design choice", "Read only")
	if strings.Contains(ask, "Owner-ask rules: unknown") {
		t.Fatal("known rules were lost")
	}
	m.settingsPage = "budgets"
	view := screen(m, 80, 24)
	mustContain(t, "record budgets", view, "At most 3", "80%", "not available yet", "Read only")
	for _, page := range []string{"owner_ask", "budgets"} {
		m.settingsPage = page
		before := rawPrefs(t, m.prefsFile)
		m = key(m, "enter")
		if len(m.settingOptions()) != 0 || !reflect.DeepEqual(before, rawPrefs(t, m.prefsFile)) {
			t.Fatal("core settings became personal edits")
		}
	}
	for _, method := range methods {
		if strings.HasSuffix(method, ".set") || strings.HasPrefix(method, "goal.") {
			t.Fatalf("settings requested a writer or alternate record read: %s", method)
		}
	}
}

func TestS33hLongRulesScrollAt80x24(t *testing.T) {
	list := []any{}
	for _, kind := range []string{"install", "publish", "design_choice", "merge", "deploy", "release", "restart", "configure", "delete", "review", "approve", "backup", "restore", "pause", "resume", "upgrade", "archive", "create", "remove", "final_question"} {
		list = append(list, kind)
	}
	var methods []string
	s := s33hSnapshot(t, map[string]any{"settings": map[string]any{"owner_ask": list}}, &methods)
	m := s33fModel(t)
	m.settings, m.settingsPage = s.Settings, "owner_ask"
	m.w, m.h = 80, 24
	_ = screen(m, 80, 24)
	m = key(m, "end")
	mustContain(t, "last question", screen(m, 80, 24), "final question", "Esc back")
	last := screen(m, 80, 24)
	m = key(m, "up")
	if screen(m, 80, 24) == last {
		t.Fatal("End followed by Up must move back through the rules")
	}
	m = key(m, "home")
	mustContain(t, "first rule", screen(m, 80, 24), "Read only", "install")
}

func TestS33hUnknownEmptyAndMalformed(t *testing.T) {
	for _, tc := range []struct {
		name string
		raw  map[string]any
		ask  string
	}{
		{"unknown", map[string]any{"settings": map[string]any{"owner_ask": "unknown"}}, "unknown"},
		{"empty", map[string]any{"settings": map[string]any{"owner_ask": []any{}}}, "No question kinds"},
		{"bad", map[string]any{"settings": map[string]any{"owner_ask": []any{123, "install"}}}, "unknown"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var methods []string
			s := s33hSnapshot(t, tc.raw, &methods)
			m := s33fModel(t)
			m.settings = s.Settings
			m.settingsPage = "owner_ask"
			mustContain(t, "owner unknown", screen(m, 80, 24), tc.ask)
			m.settingsPage = "budgets"
			mustContain(t, "limits unknown", screen(m, 80, 24), "unknown", "Read only")
		})
	}
}

func TestS33hWriterKindsAndDroppedCount(t *testing.T) {
	var methods []string
	kinds := []any{"design-choice", "Install", "claude_login", "review.v2:ready", "7question", "sonnet", nil, "api_key", "sk-abcdefghijk", "/private/path", strings.Repeat("a", 24)}
	s := s33hSnapshot(t, map[string]any{"settings": map[string]any{"owner_ask": kinds, "owner_ask_dropped": 2, "goal_state": "running"}}, &methods)
	m := s33fModel(t)
	m.settings, m.settingsPage = s.Settings, "owner_ask"
	view := strings.Join(m.coreSettingLines(), "\n")
	mustContain(t, "writer kinds", view, "design-choice", "Install", "claude login", "review.v2:ready", "7question", "sonnet", "7 invalid entries omitted", "The goal may ask")
	mustNotContain(t, "invalid entries", view, "unknown", "api_key", "sk-abcdefghijk", "/private/path", strings.Repeat("a", 24))
	list := []any{}
	for i := 0; i < 40; i++ {
		list = append(list, "kind-"+strings.Repeat("x", i%30))
	}
	if got := parseCoreSettings(map[string]any{"owner_ask": list}); len(got.OwnerAsk) != 40 {
		t.Fatalf("writer's 40-kind list lost: %+v", got)
	}
}

func TestS33hFixedEngineReserveAndGoalState(t *testing.T) {
	for _, state := range []string{"running", "paused", "stopped", "done", "draft", "unknown"} {
		m := s33fModel(t)
		m.settings = &ScreenInfo{Policy: parseCoreSettings(map[string]any{"owner_ask": []any{"design-choice"}, "goal_state": state, "limits": map[string]any{"reserve_pct": float64(75)}})}
		m.settingsPage = "owner_ask"
		view := strings.Join(m.coreSettingLines(), "\n")
		if strings.Contains(view, "The goal may ask") != (state == "running") {
			t.Fatalf("ask wording for %s: %s", state, view)
		}
		m.settingsPage = "budgets"
		view = strings.Join(m.coreSettingLines(), "\n")
		mustContain(t, "effective reserve", view, "80%", "fixed in this version")
		mustNotContain(t, "ignored reserve", view, "75%")
	}
}

func TestS33hRound2CapturedSettings(t *testing.T) {
	seen := map[string]bool{}
	for _, c := range coreContract(t) {
		if c.Method != "settings.get" {
			continue
		}
		seen[c.Variant] = true
		var methods []string
		s := s33hSnapshot(t, c.Result, &methods)
		m := s33fModel(t)
		m.settings, m.settingsPage = s.Settings, "budgets"
		mustContain(t, c.Variant, strings.Join(m.coreSettingLines(), "\n"), "80%", "fixed in this version", "Health limit settings: not available yet")
		m.settingsPage = "owner_ask"
		view := strings.Join(m.coreSettingLines(), "\n")
		switch c.Variant {
		case "settings-populated", "settings-mixed":
			mustContain(t, c.Variant, view, "design-choice", "Install", "The goal may ask")
			mustNotContain(t, c.Variant, view, "unknown")
		case "settings-stopped", "settings-draft":
			mustContain(t, c.Variant, view, "Goal state:", "design-choice")
			mustNotContain(t, c.Variant, view, "The goal may ask")
		}
		if c.Variant == "settings-mixed" {
			mustContain(t, c.Variant, view, "3 invalid entries omitted")
		}
	}
	for _, variant := range []string{"settings-populated", "settings-mixed", "settings-stopped", "settings-draft"} {
		if !seen[variant] {
			t.Fatalf("missing current core capture: %s", variant)
		}
	}
}
