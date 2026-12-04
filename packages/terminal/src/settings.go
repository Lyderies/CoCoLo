package main

import (
	"encoding/json"
	"strings"

	tea "charm.land/bubbletea/v2"
)

var paneNames = []string{"conversation", "cobits"}
var columnNames = []string{"kind", "state", "elapsed", "last", "role"}
var statusNames = []string{"context", "handoff", "session", "windows", "tokens", "health"}
var birdRoles = []string{"orch", "builder", "verifier", "research", "system"}
var birdNames = []string{birdKea, birdKotare, birdTui, birdMascot}

func includes(list []string, s string) bool {
	for _, v := range list {
		if v == s {
			return true
		}
	}
	return false
}
func selected(list, defaults []string, s string) bool {
	if list == nil {
		list = defaults
	}
	return includes(list, s)
}

// A separate, closed entry point for personal settings. Internal state (last project, setup drafts)
// uses updatePrefs; policy/routing never passes through this allowlist.
func (m Model) userSetting(key string, value any) Model {
	if m.prefsFile == "" {
		m.toast, m.toastAt = "Personal settings are unavailable because your preferences location could not be found.", m.ticks
		return m
	}
	b, err := json.Marshal(value)
	var valid bool
	switch key {
	case "density":
		valid = value == "comfortable" || value == "compact"
	case "colour", "mouse":
		_, valid = value.(bool)
	case "terminal_app":
		for _, a := range terminalApps {
			if value == a.name {
				valid = true
			}
		}
	case "panes", "columns", "status_items":
		allowed := paneNames
		if key == "columns" {
			allowed = columnNames
		}
		if key == "status_items" {
			allowed = statusNames
		}
		var list []string
		if json.Unmarshal(b, &list) == nil && list != nil {
			valid = true
			seen := map[string]bool{}
			for _, s := range list {
				if !includes(allowed, s) || seen[s] {
					valid = false
				}
				seen[s] = true
			}
		}
	case "role_birds", "file_viewers":
		var choices map[string]string
		if json.Unmarshal(b, &choices) == nil && choices != nil {
			valid = true
			for k, v := range choices {
				if key == "role_birds" {
					valid = valid && includes(birdRoles, k) && includes(birdNames, v)
				} else {
					valid = valid && includes([]string{"text", "markdown", "diff"}, k) && includes([]string{"builtin", "system", "vscode"}, v)
				}
			}
		}
	default:
		m.toast, m.toastAt = "That is not a personal setting; nothing was saved.", m.ticks
		return m
	}
	if err != nil || !valid {
		m.toast, m.toastAt = "That choice is not saved: choose one of the offered options.", m.ticks
		return m
	}
	// Snapshot the value now, so later UI edits cannot change a queued save.
	var frozen any
	_ = json.Unmarshal(b, &frozen)
	return m.savePrefs(func(r map[string]any) { r[key] = frozen }, func(p *prefs) {
		all, _ := json.Marshal(p)
		var raw map[string]json.RawMessage
		_ = json.Unmarshal(all, &raw)
		raw[key] = b
		all, _ = json.Marshal(raw)
		*p = prefs{}
		_ = json.Unmarshal(all, p)
	}, func(m Model, err error) Model {
		if err != nil {
			return toastSaveErr(m, err)
		}
		m = m.applyPersonal()
		m.toast, m.toastAt = "Personal preference saved.", m.ticks
		return m
	})
}
func (m Model) applyPersonal() Model {
	p := m.renderPrefs()
	if p.Density != "" {
		m.compact = p.Density == "compact"
	}
	if p.Mouse != nil {
		m.mouse = *p.Mouse
	}
	if m.forceNoMouse {
		m.mouse = false
	}
	off := m.noColor
	if p.Colour != nil && !*p.Colour {
		off = true
	}
	if m.th.NoColor != off {
		m.th = NewTheme(m.th.IsDark, off)
	}
	return m
}
func (m Model) roleBird(role string) string {
	if b := m.renderPrefs().RoleBirds[role]; includes(birdNames, b) {
		return b
	}
	return birdFor(role)
}
func (m Model) paneOn(s string) bool   { return selected(m.renderPrefs().Panes, paneNames, s) }
func (m Model) columnOn(s string) bool { return selected(m.renderPrefs().Columns, columnNames, s) }
func (m Model) statusOn(s string) bool { return selected(m.renderPrefs().StatusItems, statusNames, s) }

