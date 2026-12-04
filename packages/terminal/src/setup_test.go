package main

// TERM checks for step 8, first part: first-run setup (TERM-34 preferences, TERM-35 routing).

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	tea "charm.land/bubbletea/v2"
)

type fakeRouting struct {
	saved []Routing
	err   error
}

func (f *fakeRouting) SaveRouting(r Routing) error {
	if f.err != nil {
		return f.err
	}
	f.saved = append(f.saved, r)
	return nil
}

// skey adds the arrow keys the shared keyMsg helper lacks.
func skey(m Model, s string) Model {
	switch s {
	case "left":
		return send(m, tea.KeyPressMsg{Code: tea.KeyLeft})
	case "right":
		return send(m, tea.KeyPressMsg{Code: tea.KeyRight})
	case "f5":
		return send(m, tea.KeyPressMsg{Code: tea.KeyF5})
	}
	return key(m, s)
}

func keys(m Model, ks ...string) Model {
	for _, k := range ks {
		m = skey(m, k)
	}
	return m
}

func setupModel(t *testing.T) (Model, *fakeRouting, string) {
	t.Helper()
	m := sized(t, 130, 44)
	pf := filepath.Join(t.TempDir(), "cfg", "prefs.json")
	m.prefsFile = pf
	m.exists = func(p string) bool { return strings.Contains(p, "Visual Studio Code") }
	m.haveCLI = func(n string) bool { return n == "claude" || n == "codex" }
	fr := &fakeRouting{}
	m.routing = fr
	return m.openSetup(), fr, pf
}

func rawPrefs(t *testing.T, pf string) map[string]any {
	t.Helper()
	b, err := os.ReadFile(pf)
	if err != nil {
		t.Fatal(err)
	}
	var raw map[string]any
	if err := json.Unmarshal(b, &raw); err != nil {
		t.Fatal(err)
	}
	return raw
}

// TERM-34a: first run shows setup; terminal app is a pick-list with a recommendation and a plain reason.
func TestT5Term34a_FirstRunTerminalStep(t *testing.T) {
	pf := filepath.Join(t.TempDir(), "prefs.json")
	if !needsSetup(pf) {
		t.Fatal("no prefs file: first run, setup should be needed")
	}
	m, _, _ := setupModel(t)
	if m.view != "setup" {
		t.Fatalf("view %q", m.view)
	}
	all := screen(m, 130, 44)
	mustContain(t, "terminal step", all, "CoCoLo", "Set up", "Terminal app", "Terminal", "iTerm2", "Ghostty", "VS Code terminal",
		"recommended", "comes with every Mac", "◆ Tūī (orch)")
	mustNotContain(t, "terminal step", all, "$", "USD")
}

// TERM-34b: the chosen terminal app and file viewer are saved to prefs.json, other keys kept; the opener uses it.
func TestT5Term34b_ChoicesSaved(t *testing.T) {
	m, _, pf := setupModel(t)
	saveLastProject(pf, "/p/alpha")
	m = keys(m, "down", "enter") // iTerm2
	m = key(m, "enter")          // viewer: VS Code (recommended, installed)
	raw := rawPrefs(t, pf)
	if raw["terminal_app"] != "iTerm2" {
		t.Fatalf("terminal_app = %v", raw["terminal_app"])
	}
	if raw["file_opener"] != `open -a "Visual Studio Code"` {
		t.Fatalf("file_opener = %v", raw["file_opener"])
	}
	if raw["last_project"] != "/p/alpha" {
		t.Fatal("last_project lost")
	}
	name, args, _ := openerCommand(loadPrefs(pf), "darwin", func(string) bool { return false }, "/x/f.md")
	if name != "open" || strings.Join(args, "|") != "-a|Visual Studio Code|/x/f.md" {
		t.Fatalf("opener %s %v", name, args)
	}
}

