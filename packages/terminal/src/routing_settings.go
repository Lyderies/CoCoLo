package main

import (
	"encoding/json"
	"strings"

	tea "charm.land/bubbletea/v2"
)

// The core enforces owner scope and binds its confirmation to the complete routing table.
// The terminal neither mints tokens nor falls back to a local policy writer.
type RoutingCore interface {
	RoutingSet(Routing, string) (ControlReply, error)
}

func parseRouting(res map[string]any) *Routing {
	raw, ok := res["routing"].(map[string]any)
	if !ok {
		return nil
	}
	b, err := json.Marshal(raw)
	if err != nil {
		return nil
	}
	var r Routing
	if json.Unmarshal(b, &r) != nil || r.Profile == "" || len(r.Rows) != 9 {
		return nil
	}
	return &r
}

// Decoding is deliberately separate from editor compatibility. The raw saved value survives
// even when a future provider, field or schema cannot be edited by this terminal.
func (m Model) routingEditable() bool {
	r := m.coreRoutingChoice
	if r == nil || !includes(profileNames, r.Profile) || validateRows(r.Rows, m.capsNow()) != nil {
		return false
	}
	for _, p := range r.Providers {
		if len(m.capsNow()[p]) == 0 {
			return false
		}
	}
	if raw, ok := m.coreRoutingRaw.(map[string]any); ok {
		for key := range raw {
			if !includes([]string{"profile", "providers", "rows", "Profile", "Providers", "Rows", "set_by", "ts"}, key) {
				return false
			}
		}
		for _, value := range asList(raw["rows"]) {
			row, ok := value.(map[string]any)
			if !ok {
				return false
			}
			for key := range row {
				if !includes([]string{"task", "provider", "model", "effort", "fallback"}, key) {
					return false
				}
			}
		}
	}
	return true
}

func (m Model) savedRoutingLines() []string {
	lines := []string{"CoCoLo could not show this routing table here; it is unchanged", "Saved core routing · read-only"}
	if m.coreRoutingReason != "" {
		lines = append(lines, clean(m.coreRoutingReason))
	}
	lines = append(lines, "Update CoCoLo to edit this saved table, then return to Settings. Enter details shows the saved data.")
	if m.coreRoutingChoice != nil {
		lines = append(lines, "Saved profile: "+stripControl(m.coreRoutingChoice.Profile))
		for _, r := range m.coreRoutingChoice.Rows {
			lines = append(lines, stripControl(r.Task+": "+r.Provider+" · "+r.Model+" · "+r.Effort+" · fallback: "+r.Fallback))
		}
	}
	if m.routingDetails && m.coreRoutingRaw != nil {
		b, err := json.Marshal(m.coreRoutingRaw)
		if err == nil {
			lines = append(lines, stripControl(string(b)))
		}
	}
	var out []string
	for _, line := range lines {
		out = append(out, strings.Split(line, "\n")...)
	}
	return out
}
func (m Model) openRouting() Model {
	if m.core == nil || m.coreErr != "" {
		m.toast, m.toastAt = "Connect to the core before changing models and effort.", m.ticks
		return m
	}
	if m.coreRoutingReason != "" || ((m.coreRoutingRaw != nil || m.coreRoutingChoice != nil) && !m.routingEditable()) {
		m.view, m.settingsPage, m.reportScroll = "settings", "routing_saved", 0
		m.routingEditing = false
		m.routingDetails = false
		return m
	}
	if m.coreRoutingChoice == nil {
		m.routingEditing = true
		m.su.prev = "settings"
		m = m.initProviders()
		m.view = "setup"
		if m.exists == nil || m.haveCLI == nil {
			m.queue(m.probeCmd())
		}
		m = m.enterStep(2)
		m.su.msg = "No saved core routing is available. Choose providers, then a profile; only the core can save it."
		return m
	}
	m.routingEditing = true
	m.su.prev = "settings"
	m.su.on = map[string]bool{}
	for _, p := range m.coreRoutingChoice.Providers {
		m.su.on[p] = true
	}
	m.view = "setup"
	m = m.enterStep(3)
	for i, n := range profileNames {
		if n == m.coreRoutingChoice.Profile {
			m.su.cur = i
		}
	}
	return m
}
func (m Model) sendRouting(p controlPrompt) (Model, tea.Cmd) {
	if m.controlBusy {
		return m, nil
	}
	if _, ok := m.core.(RoutingCore); !ok {
		m.toast, m.toastAt = "This core cannot save routing yet.", m.ticks
		return m, nil
	}
	m.controlBusy = true
	return m.beginMutation(func(m Model) (Model, tea.Cmd) {
		return m.spawn(func(c Core) func(Model) Model {
			r, err := c.(RoutingCore).RoutingSet(*p.Routing, p.ConfirmID)
			return func(m Model) Model {
				m.controlBusy = false
				m = m.endMutation()
				m.control = nil
				if err != nil {
					m.toast = "Routing was not saved: " + plainReason(err)
					if _, ok := err.(*UncertainError); ok {
						m.toast = "The reply was lost; whether routing was saved is unknown. Read the core before trying again."
						m.coreRoutingChoice = nil
					}
					m.toastAt = m.ticks
					return m.readToFindOut()
				}
				if r.ConfirmID != "" {
					p.ConfirmID = r.ConfirmID
					m.control = &p
					return m
				}
				m.coreRoutingChoice = p.Routing
				if p.Setup {
					return m.finishPersonalSetup("Personal setup and core routing saved.")
				}
				m.toast, m.toastAt = "Routing saved by the core.", m.ticks
				return m.readToFindOut()
			}
		})
	})
}

func (m Model) finishPersonalSetup(text string) Model {
	return m.savePrefs(func(r map[string]any) { r["setup_done"] = true }, func(p *prefs) { p.SetupDone = true }, func(m Model, err error) Model {
		if err != nil {
			return toastSaveErr(m, err)
		}
		m = m.leaveSetup()
		m.toast, m.toastAt = text, m.ticks
		return m
	})
}
