package main

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
)

// TERM-7.R2.UNKNOWN: this is the captured runner's actual usage:"unknown" reply.
func TestS33cR2RealUnreadableUsage(t *testing.T) {
	m := s33cModel(t, "reports-unknown", "reports-unknown", false)
	m.view = "usage"
	m = m.reload()
	mustContain(t, "real unreadable report", screen(m, 160, 65), "Usage report: unknown")
}

// TERM-7.R2.UNKNOWN: numbers from one readable source must say they are partial.
func TestS33cR2PartialSource(t *testing.T) {
	for _, source := range []string{"ledger", "project_store"} {
		r := parseUsageReport(map[string]any{"models": []any{map[string]any{"provider": "codex", "model": "gpt-5.6-sol", "runs": float64(1), "runs_with_complete_usage": float64(1), "input_tokens": float64(42)}}, "sources": map[string]any{"ledger": source == "ledger", "project_store": source == "project_store"}})
		m := NewModel(true)
		m.usageReport = r
		m.w = 180
		mustContain(t, source, strings.Join(m.usageReportLines(), "\n"), "Partial report", "input 42")
	}
}

// TERM-6.R2.SNAPSHOT: stopped runners leave saved projections, not current counts/usage.
func TestS33cR2SavedReportWhenAndScope(t *testing.T) {
	m := s33cModel(t, "reports", "reports-pending", false)
	for _, view := range []string{"runs", "usage"} {
		m.view = view
		m = m.reload()
		all := screen(m, 180, 90)
		mustContain(t, view, all, "Saved snapshot", "not current", "2026-11-21T14:00:00Z")
		if view == "runs" {
			mustContain(t, view, all, "this orchestration")
		}
	}
}

// TERM-6.R2.KEYS and TERM-7.R2.MODELS/d590: new report strings obey each screen's rules.
func TestS33cR2ModelIsolationAndCountControls(t *testing.T) {
	model := "gpt-5.6-sol"
	escaped := "\x1b[31m" + model + "\x1b[0m\x07\n"
	counts := parseReportCounts(map[string]any{"counts": map[string]any{"admitted": float64(1), "agent_bound": float64(1), "current_active": float64(1), "deadlines_observed": float64(2), escaped: float64(1)}})
	snap := Snapshot{RunCounts: counts, UsageReport: &UsageReport{Models: []UsageModel{{Provider: "codex", Model: escaped}}}, Units: []Unit{moneyUnit()}}
	filtered := redactSnapshot(snap)
	if got := filtered.UsageReport.Models[0].Model; got != model {
		t.Fatalf("unsafe F3 model: %q", got)
	}
	for name := range filtered.RunCounts.Counts {
		if strings.ContainsAny(name, "\x1b\x07\n") || strings.Contains(name, model) {
			t.Fatalf("unsafe count name: %q", name)
		}
	}
	m := send(stubModel(&stubCore{snap: snap}), snapMsg{snap: snap})
	m.w, m.h, m.focus = 180, 90, 1
	for _, action := range []string{"", "d", "enter"} {
		if action != "" {
			m = key(m, action)
		}
		mustNotContain(t, "Home/details/CoBit", screen(m, 180, 90), model)
	}
	m.view = "runs"
	mustContain(t, "plain count labels", screen(m, 180, 90), "started child runs: 1", "time limits reached: 2")
	mustNotContain(t, "plain count labels", screen(m, 180, 90), "agent bound", "deadlines observed")
}

// TERM-9.R2.STARTUP/LIMIT: show the diagnostic reason and distinguish no configured limit.
func TestS33cR2CapacityReasonAndNoLimit(t *testing.T) {
	m := NewModel(true)
	m.w = 180
	m.capacity = parseCapacity(map[string]any{"capacity": "unknown", "capacity_reason": "The project service could not be reached."})
	mustContain(t, "capacity failure", strings.Join(m.capacityLines(), "\n"), "project service could not be reached")
	m.capacity = parseCapacity(map[string]any{"capacity": map[string]any{"results": map[string]any{"live": float64(2), "limit": nil}, "bytes": map[string]any{"live": float64(3)}}})
	all := strings.Join(m.capacityLines(), "\n")
	mustContain(t, "capacity limits", all, "results: 2/no limit set", "bytes: 3/unknown")
}

// TERM-6.R2.CLI: capture has compared the real in-process CLI runs with the report function.
func TestS33cR2CountCLIOracle(t *testing.T) {
	data, err := os.ReadFile("testdata/core-replies.json")
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		ReportOracles map[string]any `json:"report_oracles"`
	}
	if err := json.Unmarshal(data, &doc); err != nil {
		t.Fatal(err)
	}
	cli, present := doc.ReportOracles["counts_cli"]
	a, _ := json.Marshal(cli)
	b, _ := json.Marshal(doc.ReportOracles["counts"])
	if !present || string(a) != string(b) {
		t.Fatalf("missing/mismatched CLI counts: %s / %s", a, b)
	}
}