// TERM-34c: the viewer recommendation follows what is installed; the system default is explicit; the built-in reader is not offered yet.
func TestT5Term34c_ViewerStep(t *testing.T) {
	m, _, pf := setupModel(t)
	m = key(m, "enter") // terminal: recommended
	all := screen(m, 130, 44)
	mustContain(t, "viewer", all, "File viewer", "VS Code", "System default", "Built-in reader", "later release", "recommended", "installed on this Mac")
	m = keys(m, "down", "enter") // System default
	if rawPrefs(t, pf)["file_opener"] != "open" {
		t.Fatalf("file_opener = %v", rawPrefs(t, pf)["file_opener"])
	}
	// without VS Code the recommendation moves to the system default
	m2, _, _ := setupModel(t)
	m2.exists = func(string) bool { return false }
	m2 = m2.openSetup()
	m2 = key(m2, "enter")
	mustContain(t, "viewer, no VS Code", screen(m2, 130, 44), "System default")
	if m2.su.cur != 1 {
		t.Fatalf("cursor %d, want system default recommended", m2.su.cur)
	}
	// the built-in reader cannot be chosen
	m3, _, _ := setupModel(t)
	m3 = keys(m3, "enter", "down", "down", "enter")
	if m3.su.step != 1 {
		t.Fatalf("step %d: built-in reader should not be selectable", m3.su.step)
	}
}

// TERM-34d: finishing marks setup done; later starts skip it; F5 reopens with the saved values.
func TestT5Term34d_DoneAndReopen(t *testing.T) {
	m, _, pf := setupModel(t)
	m = keys(m, "down", "down", "enter", "enter") // Ghostty, VS Code
	m = keys(m, "enter")                          // providers: keep detected
	m = keys(m, "enter")                          // profile: Recommended
	if m.view == "setup" {
		t.Fatalf("setup should be finished, step %d", m.su.step)
	}
	if rawPrefs(t, pf)["setup_done"] != true || needsSetup(pf) {
		t.Fatal("setup_done not saved")
	}
	m.view = "home"
	m = skey(key(m, "tab"), "a")
	if m.view != "setup" {
		t.Fatalf("F5 gave view %q", m.view)
	}
	if m.su.cur != 2 {
		t.Fatalf("cursor %d, want Ghostty (saved) preselected", m.su.cur)
	}
	m = key(m, "esc") // cancel keeps what was saved
	if m.view == "setup" || needsSetup(pf) {
		t.Fatal("Esc should leave setup and keep the saved choices")
	}
}

// TERM-35a: providers are detected from installed CLIs; Local says later release.
func TestT5Term35a_ProvidersStep(t *testing.T) {
	m, _, _ := setupModel(t)
	m.haveCLI = func(n string) bool { return n == "claude" }
	m = m.openSetup()
	m = keys(m, "enter", "enter") // terminal, viewer
	all := screen(m, 130, 44)
	mustContain(t, "providers", all, "Providers", "Claude", "on", "Codex", "not found", "Local", "later release")
	m = keys(m, "down", "space")
	if m.su.on["Codex"] {
		t.Fatal("Codex has no CLI and must stay off")
	}
	// at least one provider must stay on
	m = keys(m, "up", "space", "enter")
	if m.su.step != 2 {
		t.Fatalf("step %d: need at least one provider", m.su.step)
	}
	mustContain(t, "providers, none on", screen(m, 130, 44), "Turn on at least one")
}

func toProfileStep(m Model) Model { return keys(m, "enter", "enter", "enter") }

// TERM-35b: profile pick-list, Recommended first and default, plain reasons, no money.
func TestT5Term35b_ProfileStep(t *testing.T) {
	if got := strings.Join(routingProfiles(), ","); got != "Recommended,Economy,Max quality,Custom" {
		t.Fatalf("profiles %q", got)
	}
	m, _, _ := setupModel(t)
	m = toProfileStep(m)
	all := screen(m, 130, 44)
	mustContain(t, "profile", all, "Routing", "Recommended", "Economy", "Max quality", "Custom", "recommended",
		"Planning and risky work get the strongest model", "lighter models", "uses your usage windows fastest", "change any row")
	mustNotContain(t, "profile", all, "$", "USD", "per token", "price")
	if m.su.cur != 0 {
		t.Fatalf("default cursor %d, want Recommended", m.su.cur)
	}
}

