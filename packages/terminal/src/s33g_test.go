package main

import (
	"strings"
	"testing"
)

func TestS33gRangeAndCheckResults(t *testing.T) {
	for _, warning := range []string{"outside the reviewed range; needs a COCOLO patch", "at the top of the reviewed range"} {
		res := map[string]any{"clients": []any{map[string]any{
			"provider": "third", "label": "Third client", "version": "1.9.0", "safe": false,
			"range":  map[string]any{"status": "outside", "message": warning},
			"checks": []any{map[string]any{"name": "launch", "status": "passed", "message": "Launch passed."}, map[string]any{"name": "frames", "status": "failed", "message": "Frames failed."}},
		}}}
		lines := strings.Join(clientCheckLines(res), "\n")
		for _, want := range []string{"Third client", warning, "Launch passed", "Frames failed", "result schema", "unknown", "containment"} {
			if !strings.Contains(lines, want) {
				t.Fatalf("missing %q: %s", want, lines)
			}
		}
		if strings.Contains(lines, "Safe") {
			t.Fatal("failed check claimed safe")
		}
	}
}

func TestS33gF4AndRefreshAreReadOnly(t *testing.T) {
	m := s33eModel()
	m.install.Clients = []string{"Third client: outside the reviewed range; needs a COCOLO patch", "Frames failed."}
	lines := strings.Join(m.installView(40), "\n")
	if !strings.Contains(lines, "outside the reviewed range") || !strings.Contains(lines, "Frames failed") {
		t.Fatal(lines)
	}
	n, cmd := m.installKey("2")
	if cmd == nil {
		t.Fatal("2 must refresh recorded checks")
	}
	got := n.(Model)
	if !strings.Contains(got.wizardNote, "owner") || !strings.Contains(got.wizardNote, "check-client") {
		t.Fatal(got.wizardNote)
	}
	if got.wizardBusy {
		t.Fatal("read action launched wizard")
	}
}

func TestS33gUnknownAndSanitization(t *testing.T) {
	if lines := strings.Join(clientCheckLines(nil), "\n"); !strings.Contains(lines, "unknown") {
		t.Fatal(lines)
	}
	lines := strings.Join(clientCheckLines(map[string]any{"clients": []any{map[string]any{"label": "Third\x1b[31m", "checks": []any{}}}}), "\n")
	if strings.Contains(lines, "\x1b") || strings.Contains(lines, "Safe") {
		t.Fatal(lines)
	}
}

func TestS33gRPCSnapshotReadsClients(t *testing.T) {
	m, f := t2Model(t, nil)
	f.mu.Lock()
	f.State["clients_reply"] = map[string]any{"clients": []any{map[string]any{
		"provider": "third", "label": "Third client", "version": "1.10.0",
		"range":  map[string]any{"status": "outside", "message": "Outside range; needs a COCOLO patch."},
		"checks": []any{map[string]any{"name": "frames", "status": "failed", "message": "Frames failed."}},
	}}}
	f.mu.Unlock()
	m.view = "install"
	m = m.reload()
	if !has(f.Calls(), "clients.get") {
		t.Fatal("F4 did not read clients.get")
	}
	if m.install == nil || !strings.Contains(strings.Join(m.install.Clients, "\n"), "COCOLO patch") {
		t.Fatal("range warning lost")
	}
	if !idempotent("clients.get") {
		t.Fatal("recorded read is not idempotent")
	}
}

// TERM15-M2: a check belongs to one binary and one dated owner run.
func TestS33gDatedBinaryEvidence(t *testing.T) {
	res := map[string]any{"checked_at": float64(1795900000), "clients": []any{map[string]any{
		"label": "Third client", "version": "1.8.0", "executable_sha256": strings.Repeat("a", 64),
		"message": "Client not checked for this version; run owner check-client.",
	}}}
	got := strings.Join(clientCheckLines(res), "\n")
	for _, want := range []string{"last owner run 2026-11-28", strings.Repeat("a", 64), "not checked for this version"} {
		if !strings.Contains(got, want) {
			t.Fatalf("missing %q: %s", want, got)
		}
	}
}

// TERM15-L3: clients remain visible independently of the existing details toggle.
func TestS33gClientSummaryRespectsDetailsToggle(t *testing.T) {
	m := s33eModel()
	m.install.Clients = []string{"Third client diagnostic"}
	m.install.Lines = []string{"Private install detail"}
	closed := strings.Join(m.installView(80), "\n")
	if !strings.Contains(closed, "Third client diagnostic") || strings.Contains(closed, "Private install detail") {
		t.Fatal(closed)
	}
	m.installDetails = true
	open := strings.Join(m.installView(80), "\n")
	if strings.Count(open, "Private install detail") != 1 {
		t.Fatal(open)
	}
}
