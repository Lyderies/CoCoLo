package main

import (
	"fmt"
	"regexp"
	"strings"
)

// Nonmonetary goal budgets; ceiling -1 and nil kinds retain unreadable values.
// The engine's usage reserve is fixed at 80% in this version.
type CoreSettings struct {
	OwnerAsk         []string
	OwnerAskDropped  int
	GoalState        string
	Ceiling, Reserve int
	Health           string
}

// Keep these aligned with the goal writer's SAFE_NAME and core SECRET checks.
var settingKind = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,39}$`)
var settingSecretKey = regexp.MustCompile(`(?i)(^token$|_token$|^passphrase$|password|secret|transcript|authorization|api_key)`)
var settingSecretValue = regexp.MustCompile(`(?i)(bearer\s+\S+|\bsk-[A-Za-z0-9_-]{8,}|\bgh[pousr]_[A-Za-z0-9]{8,}|-----BEGIN[^-]*-----|\b[0-9a-fA-F]{24,}\b|\b[A-Za-z0-9_-]{40,}|\b(?:password|passwd|passphrase|secret|token|api[_-]?key|authorization)\b\s*[:=]\s*(?:(?:bearer|basic|token)\s+)?\S+)`)

func parseCoreSettings(raw any) *CoreSettings {
	s := &CoreSettings{Ceiling: -1, Reserve: 80, Health: "unknown"}
	m := asMap(raw)
	if list, ok := m["owner_ask"].([]any); ok && len(list) <= 40 {
		s.OwnerAsk = []string{}
		for _, item := range list {
			kind, ok := item.(string)
			if !ok || !settingKind.MatchString(kind) || settingSecretKey.MatchString(kind) || settingSecretValue.MatchString(kind) {
				s.OwnerAskDropped++
				continue
			}
			s.OwnerAsk = append(s.OwnerAsk, kind)
		}
	}
	switch state, _ := m["goal_state"].(string); state {
	case "draft", "running", "paused", "done", "stopped":
		s.GoalState = state
	}
	limits := asMap(m["limits"])
	integer := func(v any, low, high int) int {
		f, ok := v.(float64)
		if ok && f >= float64(low) && f <= float64(high) && f == float64(int(f)) {
			return int(f)
		}
		return -1
	}
	s.Ceiling = integer(limits["goal_ceiling"], 1, 6)
	if dropped := integer(m["owner_ask_dropped"], 0, 40); dropped >= 0 {
		s.OwnerAskDropped += dropped
	}
	if limits["health"] == "not available yet" {
		s.Health = "not available yet"
	}
	return s
}

func (m Model) coreSettingLines() []string {
	p := parseCoreSettings(nil)
	if m.settings != nil && m.settings.Policy != nil {
		p = m.settings.Policy
	}
	lines := []string{"Read only. These settings belong to the core."}
	if m.settingsPage == "owner_ask" {
		if p.GoalState != "" && p.GoalState != "running" {
			lines = append(lines, "Goal state: "+p.GoalState+".")
		}
		switch {
		case p.OwnerAsk == nil:
			lines = append(lines, "Owner-ask rules: unknown.")
		case len(p.OwnerAsk) == 0:
			lines = append(lines, "No question kinds are listed for asking the owner.")
		default:
			intro := "Listed owner-ask kinds:"
			if p.GoalState == "running" {
				intro = "The goal may ask the owner about:"
			}
			lines = append(lines, intro)
			for _, kind := range p.OwnerAsk {
				lines = append(lines, "• "+strings.ReplaceAll(kind, "_", " "))
			}
		}
		if p.OwnerAskDropped > 0 {
			lines = append(lines, fmt.Sprintf("%d invalid entries omitted.", p.OwnerAskDropped))
		}
		return lines
	}
	ceiling, reserve := "Goal launch limit: unknown.", "Usage reserve threshold: unknown."
	if p.Ceiling >= 1 {
		ceiling = fmt.Sprintf("At most %d goal units may run at once.", p.Ceiling)
	}
	if p.Reserve >= 0 {
		reserve = "Usage reserve threshold: 80% of the provider's usage window (fixed in this version)."
	}
	return append(lines, ceiling, reserve, "Health limit settings: "+p.Health+".")
}

func (m Model) coreSettingRows() []string {
	var lines []string
	for _, line := range m.coreSettingLines() {
		lines = append(lines, m.wrapped(m.th.Text, line)...)
	}
	return lines
}

func (m Model) coreSettingView(h int) []string {
	lines := m.coreSettingRows()
	room := max(1, h-4)
	off := min(m.settingsCur, max(0, len(lines)-room))
	visible := append([]string{}, lines[off:min(len(lines), off+room)]...)
	visible = append(visible, m.th.Nav.Render("↑↓ / PgUp PgDown scroll · Esc back"))
	return m.box("Settings · "+settingLabel(m.settingsPage), m.th.PillKotare, visible, m.w, h, false, true)
}
