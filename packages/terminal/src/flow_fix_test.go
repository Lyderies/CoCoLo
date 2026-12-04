package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
)

func olderGateModel(t *testing.T, r *flowRig) Model {
	t.Helper()
	r.start(t)
	m := r.model(t)
	m = m.connect(*m.project)
	m = settleDials(t, m)
	if m.gate == nil || m.gate.Kind != "update" {
		t.Fatalf("no update offer: %+v", m.gate)
	}
	return m
}

func hasRun(r *flowRig, method string) bool {
	for _, l := range r.lines(nil) {
		if strings.HasPrefix(l, "run "+method) {
			return true
		}
	}
	return false
}

// H1: the older-version offer never sends update.run without the core's own control-project identity.
func TestFlowUpdateOfferFailsClosedWithoutTheControlProjectIdentity(t *testing.T) {
	r := newRig(t, map[string]string{"case": "older"})
	m := olderGateModel(t, r)
	mm, _ := m.gateKey("enter") // identity unknown (no install read yet)
	m = mm.(Model)
	if m.eng != nil || hasRun(r, "update.run") {
		t.Fatal("update.run was sent although the control project identity is unknown")
	}
	if m.gate == nil || m.gate.Note == "" || !strings.Contains(m.gate.Note, "control project") {
		t.Fatalf("the refusal must be shown on the gate: %+v", m.gate)
	}
}

func TestFlowControlProjectGoesOnlyThroughTheReviewedInstall(t *testing.T) {
	r := newRig(t, map[string]string{"case": "older"})
	m := olderGateModel(t, r)
	m.install = &ScreenInfo{Available: true, Install: &InstallStatus{Installed: "0.8.0", Reviewed: "9.9.9", ControlProject: m.project.Path, Gates: map[string]InstallGate{}}}
	mm, _ := m.gateKey("enter") // the control project, a failed gate: refused with the gate's reason, nothing sent
	m = mm.(Model)
	if m.eng != nil || hasRun(r, "update.run") || hasRun(r, "install.reviewed") || m.gate.Note == "" {
		t.Fatalf("a control project with failed gates must send nothing: %v note=%q", r.lines(nil), m.gate.Note)
	}
	for _, id := range installGateIDs {
		m.install.Install.Gates[id] = InstallGate{OK: true}
	}
	m.coreErr = ""
	mm, _ = m.gateKey("enter")
	m = mm.(Model)
	if m.eng == nil || m.eng.method != "install.reviewed" {
		t.Fatalf("the control project must use install.reviewed only: %+v", m.eng)
	}
	finishRun(t, m)
	if hasRun(r, "update.run") {
		t.Fatal("update.run reached the engine for the control project")
	}
}

// the one place that sends update.run is guarded, whoever asks
func TestFlowStartRunRefusesUpdateRunWithoutIdentity(t *testing.T) {
	r := newRig(t, nil)
	r.start(t)
	m := r.model(t)
	m, _ = m.startRun("update.run", map[string]any{"project": m.project.Path})
	if m.eng != nil || hasRun(r, "update.run") {
		t.Fatal("startRun sent update.run without identity")
	}
}

// H2: the core connection is closed (and waited for) before update.run is sent.
type closeOrderCore struct {
	stubCore
	r        *flowRig
	violated *bool
	closed   *bool
}

func (c *closeOrderCore) Close() error {
	time.Sleep(150 * time.Millisecond) // a slow close: the update must still wait for it
	if hasRun(c.r, "update.run") {
		*c.violated = true
	}
	*c.closed = true
	return nil
}

func TestFlowCoreIsClosedBeforeTheUpdateRuns(t *testing.T) {
	r := newRig(t, map[string]string{"case": "older"})
	m := olderGateModel(t, r)
	m.install = &ScreenInfo{Available: true, Install: &InstallStatus{ControlProject: "/other/control"}}
	var violated, closed bool
	m.core = &closeOrderCore{r: r, violated: &violated, closed: &closed}
	gen := m.gen
	mm, _ := m.gateKey("enter")
	m = mm.(Model)
	if !closed {
		t.Fatal("the update was sent before the core connection finished closing")
	}
	if violated || m.core != nil || m.gen == gen {
		t.Fatalf("core traffic must stop first: violated=%v core=%v gen %d->%d", violated, m.core, gen, m.gen)
	}
	finishRun(t, m)
}

// M4: a stopped first run can be retried with no project.
func TestFlowFirstRunRetryWorksWithoutAProject(t *testing.T) {
	r := newRig(t, map[string]string{"project": "/new/project"})
	r.start(t)
	m := NewModel(true)
	m.fl, m.dial = r.f, r.f.dial
	m.gate, m.view = &sessionGate{Kind: "start", Text: "Setup did not finish.", Action: "Press Enter to run setup again."}, "gate"
	mm, _ := m.gateKey("enter")
	m = mm.(Model)
	if m.eng == nil || m.eng.method != "setup.run" {
		t.Fatal("Enter on the first-run retry gate must start setup.run without a project")
	}
	finishRun(t, m)
}

