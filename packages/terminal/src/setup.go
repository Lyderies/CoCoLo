package main

// First-run setup (TERM-34 preferences, TERM-35 routing). Steps: 0 terminal app, 1 file viewer,
// 2 providers, 3 routing profile (? shows the details), 4 custom routing table (only for Custom).
// Models and efforts are chosen only here, never in a pop-up. No money values anywhere.

import (
	"fmt"
	"os/exec"
	"runtime"
	"sort"
	"strings"

	tea "charm.land/bubbletea/v2"
	"charm.land/lipgloss/v2"
)

// RouteRow is one task kind in a routing profile.
type RouteRow struct {
	Task     string `json:"task"`
	Provider string `json:"provider"`
	Model    string `json:"model"`
	Effort   string `json:"effort"`
	Fallback string `json:"fallback"`
}

// Routing is what the person chose in setup: which providers are on, which profile, and the rows.
type Routing struct {
	Profile   string
	Providers []string
	Rows      []RouteRow
}

// RoutingStore is the legacy injectable setup-draft adapter. Runtime setup and F5 use RoutingCore.
type RoutingStore interface{ SaveRouting(Routing) error }

// coreRouting marks runtime setup; finish uses the connected owner-scoped core API.
type coreRouting struct{}

func (coreRouting) SaveRouting(Routing) error {
	return &CoreError{Code: "method_not_found", Text: "routing.set"}
}

type setupState struct {
	step, cur int
	on        map[string]bool
	rows      []RouteRow
	details   bool
	touched   bool   // the owner changed a provider: a late probe result must not undo it
	saving    bool   // a save is running off the UI loop
	saveOp    int    // the newest step save; only its completion clears saving
	row, col  int    // custom table cursor
	msg       string // one plain line under the list
	prev      string // view to return to
}

// ---- profiles (owner-approved: DRAFT-0.4.0-routing-profiles.md) ----

var profileNames = []string{"Recommended", "Economy", "Max quality", "Custom"}

func routingProfiles() []string { return append([]string(nil), profileNames...) }

var profileWhy = map[string]string{
	"Recommended": "Planning and risky work get the strongest model; routine work gets a lighter one.",
	"Economy":     "Uses lighter models where that is safe; less thorough on hard problems.",
	"Max quality": "Strongest model on every task; uses your usage windows fastest.",
	"Custom":      "Start from Recommended and change any row yourself.",
}

const (
	pCodex, pClaude = "Codex", "Claude"
	otherProvider   = "The other provider than the author"
)

func r(task, prov, model, effort, fb string) RouteRow { return RouteRow{task, prov, model, effort, fb} }

var recommendedRows = []RouteRow{
	r("Code with a clear spec", pCodex, "gpt-6.1-sol (build mode)", "medium", "Claude Sonnet high; Local: later release"),
	r("Mechanical", "Codex or Claude", "gpt-6-luna or Haiku", "low", "the other of the two; Local: later release"),
	r("Research", pClaude, "Sonnet", "medium", "Codex gpt-6.1-sol medium"),
	r("Review", otherProvider, "Sonnet or gpt-6.1-sol", "medium", "any third provider; else wait"),
	r("Planning / design", pClaude, "Sonnet", "high", "Codex gpt-6.1-sol high"),
	r("Unknown-cause or recurring bug", pClaude, "Opus (reason stated)", "high", "Codex gpt-6.1-sol high"),
	r("Security review", pClaude, "Opus (reason stated)", "high", "Codex gpt-6.1-sol high, by another provider than the author"),
	r("Orchestrator routine turn", pClaude, "Sonnet", "medium", "Codex gpt-6.1-sol medium"),
	r("Orchestrator planning", pClaude, "Opus (reason stated)", "high", "Sonnet high"),
}

var economyRows = []RouteRow{
	r("Code with a clear spec", pCodex, "gpt-6-luna", "medium", "Claude Sonnet medium"),
	r("Mechanical", "Codex or Claude", "gpt-6-luna or Haiku", "low", "the other; Local: later release"),
	r("Research", pClaude, "Haiku", "medium", "Codex gpt-6-luna"),
	r("Review", otherProvider, "Haiku or gpt-6-luna", "medium", "wait"),
	r("Planning / design", pClaude, "Sonnet", "medium", "Codex gpt-6.1-sol medium"),
	r("Unknown-cause or recurring bug", pClaude, "Sonnet", "high, then Opus once if it fails", "Codex gpt-6.1-sol high"),
	r("Security review", pClaude, "Opus (reason stated)", "medium", "Codex gpt-6.1-sol high"),
	r("Orchestrator routine turn", pClaude, "Haiku", "low", "Codex gpt-6-luna"),
	r("Orchestrator planning", pClaude, "Sonnet", "high", "Codex gpt-6.1-sol high"),
}

