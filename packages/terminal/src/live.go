package main

import (
	"errors"
	"fmt"
	"strings"
	"time"

	tea "charm.land/bubbletea/v2"
	"charm.land/lipgloss/v2"
)

// snapMsg carries one core read from the poll command back into Update.
type snapMsg struct {
	snap Snapshot
	err  error
	id   int   // generation: reads started before a project switch are dropped
	seq  int64 // read order: 0 = unordered
	// counted: this read held the read slot (started through startRead)
	counted bool
}

// workMsg carries the result of one core call that ran off the UI loop. fn applies it to the
// model; results from an older generation (a project that was switched away from) are dropped.
type workMsg struct {
	gen int
	fn  func(Model) Model
}

// connMsg is the result of dialling a project's core off the UI loop.
type connMsg struct {
	gen  int
	core Core
	err  error
	name string
}

// queue puts a command on the shared queue; Update and Init hand it to Bubble Tea.
func (m Model) queue(c tea.Cmd) {
	if c != nil {
		m.st.queued = append(m.st.queued, c)
	}
}

func (m Model) drain() tea.Cmd {
	q := m.st.queued
	m.st.queued = nil
	if len(q) == 0 {
		return nil
	}
	return tea.Batch(q...)
}

// spawn runs one core call (do) as a command: it never runs on the Update goroutine. do returns
// the function that applies its result to the model.
func (m Model) spawn(do func(c Core) func(Model) Model) (Model, tea.Cmd) {
	c, gen := m.core, m.gen
	if c == nil {
		return m, nil
	}
	m.busy++
	return m, func() tea.Msg { return workMsg{gen: gen, fn: do(c)} }
}

// connect attaches a core for a project through m.dial (nil dial = keep the current core). A new
// generation starts at once, so anything still in flight for the old project is ignored when it
// lands; the dial and the first read run as commands.
func (m Model) connect(p Project) Model {
	if m.dial == nil {
		return m
	}
	m.gen++
	if old := m.core; old != nil {
		m.queue(func() tea.Msg { _ = old.Close(); return nil })
	}
	m.core = nil
	m.resetData()
	m.busy, m.fetching, m.connecting, m.connFailed, m.connTries, m.appliedSeq = 0, false, true, false, 0, 0
	m.reads, m.muts, m.mutQ = 0, 0, nil
	dial, gen := m.dial, m.gen
	m.queue(func() tea.Msg {
		c, err := dial(p)
		return connMsg{gen: gen, core: c, err: err, name: p.Name}
	})
	return m
}

// redial tries the current project's core again (same generation: nothing on screen is reset).
func (m Model) redial() Model {
	p, dial, gen := *m.project, m.dial, m.gen
	m.connecting = true
	m.queue(func() tea.Msg {
		c, err := dial(p)
		return connMsg{gen: gen, core: c, err: err, name: p.Name}
	})
	return m
}

// onConn applies a finished dial.
func (m Model) onConn(msg connMsg) (Model, tea.Cmd) {
	if msg.gen != m.gen {
		if msg.core != nil {
			c := msg.core
			return m, func() tea.Msg { _ = c.Close(); return nil }
		}
		return m, nil
	}
	m.connecting = false
	m.afterRun = false
	var gate *sessionGate
	if errors.As(msg.err, &gate) { // not a failed dial: a screen the owner acts on (update offer, refusal, check)
		m.gate, m.view, m.connFailed, m.connTries = gate, "gate", false, 0
		return m, nil
	}
	var refusal *engineRefusal
	if errors.As(msg.err, &refusal) { // the engine refused the session (also on a retry after a timeout): always a refused gate
		m.gate, m.view, m.connFailed, m.connTries = &sessionGate{Kind: "refused", Text: clean2(refusal.Message), Action: clean2(refusal.Action)}, "gate", false, 0
		return m, nil
	}
	if msg.err != nil {
		m.coreErr = "Cannot reach the core for " + msg.name + ": " + plainReason(msg.err)
		// keep trying, slower each time (2 s, 4 s ... 30 s), so a core that starts later is found
		m.connFailed = true
		m.connTries++
		m.redialAt = m.ticks + min(pollEvery<<min(m.connTries, 4), 120)
		return m, nil
	}
	m.connFailed, m.connTries = false, 0
	if m.view == "gate" { // an update or check opened the project: on to Home
		m.view, m.gate = "home", nil
	}
	m.core = msg.core
	if m.firstRunRouting { // ONE-1: the session is open; now routing, limited to the providers setup returned
		m.firstRunRouting = false
		m = m.openFirstRouting()
	}
	return m.startRead()
}

