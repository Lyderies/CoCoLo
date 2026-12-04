package main

import (
	tea "charm.land/bubbletea/v2"
	"strings"
	"unicode"
	"unicode/utf8"
)

func goalInput(s string) string {
	s = strings.Map(func(r rune) rune {
		if r == '\n' || r == '\t' || !unicode.IsControl(r) {
			return r
		}
		return -1
	}, s)
	if len(s) > 256*1024 {
		s = s[:256*1024]
		for !utf8.ValidString(s) {
			s = s[:len(s)-1]
		}
	}
	return s
}
func (m Model) goalFormKey(k tea.KeyPressMsg) (tea.Model, tea.Cmd) {
	switch k.String() {
	case "esc":
		m.view = "goal"
		m.goalChoiceFocus, m.goalChoice = false, 0
		m.goalText = ""
	case "backspace":
		r := []rune(m.goalText)
		if len(r) > 0 {
			m.goalText = string(r[:len(r)-1])
		}
	case "alt+enter", "shift+enter":
		m.goalText = m.limitGoalInput(m.goalText + "\n")
	case "enter":
		text := strings.TrimSpace(m.limitGoalInput(m.goalText))
		if text == "" {
			return m, nil
		}
		method, p := "goal.create", map[string]any{"text": text, "draft": true}
		switch m.goalForm {
		case "import":
			method, p = "goal.import", map[string]any{"markdown": text}
		case "edit":
			if m.goal == nil {
				return m, nil
			}
			method, p = "goal.update", map[string]any{"id": m.goal.ID, "change": map[string]any{"text": text}}
		case "stop":
			if m.goal == nil {
				return m, nil
			}
			method, p = "goal.stop", map[string]any{"id": m.goal.ID, "reason": text}
		}
		return m.sendGoal(controlPrompt{Method: method, GoalParams: p})
	default:
		if k.Text != "" {
			m.goalText = m.limitGoalInput(m.goalText + k.Text)
		}
	}
	return m, nil
}
func (m Model) sendGoal(p controlPrompt) (Model, tea.Cmd) {
	if m.controlBusy {
		return m, nil
	}
	if _, ok := m.core.(GoalCore); !ok {
		m.toast, m.toastAt = "Connect to a core that supports goals before requesting this action.", m.ticks
		return m, nil
	}
	m.controlBusy = true
	return m.beginMutation(func(m Model) (Model, tea.Cmd) {
		return m.spawn(func(c Core) func(Model) Model {
			r, e := c.(GoalCore).GoalCommand(p.Method, p.GoalParams, p.ConfirmID)
			return func(m Model) Model {
				m.controlBusy = false
				m = m.endMutation()
				m.control = nil
				if e != nil {
					m.toast = "Goal request was not accepted: " + plainReason(e)
					if _, ok := e.(*UncertainError); ok {
						m.toast = "The reply was lost; whether this goal action was requested is unknown. Read the core before trying again."
					}
					m.toastAt = m.ticks
					return m.readToFindOut()
				}
				if r.ConfirmID != "" {
					p.ConfirmID = r.ConfirmID
					p.ID = str(p.GoalParams["id"])
					m.control = &p
					return m
				}
				m.goalText = ""
				m.goalForm = ""
				m.view = "goal"
				m.goalChoiceFocus, m.goalChoice = false, 0
				m.goalLoaded = false
				m.toast, m.toastAt = "Requested; waiting for the runner to report the goal result.", m.ticks
				return m.readToFindOut()
			}
		})
	})
}
func (m Model) goalKey(s string) (tea.Model, tea.Cmd) {
	if s == "esc" || s == "q" {
		if m.view == "goal_step" || m.view == "decisions" {
			m.view = "goal"
		} else {
			m.view = "home"
		}
		m.goalScroll = 0
		return m, nil
	}
	if s == "ctrl+d" {
		m.view = "decisions"
		m.goalScroll = 0
		if m.fetching {
			return m, nil
		}
		return m.startRead()
	}
	switch s {
	case "pgdown":
		m.goalScroll += max(1, m.h-12)
		return m, nil
	case "pgup":
		m.goalScroll = max(0, m.goalScroll-max(1, m.h-12))
		return m, nil
	case "home":
		m.goalScroll = 0
		return m, nil
	case "end":
		m.goalScroll = 10000
		return m, nil
	}
	if m.view == "goal" {
		if m.goal != nil && m.goal.State == "draft" {
			if s == "tab" {
				m.goalChoiceFocus = !m.goalChoiceFocus
				if m.goalChoiceFocus {
					m.goalChoice = 0
				}
				return m, nil
			}
			if m.goalChoiceFocus {
				switch s {
				case "up", "k":
					m.goalChoice = max(0, m.goalChoice-1)
					return m, nil
				case "down", "j":
					m.goalChoice = min(2, m.goalChoice+1)
					return m, nil
				case "enter":
					s = []string{"a", "e", "x"}[m.goalChoice]
					m.goalChoiceFocus = false
				}
			}
		}
		switch s {
		case "n", "i":
			m.goalText = ""
			m.goalForm = "new"
			if s == "i" {
				m.goalForm = "import"
			}
			m.view = "goal_form"
		case "e":
			if m.goal != nil {
				m.goalForm, m.goalText, m.view = "edit", m.goal.Text, "goal_form"
			}
		case "s":
			if m.goal != nil {
				m.goalForm, m.goalText, m.view = "stop", "", "goal_form"
			}
		case "p", "r", "a":
			if m.goal != nil {
				method := map[string]string{"p": "goal.pause", "r": "goal.resume", "a": "goal.approve"}[s]
				return m.sendGoal(controlPrompt{Method: method, GoalParams: map[string]any{"id": m.goal.ID}})
			}
		case "[", "]":
			if m.goal != nil && (m.goalReason != "" || len(m.goal.Steps) > 40) {
				m.toast, m.toastAt = "Cannot reorder: the step list is incomplete. Read the complete goal in the core first.", m.ticks
				return m, nil
			}
			if m.goal != nil && m.goalSel >= 0 && m.goalSel < len(m.goal.Steps) {
				target := m.goalSel - 1
				if s == "]" {
					target = m.goalSel + 1
				}
				if target >= 0 && target < len(m.goal.Steps) {
					order := make([]string, len(m.goal.Steps))
					for i, step := range m.goal.Steps {
						order[i] = step.ID
					}
					order[m.goalSel], order[target] = order[target], order[m.goalSel]
					return m.sendGoal(controlPrompt{Method: "goal.update", GoalParams: map[string]any{"id": m.goal.ID, "change": map[string]any{"step_order": order}}})
				}
			}
		case "x":
			if m.goal != nil && m.goal.State == "draft" {
				return m.sendGoal(controlPrompt{Method: "goal.stop", GoalParams: map[string]any{"id": m.goal.ID, "reason": "Owner cancelled the draft"}, DraftCancel: true})
			}
		case "up", "k":
			m.goalSel = max(0, m.goalSel-1)
		case "down", "j":
			if m.goal != nil {
				m.goalSel = min(max(0, len(m.goal.Steps)-1), m.goalSel+1)
			}
		case "enter":
			if m.goal != nil && m.goalSel < len(m.goal.Steps) {
				m.goalStepID = m.goal.Steps[m.goalSel].ID
				m.goalStep = nil
				m.view = "goal_step"
				m.goalScroll, m.goalItem, m.goalPart = 0, 0, 0
			}
		}
		return m, nil
	}
	if m.view == "decisions" {
		qs := orderedQuestions(m.goalQuestions)
		m.goalQuestionSel = min(m.goalQuestionSel, max(0, len(qs)-1))
		switch s {
		case "up", "k":
			m.goalQuestionSel = max(0, m.goalQuestionSel-1)
		case "down", "j":
			m.goalQuestionSel = min(max(0, len(qs)-1), m.goalQuestionSel+1)
		case "enter":
			if len(qs) > 0 {
				q := qs[m.goalQuestionSel]
				if q.Answered == "" {
					m.dec = goalDecision(q)
					m.pending, m.modal, m.modalID, m.cursor = true, true, q.ID, 0
				}
			}
		case "?":
			if len(qs) > 0 {
				m.toast, m.toastAt = clean(qs[m.goalQuestionSel].Why), m.ticks
			}
		}
		return m, nil
	}
	if m.goalStep == nil {
		return m, nil
	}
	step := m.goalStep
	count := len(step.Checks)
	if m.goalPart == 1 {
		count = len(step.Units)
	}
	switch s {
	case "e":
		m.toast, m.toastAt = "To change a step title, ask the orchestrator for revised steps. This core supports step order changes from Goal with [ and ].", m.ticks
	case "tab":
		m.goalPart = 1 - m.goalPart
		m.goalItem = 0
	case "up", "k":
		m.goalItem = max(0, m.goalItem-1)
	case "down", "j":
		m.goalItem = min(max(0, count-1), m.goalItem+1)
	case "o", "y":
		if m.goalPart == 0 && m.goalItem < len(step.Checks) {
			c := step.Checks[m.goalItem]
			if s == "o" && c.Path != "" {
				return m.openFile(c.Path)
			}
			if s == "y" {
				m.lastCopy = clean(c.Evidence)
				return m, tea.SetClipboard(m.lastCopy)
			}
		}
	case "enter":
		if m.goalPart == 1 && m.goalItem < len(step.Units) {
			id := step.Units[m.goalItem].ID
			for _, u := range m.allRuns() {
				if u.ID == id {
					m = m.openUnit(u, "goal_step")
					return m, nil
				}
			}
			m.toast, m.toastAt = "This CoBit is no longer in the core run list.", m.ticks
		}
	}
	return m, nil
}
func (m Model) goalView(h int) []string {
	w := max(1, m.w-4)
	var text, title string
	switch m.view {
	case "goal_form":
		title = "Goal · " + m.goalForm
		text = "Write in plain words, or paste Markdown to import.\nEnter submit · Alt+Enter newline · Esc cancel\n"
		for _, line := range strings.Split(m.goalText, "\n") {
			text += clean(line) + "\n"
		}
	case "goal_step":
		title = "Step"
		if m.goalStep != nil {
			text = RenderStep(m.th, *m.goalStep, w)
			if m.goalPart == 0 && m.goalItem < len(m.goalStep.Checks) {
				text = "Selected check: " + clean(m.goalStep.Checks[m.goalItem].ID) + "\n" + text
			}
			if m.goalPart == 1 && m.goalItem < len(m.goalStep.Units) {
				text = "Selected CoBit: " + clean(m.goalStep.Units[m.goalItem].ID) + "\n" + text
			}
		} else {
			text = "Waiting for the core to report this step."
		}
	case "decisions":
		title = "Decisions"
		text = RenderDecisionsInbox(m.th, m.goalQuestions, w)
		if m.goalQuestionSel < len(m.goalQuestions) {
			text = "Selected question: " + clean(m.goalQuestions[m.goalQuestionSel].ID) + "\n" + text
		}
	default:
		title = "Goal"
		if m.goal != nil {
			g := *m.goal
			g.Questions = m.goalQuestions
			if m.goalSel >= 0 && m.goalSel < len(g.Steps) {
				g.SelectedStep = g.Steps[m.goalSel].ID
			}
			text = RenderGoal(m.th, g, w)
			if m.goalSel < len(g.Steps) {
				text = "Selected step: " + clean(g.Steps[m.goalSel].ID) + "\n" + text
			}
			if g.State == "draft" {
				choices := "Draft preview · Tab choices/steps · Enter choose / inspect step\n"
				for i, choice := range []string{"Approve (recommended)", "Change", "Cancel"} {
					marker := "  "
					if m.goalChoiceFocus && m.goalChoice == i {
						marker = "> "
					}
					choices += marker + choice + "\n"
				}
				text = choices + text
			}
		} else {
			text = "No goal yet. Press n for a new goal or i to import one."
			if m.goalReason != "" && !m.goalAbsent {
				text = "Waiting for a successful goal read from the core."
			}
		}
	}
	var lines []string
	if m.goalReason != "" {
		lines = append(lines, m.wrapped(m.th.Attn, m.goalReason)...)
	}
	if m.coreErr != "" {
		lines = append(lines, m.wrapped(m.th.Attn, m.coreErr)...)
	}
	if m.toast != "" {
		lines = append(lines, m.wrapped(m.th.Attn, clean(m.toast))...)
	}
	lines = append(lines, strings.Split(text, "\n")...)
	room := max(1, h-4)
	off := min(max(0, m.goalScroll), max(0, len(lines)-room))
	// Selection follows its row while browsing; page scrolling keeps an independent offset.
	lines = append([]string{m.th.Nav.Render("↑↓ select · PgUp/PgDown scroll · Esc back")}, lines[off:]...)
	return m.box(title, m.th.PillTui, lines, m.w, h, false, true)
}
func (m Model) goalKeyItems() []kitem {
	if m.view == "goal_form" {
		return []kitem{{"Enter submit", "enter"}, {"Alt+Enter newline", "alt+enter"}, {"Esc cancel", "esc"}}
	}
	if m.view == "decisions" {
		return []kitem{{"↑↓ select", ""}, {"Enter answer", "enter"}, {"? why", "?"}, {"PgUp/PgDown scroll", ""}, {"Esc Goal", "esc"}}
	}
	if m.view == "goal_step" {
		return []kitem{{"Tab checks/CoBits", "tab"}, {"↑↓ select", ""}, {"Enter CoBit", "enter"}, {"o evidence", "o"}, {"y copy", "y"}, {"PgUp/PgDown scroll", ""}, {"Esc Goal", "esc"}}
	}
	if m.goal != nil && m.goal.State == "draft" {
		return []kitem{{"Tab choices/steps", "tab"}, {"↑↓ select", ""}, {"Enter choose/step", "enter"}, {"a approve", "a"}, {"e change", "e"}, {"x cancel draft", "x"}, {"[ / ] reorder", ""}, {"Esc Home", "esc"}}
	}
	return []kitem{{"Enter step", "enter"}, {"Ctrl+D decisions", "ctrl+d"}, {"n new", "n"}, {"i import", "i"}, {"a approve", "a"}, {"e change", "e"}, {"[ / ] reorder", ""}, {"p pause", "p"}, {"r resume", "r"}, {"s stop", "s"}, {"Esc Home", "esc"}}
}

// Keep wire choices separate from their sanitized presentation in the existing modal.
func goalDecision(q GoalQuestion) *Decision {
	d := &Decision{ID: q.ID, Text: clean(q.Text), Reason: clean(q.Why)}
	for i, text := range q.Options {
		d.Options = append(d.Options, Option{Text: clean(text), Send: text, Recommended: goalRecommended(q, i)})
	}
	return d
}

// The core limits stop reasons by bytes; trim only at a valid UTF-8 boundary.
func (m Model) limitGoalInput(s string) string {
	s = goalInput(s)
	if m.goalForm == "stop" && len(s) > 2000 {
		s = s[:2000]
		for !utf8.ValidString(s) {
			s = s[:len(s)-1]
		}
	}
	return s
}