type settingOption struct {
	label, key string
	value      any
}

func (m Model) settingOptions() []settingOption {
	p := m.renderPrefs()
	switch m.settingsPage {
	case "owner_ask", "budgets":
		return nil
	case "terminal_app":
		var out []settingOption
		for i, a := range terminalApps {
			label := a.label
			if i == 0 {
				label += " (recommended)"
			}
			if p.TerminalApp == a.name {
				label += " · current"
			}
			label += " · " + a.why
			if a.bundle != "" {
				if m.appThere(a.bundle) {
					label += " Installed on this Mac."
				} else {
					label += " Not installed on this Mac."
				}
			}
			out = append(out, settingOption{label, "terminal_app", a.name})
		}
		return out
	case "density":
		return []settingOption{{"Comfortable (recommended)", "density", "comfortable"}, {"Compact", "density", "compact"}}
	case "mouse":
		return []settingOption{{"On (recommended)", "mouse", true}, {"Off — select text normally", "mouse", false}}
	case "colour":
		return []settingOption{{"On (recommended)", "colour", true}, {"Off", "colour", false}}
	case "panes", "columns", "status_items":
		names, chosen := paneNames, p.Panes
		if m.settingsPage == "columns" {
			names, chosen = columnNames, p.Columns
		}
		if m.settingsPage == "status_items" {
			names, chosen = statusNames, p.StatusItems
		}
		var out []settingOption
		for _, name := range names {
			mark := "[ ] "
			if selected(chosen, names, name) {
				mark = "[x] "
			}
			out = append(out, settingOption{mark + name, m.settingsPage, name})
		}
		return out
	case "birds":
		var out []settingOption
		for _, role := range birdRoles {
			out = append(out, settingOption{role + ": " + birdDisplay[m.roleBird(role)], "bird:" + role, nil})
		}
		return out
	case "viewers":
		return []settingOption{{"File viewer · text", "viewer:text", nil}, {"File viewer · Markdown", "viewer:markdown", nil}, {"File viewer · diff", "viewer:diff", nil}}
	}
	if strings.HasPrefix(m.settingsPage, "bird:") {
		var out []settingOption
		for _, b := range birdNames {
			out = append(out, settingOption{birdDisplay[b], m.settingsPage, b})
		}
		return out
	}
	if strings.HasPrefix(m.settingsPage, "viewer:") {
		var out []settingOption
		for i, value := range []string{"vscode", "system", "builtin"} {
			label := []string{"VS Code", "System default", "Built-in reader"}[i]
			if i == m.viewerRecommended() {
				label += " (recommended)"
			}
			if value == m.currentViewer(strings.TrimPrefix(m.settingsPage, "viewer:")) {
				label += " · current"
			}
			why := []string{"Opens files in the editor you already use.", "Opens each file with the app already chosen on this computer.", "A reader inside CoCoLo."}[i]
			if i == 0 {
				if m.appThere(vscodeApps[0]) {
					why = "Installed on this Mac. " + why
				} else {
					why = "Not installed on this Mac. " + why
				}
			}
			out = append(out, settingOption{label + " · " + why, m.settingsPage, value})
		}
		return out
	}
	return []settingOption{{"Terminal app", "terminal_app", nil}, {"File viewer per type", "viewers", nil}, {"Mouse", "mouse", nil}, {"Density", "density", nil}, {"Colour", "colour", nil}, {"Panes", "panes", nil}, {"Columns", "columns", nil}, {"Status bar items", "status_items", nil}, {"Bird per role", "birds", nil}, {"Models / effort per phase", "routing", nil}, {"Limits and bottleneck", "limits", nil}, {"Owner-ask rules", "owner_ask", nil}, {"Budgets", "budgets", nil}}
}
func (m Model) settingsKey(s string) (tea.Model, tea.Cmd) {
	if includes([]string{"owner_ask", "budgets"}, m.settingsPage) {
		limit := max(0, len(m.coreSettingRows())-max(1, m.h-8))
		m.settingsCur = min(limit, max(0, m.settingsCur))
		switch s {
		case "esc", "q":
			m.settingsPage, m.settingsCur = "", 0
		case "down", "j":
			m.settingsCur = min(limit, m.settingsCur+1)
		case "up", "k":
			m.settingsCur = max(0, m.settingsCur-1)
		case "pgdown":
			m.settingsCur = min(limit, m.settingsCur+max(1, m.h-10))
		case "pgup":
			m.settingsCur = max(0, m.settingsCur-max(1, m.h-10))
		case "home":
			m.settingsCur = 0
		case "end":
			m.settingsCur = limit
		}
		return m, nil
	}
	if m.settingsPage == "routing_saved" {
		switch s {
		case "enter", "d":
			m.routingDetails = true
			m.reportScroll = 0
		case "esc", "q":
			m.settingsPage = ""
		case "up", "k":
			m.reportScroll = max(0, m.reportScroll-1)
		case "down", "j":
			m.reportScroll++
		case "pgdown":
			m.reportScroll += max(1, m.h-10)
		case "pgup":
			m.reportScroll = max(0, m.reportScroll-max(1, m.h-10))
		case "home":
			m.reportScroll = 0
		}
		return m, nil
	}
	if m.prefsFile == "" {
		if s == "esc" {
			m.view = "home"
		}
		return m, nil
	}
	opts := m.settingOptions()
	m.settingsCur = min(max(0, m.settingsCur), len(opts)-1)
	switch s {
	case "esc", "q":
		if m.settingsPage != "" {
			m.settingsPage = ""
			m.settingsCur = 0
		} else {
			m.view = m.settingsReturn
			if m.view == "" {
				m.view = "home"
			}
			m.settingsReturn = ""
		}
	case "up", "k":
		m.settingsCur = (m.settingsCur + len(opts) - 1) % len(opts)
	case "down", "j":
		m.settingsCur = (m.settingsCur + 1) % len(opts)
	case "home":
		m.settingsCur = 0
	case "end":
		m.settingsCur = len(opts) - 1
	case "pgup":
		m.settingsCur = max(0, m.settingsCur-5)
	case "pgdown":
		m.settingsCur = min(len(opts)-1, m.settingsCur+5)
	case "enter", "space", " ":
		o := opts[m.settingsCur]
		if m.settingsPage == "" || m.settingsPage == "birds" || m.settingsPage == "viewers" {
			if o.key == "routing" {
				return m.openRouting(), nil
			}
			if includes([]string{"limits", "owner_ask", "budgets"}, o.key) {
				m.settingsPage = o.key
				m.settingsCur = 0
				return m, nil
			}
			m.settingsPage = o.key
			m.settingsCur = 0
			m = m.selectSavedSetting()
			return m, nil
		}
		if includes([]string{"limits", "owner_ask", "budgets"}, m.settingsPage) {
			return m, nil
		}
		if includes([]string{"panes", "columns", "status_items"}, o.key) {
			return m.editPersonal(o.key, func(p *prefs) {
				names, list := paneNames, p.Panes
				if o.key == "columns" {
					names, list = columnNames, p.Columns
				}
				if o.key == "status_items" {
					names, list = statusNames, p.StatusItems
				}
				if list == nil {
					list = names
				}
				out := []string{}
				for _, v := range list {
					if v != o.value && includes(names, v) {
						out = append(out, v)
					}
				}
				if !includes(list, o.value.(string)) {
					out = append(out, o.value.(string))
				}
				switch o.key {
				case "panes":
					p.Panes = out
				case "columns":
					p.Columns = out
				case "status_items":
					p.StatusItems = out
				}
			}), nil
		}
		if strings.HasPrefix(o.key, "bird:") {
			return m.editPersonal("role_birds", func(p *prefs) {
				out := map[string]string{}
				for k, v := range p.RoleBirds {
					out[k] = v
				}
				out[strings.TrimPrefix(o.key, "bird:")] = o.value.(string)
				p.RoleBirds = out
			}), nil
		}
		if strings.HasPrefix(o.key, "viewer:") {
			return m.editPersonal("file_viewers", func(p *prefs) {
				out := map[string]string{}
				for k, v := range p.FileViewers {
					out[k] = v
				}
				out[strings.TrimPrefix(o.key, "viewer:")] = o.value.(string)
				p.FileViewers = out
			}), nil
		}
		return m.userSetting(o.key, o.value), nil
	}
	return m, nil
}
func (m Model) settingsView(h int) []string {
	if includes([]string{"owner_ask", "budgets"}, m.settingsPage) {
		return m.coreSettingView(h)
	}
	if m.settingsPage == "routing_saved" {
		var lines []string
		for _, line := range m.savedRoutingLines() {
			lines = append(lines, m.wrapped(m.th.Text, line)...)
		}
		off := min(m.reportScroll, max(0, len(lines)-max(1, h-4)))
		lines = append([]string{"↑↓ / PgUp PgDown scroll · Esc back"}, lines[off:]...)
		return m.box("Saved core routing · read-only", m.th.PillKotare, lines, m.w, h, false, true)
	}
	// Without a per-user preference location this is a read-only API summary.
	if m.prefsFile == "" {
		return m.summaryView(h)
	}
	title := "Settings · Personal preferences"
	opts := m.settingOptions()
	var intro []string
	if m.settingsPage != "" {
		title = "Settings · " + settingLabel(m.settingsPage)
	}
	switch m.settingsPage {
	case "terminal_app":
		intro = []string{"Terminal is recommended on macOS. " + vscodeTerminalNote}
	case "mouse":
		intro = []string{"On uses clicks and the wheel. Off lets you select text normally."}
		if m.forceNoMouse {
			intro = append(intro, "Mouse capture is off for this window because --no-mouse was chosen.")
		}
	case "colour":
		intro = []string{"Colour uses CoCoLo's theme. Off keeps every state readable with labels."}
		if m.noColor {
			intro = append(intro, "Colour is off for this window because the startup setting requests it.")
		}
	case "panes", "columns", "status_items":
		intro = []string{"Enter adds or removes an item. Saved for your next window too."}
	case "limits":
		intro = append(m.capacityLines(), "Limit editing is unavailable: the core has no settings writer yet.")
	case "":
		if m.settings == nil || !m.settings.Available {
			intro = []string{"The core does not report settings yet."}
		} else {
			intro = append(intro, m.settings.Lines...)
		}
	}
	if includes([]string{"limits", "owner_ask", "budgets"}, m.settingsPage) {
		opts = nil
	}
	// Keep the selection visible at 80x24 while leaving space for the reason and saved state.
	var lines []string
	for _, s := range intro {
		lines = append(lines, m.wrapped(m.th.Muted, s)...)
	}
	lines = append(lines, "")
	room := max(1, h-4-len(lines))
	wrapped := make([][]string, len(opts))
	for i, opt := range opts {
		mark := "  "
		if i == m.settingsCur {
			mark = "> "
		}
		wrapped[i] = m.wrapped(m.th.Text, mark+opt.label)
	}
	off, used := min(m.settingsCur, max(0, len(opts)-1)), 0
	if len(opts) > 0 {
		used = len(wrapped[off])
	}
	for off > 0 && used+len(wrapped[off-1]) <= room {
		off--
		used += len(wrapped[off])
	}
	used = 0
	for i := off; i < len(opts) && used < room; i++ {
		for _, line := range wrapped[i] {
			if used >= room {
				break
			}
			lines = append(lines, line)
			used++
			m.st.regions = append(m.st.regions, region{y: m.st.bodyTop + len(lines), x0: 1, x1: m.w - 1, key: "setting", idx: i})
		}
	}
	if m.toast != "" {
		lines = append(lines, m.th.Attn.Render(clean(m.toast)))
	}
	lines = append(lines, m.th.Nav.Render("↑↓ choose · Enter select · Esc back"))
	return m.box(title, m.th.PillKotare, lines, m.w, h, false, true)
}