var maxRows = []RouteRow{
	r("Code with a clear spec", pCodex, "gpt-6.1-sol", "high", "Claude Sonnet high"),
	r("Mechanical", "Claude or Codex", "Sonnet or gpt-6.1-sol", "medium", "the other"),
	r("Research", pClaude, "Opus", "medium", "Codex gpt-6.1-sol high"),
	r("Review", otherProvider, "top model there", "high", "wait"),
	r("Planning / design", pClaude, "Opus", "high", "Codex gpt-6.1-sol high"),
	r("Unknown-cause or recurring bug", pClaude, "Opus", "high", "Codex gpt-6.1-sol high"),
	r("Security review", pClaude, "Opus", "high", "Codex gpt-6.1-sol high"),
	r("Orchestrator routine turn", pClaude, "Sonnet", "high", "Codex gpt-6.1-sol medium"),
	r("Orchestrator planning", pClaude, "Opus", "high", "Sonnet high"),
}

// profileRows returns a copy of the rows of a profile; Custom starts from Recommended.
func profileRows(name string) []RouteRow {
	src := recommendedRows
	switch name {
	case "Economy":
		src = economyRows
	case "Max quality":
		src = maxRows
	}
	return append([]RouteRow(nil), src...)
}

var (
	efforts      = []string{"low", "medium", "high"}
	providerList = []string{"Claude", "Codex", "Local"} // Local: later release
	// modelsOf is the built-in model list for this release. CoCoLo does not yet ask a provider which
	// models an account has; "provider_models" in the settings file replaces this list.
	modelsOf = map[string][]string{"Claude": {"Haiku", "Sonnet", "Opus"}, "Codex": {"gpt-6-luna", "gpt-6.1-sol"}}
)

// capsNow is the models each provider offers here: injected (tests), the settings file's
// provider_models, else the built-in list. Lists run from lightest to strongest.
func (m Model) capsNow() map[string][]string {
	if m.caps != nil {
		return m.caps
	}
	if pm := validProviderModels(m.renderPrefs().ProviderModels); pm != nil {
		return pm
	}
	return modelsOf
}

// validProviderModels accepts pluggable provider names with
// at least one plain model name each; anything else is ignored (nil).
func validProviderModels(in map[string][]string) map[string][]string {
	if len(in) == 0 {
		return nil
	}
	out := map[string][]string{}
	for p, list := range in {
		if p == "" || len(p) > 60 || strings.Contains(p, " or ") || stripControl(p) != p || len(list) == 0 {
			return nil
		}
		for _, mdl := range list {
			if mdl == "" || len(mdl) > 40 || strings.ContainsAny(mdl, "() \n\t") {
				return nil
			}
		}
		out[p] = append([]string(nil), list...)
	}
	for _, p := range []string{"Claude", "Codex"} {
		if _, ok := out[p]; !ok {
			out[p] = modelsOf[p]
		}
	}
	return out
}

func modelBase(part string) string { return strings.TrimSpace(strings.SplitN(part, " (", 2)[0]) }

func inCaps(caps map[string][]string, prov, model string) bool {
	for _, x := range caps[prov] {
		if x == model {
			return true
		}
	}
	return false
}

// providerOf names the provider a model belongs to: the one whose list has it, else by its name.
func providerOf(caps map[string][]string, part string) string {
	b := modelBase(part)
	providers := map[string]bool{}
	for p := range caps {
		providers[p] = true
	}
	for _, p := range sortedProviders(providers) {
		if inCaps(caps, p, b) {
			return p
		}
	}
	return providerOfModel(b)
}

func providerOfModel(s string) string {
	switch {
	case strings.HasPrefix(s, "gpt"):
		return "Codex"
	case strings.HasPrefix(s, "Haiku"), strings.HasPrefix(s, "Sonnet"), strings.HasPrefix(s, "Opus"):
		return "Claude"
	}
	return ""
}

// defaultModel is a provider's middle model (its second lightest); strongest is its last.
func defaultModel(caps map[string][]string, p string) string {
	l := caps[p]
	if len(l) == 0 {
		return ""
	}
	return l[min(1, len(l)-1)]
}

func strongest(caps map[string][]string, p string) string {
	l := caps[p]
	if len(l) == 0 {
		return ""
	}
	return l[len(l)-1]
}

// isFixedRow: Review and Security review keep their rules; only their effort can change.
func isFixedRow(r RouteRow) bool { return r.Task == "Review" || r.Task == "Security review" }