// TERM-35c: profile content is the owner-approved draft, cell for cell (the cells that carry the profiles' differences).
func TestT5Term35c_ProfileContent(t *testing.T) {
	cell := func(name, task string) RouteRow {
		for _, r := range profileRows(name) {
			if r.Task == task {
				return r
			}
		}
		t.Fatalf("%s has no row %q", name, task)
		return RouteRow{}
	}
	for _, p := range routingProfiles()[:3] {
		if n := len(profileRows(p)); n != 9 {
			t.Fatalf("%s has %d rows, want 9", p, n)
		}
	}
	r := cell("Recommended", "Code with a clear spec")
	if r.Provider != "Codex" || r.Model != "gpt-6.1-sol (build mode)" || r.Effort != "medium" || r.Fallback != "Claude Sonnet high; Local: later release" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Recommended", "Security review"); r.Model != "Opus (reason stated)" || r.Effort != "high" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Economy", "Research"); r.Model != "Haiku" || r.Fallback != "Codex gpt-6-luna" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Economy", "Orchestrator routine turn"); r.Model != "Haiku" || r.Effort != "low" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Max quality", "Research"); r.Model != "Opus" || r.Effort != "medium" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Max quality", "Code with a clear spec"); r.Model != "gpt-6.1-sol" || r.Effort != "high" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Max quality", "Orchestrator planning"); r.Model != "Opus" || r.Fallback != "Sonnet high" {
		t.Fatalf("%+v", r)
	}
	if r := cell("Recommended", "Review"); r.Provider != "The other provider than the author" {
		t.Fatalf("%+v", r)
	}
	// RT-5 and RT-6 are "no": no profile lets a review be skipped or security get a cheaper route
	for _, p := range routingProfiles()[:3] {
		if r := cell(p, "Security review"); strings.Contains(r.Model, "Haiku") || strings.Contains(r.Model, "luna") {
			t.Fatalf("%s: security must stay strong-only: %+v", p, r)
		}
		if r := cell(p, "Review"); !strings.Contains(r.Provider, "other provider") {
			t.Fatalf("%s: review must be by another provider: %+v", p, r)
		}
	}
	if got := profileRows("Custom"); len(got) != 9 || got[0] != profileRows("Recommended")[0] {
		t.Fatal("Custom should start from Recommended")
	}
}

// TERM-35d: the details view shows the rows of the highlighted profile; models appear only here.
func TestT5Term35d_DetailsView(t *testing.T) {
	m, _, _ := setupModel(t)
	m = toProfileStep(m)
	mustNotContain(t, "list", screen(m, 130, 44), "gpt-6.1-sol", "Haiku")
	m = key(m, "?")
	all := screen(m, 130, 44)
	mustContain(t, "details", all, "Recommended", "Task", "Provider", "Model", "Effort", "Fallback at 80%", "Code with a clear spec",
		"gpt-6.1-sol", "Orchestrator planning", "Opus (reason stated)", "80%", "Esc")
	mustNotContain(t, "details", all, "$", "USD")
	m = key(m, "esc")
	if m.view != "setup" || m.su.step != 3 || m.su.details {
		t.Fatalf("Esc should close details only: view %q step %d", m.view, m.su.step)
	}
	m = keys(m, "down", "?")
	mustContain(t, "economy details", screen(m, 130, 44), "Economy", "gpt-6-luna")
}

// TERM-35e: choosing a profile saves it through the RoutingStore and to prefs.
func TestT5Term35e_ProfileSaved(t *testing.T) {
	m, fr, pf := setupModel(t)
	m = toProfileStep(m)
	m = keys(m, "down", "enter") // Economy
	if len(fr.saved) != 1 {
		t.Fatalf("saved %d times", len(fr.saved))
	}
	r := fr.saved[0]
	if r.Profile != "Economy" || strings.Join(r.Providers, ",") != "Claude,Codex" || len(r.Rows) != 9 || r.Rows[0] != profileRows("Economy")[0] {
		t.Fatalf("%+v", r)
	}
	if rawPrefs(t, pf)["routing_profile"] != "Economy" {
		t.Fatalf("routing_profile = %v", rawPrefs(t, pf)["routing_profile"])
	}
	if m.view == "setup" {
		t.Fatal("setup should be finished")
	}
	mustContain(t, "toast", screen(m, 130, 44), "Setup saved")
}

