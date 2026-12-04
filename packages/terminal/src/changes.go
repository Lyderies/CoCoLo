package main

import (
	"fmt"
	"strings"

	"charm.land/lipgloss/v2"
)

// fitPathLeft shortens a path from the left ("…/tests/x.py") to width w.
func fitPathLeft(p string, w int) string {
	r := []rune(p)
	if len(r) <= w {
		return p
	}
	return "…" + string(r[len(r)-w+1:])
}

// changeFile returns the i-th changed file (a zero value when there is none).
func (m Model) changeFile(i int) ChangeFile {
	fs := m.changes.files()
	if len(fs) == 0 {
		return ChangeFile{}
	}
	return fs[min(max(0, i), len(fs)-1)]
}

// changeGroup returns the group owning a flattened file index.
func (m Model) changeGroup(i int) ChangeGroup {
	if m.changes == nil || i < 0 {
		return ChangeGroup{}
	}
	for _, g := range m.changes.Groups {
		if i < len(g.Files) {
			return g
		}
		i -= len(g.Files)
	}
	return ChangeGroup{}
}
func (m Model) nChanges() int { return len(m.changes.files()) }

const (
	changesNoteFallback = "Line-by-line changes are not available yet in this version."
	codexMovesNote      = "Moves by Codex list only the old name."
	ownersCopyLabel     = "Open owner's copy (may differ)"
)

func plural(n int, one, many string) string {
	if n == 1 {
		return fmt.Sprintf("1 %s", one)
	}
	return fmt.Sprintf("%d %s", n, many)
}

// groupNotes are the plain per-agent counts (CH-3, CH-4, CH-6, CH-7); an unreported count says nothing.
func groupNotes(g ChangeGroup) []string {
	var out []string
	if g.Commands > 0 {
		out = append(out, fmt.Sprintf("Also ran %s; files they changed are not listed.", plural(g.Commands, "command", "commands")))
	}
	if g.Outside > 0 {
		out = append(out, fmt.Sprintf("%s outside the project not listed.", plural(g.Outside, "change", "changes")))
	}
	if g.Unreadable > 0 {
		out = append(out, fmt.Sprintf("%s could not be read.", plural(g.Unreadable, "action", "actions")))
	}
	if g.More > 0 {
		out = append(out, fmt.Sprintf("%s not shown.", plural(g.More, "more file", "more files")))
	}
	return out
}

func (m Model) changeNote() string {
	if m.changes != nil && m.changes.Note != "" {
		return m.changes.Note
	}
	return changesNoteFallback
}

