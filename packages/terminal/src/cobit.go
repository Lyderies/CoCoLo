package main

import (
	"fmt"
	"strings"

	"charm.land/lipgloss/v2"
)

// Bird characters: personalities per role, never provider claims.
const (
	birdKea    = "kea"
	birdKotare = "kotare"
	birdTui    = "tui"
	birdMascot = "mascot"
)

// roleBirds: tui = orchestrator, kotare = builders and verifiers, kea = research, mascot = system.
var roleBirds = map[string]string{"orch": birdTui, "builder": birdKotare, "verifier": birdKotare, "research": birdKea, "system": birdMascot}

// birdFor returns the bird for a role (the mascot when the role is unknown).
func birdFor(role string) string {
	if b, ok := roleBirds[role]; ok {
		return b
	}
	return birdMascot
}

// usageText: tokens and the provider usage windows, as the core reports them. "unknown" when the
// core cannot read a value; never a guess and never a money value.
func (m Model) usageText() string {
	st := m.state
	var parts []string
	for _, p := range []struct {
		label string
		v     int
	}{{"in", st.Input}, {"out", st.Output}, {"cached", st.Cached}} {
		if p.v >= 0 {
			parts = append(parts, fmt.Sprintf("%s %s", p.label, kTokens(p.v)))
		}
	}
	if len(parts) == 0 {
		parts = append(parts, "tokens unknown")
	}
	return strings.Join(parts, "  ") + "   window: " + m.windowsText()
}

func (m Model) windowsText() string {
	if len(m.state.Windows) == 0 {
		return "unknown"
	}
	var w []string
	for _, x := range m.state.Windows {
		if x.Pct < 0 {
			w = append(w, x.Label+" unknown")
		} else {
			w = append(w, fmt.Sprintf("%s %d%%", x.Label, x.Pct))
		}
	}
	return strings.Join(w, "  ")
}

func kTokens(n int) string {
	if n >= 1000 {
		return fmt.Sprintf("%dk", n/1000)
	}
	return fmt.Sprintf("%d", n)
}

// Bird badge: a coloured diamond plus the bird's name, the role small and muted.
// Used wherever a bird is shown below 24x24 (native small art comes later).
var birdDisplay = map[string]string{birdKea: "Kea", birdKotare: "Kōtare", birdTui: "Tūī", birdMascot: "CoCoLo"}

func (m Model) birdStyle(bird string) lipgloss.Style {
	switch bird {
	case birdKea:
		return m.th.Kea
	case birdKotare:
		return m.th.Kotare
	case birdTui:
		return m.th.Tui
	}
	return m.th.Nav
}

func (m Model) badge(bird, role string) string {
	return m.birdStyle(bird).Render("◆ "+birdDisplay[bird]) + m.th.Muted.Render(" ("+role+")")
}

// canMessage: only a native agent can be steered; the reason is shown otherwise.
func canMessage(u Unit) (bool, string) {
	switch u.Kind {
	case "native":
		return true, ""
	case "child":
		return false, "CoCoLo children are sealed read-only runs; steering comes later"
	}
	return false, "commands take no messages"
}

func resultPath(u Unit) string { return u.Result }

// activity returns the latest n tool calls the core reported, oldest first.
func (m Model) activity(id string, n int) []string {
	if m.detail == nil || m.detail.ID != id {
		return nil
	}
	var out []string
	for _, a := range m.detail.Activity {
		out = append(out, a.At+"  "+a.Text)
	}
	if len(out) > n {
		out = out[len(out)-n:]
	}
	return out
}

func (m Model) outputTail(id string, n int) []string {
	if m.detail == nil || m.detail.ID != id {
		return nil
	}
	if m.detail.TailUnknown {
		return []string{"unknown"}
	}
	o := m.detail.Output
	if len(o) > n {
		o = o[len(o)-n:]
	}
	return o
}

// cobitView is the full-screen view of one CoBit.
func (m Model) cobitView(bodyH int) []string {
	u, ok := m.selUnit()
	if !ok {
		return m.box("CoBit", m.th.PillKotare, []string{m.th.Muted.Render("No CoBit selected.")}, m.w, bodyH, false, false)
	}
	st := m.st
	what := u.Kind
	if u.Effort != "" { // model names show only in setup
		what = fmt.Sprintf("%s · %s", u.Kind, u.Effort)
	}
	pst, label := m.pillFor(u)
	head := m.badge(m.roleBird(u.Role), u.Role) + "   " + m.th.Text.Render(what) + "   " +
		pst.Render(m.th.Pill(label)) + "   " + m.th.Muted.Render(m.elapsedText(u))
	sec := func(s string) string { return m.th.Nav.Render(s) }
	airy := bodyH >= 30
	sp := func(l []string) []string {
		if airy {
			return append(l, "")
		}
		return l
	}
	inner := bodyH - 2
	var lines []string
	lines = sp(append(lines, head))
	lines = append(lines, sec("Activity (live)"))
	// fixed lines below the log: output section 5, usage, result, message (+ blanks)
	fixed := len(lines) + 5 + 3
	if airy {
		fixed += 3
	}
	n := min(14, max(3, inner-fixed))
	act := m.activity(u.ID, n)
	if len(act) == 0 {
		lines = append(lines, m.th.Muted.Render("  "+m.noActivityText()))
	}
	for i, a := range act {
		mark := m.th.Muted.Render("  ")
		if i == len(act)-1 && !finishedUnit(u) {
			mark = m.th.Kotare.Render(m.spin()) + " "
		}
		lines = append(lines, mark+m.th.Text.Render(a))
	}
	lines = sp(lines)
	lines = append(lines, sec("Output (tail)"))
	for _, o := range m.outputTail(u.ID, 3) {
		lines = append(lines, m.th.Muted.Render("  │ "+o))
	}
	lines = sp(lines)
	lines = append(lines, m.th.Nav.Render(fmt.Sprintf("%-8s", "Usage"))+m.th.Text.Render(m.runUsageText(u)))
	lines = append(lines, m.th.Nav.Render(fmt.Sprintf("%-8s", "Project"))+m.th.Text.Render("whole project: "+m.usageText()))
	rp := resultPath(u)
	resY := len(lines)
	if rp == "" {
		none := "none recorded"
		if u.Kind == "command" {
			none = "none (a command writes no result file)"
		}
		lines = append(lines, m.th.Nav.Render(fmt.Sprintf("%-8s", "Result"))+m.th.Muted.Render(none))
	} else {
		lines = append(lines, m.th.Nav.Render(fmt.Sprintf("%-8s", "Result"))+m.th.Text.Render(rp)+m.th.Muted.Render("  (o: open)"))
	}
	lines = sp(lines)
	msgY := len(lines)
	if ok, _ := canMessage(u); ok {
		lines = append(lines, m.th.Nav.Render("[m] Message this CoBit"))
	} else {
		_, why := canMessage(u)
		lines = append(lines, m.th.Muted.Render("[m] Message (not available) "+why))
	}
	pv := airy && len(lines)+2 <= inner
	if st != nil {
		base := st.bodyTop + 1
		if pv {
			base++
		}
		st.regions = append(st.regions, region{y: base + msgY, x0: 0, x1: 1000, key: "m"})
		if rp != "" {
			st.regions = append(st.regions, region{y: base + resY, x0: 2 + 8, x1: 2 + 8 + lipgloss.Width(rp), path: rp})
		}
	}
	return m.box(u.ID+"  "+u.Title, m.th.PillKotare, lines, m.w, bodyH, pv, false)
}
