package main

import (
	tea "charm.land/bubbletea/v2"
	"fmt"
	"strings"
)

var screenNames = []string{"Home", "Runs & data", "Usage & health", "Install & update", "Settings"}
var screenViews = []string{"home", "runs", "usage", "install", "settings"}

// Text input owns plain digits. Function keys and Alt digits remain global,
// except within picker/setup and confirmation flows.
func (m Model) textInputFocused() bool { return m.view == "home" && m.focus == 0 }

func (m Model) navigateScreen(n int) Model {
	if n < 1 || n > len(screenViews) || m.modal || m.control != nil || m.view == "picker" || m.view == "setup" {
		return m
	}
	m.view = screenViews[n-1]
	m.selectedID = ""
	m.focus = 0
	m.reportScroll = 0
	return m
}

func screenLabels() []string {
	var labels []string
	for i, name := range screenNames {
		labels = append(labels, fmt.Sprintf("F%d %s", i+1, name))
	}
	return append(labels, "? help", "q quit")
}

func (m Model) screenBar() string {
	var parts []string
	for i, label := range screenLabels() {
		if i == len(screenViews)+1 && m.qBack() {
			label = "q back" // Same width and click region as q quit.
		}
		if i < len(screenViews) && m.view == screenViews[i] {
			label = m.th.Nav.Render(label)
		} else {
			label = m.th.Muted.Render(label)
		}
		parts = append(parts, label)
	}
	return " " + strings.Join(parts, "  ")
}

func (m Model) screenRegions() [][2]int {
	x := 1
	var out [][2]int
	for _, label := range screenLabels() {
		w := len(label)
		out = append(out, [2]int{x, x + w})
		x += w + 2
	}
	return out
}

func finishedUnit(u Unit) bool {
	return u.State == "done" || u.State == "failed" || u.State == "cancelled"
}

func unknownText(s string) string {
	if s == "" {
		return "unknown"
	}
	return s
}

func (m Model) runUsageText(u Unit) string {
	if u.Usage == nil {
		return "this run: unknown"
	}
	token := func(n int) string {
		if n < 0 {
			return "unknown"
		}
		return kTokens(n)
	}
	return fmt.Sprintf("this run: in %s  out %s  cached %s", token(u.Usage.Input), token(u.Usage.Output), token(u.Usage.Cached))
}

func (m Model) allRuns() []Unit { return append(append([]Unit{}, m.units...), m.completed...) }

func (m Model) openUnit(u Unit, back string) Model {
	m.selectedID, m.detailBack, m.view = u.ID, back, "details"
	return m
}

func (m Model) runsKey(s string) (tea.Model, tea.Cmd) {
	runs := m.allRuns()
	m.runSel = min(max(0, m.runSel), max(0, len(runs)-1))
	switch s {
	case "esc":
		m.view = "home"
	case "up", "k":
		m.runSel = max(0, m.runSel-1)
	case "down", "j":
		m.runSel = min(max(0, len(runs)-1), m.runSel+1)
	case "home", "g":
		m.runSel = 0
	case "end", "G":
		m.runSel = max(0, len(runs)-1)
	case "enter", "d":
		if len(runs) > 0 {
			m = m.openUnit(runs[m.runSel], "runs")
		}
	case "c":
		m.back, m.view, m.changes = "runs", "changes", nil
	}
	return m, nil
}

func (m Model) runsView(bodyH int) []string {
	runs := m.allRuns()
	inner := max(1, bodyH-2)
	selected := min(max(0, m.runSel), max(0, len(runs)-1))
	lines := m.reportCountLines()
	lines = append(lines, "", fmt.Sprintf("CoBits · %d active CoBits · %d finished CoBits · Enter opens any run · c Changes", len(m.units), len(m.completed)))
	// An older core can still supply its unit list without report reads.
	if m.runCounts == nil {
		lines = []string{m.th.Muted.Render(fmt.Sprintf("%d active · %d finished · Enter opens any run · c Changes", len(m.units), len(m.completed)))}
	}
	off := max(0, selected-max(1, inner-len(lines))+1)
	if m.unitsUnknown {
		lines = m.reportCountLines()
		if m.runCounts == nil {
			lines = []string{"unknown"}
		}
		return m.box("Runs & data", m.th.PillKotare, append(lines, "CoBits: unknown"), m.w, bodyH, false, true)
	}

	for i := off; i < len(runs) && len(lines) < inner; i++ {
		u := runs[i]
		pill, label := m.pillFor(u)
		marker := "  "
		if i == selected {
			marker = "> "
		}
		titleW := max(8, m.w-45)
		row := marker + m.th.Text.Render(pad(u.ID, 9)+" "+pad(fitWords(u.Title, titleW), titleW)) + " " + pill.Render(label) + " " + m.th.Muted.Render(u.Kind)
		if m.st != nil {
			m.st.regions = append(m.st.regions, region{y: m.st.bodyTop + 1 + len(lines), x0: 2, x1: m.w - 2, key: "run", idx: i})
		}
		lines = append(lines, row)
	}
	if len(runs) == 0 {
		lines = append(lines, m.th.Muted.Render("No runs reported by the core."))
	}
	return m.box("Runs & data", m.th.PillKotare, lines, m.w, bodyH, false, false)
}

func (m Model) usageView(bodyH int) []string {
	lines := []string{m.th.Nav.Render("Whole project"), m.th.Text.Render(m.usageText()), "", m.contextPart(), "", m.th.Nav.Render("Health")}
	if m.usageReport != nil {
		lines = m.usageReportLines()
		lines = append(lines, "", m.contextPart(), "", m.th.Nav.Render("Health"))
	}
	if len(m.health) == 0 {
		lines = append(lines, m.th.Muted.Render("No findings reported by the core."))
	}
	for _, f := range m.health {
		lines = append(lines, m.th.Text.Render(f.Text))
	}
	if m.capacity != nil {
		lines = append(lines, "")
		lines = append(lines, m.capacityLines()...)
	}
	lines = append(lines, "", m.th.Muted.Render("Run usage is shown inside each CoBit when the core reports it."))
	if m.capacity != nil || m.usageReport != nil {
		maximum := max(0, len(lines)-max(1, bodyH-3))
		if m.st != nil {
			m.st.reportMax = maximum
		}
		off := min(max(0, m.reportScroll), maximum)
		lines = append([]string{m.th.Muted.Render("↑↓ / PgUp PgDown scroll · Home top")}, lines[off:]...)
	}
	return m.box("Usage & health", m.th.PillKotare, lines, m.w, bodyH, false, true)
}

func (m Model) summaryView(bodyH int) []string {
	title, info, missing := "Install & update", m.install, "The core does not report install gates yet."
	if m.view == "settings" {
		title, info, missing = "Settings", m.settings, "The core does not report settings yet."
	}
	var lines []string
	switch {
	case info == nil:
		lines = []string{"Waiting for the core to report this screen."}
	case !info.Available:
		lines = []string{missing}
	case len(info.Lines) == 0:
		lines = []string{"The core has no information for this screen yet."}
	default:
		lines = info.Lines
	}
	if m.view == "install" && info != nil {
		lines = append(info.Clients, lines...)
	}
	return m.box(title, m.th.PillKotare, lines, m.w, bodyH, false, true)
}

// The API's plain reason is shown only for the three allowed non-decision
// interrupt kinds. Decisions retain their own idle, empty-input gate.
func (m Model) alertBanners() []string {
	var out []string
	for _, f := range m.health {
		switch f.Code {
		case "guard_tripped", "unit_failed", "usage_window_80":
			out = append(out, f.Text)
		}
	}
	return out
}