// fitRow makes a row use only providers that are on and models they offer (Custom must be limited
// to what the person has).
func fitRow(row RouteRow, on map[string]bool, caps map[string][]string) RouteRow {
	other := row.Provider == otherProvider
	var provs []string
	for _, p := range strings.Split(row.Provider, " or ") {
		if on[p] {
			provs = append(provs, p)
		}
	}
	switch {
	case other:
		// kept: the review rule is "the other provider"
	case len(provs) == 0:
		p := firstOn(on)
		row.Provider, row.Model = p, defaultModel(caps, p)
		if row.Task == "Security review" {
			row.Model = strongest(caps, p)
		}
	case len(provs) < len(strings.Split(row.Provider, " or ")):
		row.Provider = provs[0]
	}
	var keep []string
	for _, mdl := range strings.Split(row.Model, " or ") {
		pm := providerOf(caps, mdl)
		switch {
		case pm == "":
			keep = append(keep, mdl) // a rule in words ("top model there")
		case !on[pm] || !inCaps(caps, pm, modelBase(mdl)):
		case other || pm == row.Provider || strings.Contains(row.Provider, " or "):
			keep = append(keep, mdl)
		}
	}
	if len(keep) == 0 {
		p := firstOn(on)
		if on[row.Provider] {
			p = row.Provider
		}
		keep = []string{defaultModel(caps, p)}
		if row.Task == "Security review" {
			keep = []string{strongest(caps, p)}
		}
	}
	row.Model = strings.Join(keep, " or ")
	for p := range caps {
		if !on[p] && strings.Contains(row.Fallback, p) {
			row.Fallback = "wait"
		}
	}
	for _, w := range strings.Fields(row.Fallback) {
		w = strings.Trim(w, ",;")
		if p := providerOfModel(w); p != "" && (!on[p] || !inCaps(caps, p, w)) {
			row.Fallback = "wait" // it names a model of a provider that is off, or one it does not offer here
		}
	}
	return row
}

func firstOn(on map[string]bool) string {
	for _, p := range sortedProviders(on) {
		if on[p] {
			return p
		}
	}
	return "Claude"
}

// reviewRules are the Review row's models written as rules rather than names.
var reviewRules = map[string]bool{"top model there": true, "wait (needs a second provider)": true}

// validateRows checks a routing table before it is used or saved: the nine task rows in order;
// Review done by the other provider than the author and Security review by the strongest model of
// one provider, neither with a fallback of the person's choosing; every other row on Claude and/or
// Codex with models those providers offer here, a known effort, and a fallback that is "wait", a
// profile's own, or one of the offered choices. The reason is plain.
func validateRows(rows []RouteRow, caps map[string][]string) error {
	want := profileRows("Recommended")
	if len(rows) != len(want) {
		return fmt.Errorf("it has %d rows, not %d", len(rows), len(want))
	}
	presetFallback := func(i int, fb string) bool {
		for _, name := range profileNames[:3] {
			if profileRows(name)[i].Fallback == fb {
				return true
			}
		}
		return fb == "wait"
	}
	for i, r := range rows {
		if r.Task != want[i].Task {
			return fmt.Errorf("row %d is %q, not %q", i+1, r.Task, want[i].Task)
		}
		effort := strings.Trim(strings.Fields(r.Effort + " x")[0], ",")
		okEffort := false
		for _, e := range efforts {
			okEffort = okEffort || e == effort
		}
		if !okEffort {
			return fmt.Errorf("%s has an unknown effort %q", r.Task, r.Effort)
		}
		switch r.Task {
		case "Review":
			if r.Provider != otherProvider {
				return fmt.Errorf("Review must be done by the other provider than the author")
			}
			for _, part := range strings.Split(r.Model, " or ") {
				pm := providerOf(caps, part)
				if !reviewRules[part] && (pm == "" || !inCaps(caps, pm, modelBase(part))) {
					return fmt.Errorf("Review uses %q, which no provider offers here", part)
				}
			}
			if !presetFallback(i, r.Fallback) {
				return fmt.Errorf("Review keeps its own fallback")
			}
			continue
		case "Security review":
			if len(caps[r.Provider]) == 0 || modelBase(r.Model) != strongest(caps, r.Provider) {
				return fmt.Errorf("Security review must use the strongest model of one provider")
			}
			if !presetFallback(i, r.Fallback) {
				return fmt.Errorf("Security review keeps its own fallback")
			}
			continue
		}
		for _, provider := range strings.Split(r.Provider, " or ") {
			if len(caps[provider]) == 0 {
				return fmt.Errorf("%s uses an unknown provider %q", r.Task, provider)
			}
		}
		for _, part := range strings.Split(r.Model, " or ") {
			pm := providerOf(caps, part)
			if pm == "" || !inCaps(caps, pm, modelBase(part)) || !strings.Contains(r.Provider, pm) {
				return fmt.Errorf("%s uses %q, which %s does not offer here", r.Task, part, r.Provider)
			}
		}
		if presetFallback(i, r.Fallback) {
			continue
		}
		f := strings.Fields(r.Fallback)
		if len(f) != 3 || len(caps[f[0]]) == 0 || !inCaps(caps, f[0], f[1]) || (f[2] != "low" && f[2] != "medium" && f[2] != "high") {
			return fmt.Errorf("%s has a fallback CoCoLo cannot use: %q", r.Task, r.Fallback)
		}
	}
	return nil
}

// ---- prefs ----

func needsSetup(path string) bool {
	p := loadPrefs(path)
	// A recovery choice takes precedence over setup; deferring is distinct from completing it.
	return path != "" && !p.SetupDone && !p.damaged && !p.SetupDeferred
}

func cliOnPath(name string) bool { _, err := exec.LookPath(name); return err == nil }

// appThere and cliThere answer from the probe results (filled by a command, never on the UI
// goroutine); until they arrive nothing counts as installed. Tests inject exists / haveCLI.
func (m Model) appThere(p string) bool {
	if m.exists != nil {
		return m.exists(p)
	}
	return m.st != nil && m.st.probes["app:"+p]
}