// Configured columns carry roles and state, never model names (FIX-4).
func (m Model) customUnitRows(i int, u Unit, iw int, two bool) []string {
	parts := []string{u.Title}
	if m.columnOn("kind") {
		parts = append(parts, u.Kind)
	}
	if m.columnOn("state") {
		parts = append(parts, unknownText(u.State))
	}
	if m.columnOn("elapsed") {
		parts = append(parts, m.elapsedText(u))
	}
	if m.columnOn("role") {
		parts = append(parts, m.badge(m.roleBird(u.Role), u.Role))
	}
	if m.columnOn("last") {
		parts = append(parts, "last: "+m.lastText(u))
	}
	mark := "  "
	if m.focus == 1 && i == m.sel {
		mark = "> "
	}
	return []string{mark + fitWords(strings.Join(parts, " · "), max(1, iw-2))}
}

func invalidPrefs(err error) error {
	return &damagedPrefsError{}
}

func densityName(compact bool) string {
	if compact {
		return "compact"
	}
	return "comfortable"
}

// Aggregate edits run against the latest locked disk state and latest cache, rather than the
// cached state at click time. Two quick toggles or map choices cannot erase each other.
func (m Model) editPersonal(key string, edit func(*prefs)) Model {
	return m.savePrefs(func(raw map[string]any) {
		b, _ := json.Marshal(raw)
		var p prefs
		_ = json.Unmarshal(b, &p)
		edit(&p)
		b, _ = json.Marshal(p)
		var next map[string]any
		_ = json.Unmarshal(b, &next)
		v, ok := next[key]
		if !ok {
			v = []string{}
		}
		raw[key] = v
	}, edit, func(m Model, err error) Model {
		if err != nil {
			return toastSaveErr(m, err)
		}
		m = m.applyPersonal()
		m.toast, m.toastAt = "Personal preference saved.", m.ticks
		return m
	})
}

