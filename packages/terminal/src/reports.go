package main

import (
	"charm.land/lipgloss/v2"
	"fmt"
	"sort"
	"strings"
)

func parseUsageReport(r map[string]any) *UsageReport {
	if r == nil {
		return nil
	}
	rows, ok := r["models"].([]any)
	if !ok {
		return nil
	}
	sources := asMap(r["sources"])
	if sources != nil && sources["ledger"] != true && sources["project_store"] != true {
		return &UsageReport{Unavailable: true}
	}
	window := asMap(r["window"])
	report := &UsageReport{Since: str(window["since"]), Until: str(window["until"]), Truncated: r["truncated"] == true,
		Partial: sources != nil && (sources["ledger"] != true || sources["project_store"] != true)}
	for _, row := range rows {
		v := asMap(row)
		report.Models = append(report.Models, UsageModel{Provider: str(v["provider"]), Model: str(v["model"]), Runs: int(num(v["runs"], -1)), Complete: int(num(v["runs_with_complete_usage"], -1)), Input: int(num(v["input_tokens"], -1)), Output: int(num(v["output_tokens"], -1)), CacheRead: int(num(v["cache_read_input_tokens"], -1)), CacheCreation: int(num(v["cache_creation_input_tokens"], -1))})
	}
	return report
}
func parseCapacity(r map[string]any) *CapacityInfo {
	c := &CapacityInfo{Reason: str(r["capacity_reason"])}
	if rows := asMap(r["capacity"]); rows != nil {
		c.Known = true
		for name, row := range rows {
			v := asMap(row)
			limit, present := v["limit"]
			if name == "run_slots" {
				c.Rows = append(c.Rows, CapacityRow{"stuck run slots", int(num(v["stuck"], -1)), int(num(limit, -1)), present && limit == nil})
			} else {
				c.Rows = append(c.Rows, CapacityRow{strings.ReplaceAll(name, "_", " "), int(num(v["live"], -1)), int(num(limit, -1)), present && limit == nil})
			}
		}
		sort.Slice(c.Rows, func(i, j int) bool { return c.Rows[i].Name < c.Rows[j].Name })
	}
	c.Bottlenecks = strList(r["bottlenecks"])
	for _, row := range asList(r["warnings"]) {
		v := asMap(row)
		c.Warnings = append(c.Warnings, Finding{str(v["code"]), str(v["text"])})
	}
	return c
}
func exactCount(n int) string {
	if n < 0 {
		return "unknown"
	}
	return fmt.Sprint(n)
}
func (m Model) reportCountLines() []string {
	if m.runCounts == nil || m.runCounts.Counts == nil {
		return []string{"Run counts: unknown"}
	}
	keys := make([]string, 0, len(m.runCounts.Counts))
	for k := range m.runCounts.Counts {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	var parts []string
	for _, k := range keys {
		label := strings.ReplaceAll(k, "_", " ")
		switch k {
		case "agent_bound":
			label = "started child runs"
		case "deadlines_observed":
			label = "time limits reached"
		}
		parts = append(parts, clean(label)+": "+exactCount(m.runCounts.Counts[k]))
	}
	lines := wrapWords("Saved snapshot · this orchestration · "+m.runCounts.Projection.when()+" · not current", max(1, m.w-6))
	return append(lines, wrapWords("Run counts · "+strings.Join(parts, " · "), max(1, m.w-6))...)
}
func (m Model) capacityLines() []string {
	lines := []string{m.th.Nav.Render("Warnings")}
	if m.capacity == nil || !m.capacity.Known {
		lines = append(lines, "Preparation cleanup warnings: unknown")
	} else if len(m.capacity.Warnings) == 0 {
		lines = append(lines, "No capacity warnings reported.")
	}
	if m.capacity != nil {
		for _, w := range m.capacity.Warnings {
			lines = append(lines, wrapWords(w.Text, max(1, m.w-6))...)
		}
	}
	lines = append(lines, "", m.th.Nav.Render("Capacity"))
	if m.capacity == nil || !m.capacity.Known {
		lines = append(lines, "Capacity: unknown", "Bottleneck: unknown")
		if m.capacity != nil && m.capacity.Reason != "" {
			lines = append(lines, wrapWords(clean(m.capacity.Reason), max(1, m.w-6))...)
		}
		return lines
	}
	var parts []string
	for _, r := range m.capacity.Rows {
		limit := exactCount(r.Limit)
		if r.NoLimit {
			limit = "no limit set"
		}
		parts = append(parts, fmt.Sprintf("%s: %s/%s", r.Name, exactCount(r.Live), limit))
	}
	lines = append(lines, wrapWords(strings.Join(parts, " · "), max(1, m.w-6))...)
	lines = append(lines, "Bottleneck:")
	if len(m.capacity.Bottlenecks) == 0 {
		lines = append(lines, "No bottlenecks reported by the core.")
	}
	for _, text := range m.capacity.Bottlenecks {
		lines = append(lines, wrapWords(text, max(1, m.w-6))...)
	}
	return lines
}
func (m Model) usageReportLines() []string {
	r := m.usageReport
	lines := []string{m.th.Nav.Render("Whole project · child usage report")}
	lines = append(lines, wrapWords("Saved snapshot · "+r.Projection.when()+" · not current", max(1, m.w-6))...)
	if r.Unavailable {
		return append(lines, "Usage report: unknown — the report stores could not be read.")
	}
	lines = append(lines, wrapWords("Window: "+unknownText(r.Since)+" to "+unknownText(r.Until)+" (until excluded)", max(1, m.w-6))...)
	lines = append(lines, "Primary session: unknown (not reported)")
	if r.Partial {
		lines = append(lines, "Partial report; one report store could not be read. Missing usage is unknown.")
	}
	if r.Truncated {
		lines = append(lines, "Report is truncated; these totals cover only the reported rows.")
	}
	if len(r.Models) == 0 {
		lines = append(lines, "No child usage rows reported for this window.")
	}
	for _, row := range r.Models {
		lines = append(lines, "", m.th.Text.Render(unknownText(row.Provider)+" / "+unknownText(row.Model)))
		lines = append(lines, fmt.Sprintf("runs %s · %s/%s complete", exactCount(row.Runs), exactCount(row.Complete), exactCount(row.Runs)))
		if row.Complete == 0 {
			lines = append(lines, "tokens: unknown (no complete usage reported)")
		} else {
			lines = append(lines, wrapWords(fmt.Sprintf("input %s · output %s · cache read %s · cache creation %s", exactCount(row.Input), exactCount(row.Output), exactCount(row.CacheRead), exactCount(row.CacheCreation)), max(1, m.w-6))...)
			if row.Complete < row.Runs {
				lines = append(lines, "Partial totals; missing run usage is unknown.")
			}
		}
	}
	return lines
}

func wrapWords(text string, width int) []string {
	return strings.Split(lipgloss.NewStyle().Width(max(1, width)).Render(text), "\n")
}

func parseReportCounts(r map[string]any) *ReportCounts {
	result := &ReportCounts{Projection: parseProjection(r)}
	counts := asMap(r["counts"])
	admitted, report := counts["admitted"].(float64)
	if !report || admitted < 0 || r["incomplete"] == true {
		return result
	}
	result.Counts = map[string]int{}
	for name, value := range counts {
		if n, ok := value.(float64); ok {
			result.Counts[name] = int(n)
		}
	}
	return result
}

func parseProjection(r map[string]any) ReportProjection {
	p := asMap(r["projection"])
	return ReportProjection{AsOf: clean(str(p["as_of"])), TimeBasis: clean(str(p["time_basis"]))}
}

func (p ReportProjection) when() string {
	label := "report saved"
	if p.TimeBasis != "" {
		label = p.TimeBasis
	}
	return label + ": " + unknownText(p.AsOf)
}
