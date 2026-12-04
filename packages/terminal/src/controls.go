package main

import (
	"fmt"

	tea "charm.land/bubbletea/v2"
)

type ControlReply struct{ ConfirmID, CommandID string }
type ControlCore interface {
	Control(method, id, confirmID string) (ControlReply, error)
}
type controlPrompt struct {
	Method, ID, ConfirmID string
	Step                  int
	DraftCancel           bool
	GoalParams            map[string]any
	Routing               *Routing
	Setup                 bool
}

func controlLabel(method string) string {
	switch method {
	case "goal.approve":
		return "Approve this goal and its steps?"
	case "goal.import":
		return "Import this goal as a draft?"
	case "goal.update":
		return "Save this goal change?"
	case "goal.pause":
		return "Pause this goal? Running CoBits may finish."
	case "goal.resume":
		return "Resume this goal?"
	case "goal.stop":
		return "Stop this goal? Running CoBits may finish."
	case "routing.set":
		return "Save models and effort for each phase?"
	case "unit.cancel":
		return "Cancel this CoBit?"
	case "control.pause":
		return "Pause the orchestrator?"
	case "control.resume":
		return "Resume the orchestrator?"
	case "control.handoff":
		return "Hand off now?"
	case "control.stop":
		return "Stop the orchestrator?"
	}
	return "Confirm this action?"
}

func (m Model) requestControl(method, id string) (Model, tea.Cmd) {
	if m.controlBusy {
		return m, nil
	}
	if method == "unit.cancel" {
		u, ok := m.selUnit()
		if !ok || u.ID != id {
			return m, nil
		}
		if u.Kind == "native" {
			m.toast, m.toastAt = "CoCoLo cannot cancel a native agent here. Ask the orchestrator to stop it.", m.ticks
			return m, nil
		}
		if finishedUnit(u) {
			m.toast, m.toastAt = "This CoBit has already finished.", m.ticks
			return m, nil
		}
	}
	if _, ok := m.core.(ControlCore); !ok {
		m.toast, m.toastAt = "This core does not offer owner controls yet.", m.ticks
		return m, nil
	}
	return m.sendControl(controlPrompt{Method: method, ID: id})
}

// A confirmation is never automatically retried. Lost replies are uncertain;
// "requested" is not represented as an action already carried out by the runner.
func (m Model) sendControl(p controlPrompt) (Model, tea.Cmd) {
	m.controlBusy = true
	return m.beginMutation(func(m Model) (Model, tea.Cmd) {
		return m.spawn(func(c Core) func(Model) Model {
			reply, err := c.(ControlCore).Control(p.Method, p.ID, p.ConfirmID)
			return func(m Model) Model {
				m.controlBusy = false
				m = m.endMutation()
				if err != nil {
					m.control = nil
					if _, lost := err.(*UncertainError); lost {
						m.toast = "The reply was lost; it is unknown whether this action was requested."
					} else {
						m.toast = "Action not accepted: " + plainReason(err)
					}
					m.toastAt = m.ticks
					return m.readToFindOut()
				}
				if reply.ConfirmID != "" {
					p.ConfirmID = reply.ConfirmID
					m.control = &p
				} else {
					m.control = nil
					m.toast, m.toastAt = "Requested; waiting for the runner to report the result.", m.ticks
				}
				return m
			}
		})
	})
}

func (m Model) controlKey(s string) (tea.Model, tea.Cmd) {
	if m.controlBusy {
		return m, nil
	}
	switch s {
	case "esc":
		m.control = nil
	case "enter":
		p := *m.control
		if p.Method == "control.stop" && p.Step == 0 {
			p.Step = 1
			m.control = &p
			return m, nil
		}
		m.control = nil
		if p.GoalParams != nil {
			return m.sendGoal(p)
		}
		if p.Routing != nil {
			return m.sendRouting(p)
		}
		return m.sendControl(p)
	}
	return m, nil
}

func (m Model) controlView(bodyH int) []string {
	p := m.control
	lines := []string{m.th.Text.Render("The core asks for your confirmation before requesting this action.")}
	if p.ID != "" {
		label := "CoBit: "
		if p.GoalParams != nil {
			label = "Goal: "
		}
		lines = append(lines, m.th.Text.Render(label+p.ID))
	}
	if p.Method == "control.stop" {
		lines = append(lines, "", m.th.Attn.Render("Stopping can leave unfinished work. Enter twice to confirm."))
	}
	if p.Step > 0 {
		lines = append(lines, m.th.Attn.Render("Press Enter again to request the stop."))
	}
	label := controlLabel(p.Method)
	if p.DraftCancel {
		label = "Cancel this draft?"
		lines = append(lines, m.wrapped(m.th.Text, "The draft is kept in the goal history as stopped; nothing has run.")...)
	}
	lines = append(lines, "", m.th.Nav.Render("Enter confirm   Esc back"))
	return m.box(label, m.th.PillTui, lines, m.w, bodyH, false, true)
}

func (c *RPCClient) Control(method, id, confirmID string) (ControlReply, error) {
	switch method {
	case "unit.cancel", "control.pause", "control.resume", "control.handoff", "control.stop":
	default:
		return ControlReply{}, fmt.Errorf("this control is not supported")
	}
	p := map[string]any{}
	if id != "" {
		p["id"] = id
	}
	if confirmID != "" {
		p["confirm_id"] = confirmID
	}
	res, err := c.call(method, p)
	if ce, ok := err.(*CoreError); ok && ce.Code == "confirm_required" {
		token := str(res["confirm_id"])
		if token == "" {
			return ControlReply{}, fmt.Errorf("the core did not supply a confirmation")
		}
		return ControlReply{ConfirmID: token}, nil
	}
	if err != nil {
		return ControlReply{}, err
	}
	return ControlReply{CommandID: str(res["command_id"])}, nil
}
