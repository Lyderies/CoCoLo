package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// F4-ONE (decision 825; ONE-13, ONE-15): at the 'older' gate no core is connected, so the engine's own session.open answer
// (control_project) decides F4 when there is no core install read; neither naming the control project, or the two disagreeing,
// still refuses.

func f4Gate(t *testing.T, control string) (*flowRig, Model) {
	t.Helper()
	cfg := map[string]string{"case": "older"}
	if control != "" {
		cfg["control"] = control
	}
	r := newRig(t, cfg)
	return r, olderGateModel(t, r)
}

func TestF4OneGateUpdateRunsWhenTheEngineSaysThisIsNotTheControlProject(t *testing.T) {
	r, m := f4Gate(t, "false")
	mm, _ := m.gateKey("enter") // no core install read at the gate: the engine's answer decides
	m = mm.(Model)
	if m.eng == nil || m.eng.method != "update.run" {
		t.Fatalf("the engine said this is not the control project, so Enter must start update.run: gate=%+v note=%q", m.gate, m.wizardNote)
	}
	finishRun(t, m)
	if !hasRun(r, "update.run") {
		t.Fatal("update.run never reached the engine")
	}
}

func TestF4OneGateNeverUpdatesWhatTheEngineNamesAsTheControlProject(t *testing.T) {
	r, m := f4Gate(t, "true")
	mm, _ := m.gateKey("enter")
	m = mm.(Model)
	if m.eng != nil || hasRun(r, "update.run") || hasRun(r, "install.reviewed") {
		t.Fatalf("the control project must not be updated from the offer: %v", r.lines(nil))
	}
	if m.gate == nil || m.gate.Note == "" {
		t.Fatalf("the refusal must be shown on the gate: %+v", m.gate)
	}
}

func TestF4OneGateRefusesWhenTheEngineAnswerIsMissingOrNotABoolean(t *testing.T) {
	for _, control := range []string{"", "null", `"/p/control"`, "1"} {
		t.Run("control="+control, func(t *testing.T) {
			r, m := f4Gate(t, control)
			mm, _ := m.gateKey("enter")
			m = mm.(Model)
			if m.eng != nil || hasRun(r, "update.run") {
				t.Fatal("update.run was sent without a known control-project answer")
			}
			if m.gate == nil || !strings.Contains(m.gate.Note, "control project") {
				t.Fatalf("the refusal must be shown on the gate: %+v", m.gate)
			}
		})
	}
}

func TestF4OneGateRefusesWhenTheCoreAndTheEngineDisagree(t *testing.T) {
	for _, tc := range []struct{ engine, core string }{{"false", "self"}, {"true", "/some/other/control"}} {
		t.Run(tc.engine, func(t *testing.T) {
			r, m := f4Gate(t, tc.engine)
			core := tc.core
			if core == "self" {
				core = m.project.Path
			}
			m.install = &ScreenInfo{Available: true, Install: &InstallStatus{Installed: "0.8.0", Reviewed: "9.9.9", ControlProject: core,
				Gates: map[string]InstallGate{}}}
			for _, id := range installGateIDs {
				m.install.Install.Gates[id] = InstallGate{OK: true}
			}
			mm, _ := m.gateKey("enter")
			m = mm.(Model)
			if m.eng != nil || hasRun(r, "update.run") || hasRun(r, "install.reviewed") {
				t.Fatalf("a disagreement must send nothing: %v", r.lines(nil))
			}
			if m.gate == nil || !strings.Contains(m.gate.Note, "control project") {
				t.Fatalf("the refusal must be shown on the gate: %+v", m.gate)
			}
		})
	}
}

func TestF4OneTheEngineAnswerBelongsToTheProjectItWasGivenFor(t *testing.T) {
	r, m := f4Gate(t, "false")
	other := Project{Name: "other", Path: m.project.Path + "-other"}
	m.project = &other // the gate's answer was for another folder: it does not decide this one
	m, _ = m.startRun("update.run", map[string]any{"project": other.Path})
	if m.eng != nil || hasRun(r, "update.run") {
		t.Fatal("an engine answer for one project was used for another")
	}
}

// F4-ONE review r1 (decisions 607, 834): a real engine has no trusted control-project record, so its session.open answer is
// null. The gate refuses Update and tells the owner, plainly, how to update a project that is not the control project.
func TestF4OneRealEngineNullAnswerRefusesWithThePlainSetupUpdateReason(t *testing.T) {
	r, m := f4Gate(t, "null")
	mm, _ := m.gateKey("enter")
	m = mm.(Model)
	if m.eng != nil || hasRun(r, "update.run") || hasRun(r, "install.reviewed") {
		t.Fatalf("a null control-project answer must send nothing: %v", r.lines(nil))
	}
	if m.gate == nil || !strings.Contains(m.gate.Note, "control project") || !strings.Contains(m.gate.Note, "./setup.sh --update") {
		t.Fatalf("the gate must show the plain reason with ./setup.sh --update: %+v", m.gate)
	}
}

// F4-ONE review r1 LOW (607's LOW-5): the window's project reached through a symlink is still the control project the core
// names by its real path; symlinks are resolved before comparing, as the engine's resolve() does.
func TestF4OneASymlinkedControlProjectIsStillTheControlProject(t *testing.T) {
	r, m := f4Gate(t, "false")
	real := filepath.Join(t.TempDir(), "control")
	if err := os.Mkdir(real, 0o755); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	p := Project{Name: "control", Path: link}
	m.project = &p
	m.gate.Project, m.gate.Control = link, nil // the core read alone decides here
	m.install = &ScreenInfo{Available: true, Install: &InstallStatus{Installed: "0.8.0", Reviewed: "9.9.9", ControlProject: real,
		Gates: map[string]InstallGate{}}}
	if !m.isControlProject() {
		t.Fatal("a symlink to the control project was not recognised as the control project")
	}
	mm, _ := m.gateKey("enter")
	m = mm.(Model)
	if m.eng != nil && m.eng.method == "update.run" || hasRun(r, "update.run") {
		t.Fatal("the control project was updated through its symlink")
	}
}

// resolvedPath fails closed: a symlink loop is not resolvable, so the control-project answer is unknown and Update refused.
func TestF4OneAnUnresolvableProjectPathIsUnknown(t *testing.T) {
	dir := t.TempDir()
	loop := filepath.Join(dir, "loop")
	if err := os.Symlink(loop, loop); err != nil {
		t.Fatal(err)
	}
	if _, ok := resolvedPath(loop); ok {
		t.Fatal("a symlink loop resolved")
	}
	m := NewModel(true)
	m.project = &Project{Name: "loop", Path: loop}
	ctl := false
	m.gate = &sessionGate{Kind: "update", Control: &ctl, Project: loop}
	if _, known := m.controlAnswer(); known {
		t.Fatal("an unresolvable project path gave a known control-project answer")
	}
	if !strings.Contains(m.updateRefusal(), "./setup.sh --update") {
		t.Fatalf("refusal: %q", m.updateRefusal())
	}
}