func settingLabel(s string) string {
	labels := map[string]string{"terminal_app": "Terminal app", "viewers": "File viewers", "mouse": "Mouse", "density": "Density", "colour": "Colour", "panes": "Panes", "columns": "Columns", "status_items": "Status bar items", "birds": "Bird per role", "limits": "Limits and bottleneck", "owner_ask": "Owner-ask rules", "budgets": "Budgets"}
	if name := labels[s]; name != "" {
		return name
	}
	if strings.HasPrefix(s, "bird:") {
		return "Bird · " + strings.TrimPrefix(s, "bird:")
	}
	if strings.HasPrefix(s, "viewer:") {
		return "File viewer · " + strings.TrimPrefix(s, "viewer:")
	}
	return s
}
func (m Model) selectSavedSetting() Model {
	p := m.renderPrefs()
	var saved any
	switch m.settingsPage {
	case "terminal_app":
		saved = p.TerminalApp
	case "density":
		saved = p.Density
	case "mouse":
		saved = m.mouse
	case "colour":
		saved = !m.th.NoColor
	}
	if strings.HasPrefix(m.settingsPage, "bird:") {
		saved = m.roleBird(strings.TrimPrefix(m.settingsPage, "bird:"))
	}
	if strings.HasPrefix(m.settingsPage, "viewer:") {
		saved = m.currentViewer(strings.TrimPrefix(m.settingsPage, "viewer:"))
	}
	for i, o := range m.settingOptions() {
		if o.value != nil && o.value == saved {
			m.settingsCur = i
		}
	}
	return m
}