func (m *Model) resetData() {
	m.goal, m.goalStep, m.goalQuestions = nil, nil, nil
	m.goalLoaded = false
	m.goalAbsent = false
	m.goalReason, m.goalStepID, m.goalForm, m.goalText = "", "", "", ""
	m.goalSel, m.goalQuestionSel, m.goalScroll = 0, 0, 0

	m.units, m.finished, m.dec, m.detail, m.changes, m.lines, m.sent, m.health = nil, 0, nil, nil, nil, nil, nil, nil
	m.completed, m.selectedID, m.detailBack, m.runSel = nil, "", "", 0
	m.control, m.controlBusy = nil, false
	m.install, m.settings = nil, nil
	m.coreRoutingChoice = nil
	m.coreRoutingRaw, m.coreRoutingReason = nil, ""
	m.routingEditing = false
	m.runCounts, m.usageReport, m.capacity, m.reportScroll = nil, nil, nil, 0
	m.state = NewModel(m.noColor).state
	m.coreErr, m.answeredID, m.pending, m.modal = "", "", false, false
	m.sel, m.chSel, m.unitOff = 0, 0, 0
}

func (m Model) opts() SnapOpts {
	o := SnapOpts{Changes: m.view == "changes"}
	if m.view == "install" || m.view == "settings" || m.view == "runs" || m.view == "usage" || includes([]string{"goal", "goal_step", "decisions"}, m.view) {
		o.Screen = m.view
	}
	if m.view == "goal_step" {
		o.GoalStep = m.goalStepID
	}
	if m.view == "details" || m.view == "cobit" {
		if u, ok := m.selUnit(); ok {
			o.DetailID = u.ID
		}
	}
	return o
}

// reload reads the core on the calling goroutine. Tests only: the terminal itself reads through
// fetchCmd/spawn so a slow core never blocks the UI.
func (m Model) reload() Model {
	if m.core == nil {
		return m
	}
	snap, err := m.core.Snapshot(m.opts())
	return m.apply(snap, err)
}

// fetchCmd reads the core off the UI loop (a read that holds no slot: Init and tests).
func (m Model) fetchCmd() tea.Cmd { return m.snapCmd(false) }

// readCmd is a read that holds the read slot; use startRead.
func (m Model) readCmd() tea.Cmd { return m.snapCmd(true) }

func (m Model) snapCmd(counted bool) tea.Cmd {
	c, o, gen := m.core, m.opts(), m.gen
	if c == nil {
		return nil
	}
	st := m.st
	return func() tea.Msg {
		sq := st.seq.Add(1) // numbered when the read starts: a later read is newer
		s, err := c.Snapshot(o)
		return snapMsg{snap: s, err: err, id: gen, seq: sq, counted: counted}
	}
}