func (m Model) changesView(bodyH int) []string {
	if m.changes != nil && m.changes.Unknown {
		return m.box("Changes", m.th.PillKotare, []string{m.th.Text.Render("unknown"), "", m.th.Muted.Render(m.changeNote())}, m.w, bodyH, false, true)
	}
	if m.changes == nil || !m.changes.Available {
		why := "The core has not answered yet."
		if m.changes != nil {
			why = "The core does not offer a changes list yet, so there is nothing to show here."
		}
		return m.box("Changes", m.th.PillKotare, []string{m.th.Text.Render(why), "", m.th.Muted.Render("Esc goes back.")}, m.w, bodyH, false, true)
	}
	iw := m.w - 4
	inner := bodyH - 2
	airy := bodyH >= 30
	const kindW, whenW = 9, 5
	pw := max(12, min(48, iw-3-kindW-whenW-4))
	var lines []string
	type fr struct{ line, idx, plen int }
	var frs []fr
	fi := 0
	for gi, g := range m.changes.Groups {
		if gi > 0 && airy {
			lines = append(lines, "")
		}
		role := g.Role
		if role == "" {
			role = "agent"
		}
		head := m.badge(m.roleBird(role), role)
		if g.Name != "" {
			head += m.th.Text.Render("  " + g.Name)
		} else if g.ID != "" {
			head += m.th.Muted.Render("  " + g.ID)
		}
		lines = append(lines, m.th.Nav.Render("▾ ")+head)
		for _, f := range g.Files {
			p := fitPathLeft(f.Path, pw)
			mark, ps := "  ", m.th.Text
			if fi == m.chSel {
				mark, ps = m.th.Bar.Render("▌")+" ", m.th.Select
			}
			row := mark + ps.Render(pad(p, pw)) + "  " + m.th.Muted.Render(pad(unknownText(f.Kind), kindW)) + " " + m.th.Muted.Render(f.When)
			frs = append(frs, fr{len(lines), fi, lipgloss.Width(p)})
			lines = append(lines, row)
			fi++
		}
		if len(g.Files) == 0 {
			lines = append(lines, "  "+m.th.Muted.Render("no files listed"))
		}
		for _, n := range groupNotes(g) {
			lines = append(lines, "  "+m.th.Muted.Render(n))
		}
	}
	if len(m.changes.Groups) == 0 {
		lines = append(lines, m.th.Muted.Render("No agent has changed a file yet."))
	}
	if d := m.changes.Dropped; droppedAny(d) {
		for _, p := range strings.Split(lipgloss.NewStyle().Width(max(10, iw)).Render(droppedText(d)), "\n") {
			lines = append(lines, m.th.Muted.Render(strings.TrimRight(p, " ")))
		}
	}
	if m.changes.Incomplete {
		lines = append(lines, m.th.Muted.Render("Some entries could not be read, so this list may be incomplete."))
	}
	// The footer is reserved: the Codex warning, the Enter note and the child's open action never scroll away.
	footer := []string{m.th.Muted.Render(codexMovesNote)}
	if m.chNote {
		footer = append(footer, m.th.Text.Render(m.changeNote()))
	}
	child := m.nChanges() > 0 && m.changeGroup(m.chSel).IsChild()
	if child {
		footer = append(footer, m.th.Muted.Render("o  "+ownersCopyLabel))
	}
	view := max(1, inner-len(footer))
	// Window: follows the selection until the owner scrolls (PgUp/PgDn, Home/End), so every content line is reachable.
	off := 0
	for _, f := range frs {
		if f.idx == m.chSel && f.line >= view-1 {
			off = f.line - view + 2
		}
	}
	maxOff := max(0, len(lines)-view)
	if m.chScrolled {
		off = m.chTop
	}
	off = max(0, min(off, maxOff))
	if st := m.st; st != nil {
		st.chOff, st.chMax = off, maxOff
		for _, f := range frs {
			y := f.line - off
			if y >= 0 && y < view {
				st.regions = append(st.regions, region{y: st.bodyTop + 1 + y, x0: 2, x1: 1000, key: "row", idx: f.idx})
				if !m.changes.Groups[m.groupOf(f.idx)].IsChild() { // only the owner's own agent opens on a path click
					st.regions = append(st.regions, region{y: st.bodyTop + 1 + y, x0: 4, x1: 4 + f.plen, path: m.changeFile(f.idx).Path, idx: f.idx})
				}
			}
		}
		if child {
			st.regions = append(st.regions, region{y: st.bodyTop + 1 + view + len(footer) - 1, x0: 2, x1: 1000, key: "o"})
		}
	}
	end := min(len(lines), off+view)
	window := append([]string(nil), lines[min(off, len(lines)):end]...)
	for len(window) < view {
		window = append(window, "")
	}
	window = append(window, footer...)
	return m.box(fmt.Sprintf("Changes · %s, %s", plural(m.nChanges(), "file", "files"), plural(len(m.changes.Groups), "agent", "agents")), m.th.PillKotare, window, m.w, bodyH, false, false)
}

// groupOf returns the group index owning a flattened file index.
func (m Model) groupOf(i int) int {
	for gi, g := range m.changes.Groups {
		if i < len(g.Files) {
			return gi
		}
		i -= len(g.Files)
	}
	return 0
}

func droppedAny(d DroppedAgents) bool {
	return d.Count != 0 || d.Files != 0 || d.Commands != 0 || d.Outside != 0 || d.Unreadable != 0
}

func totalOrUnknown(n int) string {
	if n < 0 {
		return "unknown"
	}
	return fmt.Sprintf("%d", n)
}

// droppedText shows every total the core reported; an unreported one says "unknown", never zero.
func droppedText(d DroppedAgents) string {
	who := "Some agents"
	switch {
	case d.Count == 1:
		who = "1 more agent"
	case d.Count > 1:
		who = fmt.Sprintf("%d more agents", d.Count)
	}
	return fmt.Sprintf("%s not shown (files %s, commands %s, outside the project %s, unreadable %s).", who,
		totalOrUnknown(d.Files), totalOrUnknown(d.Commands), totalOrUnknown(d.Outside), totalOrUnknown(d.Unreadable))
}
