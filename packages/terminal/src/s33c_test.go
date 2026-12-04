package main

import (
	"bufio"
	"encoding/json"
	"net"
	"os"
	"strings"
	"testing"
)

// Real captured core replies over an in-memory pipe: no OS socket or executable.
func s33cModel(t *testing.T, variant, capacity string, failHealth bool) Model {
	t.Helper()
	replies := map[string]contractCase{}
	for _, c := range coreContract(t) {
		if c.Variant == "populated" || c.Variant == "missing" {
			replies[c.Method] = c
		}
	}
	for _, c := range coreContract(t) {
		if c.Variant == variant || c.Method == "health.get" && c.Variant == capacity {
			replies[c.Method] = c
		}
	}
	if variant == "unreadable-usage" {
		replies["usage.get"] = contractCase{Result: map[string]any{"usage": map[string]any{"extra": map[string]any{"models": []any{}, "sources": map[string]any{"ledger": false, "project_store": false}}}}}
	}
	if variant == "bad-health" {
		replies["health.get"] = contractCase{Result: map[string]any{"findings": "unknown", "capacity": "unknown", "bottlenecks": "unknown", "warnings": []any{}}}
	}
	a, b := net.Pipe()
	go func() {
		defer b.Close()
		sc := bufio.NewScanner(b)
		for sc.Scan() {
			var req struct {
				ID     any
				Method string
			}
			if json.Unmarshal(sc.Bytes(), &req) != nil {
				return
			}
			c, ok := replies[req.Method]
			rep := map[string]any{"jsonrpc": "2.0", "id": req.ID}
			if !ok || failHealth && req.Method == "health.get" {
				rep["error"] = map[string]any{"message": "This read is unavailable", "data": map[string]any{"code": "method_not_found"}}
			} else {
				rep["result"] = c.Result
			}
			data, _ := json.Marshal(rep)
			if _, err := b.Write(append(data, '\n')); err != nil {
				return
			}
		}
	}()
	client := newClient("", fakeToken, protocolVersion)
	client.conn, client.rd = a, bufio.NewReader(a)
	t.Cleanup(func() { client.Close(); b.Close() })
	m := NewModel(true)
	m.core = client
	m.st.prefs = &prefs{}
	return m
}

// TERM-6/d258: the oracle is the real learning-orchestration-report implementation.
func TestS33cTERM6ReportCounts(t *testing.T) {
	m := s33cModel(t, "reports", "reports-pending", false)
	m.view = "runs"
	m = m.reload()
	all := screen(m, 160, 60)
	mustContain(t, "report counts", all, "admitted: 3", "current active: 2", "abandoned: 1", "failed before open: 1", "pending: 2", "CoBits")
	mustNotContain(t, "report counts", all, "0 active · 1 finished")
}

// TERM-7: the captured wire report equals the real windowed learning report, independently of UI parsing.
func TestS33cTERM7ReportUsage(t *testing.T) {
	var doc struct {
		ReportOracles map[string]any `json:"report_oracles"`
	}
	data, err := os.ReadFile("testdata/core-replies.json")
	if err != nil {
		t.Fatal(err)
	}
	if err = json.Unmarshal(data, &doc); err != nil {
		t.Fatal(err)
	}
	var wire any
	for _, c := range coreContract(t) {
		if c.Method == "usage.get" && c.Variant == "reports" {
			wire = asMap(c.Result["usage"])["extra"]
		}
	}
	a, _ := json.Marshal(wire)
	b, _ := json.Marshal(doc.ReportOracles["usage"])
	if string(a) != string(b) || wire == nil {
		t.Fatalf("captured report != oracle: %s / %s", a, b)
	}
	m := s33cModel(t, "reports", "reports-pending", false)
	m.view = "usage"
	m = m.reload()
	all := screen(m, 180, 90)
	mustContain(t, "usage report", all, "2027-01-15T08:00:00Z", "2027-01-15T12:00:00Z", "claude-sonnet-5-5", "gpt-5.6-sol", "input 1000", "output 50", "cache read 800", "cache creation 80", "1/2 complete", "Primary session: unknown")
	mustNotContain(t, "outside window", all, "9999")
}

// TERM-8/9/d309: warnings persist while pending and never pretend a health read succeeded.
func TestS33cTERM8TERM9WarningsCapacity(t *testing.T) {
	m := s33cModel(t, "reports", "reports-pending", false)
	m.view = "usage"
	m = m.reload()
	all := screen(m, 180, 90)
	mustContain(t, "warnings and capacity", all, "Warnings", "preparation folder", "retrying", "Capacity", "orchestrations: 1/4", "Bottleneck", "run slots")
	m.core.Close()
	m = s33cModel(t, "reports", "reports-cleared", false)
	m.view = "usage"
	m = m.reload()
	mustNotContain(t, "cleared warning", screen(m, 180, 90), "preparation folder could not be removed")
	m.core.Close()
	m = s33cModel(t, "reports-unknown", "reports-unknown", true)
	m.view = "usage"
	m = m.reload()
	all = screen(m, 180, 90)
	mustContain(t, "unreadable", all, "unknown", "Health", "Capacity")
	mustNotContain(t, "unreadable health", all, "No findings reported", "input 0", "No bottlenecks")
	m.view = "runs"
	m = m.reload()
	all = screen(m, 160, 60)
	if !strings.Contains(all, "Run counts: unknown") {
		t.Fatalf("missing unknown counts:\n%s", all)
	}
}

// TERM-6/8: a legacy unit-state counter is not the orchestration report; unknown findings are not healthy.
func TestS33cUnreadableReportBoundaries(t *testing.T) {
	m := s33cModel(t, "unit-counts", "reports-unknown", false)
	m.view = "runs"
	m = m.reload()
	mustContain(t, "legacy counts", screen(m, 120, 40), "Run counts: unknown")
	m = s33cModel(t, "bad-health", "reports-unknown", false)
	m.view = "usage"
	m = m.reload()
	mustContain(t, "bad health", screen(m, 120, 40), "Health: unknown")
	mustNotContain(t, "bad health", screen(m, 120, 40), "No findings reported")
}

// TERM-8/9: warnings and capacity remain reachable by keyboard at a small terminal size.
func TestS33cSmallScreenScroll(t *testing.T) {
	m := s33cModel(t, "reports", "reports-pending", false)
	m.view = "usage"
	m = m.reload()
	var seen string
	for i := 0; i < 60; i++ {
		seen += screen(m, 60, 18)
		m = key(m, "down")
	}
	mustContain(t, "scroll", seen, "preparation folder", "orchestrations: 1/4", "Bottleneck")
	bottom := screen(m, 60, 18)
	m = key(m, "up")
	if screen(m, 60, 18) == bottom {
		t.Fatal("Up must move immediately after reaching the bottom")
	}
}

func TestS33cUnreadableUsageStores(t *testing.T) {
	m := s33cModel(t, "unreadable-usage", "reports-unknown", false)
	m.view = "usage"
	m = m.reload()
	all := screen(m, 120, 40)
	mustContain(t, "unreadable stores", all, "Usage report: unknown")
	mustNotContain(t, "unreadable stores", all, "No child usage rows reported")
}
