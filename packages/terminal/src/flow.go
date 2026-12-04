package main

// ONE-EXE U3b: the flows that run `cocolo` on top of the engine client (ONE-1, ONE-13, ONE-14, ONE-15, ONE-16, ONE-C).
//
//   first run   no project yet: setup.run through the engine, then session.open, then Home (ONE-1).
//   normal      session.open on the chosen project: equal -> Home; older -> the first screen offers Update and waits for the
//               owner's OK; newer / missing / malformed / unreadable / differs -> a plain refusal with its action.
//   update      update.run (core traffic stopped first), then a FRESH session.open (ONE-13a).
//   reviewed    install.reviewed {project} only: no gate booleans from this side (ONE-15, TERM-10/14).
//
// The session token lives only in this process's memory (ONE-C): it is never written, logged or put in an environment.
// Pairing (ONE-13): this program's own bytes must be in the catalogue of the folder it runs from (by digest, not name) and the
// engine's `initialize` release must equal that folder's VERSION. Python is never named here: engineCommand is the only place.

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"

	tea "charm.land/bubbletea/v2"
)

const (
	sessionOpenTimeout = 40 * time.Second // a core start waits up to 10 s for readiness; the rest is slack
	sessionCloseWait   = 2 * time.Second
	flowReadyWait      = 30 * time.Second
)

// engineFolder is the CoCoLo folder this program runs from when it has an engine (setup.sh beside it), or "".
func engineFolder(args []string, exe string) string {
	if flagSet(args, "--no-engine") {
		return ""
	}
	dir := flagValue(args, "--engine-folder")
	if dir == "" {
		dir = filepath.Dir(exe)
	}
	if !engineScriptPresent(dir) {
		return ""
	}
	return dir
}

func flagSet(args []string, name string) bool {
	for _, a := range args {
		if a == name {
			return true
		}
	}
	return false
}

// expectedRelease is the folder's own release, read as plain text (no Python).
func expectedRelease(folder string) string {
	b, err := os.ReadFile(filepath.Join(folder, "packages", "codex-agents", "native-package", "VERSION"))
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}

const pairingText = "This cocolo program is not from this CoCoLo folder. Nothing was changed. Use the matching download, or run ./setup.sh."

// pairingRefusal checks this program's own bytes against the catalogue of the folder it runs from, by digest (ONE-13).
func pairingRefusal(folder, exe string) string {
	raw, err := os.ReadFile(filepath.Join(folder, "packages", "terminal", "catalogue.json"))
	if err != nil {
		return pairingText
	}
	var cat struct {
		Binaries map[string]struct {
			SHA256 string `json:"sha256"`
		} `json:"binaries"`
	}
	if json.Unmarshal(raw, &cat) != nil {
		return pairingText
	}
	body, err := os.ReadFile(exe)
	if err != nil {
		return pairingText
	}
	sum := sha256.Sum256(body)
	mine := hex.EncodeToString(sum[:])
	for _, b := range cat.Binaries {
		if strings.EqualFold(b.SHA256, mine) {
			return ""
		}
	}
	return pairingText
}

// sessionGate is a screen the owner must act on before Home: an offer (older), a refusal, or the start-up wait.
type sessionGate struct {
	Kind    string // "starting" | "update" | "check" | "refused"
	Case    string // the engine's version case
	Text    string
	Action  string
	Release string
	Install string
	Note    string // why the last Enter was refused (shown under the action)
	// F4-ONE: the engine's own control-project answer from session.open (nil = not given or not a boolean) and the project it
	// was given for; it decides F4 only for that project and only when no core install read exists (updateRefusal).
	Control *bool
	Project string
}

func (g *sessionGate) Error() string { return g.Text + " " + g.Action }

// engineRefusal is the engine's own refusal of session.open: its message and its action, kept apart so the screen can show both.
type engineRefusal struct{ Message, Action string }

func (e *engineRefusal) Error() string {
	return strings.TrimSpace(e.Message) + " " + strings.TrimSpace(e.Action)
}

// sessionTokens are the owner-scope session's socket and token: memory only (ONE-C).
type sessionTokens struct {
	socket, token, id string
}

func (t sessionTokens) String() string   { return "session(" + t.id + ")" } // never prints the token
func (t sessionTokens) GoString() string { return t.String() }