func (m Model) apply(s Snapshot, err error) Model {
	if err != nil {
		m.retryAt = m.ticks + pollEvery // a failed read is retried on the poll rhythm, not every tick
		m.coreErr = "Cannot reach the core: " + plainReason(err) + ". Showing the last data."
		return m
	}
	// Preserve the inbox-selected question across polling, even when it is not the oldest.
	if m.view == "decisions" && m.modal && m.modalID != "" {
		for _, q := range s.GoalQuestions {
			if q.ID == m.modalID && q.Answered == "" {
				d := goalDecision(q)
				// redactSnapshot expects the original wire option text.
				for i := range d.Options {
					d.Options[i].Text = d.Options[i].Send
				}
				s.Decision = d
				break
			}
		}
	}
	s = redactSnapshot(s)
	if s.GoalRead {
		m.goalLoaded = true
		oldSelected := ""
		if m.goal != nil && m.goalSel >= 0 && m.goalSel < len(m.goal.Steps) {
			oldSelected = m.goal.Steps[m.goalSel].ID
		}
		m.goalReason = s.GoalReason
		m.goalAbsent = s.GoalAbsent
		if s.Goal != nil {
			m.goal = s.Goal
		} else if m.goal != nil && s.GoalReason != "" {
			m.goalReason += ". Showing last data."
		}
		if m.goal != nil {
			m.goalSel = min(max(0, m.goalSel), max(0, len(m.goal.Steps)-1))
			for i, step := range m.goal.Steps {
				if step.ID == oldSelected {
					m.goalSel = i
					break
				}
			}
		}
		if m.view == "goal_step" && s.GoalStep == nil {
			m.retryAt = m.ticks + pollEvery
		}
		if s.GoalStep != nil && s.GoalStep.ID == m.goalStepID {
			m.goalStep = s.GoalStep
		}
	}
	// Keep questions answered in this session visible even if the core drops them.
	if s.GoalQuestions != nil {
		seen := map[string]bool{}
		qs := append([]GoalQuestion(nil), s.GoalQuestions...)
		for _, q := range qs {
			seen[q.ID] = true
		}
		for _, q := range m.goalQuestions {
			if q.Answered != "" {
				for i := range qs {
					if qs[i].ID == q.ID {
						qs[i].Answered = q.Answered
					}
				}
			}
			if !seen[q.ID] && q.Answered != "" {
				qs = append(qs, q)
			}
		}
		m.goalQuestions = orderedQuestions(qs)
	}

	selectedRun := ""
	if runs := m.allRuns(); m.runSel >= 0 && m.runSel < len(runs) {
		selectedRun = runs[m.runSel].ID
	}
	m.completed = s.Completed
	m.usageReport = s.UsageReport
	if s.RunCounts != nil {
		m.runCounts = s.RunCounts
	}
	if s.Capacity != nil {
		m.capacity = s.Capacity
	}
	if s.Install != nil {
		m.install = s.Install
	}
	if s.Settings != nil {
		m.settings = s.Settings
		m.coreRoutingChoice = s.Routing
		m.coreRoutingRaw, m.coreRoutingReason = s.RoutingRaw, s.RoutingReason
	}
	m.coreErr = ""
	m.unitsUnknown = s.UnitsUnknown
	m.units, m.finished, m.state, m.health = s.Units, s.Finished, s.State, s.Health
	runs := m.allRuns()
	m.runSel = min(max(0, m.runSel), max(0, len(runs)-1))
	for i, u := range runs {
		if u.ID == selectedRun {
			m.runSel = i
			break
		}
	}
	if m.sel >= len(m.units) {
		m.sel = max(0, len(m.units)-1)
	}
	if s.Detail != nil {
		m.detail = s.Detail
	}
	if s.Changes != nil {
		oldFile, oldGroup := m.changeFile(m.chSel), m.changeGroup(m.chSel)
		m.changes = s.Changes
		if oldFile.Path != "" && (m.view == "changes") {
			found, idx := false, 0
			for _, g := range m.changes.Groups {
				for _, f := range g.Files {
					if g.ID == oldGroup.ID && f.Path == oldFile.Path {
						m.chSel, found = idx, true
					}
					idx++
				}
			}
			if !found {
				m.chNote = false
			}
		}
		if n := m.nChanges(); m.chSel >= n {
			m.chSel = max(0, n-1)
		}
	}
	prev := m.dec
	m.dec = s.Decision
	if m.modal && m.modalID != "" && (m.dec == nil || m.dec.ID != m.modalID) {
		m.modal = false // the decision shown was answered elsewhere or replaced
	}
	if m.dec == nil || m.dec.ID == m.answeredID {
		m.pending = false
		if m.dec == nil {
			m.answeredID = ""
		}
	} else {
		m.pending = true
		if prev == nil || prev.ID != m.dec.ID {
			m.decSeen, m.cursor = m.ticks, 0
		}
	}
	// conversation: the core's lines, then owner lines it does not list yet
	seen := map[string]bool{}
	for _, l := range s.Convo {
		if l.Who == "you" {
			seen[l.Text] = true
		}
	}
	var keep []Line
	for _, l := range m.sent {
		if !seen[l.Text] {
			keep = append(keep, l)
		}
	}
	m.sent = keep
	m.lines = append(append([]Line{}, s.Convo...), keep...)
	return m
}

// ensureDetail loads what the open view needs on the calling goroutine. Tests only; the terminal
// uses needDetail.
func (m Model) ensureDetail() Model {
	if m.core == nil {
		return m
	}
	switch m.view {
	case "details", "cobit":
		if u, ok := m.selUnit(); ok && (m.detail == nil || m.detail.ID != u.ID) {
			return m.reload()
		}
	case "install":
		if m.install == nil {
			return m.reload()
		}
	case "settings":
		if m.settings == nil {
			return m.reload()
		}
	case "goal":
		if !m.goalLoaded {
			return m.reload()
		}
	case "goal_step":
		if m.goalStep == nil || m.goalStep.ID != m.goalStepID {
			return m.reload()
		}
	case "changes":
		if m.changes == nil {
			return m.reload()
		}
	}
	return m
}