func (m Model) cliThere(name string) bool {
	if m.haveCLI != nil {
		return m.haveCLI(name)
	}
	return m.st != nil && m.st.probes["cli:"+name]
}

// terminalApps are the terminals setup offers (TERM-34); each is one the launcher opens windows in
// (windowTerminals). The VS Code terminal uses macOS Terminal until S33d and says so.
var terminalApps = []struct{ name, label, bundle, why string }{
	{"Terminal", "Terminal (macOS)", "", "It comes with every Mac, nothing to install."},
	{"iTerm2", "iTerm2", itermBundle, "A popular Mac terminal with tabs and splits."},
	{"Ghostty", "Ghostty", ghosttyBundle, "A fast, modern terminal."},
	{"VS Code terminal", "VS Code terminal", "", "Opens commands inside the VS Code window you already use. " + vscodeTerminalNote},
}

type viewerOpt struct{ name, why, opener string }

func (m Model) viewers() []viewerOpt {
	sys := "open"
	if runtime.GOOS != "darwin" {
		sys = "xdg-open"
	}
	code := `open -a "Visual Studio Code"`
	if runtime.GOOS != "darwin" {
		code = "code"
	}
	return []viewerOpt{
		{"VS Code", "", code},
		{"System default", "Opens each file with the app your Mac already uses for it.", sys},
		{"Built-in reader", "A reader inside CoCoLo; later release.", ""},
	}
}

func (m Model) viewerRecommended() int {
	if m.appThere(vscodeApps[0]) {
		return 0
	}
	return 1
}

// ---- flow ----

func (m Model) openSetup() Model {
	if m.view != "setup" {
		m.su.prev = m.view
	}
	m.su.touched, m.su.saving = false, false
	m = m.initProviders()
	if m.exists == nil || m.haveCLI == nil {
		m.queue(m.probeCmd())
	}
	m.view = "setup"
	return m.enterStep(0)
}

// initProviders sets which providers start on: the ones saved in setup, when installed. A provider
// the owner turned off stays off even when the one they kept is gone; with nothing saved, every
// installed provider starts on.
func (m Model) initProviders() Model {
	m.su.on = map[string]bool{}
	saved := map[string]bool{}
	for _, p := range m.prefsNow().RoutingProviders {
		saved[p] = true
	}
	for _, p := range m.setupProviders() {
		if p == "Local" {
			continue
		}
		m.su.on[p] = m.cliThere(strings.ToLower(p)) && (len(saved) == 0 || saved[p]) && (m.chosen == nil || m.chosen[p])
	}
	return m
}

func (m Model) enterStep(n int) Model {
	p := m.prefsNow()
	m.su.step, m.su.cur, m.su.details, m.su.msg = n, 0, false, ""
	switch n {
	case 0:
		for i, t := range terminalApps {
			if t.name == p.TerminalApp {
				m.su.cur = i
			}
		}
	case 1:
		m.su.cur = m.viewerRecommended()
		for i, v := range m.viewers() {
			if v.opener != "" && v.opener == p.FileOpener {
				m.su.cur = i
			}
		}
	case 3:
		for i, name := range profileNames {
			if name == p.RoutingProfile {
				m.su.cur = i
			}
		}
	case 4:
		caps := m.capsNow()
		rows := profileRows("Custom")
		if m.routingEditing && m.coreRoutingChoice != nil {
			rows = append([]RouteRow(nil), m.coreRoutingChoice.Rows...)
		}
		if !m.routingEditing && p.RoutingProfile == "Custom" && len(p.RoutingCustom) > 0 {
			if err := validateRows(p.RoutingCustom, caps); err != nil {
				m.su.msg = "Your saved custom table could not be used (" + err.Error() + "), so it starts from Recommended again."
			} else {
				rows = append([]RouteRow(nil), p.RoutingCustom...)
			}
		}
		for i := range rows {
			rows[i] = fitRow(rows[i], m.su.on, caps)
		}
		m.su.rows, m.su.row, m.su.col = rows, 0, 0
	}
	return m
}

// firstRunPending: a clean account whose engine setup has not run yet (personal preferences come first, ONE-1).
func (m Model) firstRunPending() bool {
	return m.fl != nil && m.fl.firstRun && m.project == nil && m.core == nil && m.eng == nil
}

// openFirstRouting is the routing step of the first run: the core is connected, so the providers (only those setup returned)
// and the profile are asked now and saved by the core; the finished step leaves for Home.
func (m Model) openFirstRouting() Model {
	m.routingEditing = false
	m.su.prev = "home"
	m = m.initProviders()
	if m.exists == nil || m.haveCLI == nil {
		m.queue(m.probeCmd())
	}
	m.view = "setup"
	return m.enterStep(2)
}

func (m Model) leaveSetup() Model {
	if m.firstRunPending() { // back to the first run's start screen, never to the wizard
		m.routingEditing = false
		m.view = "gate"
		return m
	}
	m.routingEditing = false
	m.view = m.su.prev
	if m.project == nil && m.wizard != nil {
		m.view = "install"
		m.installCur = 2
		return m
	}
	if m.view == "" || m.view == "setup" {
		m.view = "home"
		if m.project == nil {
			m.view = "picker"
		}
	}
	return m
}

