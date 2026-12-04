package main

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
)

// ---- a stand-in engine that speaks the session API of U2c (working note not published; see the CoCoLo decisions history) ----

func TestFlowHelperProcess(t *testing.T) {
	cfgText := os.Getenv("COCOLO_FAKE_FLOW")
	if cfgText == "" {
		t.Skip("helper process only")
	}
	var cfg map[string]string
	_ = json.Unmarshal([]byte(cfgText), &cfg)
	in, out := os.NewFile(3, "req"), os.NewFile(4, "rep")
	rd := bufio.NewReader(in)
	say := func(v map[string]any) {
		v["jsonrpc"] = "2.0"
		b, _ := json.Marshal(v)
		out.Write(append(b, '\n'))
	}
	record := func(line string) {
		f, _ := os.OpenFile(cfg["log"], os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
		f.WriteString(line + "\n")
		f.Close()
	}
	current := cfg["case"]
	ran := false
	for {
		line, err := rd.ReadBytes('\n')
		if err != nil {
			return
		}
		var m map[string]any
		_ = json.Unmarshal(line, &m)
		params, _ := m["params"].(map[string]any)
		pj, _ := json.Marshal(params)
		switch method, _ := m["method"].(string); method {
		case "initialize":
			say(map[string]any{"id": m["id"], "result": map[string]any{"protocol": 1, "release": cfg["release"], "engine_pid": os.Getpid()}})
		case "session.open":
			record("open " + string(pj))
			if cfg["refuse"] != "" || (cfg["refuse_after_run"] != "" && ran) {
				if cfg["refuse"] == "" {
					cfg["refuse"] = cfg["refuse_after_run"]
				}
				say(map[string]any{"id": m["id"], "error": map[string]any{"code": -32000, "message": "The core would not start.",
					"data": map[string]any{"code": cfg["refuse"], "action": "Look at core.log in the project's .orch/records folder."}}})
				continue
			}
			if cfg["reply"] != "" { // a recorded reply, verbatim
				var rec map[string]any
				_ = json.Unmarshal([]byte(cfg["reply"]), &rec)
				say(map[string]any{"id": m["id"], "result": rec})
				continue
			}
			r := map[string]any{"version_case": current, "release": "9.9.9", "installed": "0.8.0", "action": "Use that download."}
			if v, ok := cfg["control"]; ok { // F4-ONE: the engine's own control-project answer, as raw JSON (absent unless set)
				var x any
				_ = json.Unmarshal([]byte(v), &x)
				r["control_project"] = x
			}
			if current == "equal" {
				r["installed"] = "9.9.9"
				r["socket"], r["session_id"], r["token"] = "/tmp/x.sock", "sess-1", cfg["token"]
			}
			say(map[string]any{"id": m["id"], "result": r})
		case "session.close":
			record("close")
			say(map[string]any{"id": m["id"], "result": map[string]any{"closed": true}})
		case "update.run", "setup.run", "install.reviewed":
			record("run " + method + " " + string(pj))
			say(map[string]any{"method": "log.line", "params": map[string]any{"text": "12:00:00  installer install x: started"}})
			current = "equal"
			ran = true
			project := cfg["project"]
			if p, ok := params["project"].(string); ok {
				project = p
			}
			say(map[string]any{"id": m["id"], "result": map[string]any{"status": "done", "changed": "some", "project": project,
				"providers": map[string]any{"codex": "on", "claude": "off", "bridge": "off"}, "summary": []string{}}})
		case "shutdown":
			say(map[string]any{"id": m["id"], "result": map[string]any{}})
			return
		}
	}
}

type flowRig struct {
	f      *flow
	log    string
	dialed []string
	home   string
}

// newRig builds a CoCoLo folder with a catalogue that lists this test binary's digest (so pairing passes) and a flow whose engine
// is this binary re-executed.
func newRig(t *testing.T, cfg map[string]string) *flowRig {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_STATE_HOME", filepath.Join(home, "state"))
	folder := filepath.Join(home, "cocolo")
	for _, d := range []string{"packages/terminal", "packages/codex-agents/native-package"} {
		if err := os.MkdirAll(filepath.Join(folder, d), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	os.WriteFile(filepath.Join(folder, "setup.sh"), []byte("#!/bin/bash\n"), 0o755)
	os.WriteFile(filepath.Join(folder, "packages/codex-agents/native-package/VERSION"), []byte("9.9.9\n"), 0o644)
	exe := filepath.Join(home, "cocolo-bin")
	body, _ := os.ReadFile(os.Args[0])
	os.WriteFile(exe, body, 0o755)
	sum := sha256.Sum256(body)
	cat, _ := json.Marshal(map[string]any{"binaries": map[string]any{"darwin-arm64": map[string]string{"file": "cocolo-terminal-darwin-arm64", "sha256": hex.EncodeToString(sum[:])}}})
	os.WriteFile(filepath.Join(folder, "packages/terminal/catalogue.json"), cat, 0o644)
	r := &flowRig{log: filepath.Join(home, "engine.log"), home: home}
	if cfg == nil {
		cfg = map[string]string{}
	}
	if cfg["release"] == "" {
		cfg["release"] = "9.9.9"
	}
	if cfg["case"] == "" {
		cfg["case"] = "equal"
	}
	cfg["log"] = r.log
	text, _ := json.Marshal(cfg)
	r.f = newFlow(folder, exe)
	r.f.command = func(req, rep *os.File) *exec.Cmd {
		c := exec.Command(os.Args[0], "-test.run=TestFlowHelperProcess")
		c.Env = append(os.Environ(), "COCOLO_FAKE_FLOW="+string(text))
		c.ExtraFiles = []*os.File{req, rep}
		return c
	}
	r.f.dialCore = func(socket, token string) (Core, error) {
		r.dialed = append(r.dialed, socket+"|"+token)
		return &stubCore{}, nil
	}
	return r
}

func (r *flowRig) lines(t *testing.T) []string {
	b, _ := os.ReadFile(r.log)
	var out []string
	for _, l := range strings.Split(strings.TrimSpace(string(b)), "\n") {
		if l != "" {
			out = append(out, l)
		}
	}
	return out
}

func (r *flowRig) start(t *testing.T) flowReadyMsg {
	t.Helper()
	msg := r.f.startCmd()().(flowReadyMsg)
	t.Cleanup(r.f.close)
	return msg
}

func (r *flowRig) model(t *testing.T) Model {
	m := NewModel(true)
	m.fl = r.f
	m.dial = r.f.dial
	p := Project{Name: "proj", Path: filepath.Join(r.home, "proj")}
	m.project = &p
	return m
}

// settleDials runs the model's queued dials and applies their results.
func settleDials(t *testing.T, m Model) Model { return applyCmd(t, m, m.drain()) }

func applyCmd(t *testing.T, m Model, cmd tea.Cmd) Model {
	t.Helper()
	if cmd == nil {
		return m
	}
	var apply func(tea.Msg)
	apply = func(msg tea.Msg) {
		switch v := msg.(type) {
		case connMsg:
			m, _ = m.onConn(v)
		case tea.BatchMsg:
			for _, c := range v {
				if c != nil {
					apply(c())
				}
			}
		}
	}
	apply(cmd())
	return m
}

func finishRun(t *testing.T, m Model) Model {
	t.Helper()
	c := m.eng.c
	for !m.eng.ended {
		select {
		case ev, ok := <-c.Events():
			m, _ = m.engineEvent(engineEventMsg{ev: ev, ok: ok})
		case <-time.After(15 * time.Second):
			t.Fatal("the run never finished")
		}
	}
	return m
}

func pressEnter(t *testing.T, m Model) Model {
	mm, cmd := m.engineKey("enter")
	return applyCmd(t, mm.(Model), cmd)
}

// ---- tests ----

func TestFlowNormalStartOpensASessionAndKeepsTheTokenInMemoryOnly(t *testing.T) {
	r := newRig(t, map[string]string{"token": "TOKEN-SECRET-VALUE"})
	if msg := r.start(t); msg.err != nil {
		t.Fatalf("start: %v", msg.err)
	}
	core, err := r.f.dial(Project{Name: "proj", Path: "/p"})
	if err != nil || core == nil {
		t.Fatalf("dial: %v", err)
	}
	if len(r.dialed) != 1 || r.dialed[0] != "/tmp/x.sock|TOKEN-SECRET-VALUE" {
		t.Fatalf("the core was dialled with %v", r.dialed)
	}
	if got := fmt.Sprintf("%v %+v %#v", *r.f.sess, *r.f.sess, *r.f.sess); strings.Contains(got, "TOKEN-SECRET") {
		t.Fatalf("the session printed its token: %s", got)
	}
	// ONE-C: no file this side wrote (state, prefs, logs, temp, home) holds the token.
	_ = filepath.WalkDir(r.home, func(p string, d fs.DirEntry, err error) error {
		if err == nil && !d.IsDir() && p != r.f.exe && !strings.HasSuffix(p, "engine.log") {
			if b, _ := os.ReadFile(p); strings.Contains(string(b), "TOKEN-SECRET") {
				t.Fatalf("the token was written to %s", p)
			}
		}
		return nil
	})
	for _, l := range r.lines(t) {
		if strings.Contains(l, "TOKEN-SECRET") {
			t.Fatalf("the token travelled back to the engine: %s", l)
		}
	}
}

func TestFlowOlderInstallOffersUpdateWaitsForTheOwnerThenOpensAFreshSession(t *testing.T) {
	r := newRig(t, map[string]string{"case": "older", "token": "T"})
	r.start(t)
	m := r.model(t)
	m = m.connect(*m.project)
	m = settleDials(t, m)
	if m.view != "gate" || m.gate == nil || m.gate.Kind != "update" || !strings.Contains(m.gate.Text, "0.8.0") {
		t.Fatalf("the first screen must offer the update: %+v view=%s", m.gate, m.view)
	}
	if got := r.lines(t); len(got) != 1 || !strings.HasPrefix(got[0], "open") {
		t.Fatalf("nothing may run before the owner's OK: %v", got)
	}
	// F4 (review H1): the update path needs the core's own identity of the control project, and this is not it.
	m.install = &ScreenInfo{Available: true, Install: &InstallStatus{ControlProject: "/some/other/control"}}
	mm, _ := m.gateKey("enter") // the owner's OK
	m = mm.(Model)
	if m.eng == nil || m.eng.method != "update.run" {
		t.Fatal("Enter on the offer must start update.run")
	}
	m = finishRun(t, m)
	m = pressEnter(t, m)
	want := []string{"open", "run update.run {\"project\":\"" + m.project.Path + "\"}", "open"}
	got := r.lines(t)
	if len(got) != 3 || !strings.HasPrefix(got[0], want[0]) || got[1] != want[1] || !strings.HasPrefix(got[2], want[2]) {
		t.Fatalf("sequence: %v", got)
	}
	if m.core == nil || len(r.dialed) != 1 {
		t.Fatalf("after the update the project must open on a fresh session: core=%v dialed=%v", m.core, r.dialed)
	}
}

func TestFlowRefusalsAreVersionCasesWithTheirOwnAction(t *testing.T) {
	for _, tc := range []struct{ kind, wantGate string }{{"newer", "refused"}, {"missing", "check"}, {"malformed", "check"}, {"unreadable", "check"}, {"differs", "check"}} {
		t.Run(tc.kind, func(t *testing.T) {
			r := newRig(t, map[string]string{"case": tc.kind})
			r.start(t)
			m := r.model(t)
			_, err := r.f.dial(*m.project)
			var g *sessionGate
			if !errors.As(err, &g) || g.Kind != tc.wantGate || g.Case != tc.kind || g.Text == "" {
				t.Fatalf("%s: %v", tc.kind, err)
			}
			m.gate, m.view = g, "gate"
			mm, _ := m.gateKey("enter")
			m = mm.(Model)
			if tc.kind == "newer" { // no downgrade, no action
				if m.eng != nil || len(r.lines(t)) != 1 {
					t.Fatalf("newer must refuse with no run: %v", r.lines(t))
				}
				return
			}
			if m.eng == nil || m.eng.method != "setup.run" { // "Check this project" = setup's checks on it
				t.Fatalf("%s must offer the checks", tc.kind)
			}
			finishRun(t, m)
			if last := r.lines(t)[len(r.lines(t))-1]; !strings.Contains(last, `"project":"`+m.project.Path+`"`) {
				t.Fatalf("check ran on %s", last)
			}
		})
	}
}

func TestFlowEngineRefusalIsPlainAndKeepsTheRetryPath(t *testing.T) {
	r := newRig(t, map[string]string{"refuse": "core_unidentified"})
	r.start(t)
	_, err := r.f.dial(Project{Name: "p", Path: "/p"})
	var g *sessionGate
	if err == nil || errors.As(err, &g) || !strings.Contains(err.Error(), "would not start") || !strings.Contains(err.Error(), "core.log") {
		t.Fatalf("a core that will not start must give its plain reason and action: %v", err)
	}
}

func TestFlowPairingChecksTheProgramAndTheEngineRelease(t *testing.T) {
	r := newRig(t, nil)
	if msg := r.start(t); msg.err != nil {
		t.Fatalf("a matching program and engine must start: %v", msg.err)
	}
	// a program whose bytes are not in the catalogue (by digest, whatever its name)
	other := newRig(t, nil)
	os.WriteFile(other.f.exe, []byte("not the release"), 0o755)
	msg := other.f.startCmd()().(flowReadyMsg)
	if msg.err == nil || msg.err.Text != pairingText {
		t.Fatalf("a foreign program must be refused: %+v", msg.err)
	}
	if len(other.lines(t)) != 0 {
		t.Fatal("the engine must not even start for a foreign program")
	}
	// an engine of another release
	skew := newRig(t, map[string]string{"release": "1.0.0"})
	msg = skew.f.startCmd()().(flowReadyMsg)
	if msg.err == nil || msg.err.Text != pairingText {
		t.Fatalf("an engine of another release must be refused: %+v", msg.err)
	}
}

func TestFlowFirstRunSetsUpThroughTheEngineThenOpensHomeWithOnlyTheChosenProviders(t *testing.T) {
	r := newRig(t, map[string]string{"project": "/new/project", "token": "T"})
	m := NewModel(true)
	m.fl, m.dial = r.f, r.f.dial
	m = m.startProject(nil, "", "")
	if m.gate == nil || m.gate.Kind != "starting" || !r.f.firstRun {
		t.Fatalf("no project: the first run must be pending: %+v", m.gate)
	}
	r.start(t)
	mm, _ := m.update(tickMsg(time.Now()))
	m = mm.(Model)
	if m.eng == nil || m.eng.method != "setup.run" {
		t.Fatal("the first run must start setup.run once the engine is ready")
	}
	m = finishRun(t, m)
	m = pressEnter(t, m)
	if m.project == nil || m.project.Path != "/new/project" {
		t.Fatalf("the project setup reported must become the window's project: %+v", m.project)
	}
	if !m.chosen["Codex"] || m.chosen["Claude"] { // ONE-16: routing offers only what setup chose
		t.Fatalf("chosen providers: %v", m.chosen)
	}
	if m.core == nil || len(r.dialed) != 1 || m.view == "gate" {
		t.Fatalf("after setup the project must open authenticated: core=%v dialed=%v view=%s", m.core, r.dialed, m.view)
	}
}

func TestFlowReviewedInstallSendsOnlyTheProjectAndKeepsItsOwnMethod(t *testing.T) {
	r := newRig(t, nil)
	r.start(t)
	m := s33eModel()
	m.fl = r.f
	m.dial = r.f.dial
	mm, _ := m.launchWizard("reviewed")
	m = mm
	if m.eng == nil || m.eng.method != "install.reviewed" {
		t.Fatalf("reviewed install must be its own engine method (note: %q)", m.wizardNote)
	}
	finishRun(t, m)
	got := r.lines(t)
	if last := got[len(got)-1]; last != `run install.reviewed {"project":"/control"}` {
		t.Fatalf("only the project path may go to the engine: %s", last)
	}
	// and a refused gate never reaches the engine
	n := s33eModel()
	n.fl = r.f
	delete(n.install.Install.Gates, "digest")
	nn, _ := n.launchWizard("reviewed")
	if nn.eng != nil {
		t.Fatal("a failed gate started the reviewed install")
	}
}

func TestFlowEngineFolderIsOnlyUsedWhenSetupShIsBesideThePrograms(t *testing.T) {
	dir := t.TempDir()
	if engineFolder(nil, filepath.Join(dir, "cocolo")) != "" {
		t.Fatal("no setup.sh: no engine mode")
	}
	os.WriteFile(filepath.Join(dir, "setup.sh"), nil, 0o755)
	if engineFolder(nil, filepath.Join(dir, "cocolo")) != dir {
		t.Fatal("setup.sh beside the program: engine mode")
	}
	if engineFolder([]string{"--no-engine"}, filepath.Join(dir, "cocolo")) != "" {
		t.Fatal("--no-engine must turn it off")
	}
}

// The real engine (U2/U2c), when a CoCoLo folder is named. session.open is wired after U2 merges: until then it is skipped.
func TestFlowRealEngineSession(t *testing.T) {
	folder := os.Getenv("COCOLO_ENGINE_FOLDER")
	if folder == "" {
		t.Skip("set COCOLO_ENGINE_FOLDER to a CoCoLo folder with setup.sh --engine")
	}
	f := newFlow(folder, os.Args[0])
	f.pairingOff = true // this test binary is not in the folder's catalogue
	if msg := f.startCmd()().(flowReadyMsg); msg.err != nil {
		t.Fatalf("initialize: %+v", msg.err)
	}
	defer f.close()
	_, err := f.dial(Project{Name: "p", Path: t.TempDir()})
	if err != nil && strings.Contains(err.Error(), "cannot open a session yet") {
		t.Skip("the engine does not serve session.open yet (U2c is wired after U2 merges)")
	}
	var g *sessionGate
	if err == nil || !errors.As(err, &g) { // an empty folder has no install: a version case, never a Home
		t.Fatalf("an empty folder must give a version case, got %v", err)
	}
}

// testdata/session-cases.json is recorded from U2c's version_case() (older, newer, malformed, missing); session.open returns the
// same fields with `case` as `version_case`.
func TestFlowUnderstandsTheRecordedVersionCases(t *testing.T) {
	raw, err := os.ReadFile("testdata/session-cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases map[string]map[string]any
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	want := map[string]string{"older": "update", "newer": "refused", "malformed": "check", "missing": "check"}
	for name, rec := range cases {
		reply := map[string]any{"version_case": rec["case"], "action": rec["action"], "release": rec["release"], "installed": rec["installed"]}
		text, _ := json.Marshal(reply)
		r := newRig(t, map[string]string{"reply": string(text)})
		r.start(t)
		_, err := r.f.dial(Project{Name: "p", Path: "/p"})
		var g *sessionGate
		if !errors.As(err, &g) || g.Kind != want[name] || g.Case != name {
			t.Fatalf("%s: %v", name, err)
		}
	}
}