// needDetail asks (as a command) for what the open view needs and does not have: the selected
// unit's detail, the changes list. One read at a time, and not again in the same tick for the same
// need, so a failing core is retried on the poll rhythm rather than in a loop.
func (m Model) needDetail() (Model, tea.Cmd) {
	if m.core == nil || m.fetching {
		return m, nil
	}
	need := ""
	switch m.view {
	case "details", "cobit":
		if u, ok := m.selUnit(); ok && (m.detail == nil || m.detail.ID != u.ID) {
			need = m.view + u.ID
		}
	case "install":
		if m.install == nil {
			need = "install"
		}
	case "settings":
		if m.settings == nil {
			need = "settings"
		}
	case "goal":
		if !m.goalLoaded {
			need = m.view
		}
	case "goal_step":
		if m.goalStep == nil || m.goalStep.ID != m.goalStepID {
			need = m.view + m.goalStepID
		}
	case "changes":
		if m.changes == nil {
			need = "changes"
		}
	}
	key := fmt.Sprintf("%s@%d", need, m.ticks)
	if need == "" || key == m.ensureKey || m.ticks < m.retryAt {
		return m, nil
	}
	m.ensureKey = key
	return m.startRead()
}

func (m Model) selUnit() (Unit, bool) {
	if m.selectedID != "" && (m.view == "details" || m.view == "cobit" || m.view == "changes") {
		for _, u := range append(append([]Unit{}, m.units...), m.completed...) {
			if u.ID == m.selectedID {
				return u, true
			}
		}
		return Unit{}, false
	}
	if m.sel < 0 || m.sel >= len(m.units) {
		return Unit{}, false
	}
	return m.units[m.sel], true
}

func (m Model) pillFor(u Unit) (lipgloss.Style, string) {
	switch u.State {
	case "running":
		return m.th.PillRun, "RUNNING"
	case "waiting":
		return m.th.PillWait, "WAITING"
	case "":
		return m.th.PillWait, "UNKNOWN"
	}
	return m.th.PillWait, strings.ToUpper(u.State)
}

func (m Model) elapsedSec(u Unit) int {
	if u.Started.IsZero() {
		return -1
	}
	return max(0, int(m.now().Sub(u.Started).Seconds()))
}

func (m Model) elapsedText(u Unit) string {
	if s := m.elapsedSec(u); s >= 0 {
		return fmtDur(s)
	}
	return "-"
}

func (m Model) lastText(u Unit) string {
	if u.Last == "" {
		return "nothing recorded yet"
	}
	return u.Last
}

func (m Model) noActivityText() string {
	if m.detail != nil && m.detail.CallsUnknown {
		return "unknown"
	}
	if m.detail != nil && !m.detail.Available {
		return "The core does not report tool calls yet."
	}
	return "No tool calls recorded yet."
}

func clockOf(t time.Time) string { return t.Format("15:04") }

// copyText is what the y key copies on the current screen: a path or an id, never hidden text.
func (m Model) copyText() string {
	switch m.view {
	case "changes":
		return m.changeFile(m.chSel).Path
	case "cobit", "details", "home":
		if u, ok := m.selUnit(); ok {
			if u.Result != "" && m.view != "home" {
				return u.Result
			}
			return u.ID
		}
	}
	return ""
}

func (m Model) copyKey() (Model, tea.Cmd) {
	t := m.copyText()
	if t == "" {
		m.toast, m.toastAt = "Nothing to copy here", m.ticks
		return m, nil
	}
	m.lastCopy = t
	m.toast, m.toastAt = fmt.Sprintf("Copied: %s", t), m.ticks
	return m, tea.SetClipboard(t)
}

// openWindow gives the project its own terminal window: the choice is saved first (in turn with
// any other save), then the launcher runs as a command, off the UI loop.
func (m Model) openWindow(p Project) Model {
	return m.savePrefs(func(r map[string]any) { r["last_project"] = p.Path }, func(pp *prefs) { pp.LastProject = p.Path },
		func(m Model, saveErr error) Model { return m.launchWindow(p, saveErr) })
}

func (m Model) launchWindow(p Project, saveErr error) Model {
	w, gen, term := m.windows, m.gen, m.prefsNow().TerminalApp
	m.toast, m.toastAt = "Opening a window for "+p.Name+"…", m.ticks // the launcher waits for the window to report back
	m.busy++
	m.queue(func() tea.Msg {
		res, err := w.Show(p, term)
		return workMsg{gen: gen, fn: func(m Model) Model {
			if saveErr != nil && err == nil {
				m.toast, m.toastAt = "Could not save your settings: "+plainReason(saveErr), m.ticks
				return m
			}
			switch {
			case err != nil:
				m.toast = "Could not open a window for " + p.Name + ": " + plainReason(err)
			case res == WindowRaised:
				m.toast = p.Name + " is already open; its window is now in front."
			default:
				m.toast = "Opened a new window for " + p.Name + "."
				if note := windowTerminals[term].note; note != "" {
					m.toast += " " + note
				}
			}
			m.toastAt = m.ticks
			return m
		}}
	})
	return m
}