func (m Model) providersOn() []string {
	var out []string
	for _, p := range sortedProviders(m.su.on) {
		if m.su.on[p] {
			out = append(out, p)
		}
	}
	return out
}

func (m Model) stepLen() int {
	switch m.su.step {
	case 0:
		return len(terminalApps)
	case 1:
		return len(m.viewers())
	case 2:
		return len(m.setupProviders())
	}
	return len(profileNames)
}

func isSpace(s string) bool { return s == " " || s == "space" }

func (m Model) setupKey(s string) (tea.Model, tea.Cmd) {
	su := &m.su
	if su.step == 4 {
		return m.customKey(s)
	}
	n := m.stepLen()
	switch {
	case s == "up" || s == "k":
		su.cur = (su.cur + n - 1) % n
		su.msg = ""
	case s == "down" || s == "j":
		su.cur = (su.cur + 1) % n
		su.msg = ""
	case s == "?" && su.step == 3:
		su.details = !su.details
	case isSpace(s) && su.step == 2:
		p := m.setupProviders()[su.cur]
		if m.chosen != nil && !m.chosen[p] {
			su.msg = p + " was not chosen in setup, so routing does not offer it."
		} else if p == "Local" || !m.cliThere(strings.ToLower(p)) {
			su.msg = p + " cannot be turned on here yet."
		} else {
			su.on = copyOn(su.on)
			su.on[p], su.touched = !su.on[p], true
			su.msg = ""
		}
	case s == "enter":
		return m.setupConfirm()
	case s == "esc":
		switch {
		case su.details:
			su.details = false
		case su.step == 0:
			return m.leaveSetup(), nil
		default:
			return m.enterStep(su.step - 1), nil
		}
	}
	return m, nil
}

// afterSave runs when the save of a setup step has finished: only then does setup move to the next
// step. If the save failed, setup stays on the step and says why. If the person has left the step
// meanwhile, a failure is still shown (as a toast).
func (m Model) afterSave(op, step int, err error) Model {
	mine := m.su.saving && m.su.saveOp == op
	if mine {
		m.su.saving = false // this save's hold ends wherever setup is now
		if m.su.msg == "Saving..." {
			m.su.msg = ""
		}
	}
	if !mine || m.view != "setup" || m.su.step != step {
		return toastSaveErr(m, err)
	}
	if err != nil {
		m.su.msg = "Could not save your choice: " + plainReason(err)
		return m
	}
	if step == 1 && m.firstRunPending() { // ONE-1: personal preferences done; the engine's setup runs before providers/routing
		m.view = "gate"
		return m
	}
	return m.enterStep(step + 1)
}

func copyOn(in map[string]bool) map[string]bool {
	out := map[string]bool{}
	for k, v := range in {
		out[k] = v
	}
	return out
}

func (m Model) setupConfirm() (tea.Model, tea.Cmd) {
	su := &m.su
	if su.saving {
		return m, nil
	}
	switch su.step {
	case 0:
		name, step := terminalApps[su.cur].name, su.step
		su.saving, su.msg = true, "Saving..."
		su.saveOp++
		op := su.saveOp
		return m.savePrefs(func(r map[string]any) { r["terminal_app"] = name }, func(p *prefs) { p.TerminalApp = name },
			func(m Model, err error) Model { return m.afterSave(op, step, err) }), nil
	case 1:
		v := m.viewers()[su.cur]
		if v.opener == "" {
			su.msg = v.name + " is a later release; pick another viewer for now."
			return m, nil
		}
		step := su.step
		su.saving, su.msg = true, "Saving..."
		su.saveOp++
		op := su.saveOp
		return m.savePrefs(func(r map[string]any) { r["file_opener"] = v.opener }, func(p *prefs) { p.FileOpener = v.opener },
			func(m Model, err error) Model { return m.afterSave(op, step, err) }), nil
	case 2:
		if len(m.providersOn()) == 0 {
			su.msg = "Turn on at least one provider (Space), or install Claude or Codex, then leave setup and press a to reopen it."
			return m, nil
		}
	case 3:
		if profileNames[su.cur] == "Custom" {
			return m.enterStep(4), nil
		}
		return m.finish(profileNames[su.cur], profileRows(profileNames[su.cur]))
	}
	return m.enterStep(su.step + 1), nil
}

// fitRows limits every row to the providers that are on; the review rule needs two providers
// and otherwise waits.
func fitRows(rows []RouteRow, on map[string]bool, caps map[string][]string) []RouteRow {
	n := 0
	for _, p := range sortedProviders(on) {
		if on[p] {
			n++
		}
	}
	out := make([]RouteRow, len(rows))
	for i, r := range rows {
		r = fitRow(r, on, caps)
		if r.Provider == otherProvider && n < 2 {
			r.Model = "wait (needs a second provider)"
		}
		out[i] = r
	}
	return out
}