// M5: the engine's refusal of the fresh session after an update replaces the old offer, with its message and action.
func TestFlowRefusalAfterUpdateReplacesTheGate(t *testing.T) {
	r := newRig(t, map[string]string{"case": "older", "refuse_after_run": "core_unidentified"})
	m := olderGateModel(t, r)
	m.install = &ScreenInfo{Available: true, Install: &InstallStatus{ControlProject: "/other/control"}}
	mm, _ := m.gateKey("enter")
	m = mm.(Model)
	m = finishRun(t, m)
	m = pressEnter(t, m)
	if m.view != "gate" || m.gate == nil || m.gate.Kind != "refused" ||
		!strings.Contains(m.gate.Text, "would not start") || !strings.Contains(m.gate.Action, "core.log") {
		t.Fatalf("the refusal must replace the old offer with the engine's message and action: view=%s gate=%+v err=%q", m.view, m.gate, m.coreErr)
	}
	var ref *engineRefusal
	if _, err := r.f.dial(*m.project); !errors.As(err, &ref) {
		t.Fatalf("the engine's refusal keeps its message and action apart: %v", err)
	}
}

// firstRoutingStub is a connected core that saves routing.
type firstRoutingStub struct {
	stubCore
	saved *Routing
}

func (s *firstRoutingStub) RoutingSet(r Routing, _ string) (ControlReply, error) {
	s.saved = &r
	return ControlReply{}, nil
}

// M3: personal preferences -> engine setup -> session -> routing limited to the returned providers -> Home.
func TestFlowCleanAccountSequenceEndsAtHomeWithRoutingSaved(t *testing.T) {
	r := newRig(t, map[string]string{"project": "/new/project", "token": "T"})
	core := &firstRoutingStub{}
	r.f.dialCore = func(string, string) (Core, error) { return core, nil }
	m := NewModel(true)
	dir := t.TempDir()
	m.prefsFile = filepath.Join(dir, "prefs.json")
	m.st.prefs = &prefs{}
	m.fl, m.dial = r.f, r.f.dial
	m.exists = func(p string) bool { return true }
	m.haveCLI = func(n string) bool { return n == "claude" || n == "codex" }
	m = m.startProject(nil, "", "")
	m = m.openSetup() // as main does for a clean account
	r.start(t)
	// while personal preferences are open the engine setup must not start
	mm, _ := m.update(tickMsg(time.Now()))
	if m = mm.(Model); m.eng != nil {
		t.Fatal("engine setup started while personal preferences were still open")
	}
	step := func(m Model) Model { // Enter on the current personal step, wait for its save
		nm, cmd := m.setupKey("enter")
		m = nm.(Model)
		return applyAll(t, m, cmd)
	}
	m = step(m) // terminal app
	m = step(m) // file viewer
	if m.view == "setup" || m.su.step > 1 {
		t.Fatalf("provider and routing questions must wait for the session: view=%s step=%d", m.view, m.su.step)
	}
	mm, _ = m.update(tickMsg(time.Now())) // (its commands wait on the engine; the events are read by finishRun)
	m = mm.(Model)
	if m.eng == nil || m.eng.method != "setup.run" {
		t.Fatalf("after the preferences the engine setup must start: view=%s", m.view)
	}
	m = finishRun(t, m)
	em, ecmd := m.engineKey("enter")
	m = applyAll(t, em.(Model), ecmd) // the dial, the remembered-project save and the first read
	if m.core == nil || m.view != "setup" || m.su.step != 2 {
		t.Fatalf("with the session open, routing starts at its providers: core=%v view=%s step=%d", m.core, m.view, m.su.step)
	}
	if m.su.on["Claude"] || !m.su.on["Codex"] {
		t.Fatalf("routing must offer only the providers setup returned: %v", m.su.on)
	}
	nm, _ := m.setupKey("enter") // providers
	m = nm.(Model)
	nm, cmd := m.setupKey("enter") // a profile
	m = nm.(Model)
	m = applyAll(t, m, cmd)
	if core.saved == nil || len(core.saved.Providers) != 1 || core.saved.Providers[0] != "Codex" {
		t.Fatalf("the core must save routing for Codex only: %+v", core.saved)
	}
	if m.view != "home" {
		t.Fatalf("the clean-account sequence must end at Home, not %s", m.view)
	}
	if b, _ := os.ReadFile(m.prefsFile); !strings.Contains(string(b), "setup_done") {
		t.Fatalf("personal setup must be recorded as done: %s", b)
	}
}

// applyAll runs a command's messages through the model, including save results and queued work.
func applyAll(t *testing.T, m Model, cmd tea.Cmd) Model {
	t.Helper()
	var run func(tea.Cmd)
	run = func(c tea.Cmd) {
		if c == nil {
			return
		}
		switch v := c().(type) {
		case tea.BatchMsg:
			for _, x := range v {
				run(x)
			}
		case nil:
		default:
			nm, next := m.update(v)
			m = nm.(Model)
			run(next)
		}
	}
	run(cmd)
	for i := 0; i < 40; i++ { // work queued by an applied result (saves, mutations) runs too
		run(m.drain())
	}
	return m
}
