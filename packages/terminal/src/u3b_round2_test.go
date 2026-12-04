package main

import (
	"errors"
	"strings"
	"testing"
)

// M5 (round 2): the first connection attempt after an update times out; the retry's U2c refusal must still replace the
// stale gate with the refusal (message and action), not leave the old gate with only coreErr.
func TestU3bFix2RefusalOnARetryReplacesTheStaleGate(t *testing.T) {
	m := NewModel(true)
	m.project = &Project{Name: "p"}
	m.view, m.gate, m.afterRun = "gate", &sessionGate{Kind: "update", Text: "old"}, true
	m, _ = m.onConn(connMsg{gen: m.gen, err: errors.New("timed out"), name: "p"})
	if m.view != "gate" || m.gate == nil || m.gate.Kind != "update" {
		t.Fatalf("setup: %v %+v", m.view, m.gate)
	}
	m, _ = m.onConn(connMsg{gen: m.gen, err: &engineRefusal{Message: "This project needs a newer CoCoLo.", Action: "Update it."}, name: "p"})
	if m.gate == nil || m.gate.Kind != "refused" || !strings.Contains(m.gate.Text, "newer") || !strings.Contains(m.gate.Action, "Update") {
		t.Fatalf("the refusal was not shown as a refused gate: %+v", m.gate)
	}
}