func (m Model) finish(profile string, rows []RouteRow) (tea.Model, tea.Cmd) {
	if m.su.saving {
		return m, nil
	}
	caps := m.capsNow()
	rows = fitRows(rows, m.su.on, caps)
	if err := validateRows(rows, caps); err != nil {
		m.su.msg = "This routing table cannot be saved: " + err.Error() + "."
		return m, nil
	}
	rt := Routing{Profile: profile, Providers: m.providersOn(), Rows: rows}
	if m.routingEditing {
		m.routingEditing = false
		m.view = "settings"
		return m.sendRouting(controlPrompt{Method: "routing.set", Routing: &rt})
	}
	store := m.routing
	_, runtimeStore := store.(coreRouting)
	if store == nil || runtimeStore {
		if m.core == nil {
			return m.finishPersonalSetup("Personal setup saved. Set up a project, then choose models and effort in F5 Settings."), nil
		}
		m.view = "settings"
		return m.sendRouting(controlPrompt{Method: "routing.set", Routing: &rt, Setup: true})
	}
	m.su.saving, m.su.msg = true, "Saving..."
	provs := rt.Providers
	return m.savePrefs(func(r map[string]any) {
		r["setup_done"] = true
		r["routing_profile"] = profile
		r["routing_providers"] = rt.Providers
		if profile == "Custom" {
			r["routing_custom"] = rows
		}
	}, func(p *prefs) {
		p.SetupDone, p.RoutingProfile, p.RoutingProviders = true, profile, provs
		if profile == "Custom" {
			p.RoutingCustom = rows
		}
	}, func(m Model, saveErr error) Model {
		m.su.saving = false
		if saveErr != nil {
			m.su.msg = "Could not save your setup: " + plainReason(saveErr)
			return m
		}
		text := "Setup saved"
		if err := store.SaveRouting(rt); err != nil {
			text = "Setup done, saved on this computer only: " + plainReason(err)
		}
		m = m.leaveSetup()
		m.toast, m.toastAt = text, m.ticks
		return m
	}), nil
}

// ---- custom table ----

func (m Model) cellOptions(row RouteRow, col int) []string {
	on, caps := m.providersOn(), m.capsNow()
	switch col {
	case 0:
		return on
	case 1:
		var out []string
		for _, p := range on {
			if row.Provider == p || row.Provider == "" || len(caps[row.Provider]) == 0 {
				out = append(out, caps[p]...)
			}
		}
		return out
	case 2:
		return efforts
	}
	out := []string{"wait"}
	for _, p := range on {
		for _, mdl := range caps[p] {
			out = append(out, fmt.Sprintf("%s %s %s", p, mdl, strings.TrimSuffix(strings.Fields(row.Effort + " ")[0], ",")))
		}
	}
	return out
}

func nextOf(opts []string, cur string) string {
	for i, o := range opts {
		if o == cur {
			return opts[(i+1)%len(opts)]
		}
	}
	return opts[0]
}

func (m Model) customKey(s string) (tea.Model, tea.Cmd) {
	su := &m.su
	n := len(su.rows)
	switch {
	case s == "up" || s == "k":
		su.row = (su.row + n - 1) % n
	case s == "down" || s == "j":
		su.row = (su.row + 1) % n
	case s == "left" || s == "h":
		su.col = max(0, su.col-1)
	case s == "right" || s == "l" || s == "tab":
		su.col = min(3, su.col+1)
	case isSpace(s):
		rows := append([]RouteRow(nil), su.rows...)
		row := rows[su.row]
		if su.col != 2 && isFixedRow(row) {
			su.msg = "This row is fixed: " + row.Task + " keeps its rule (review by another provider, security review by the strongest model); only its effort can change."
			return m, nil
		}
		opts := m.cellOptions(row, su.col)
		if len(opts) == 0 {
			return m, nil
		}
		switch su.col {
		case 0:
			if p := nextOf(opts, row.Provider); p != row.Provider {
				row.Provider, row.Model = p, defaultModel(m.capsNow(), p)
			}
		case 1:
			row.Model = nextOf(opts, row.Model)
			if p := providerOf(m.capsNow(), row.Model); p != "" && !strings.Contains(row.Provider, p) {
				row.Provider = p
			}
		case 2:
			row.Effort = nextOf(opts, row.Effort)
		case 3:
			row.Fallback = nextOf(opts, row.Fallback)
		}
		rows[su.row] = row
		su.rows = rows
	case s == "enter":
		return m.finish("Custom", append([]RouteRow(nil), su.rows...))
	case s == "esc":
		return m.enterStep(3), nil
	}
	return m, nil
}

// ---- view ----

type setupOpt struct {
	label, tag, why string
	off             bool
}

func (m Model) optLines(opts []setupOpt, cur int) []string {
	var out []string
	for i, o := range opts {
		mark, st := "  ", m.th.Text
		if i == cur {
			mark, st = "▶ ", m.th.Tui
		}
		if o.off {
			st = m.th.Muted
		}
		line := st.Render(mark + o.label)
		if o.tag != "" {
			line += "  " + m.th.Nav.Render(o.tag)
		}
		out = append(out, line, "    "+m.th.Muted.Render(o.why), "")
	}
	return out
}