// TERM-35f: Custom edits any cell, limited to the providers that are on.
func TestT5Term35f_Custom(t *testing.T) {
	m, fr, _ := setupModel(t)
	m = toProfileStep(m)
	m = keys(m, "down", "down", "down", "enter") // Custom
	if m.su.step != 4 {
		t.Fatalf("step %d, want the custom table", m.su.step)
	}
	all := screen(m, 130, 44)
	mustContain(t, "custom", all, "Custom", "Code with a clear spec", "Orchestrator planning", "gpt-6.1-sol", "space")
	// row 0, column Provider: cycle (Codex -> Claude), then Model follows to a Claude model
	m = keys(m, "space")
	if got := m.su.rows[0].Provider; got != "Claude" {
		t.Fatalf("provider %q", got)
	}
	// model cell: only Claude models now
	m = keys(m, "right", "space")
	if got := m.su.rows[0].Model; got != "Sonnet" && got != "Opus" && got != "Haiku" {
		t.Fatalf("model %q is not a Claude model", got)
	}
	// effort cell
	m = keys(m, "right", "space")
	if m.su.rows[0].Effort == "medium" {
		t.Fatal("effort did not change")
	}
	// fallback cell is editable too
	before := m.su.rows[0].Fallback
	m = keys(m, "right", "space")
	if m.su.rows[0].Fallback == before {
		t.Fatal("fallback did not change")
	}
	// another row
	m = keys(m, "down", "left", "left", "left", "space")
	if m.su.rows[1].Provider == profileRows("Recommended")[1].Provider {
		t.Fatal("row 1 provider did not change")
	}
	m = key(m, "enter")
	if len(fr.saved) != 1 || fr.saved[0].Profile != "Custom" || fr.saved[0].Rows[0].Provider != "Claude" {
		t.Fatalf("%+v", fr.saved)
	}
	// with Codex off, no cell cycles to Codex
	m2, fr2, _ := setupModel(t)
	m2.haveCLI = func(n string) bool { return n == "claude" }
	m2 = m2.openSetup()
	m2 = toProfileStep(m2)
	m2 = keys(m2, "down", "down", "down", "enter")
	for i := 0; i < 6; i++ {
		m2 = keys(m2, "space")
	}
	m2 = key(m2, "enter")
	for _, r := range fr2.saved[0].Rows {
		if r.Provider == "Codex" || strings.Contains(r.Model, "gpt") {
			t.Fatalf("Codex is off but row uses it: %+v", r)
		}
	}
}

// TERM-35g: when the core cannot take routing, the choice is still saved here and the person gets a plain notice.
func TestT5Term35g_StoreUnavailable(t *testing.T) {
	m, fr, pf := setupModel(t)
	fr.err = &CoreError{Code: "method_not_found", Text: "x"}
	m = toProfileStep(m)
	m = key(m, "enter")
	if rawPrefs(t, pf)["routing_profile"] != "Recommended" || rawPrefs(t, pf)["setup_done"] != true {
		t.Fatal("choice must still be saved locally")
	}
	mustContain(t, "notice", screen(m, 130, 44), "the core does not offer this yet", "saved on this computer")
	// a plain failure too
	m2, fr2, _ := setupModel(t)
	fr2.err = errors.New("connection refused")
	m2 = toProfileStep(m2)
	m2 = key(m2, "enter")
	mustContain(t, "notice 2", screen(m2, 130, 44), "the core is not running or its socket cannot be reached")
}

// TERM-35h: Esc steps back one step, keeps the earlier choice; mouse click chooses a row.
func TestT5Term35h_BackAndMouse(t *testing.T) {
	m, _, _ := setupModel(t)
	m = keys(m, "down", "enter")
	if m.su.step != 1 {
		t.Fatalf("step %d", m.su.step)
	}
	m = key(m, "esc")
	if m.su.step != 0 || m.su.cur != 1 {
		t.Fatalf("step %d cursor %d: Esc goes back and keeps the pick", m.su.step, m.su.cur)
	}
	// click: first click selects a row, second confirms it
	lines := m.plainLines()
	y := -1
	for i, l := range lines {
		if strings.Contains(l, "Ghostty") {
			y = i
		}
	}
	n, _ := m.click(10, y)
	m = n.(Model)
	if m.su.cur != 2 {
		t.Fatalf("cursor %d after click", m.su.cur)
	}
	n, _ = m.click(10, y) // r4: setup moves on once the save has finished, so run it
	if nm := n.(Model); settle(nm, nm.drain()).su.step != 1 {
		t.Fatal("second click should confirm")
	}
}

// TERM-35i: the setup screen fits narrow terminals (80x24) with the keys visible.
func TestT5Term35i_Fits(t *testing.T) {
	m, _, _ := setupModel(t)
	m.w, m.h = 80, 24
	for step := 0; step < 3; step++ {
		all := screen(m, 80, 24)
		if n := len(strings.Split(all, "\n")); n != 24 {
			t.Fatalf("step %d: %d lines", step, n)
		}
		mustContain(t, "keys", all, "Enter", "Esc")
		m = key(m, "enter")
	}
}