type flow struct {
	folder, exe string
	mu          sync.Mutex
	client      *EngineClient
	ready       chan struct{}
	readyErr    *sessionGate
	sess        *sessionTokens
	firstRun    bool
	pairingOff  bool                                     // tests only: a binary that is not in the catalogue
	dialCore    func(socket, token string) (Core, error) // DialCore in production
	command     func(req, rep *os.File) *exec.Cmd
}

func newFlow(folder, exe string) *flow {
	f := &flow{folder: folder, exe: exe, ready: make(chan struct{}), dialCore: func(s, t string) (Core, error) { return DialCore(s, t) }}
	f.command = func(req, rep *os.File) *exec.Cmd { return engineCommand(folder, req, rep) }
	return f
}

type flowReadyMsg struct{ err *sessionGate }

// startCmd starts the engine, checks the pairing both ways and runs initialize; it closes f.ready either way.
func (f *flow) startCmd() tea.Cmd {
	return func() tea.Msg {
		defer close(f.ready)
		if why := pairingRefusal(f.folder, f.exe); why != "" && !f.pairingOff {
			f.readyErr = &sessionGate{Kind: "refused", Text: why}
			return flowReadyMsg{f.readyErr}
		}
		c, err := StartEngine(f.command)
		if err != nil {
			f.readyErr = &sessionGate{Kind: "refused", Text: "Setup could not start.", Action: "Run ./setup.sh from the CoCoLo folder."}
			return flowReadyMsg{f.readyErr}
		}
		rel, err := c.Initialize(expectedRelease(f.folder))
		if want := expectedRelease(f.folder); err != nil || want == "" || rel != want {
			c.Close()
			f.readyErr = &sessionGate{Kind: "refused", Text: pairingText}
			if err != nil {
				f.readyErr.Text = "Setup stopped before it changed anything."
				f.readyErr.Action = "Run ./setup.sh from the CoCoLo folder."
			}
			return flowReadyMsg{f.readyErr}
		}
		f.mu.Lock()
		f.client = c
		f.mu.Unlock()
		return flowReadyMsg{}
	}
}

// isReady: the engine started and passed its pairing checks.
func (f *flow) isReady() bool {
	select {
	case <-f.ready:
		f.mu.Lock()
		defer f.mu.Unlock()
		return f.readyErr == nil && f.client != nil
	default:
		return false
	}
}