const setupIntro = 2 // lines before the first option: heading and a blank line

func (m Model) setupTitle() string {
	names := []string{"Terminal app", "File viewer", "Providers", "Routing profile", "Custom routing"}
	total := 4
	if m.su.step == 4 {
		total = 5
	}
	return fmt.Sprintf("Set up CoCoLo · %d of %d · %s", m.su.step+1, total, names[m.su.step])
}

func (m Model) setupView(bodyH int) []string {
	su := m.su
	t := func(s string) string { return m.th.Text.Render(s) }
	var lines []string
	switch su.step {
	case 0:
		var opts []setupOpt
		for i, a := range terminalApps {
			why, tag := a.why, ""
			if a.bundle != "" {
				if m.appThere(a.bundle) {
					why += " Installed on this Mac."
				} else {
					why += " Not installed on this Mac."
				}
			}
			if i == 0 {
				tag = "(recommended)"
			}
			opts = append(opts, setupOpt{a.label, tag, why, false})
		}
		lines = append([]string{t("Which terminal app should CoCoLo use? F5 also chooses mouse, density, colour and viewers."), ""}, m.optLines(opts, su.cur)...)
	case 1:
		var opts []setupOpt
		rec := m.viewerRecommended()
		for i, v := range m.viewers() {
			why, tag, off := v.why, "", v.opener == ""
			if i == 0 {
				if m.appThere(vscodeApps[0]) {
					why = "VS Code is installed on this Mac. Opens files in the editor you already use."
				} else {
					why = "Not installed on this Mac."
				}
			}
			if i == rec {
				tag = "(recommended)"
			}
			if off {
				tag = "(later release)"
			}
			opts = append(opts, setupOpt{v.name, tag, why, off})
		}
		lines = append([]string{t("When CoCoLo shows a file path and you open it, which viewer should it use? This applies to every file type."), ""}, m.optLines(opts, su.cur)...)
	case 2:
		var opts []setupOpt
		for _, p := range m.setupProviders() {
			label, why, off := "[ ] "+p+"  off", "", false
			switch {
			case p == "Local":
				why, off = "Local models come in a later release.", true
				label = "[ ] Local  later release"
			case su.on[p]:
				label, why = "[x] "+p+"  on", "Installed; sign-in unknown (CoCoLo cannot check it yet)."
			case m.cliThere(strings.ToLower(p)):
				why = "Installed; sign-in unknown. Press Space to turn it on."
			default:
				why, off = p+" was not found on this computer. Install it, sign in, then leave setup and press a to reopen it.", true
			}
			opts = append(opts, setupOpt{label, "", why, off})
		}
		lines = append([]string{t("Which providers may CoCoLo use? They are found from the command-line tools installed on this computer; CoCoLo does not check sign-in yet."), ""}, m.optLines(opts, su.cur)...)
	case 3:
		if su.details {
			return m.profileDetails(bodyH)
		}
		var opts []setupOpt
		for i, p := range profileNames {
			tag := ""
			if i == 0 {
				tag = "(recommended)"
			}
			opts = append(opts, setupOpt{p, tag, profileWhy[p], false})
		}
		lines = append([]string{t("Which routing profile should CoCoLo start with? It decides which provider, model and effort each kind of task gets."), ""}, m.optLines(opts, su.cur)...)
	case 4:
		return m.customView(bodyH)
	}
	if su.msg != "" {
		lines = append(lines, m.th.Attn.Render(su.msg))
	}
	return m.box(m.setupTitle(), m.th.PillKotare, lines, m.w, bodyH, false, true)
}

var routeCols = []string{"Task", "Provider", "Model", "Effort", "Fallback at 80%"}

func (m Model) routeWidths(iw int) []int {
	w := []int{28, 20, 26, 10}
	rest := iw - 2 - (w[0] + w[1] + w[2] + w[3]) - 4*2
	if rest < 10 {
		for i := range w {
			w[i] = max(6, w[i]*3/5)
		}
		rest = max(8, iw-2-(w[0]+w[1]+w[2]+w[3])-8)
	}
	return append(w, rest)
}

func cellsOf(r RouteRow) []string { return []string{r.Task, r.Provider, r.Model, r.Effort, r.Fallback} }

func (m Model) routeTable(rows []RouteRow, selRow, selCol int, iw int) []string {
	w := m.routeWidths(iw)
	head := "  "
	for i, c := range routeCols {
		head += pad(c, w[i]) + "  "
	}
	out := []string{m.th.Nav.Render(head)}
	for ri, row := range rows {
		line := m.th.Text.Render("  ")
		if ri == selRow {
			line = m.th.Tui.Render("▶ ")
		}
		for ci, c := range cellsOf(row) {
			cell := pad(m.clipTo(c, w[ci]), w[ci])
			if ri == selRow && ci == selCol {
				cell = m.th.Select.Render(cell)
			} else {
				cell = m.th.Text.Render(cell)
			}
			line += cell + "  "
		}
		out = append(out, line)
	}
	return out
}