func (f *flow) wait() (*EngineClient, *sessionGate) {
	select {
	case <-f.ready:
	case <-time.After(flowReadyWait):
		return nil, &sessionGate{Kind: "refused", Text: "Setup did not start in time.", Action: "Run ./setup.sh from the CoCoLo folder."}
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.readyErr != nil {
		return nil, f.readyErr
	}
	return f.client, nil
}

// dial is the model's dial in engine mode: session.open, then the core with the token from memory.
func (f *flow) dial(p Project) (Core, error) {
	c, gate := f.wait()
	if gate != nil {
		return nil, gate
	}
	raw, err := c.Call("session.open", map[string]any{"project": p.Path}, sessionOpenTimeout)
	if err != nil {
		var ee *EngineError
		if errors.As(err, &ee) {
			if ee.Code == "method_not_found" {
				return nil, errors.New("this CoCoLo folder's engine cannot open a session yet")
			}
			return nil, &engineRefusal{Message: ee.Message, Action: ee.Action}
		}
		return nil, err
	}
	var r struct {
		Case      string          `json:"version_case"`
		Action    string          `json:"action"`
		Release   string          `json:"release"`
		Installed string          `json:"installed"`
		Socket    string          `json:"socket"`
		SessionID string          `json:"session_id"`
		Token     string          `json:"token"`
		Control   json.RawMessage `json:"control_project"`
	}
	if json.Unmarshal(raw, &r) != nil {
		return nil, errors.New("the engine's session reply could not be read")
	}
	switch r.Case {
	case "equal":
		if r.Socket == "" || r.Token == "" {
			return nil, errors.New("the engine opened no session")
		}
		f.mu.Lock()
		f.sess = &sessionTokens{socket: r.Socket, token: r.Token, id: r.SessionID}
		f.mu.Unlock()
		return f.dialCore(r.Socket, r.Token)
	case "older":
		return nil, &sessionGate{Kind: "update", Case: r.Case, Text: fmt.Sprintf("%s has CoCoLo %s installed; this download is %s.", p.Name, r.Installed, r.Release),
			Action: "Update it now? Nothing changes until you press Enter.", Release: r.Release, Install: r.Installed,
			Control: engineControl(r.Control), Project: p.Path}
	case "newer":
		return nil, &sessionGate{Kind: "refused", Case: r.Case, Text: clean2(r.Action), Release: r.Release, Install: r.Installed}
	case "missing", "malformed", "unreadable", "differs":
		return nil, &sessionGate{Kind: "check", Case: r.Case, Text: clean2(r.Action), Action: "Press Enter to check this project (setup's checks).", Release: r.Release, Install: r.Installed}
	}
	return nil, &sessionGate{Kind: "refused", Case: r.Case, Text: "This project's version could not be decided.", Action: "Run ./setup.sh to check it."}
}

// engineControl reads the engine's control_project answer: only a JSON boolean counts; anything else is unknown (nil).
func engineControl(raw json.RawMessage) *bool {
	v := strings.TrimSpace(string(raw))
	if v != "true" && v != "false" {
		return nil
	}
	b := v == "true"
	return &b
}

// close ends the session (this session's token only) and the engine; best effort, bounded.
func (f *flow) close() {
	f.mu.Lock()
	c, had := f.client, f.sess != nil
	f.sess = nil
	f.mu.Unlock()
	if c == nil {
		return
	}
	if had && c.State() == engReady {
		_, _ = c.Call("session.close", map[string]any{}, sessionCloseWait)
	}
	c.Shutdown()
	time.Sleep(50 * time.Millisecond)
	c.Close()
}

// ---- model side ----

// gateKey handles Enter on a gate screen: update (older) and check (missing, malformed, ...) start a run.
func (m Model) gateKey(k string) (tea.Model, tea.Cmd) {
	g := m.gate
	if g == nil || m.fl == nil || k != "enter" {
		return m, nil
	}
	if g.Kind == "start" { // a first run that stopped: again (no project is needed for it)
		return m.startRun("setup.run", nil)
	}
	if m.project == nil {
		return m, nil
	}
	switch g.Kind {
	case "update":
		// F4: the control project is never updated from here. Its identity must be known from the core's own install read or,
		// with no core read, the engine's session.open answer (F4-ONE); unknown or disagreeing fails closed, and the control
		// project goes only through the reviewed install (reviewedRefusal decides).
		if why := m.updateRefusal(); why != "" {
			if m.isControlProject() {
				nm, cmd := m.reviewedViaEngine()
				return nm.gateNote(nm.wizardNote), cmd
			}
			return m.gateNote(why), nil
		}
		return m.startRun("update.run", map[string]any{"project": m.project.Path})
	case "check":
		return m.startRun("setup.run", map[string]any{"project": m.project.Path})
	}
	return m, nil
}

// isControlProject: the authoritative answers (core install read, else the engine's) agree that this window's project is the
// control project.
func (m Model) isControlProject() bool {
	ctl, known := m.controlAnswer()
	return known && ctl
}

// gateNote shows why Enter did nothing, on the gate screen itself (a copy: the shared gate is never edited in place).
func (m Model) gateNote(why string) Model {
	if m.gate != nil && why != "" {
		g := *m.gate
		g.Note = why
		m.gate = &g
	}
	return m
}

// closeBefore ends the core connection and waits for it (bounded): nothing may still talk to the core when an update runs.
func closeBefore(c Core) bool {
	done := make(chan struct{})
	go func() { _ = c.Close(); close(done) }()
	select {
	case <-done:
		return true
	case <-time.After(sessionCloseWait):
		return false
	}
}

// startRun sends ONE mutating request and shows its screens. Core traffic stops and the connection is closed first (ONE-13a);
// afterwards the project is opened again with a fresh session.open, whatever the run's outcome.
func (m Model) startRun(method string, params map[string]any) (Model, tea.Cmd) {
	if m.fl == nil || m.eng != nil {
		return m, nil
	}
	if method == "update.run" { // F4 at the one place that sends it
		if why := m.updateRefusal(); why != "" {
			m.wizardNote = why
			return m.gateNote(why), nil
		}
	}
	c, gate := m.fl.wait()
	if gate != nil {
		m.gate = gate
		m.view = "gate"
		return m, nil
	}
	old := m.core
	m.core, m.connecting, m.connFailed = nil, false, false // no scheduling, no redial, no read against the old core
	m.gen++                                                // outstanding reads, mutations and dials are ignored when they land
	m.busy, m.fetching, m.reads, m.muts, m.mutQ = 0, false, 0, 0, nil
	if old != nil && !closeBefore(old) {
		m.wizardNote = "The connection to the project could not be closed, so nothing was changed."
		if m.project != nil {
			m = m.connect(*m.project)
		}
		return m.gateNote(m.wizardNote), m.drain()
	}
	if err := c.Run(method, params); err != nil {
		m.wizardNote = "That could not start: " + plainReason(err)
		if m.project != nil && old != nil { // nothing ran: the project's core comes back
			m = m.connect(*m.project)
			return m, m.drain()
		}
		return m, nil
	}
	m, cmd := m.openEngineScreen(c, method)
	m.eng.after = firstRunOr(method)
	return m, tea.Batch(cmd, m.drain())
}

// firstRunOr is what leaves the finished run screen: first run -> remember the project and its providers; every run -> open
// the project again.
func firstRunOr(method string) func(Model, *RunResult) (Model, tea.Cmd) {
	return func(m Model, res *RunResult) (Model, tea.Cmd) {
		if res != nil && method == "setup.run" && res.Project != "" && filepath.IsAbs(res.Project) {
			p := newProject(res.Project)
			m.project = &p
			m = m.saveLast(p.Path)
			m.chosen = chosenProviders(res.Providers)
			m.gate = nil
			if m.fl != nil && m.fl.firstRun { // ONE-1: routing comes after the session, limited to the providers setup returned
				m.fl.firstRun, m.firstRunRouting = false, true
			}
		}
		if m.project == nil { // a first run that did not finish: offer it again
			m.gate = &sessionGate{Kind: "start", Text: "Setup did not finish.", Action: "Press Enter to run setup again."}
			m.view = "gate"
			return m, nil
		}
		m = m.connect(*m.project)
		m.afterRun = true // a refusal of this session.open replaces the old gate (M5)
		return m, m.drain()
	}
}

// chosenProviders is ONE-16: the providers setup.run reported, so routing offers only those (nil = no restriction).
func chosenProviders(v any) map[string]bool {
	obj, ok := v.(map[string]any)
	if !ok || len(obj) == 0 {
		return nil
	}
	out := map[string]bool{}
	for k, val := range obj {
		if s, _ := val.(string); s == "on" {
			switch k {
			case "codex":
				out["Codex"] = true
			case "claude":
				out["Claude"] = true
			}
		}
	}
	return out
}

// reviewedViaEngine is the reviewed install (TERM-10/14): its own method, the project path only.
func (m Model) reviewedViaEngine() (Model, tea.Cmd) {
	if why := m.reviewedRefusal(); why != "" {
		m.wizardNote = why
		return m, nil
	}
	return m.startRun("install.reviewed", map[string]any{"project": m.project.Path})
}

func (m Model) gateView(h int) []string {
	g := m.gate
	w := max(m.w-6, 20)
	var out []string
	if g == nil {
		return []string{"  Starting CoCoLo..."}
	}
	style := m.th.Attn
	title := map[string]string{"update": "Update available", "check": "Check this project", "refused": "CoCoLo cannot open this project",
		"starting": "Starting CoCoLo", "start": "Setup"}[g.Kind]
	out = append(out, "  "+m.th.Nav.Render(title), "")
	for _, l := range wrapWords(g.Text, w) {
		out = append(out, "  "+style.Render(l))
	}
	if g.Action != "" {
		out = append(out, "")
		for _, l := range wrapWords(g.Action, w) {
			out = append(out, "  "+m.th.Text.Render(l))
		}
	}
	if g.Note != "" {
		out = append(out, "")
		for _, l := range wrapWords(g.Note, w) {
			out = append(out, "  "+style.Render(l))
		}
	}
	if g.Kind == "refused" {
		out = append(out, "", "  "+m.th.Muted.Render("Ctrl+C quits."))
	} else if g.Kind != "starting" {
		out = append(out, "", "  "+m.th.Muted.Render("Enter go ahead   Ctrl+C quit (nothing changes until you press Enter)"))
	}
	return out
}