// wrapped re-flows prose to the inner width of a box, styled per line, so no sentence is cut off.
func (m Model) wrapped(st lipgloss.Style, text string) []string {
	iw := max(10, m.w-4)
	var out []string
	for _, l := range strings.Split(lipgloss.NewStyle().Width(iw).Render(text), "\n") {
		out = append(out, st.Render(strings.TrimRight(l, " ")))
	}
	return out
}

func (m Model) profileDetails(bodyH int) []string {
	name := profileNames[m.su.cur]
	lines := append(m.wrapped(m.th.Text, name+": "+profileWhy[name]), "")
	lines = append(lines, m.routeTable(profileRows(name), -1, -1, m.w-4)...)
	lines = append(lines, "")
	lines = append(lines, m.wrapped(m.th.Muted, "At 80% of a provider's window no new child starts on it; the last 20% is kept for the orchestrator.")...)
	lines = append(lines, m.wrapped(m.th.Muted, "Review is always by a different provider than the author. Opus only with a stated reason.")...)
	lines = append(lines, m.th.Muted.Render("Esc closes this view."))
	return m.box("Routing profile · "+name+" · details", m.th.PillKotare, lines, m.w, bodyH, false, false)
}

// customView: the table, the highlighted row in full (cells in the table may be cut short on a
// narrow screen), where the model list comes from, and the help line when there is room.
func (m Model) customView(bodyH int) []string {
	lines := append(m.wrapped(m.th.Text, "Change any cell. Only the providers you turned on are offered."), "")
	lines = append(lines, m.routeTable(m.su.rows, m.su.row, m.su.col, m.w-4)...)
	lines = append(lines, "")
	if m.su.row < len(m.su.rows) {
		r := m.su.rows[m.su.row]
		lines = append(lines, m.wrapped(m.th.Text, fmt.Sprintf("Selected: %s · %s · %s · %s · fallback %s", r.Task, r.Provider, r.Model, r.Effort, r.Fallback))...)
	}
	if m.su.msg != "" {
		lines = append(lines, m.wrapped(m.th.Attn, m.su.msg)...)
	}
	src := "Models offered come from CoCoLo's built-in list for this release"
	if m.caps != nil || validProviderModels(m.renderPrefs().ProviderModels) != nil {
		src = "Models offered come from provider_models in your settings file"
	}
	lines = append(lines, m.wrapped(m.th.Muted, src+"; CoCoLo does not ask a provider which models your account has.")...)
	help := m.wrapped(m.th.Muted, "Press space to change the highlighted cell; the arrow keys move between rows and columns.")
	if len(lines)+len(help) <= bodyH-2 {
		lines = append(lines, help...)
	}
	return m.box(m.setupTitle(), m.th.PillKotare, lines, m.w, bodyH, false, false)
}

func (m Model) setupKeyItems() []kitem {
	mouse, quit := kitem{m.mouseLabel(), "ctrl+o"}, kitem{"q quit / Ctrl+C", "q"}
	switch m.su.step {
	case 2:
		return []kitem{{"Enter next", "enter"}, {"Esc back", "esc"}, {"Space on/off", "space"}, {"↑↓ move", ""}, mouse, quit}
	case 3:
		return []kitem{{"Enter choose", "enter"}, {"Esc back", "esc"}, {"? details", "?"}, {"↑↓ move", ""}, mouse, quit}
	case 4:
		return []kitem{{"Enter save", "enter"}, {"Esc back", "esc"}, {"Space change", "space"}, {"↑↓←→ cell", ""}, mouse, quit}
	}
	esc := "Esc back"
	if m.su.step == 0 {
		esc = "Esc later"
	}
	return []kitem{{"Enter next", "enter"}, {esc, "esc"}, {"↑↓ move", ""}, mouse, quit}
}

// setupClick: first click on an option selects it, a second one confirms it.
func (m Model) setupClick(y int) (tea.Model, tea.Cmd) {
	if m.su.step == 4 || m.su.details {
		return m, nil
	}
	off := y - m.st.bodyTop - 1 - setupIntro
	i := off / 3
	if off < 0 || off%3 == 2 || i >= m.stepLen() {
		return m, nil
	}
	if m.su.cur == i {
		return m.setupConfirm()
	}
	m.su.cur, m.su.msg = i, ""
	return m, nil
}

// Keep familiar choices in their established order, with registered providers added deterministically.
func (m Model) setupProviders() []string {
	out := append([]string(nil), providerList...)
	var extra []string
	for p := range m.capsNow() {
		if !includes(out, p) {
			extra = append(extra, p)
		}
	}
	sort.Strings(extra)
	return append(out, extra...)
}
func sortedProviders(on map[string]bool) []string {
	var out []string
	for _, p := range []string{"Claude", "Codex"} {
		if on[p] {
			out = append(out, p)
		}
	}
	var extra []string
	for p, enabled := range on {
		if enabled && !includes(out, p) {
			extra = append(extra, p)
		}
	}
	sort.Strings(extra)
	return append(out, extra...)
}
