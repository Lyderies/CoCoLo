package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"
	"time"
)

// ---- a stand-in engine: this test binary, re-executed, reading fd 3 and writing fd 4 ----

func TestEngineHelperProcess(t *testing.T) {
	mode := os.Getenv("COCOLO_FAKE_ENGINE")
	if mode == "" {
		t.Skip("helper process only")
	}
	in, out := os.NewFile(3, "req"), os.NewFile(4, "rep")
	rd := bufio.NewReader(in)
	say := func(v map[string]any) {
		v["jsonrpc"] = "2.0"
		b, _ := json.Marshal(v)
		out.Write(append(b, '\n'))
	}
	if mode == "deaf" { // never reads, never answers
		time.Sleep(30 * time.Second)
		return
	}
	for {
		line, err := rd.ReadBytes('\n')
		if err != nil {
			return
		}
		var m map[string]any
		_ = json.Unmarshal(line, &m)
		switch m["method"] {
		case "initialize":
			say(map[string]any{"id": m["id"], "result": map[string]any{"protocol": 1, "release": "9.9.9", "engine_pid": os.Getpid()}})
		case "setup.run":
			switch mode {
			case "die":
				say(map[string]any{"method": "ui.step", "params": map[string]any{"step": 4, "name": "Install", "status": map[string]any{}}})
				say(map[string]any{"method": "log.line", "params": map[string]any{"text": "12:00:00  installer install --target /p: started"}})
				os.Exit(3)
			case "handover":
				say(map[string]any{"id": "r1:1", "method": "tty.handover", "params": map[string]any{"why": "attest", "qid": "r1:1"}})
				// wait for the terminal's reply on the pipe, then say tty.done
				reply, _ := rd.ReadBytes('\n')
				if strings.Contains(string(reply), `"r1:1"`) {
					time.Sleep(50 * time.Millisecond)
					say(map[string]any{"method": "tty.done", "params": map[string]any{}})
				}
				say(map[string]any{"id": m["id"], "result": map[string]any{"status": "done", "changed": "some", "project": "/p", "providers": map[string]any{}, "summary": []string{}}})
			case "handover-gate": // starts when the START file exists; the hand-over lasts until the gate file exists
				for start := os.Getenv("COCOLO_FAKE_START"); start != ""; {
					if _, err := os.Stat(start); err == nil {
						break
					}
					time.Sleep(10 * time.Millisecond)
				}
				say(map[string]any{"id": "r1:1", "method": "tty.handover", "params": map[string]any{"why": "attest", "qid": "r1:1"}})
				rd.ReadBytes('\n')
				if got := os.Getenv("COCOLO_FAKE_GOT"); got != "" { // the child owns the terminal: it prints, then reads a line typed there
					os.Stdout.WriteString("CHILD-HAS-THE-TERMINAL\r\n")
					in, _ := bufio.NewReader(os.Stdin).ReadString('\n')
					os.WriteFile(got, []byte(in), 0o600)
				}
				for {
					if _, err := os.Stat(os.Getenv("COCOLO_FAKE_GATE")); err == nil {
						break
					}
					time.Sleep(20 * time.Millisecond)
				}
				say(map[string]any{"method": "tty.done", "params": map[string]any{}})
				say(map[string]any{"id": m["id"], "result": map[string]any{"status": "done", "changed": "none", "project": "/p", "providers": map[string]any{}, "summary": []string{}}})
			case "handover-die":
				say(map[string]any{"id": "r1:1", "method": "tty.handover", "params": map[string]any{"qid": "r1:1"}})
				rd.ReadBytes('\n')
				os.Exit(4)
			case "ask":
				say(map[string]any{"id": "r1:1", "method": "ui.menu", "params": map[string]any{"title": "Providers", "items": []string{"Looks right", "Quit"}, "default": 0, "qid": "r1:1"}})
				say(map[string]any{"id": "r1:1", "method": "ui.menu", "params": map[string]any{"items": []string{"again"}}}) // a repeated id: never shown twice
				reply, _ := rd.ReadBytes('\n')
				say(map[string]any{"id": m["id"], "result": map[string]any{"status": "done", "changed": "none", "project": "/p", "providers": map[string]any{}, "summary": []string{string(reply)}}})
			}
		}
	}
}

func fakeEngine(t *testing.T, mode string) *EngineClient {
	t.Helper()
	c, err := StartEngine(func(req, rep *os.File) *exec.Cmd {
		cmd := exec.Command(os.Args[0], "-test.run=TestEngineHelperProcess")
		cmd.Env = append(os.Environ(), "COCOLO_FAKE_ENGINE="+mode)
		cmd.ExtraFiles = []*os.File{req, rep}
		return cmd
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(c.Close)
	return c
}

func nextEvent(t *testing.T, c *EngineClient, kind string) EngineEvent {
	t.Helper()
	timeout := time.After(15 * time.Second)
	for {
		select {
		case ev, ok := <-c.Events():
			if !ok {
				t.Fatalf("stream closed while waiting for %s", kind)
			}
			if ev.Kind == kind {
				return ev
			}
		case <-timeout:
			t.Fatalf("no %s event", kind)
		}
	}
}

func TestEngineHandshakeStatesAndOneMutatingRun(t *testing.T) {
	c := fakeEngine(t, "ask")
	if err := c.Run("setup.run", nil); err != errEngineNotReady {
		t.Fatalf("a run before initialize must be refused, got %v", err)
	}
	rel, err := c.Initialize("1")
	if err != nil || rel != "9.9.9" {
		t.Fatalf("initialize: %q %v", rel, err)
	}
	if _, err := c.Initialize("1"); err != errEngineNotReady {
		t.Fatalf("initialize only once, got %v", err)
	}
	if err := c.Run("setup.run", map[string]any{"project": "/p"}); err != nil {
		t.Fatal(err)
	}
	if err := c.Run("update.run", map[string]any{"project": "/p"}); err != errEngineBusy {
		t.Fatalf("one mutating run at a time, got %v", err)
	}
	q := nextEvent(t, c, "request")
	if q.QID != "r1:1" || q.Method != "ui.menu" {
		t.Fatalf("question: %+v", q)
	}
	if err := c.Answer("r1:1", map[string]any{"index": 0}); err != nil {
		t.Fatal(err)
	}
	if err := c.Answer("r1:1", map[string]any{"index": 0}); err != errQuestionClosed { // single use
		t.Fatalf("a second answer must never be sent, got %v", err)
	}
	if err := c.Answer("r1:9", map[string]any{}); err != errQuestionClosed {
		t.Fatalf("an unknown question must never be answered, got %v", err)
	}
	done := nextEvent(t, c, "done")
	if done.Result == nil || done.Result.Status != "done" || done.Result.Changed != "none" {
		t.Fatalf("final reply: %+v %v", done.Result, done.Err)
	}
	// The engine's repeated id was ignored, so exactly one answer line reached it.
	if len(done.Result.Summary) != 1 || strings.Count(done.Result.Summary[0], `"r1:1"`) != 1 {
		t.Fatalf("the engine saw: %v", done.Result.Summary)
	}
	if c.State() != engReady {
		t.Fatalf("state after the run: %v", c.State())
	}
}

func TestEngineInitializeHasADeadline(t *testing.T) {
	old := engineInitTimeout
	engineInitTimeout = 300 * time.Millisecond
	defer func() { engineInitTimeout = old }()
	c := fakeEngine(t, "deaf")
	start := time.Now()
	if _, err := c.Initialize("1"); err == nil || time.Since(start) > 5*time.Second {
		t.Fatalf("a silent engine must time out, got %v after %v", err, time.Since(start))
	}
}

func TestEngineWriterIsBoundedAndAStalledEngineIsLost(t *testing.T) {
	old := engineWriteStall
	engineWriteStall = 300 * time.Millisecond
	defer func() { engineWriteStall = old }()
	c := fakeEngine(t, "deaf") // never reads fd 3
	big := strings.Repeat("x", 200<<10)
	for i := 0; i < engineQueueLimit+5; i++ {
		_ = c.send(map[string]any{"id": 1000 + i, "method": "noop", "params": map[string]any{"pad": big}})
	}
	ev := nextEvent(t, c, "exit") // the stalled write (or the overflow) ended the engine
	if ev.Err == nil {
		t.Fatal("a lost engine must report how it ended")
	}
}

func TestEngineDeathMidRunIsHonestAndKeepsAPrivateLog(t *testing.T) {
	dir := t.TempDir()
	engineLogDir = func() string { return filepath.Join(dir, "logs") }
	defer func() { engineLogDir = func() string { return filepath.Join(stateRoot(), "terminal-logs") } }()
	c := fakeEngine(t, "die")
	if _, err := c.Initialize("1"); err != nil {
		t.Fatal(err)
	}
	m := NewModel(true)
	m.view = "home"
	if err := c.Run("setup.run", nil); err != nil {
		t.Fatal(err)
	}
	m, _ = m.openEngineScreen(c, "setup.run")
	for m.eng != nil && !m.eng.ended {
		ev, ok := <-c.Events()
		m, _ = m.engineEvent(engineEventMsg{ev: ev, ok: ok})
	}
	s := m.eng
	if !strings.Contains(s.endText, changedMaybeText) || strings.Contains(s.endText, "nothing") {
		t.Fatalf("after a change began the text must say changes may have completed: %q", s.endText)
	}
	if s.endLog == "" || !strings.Contains(s.endText, s.endLog) {
		t.Fatalf("the kept log must be named: %q", s.endText)
	}
	info, err := os.Stat(s.endLog)
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("kept log: %v %v", info, err)
	}
	if d, _ := os.Stat(filepath.Dir(s.endLog)); d.Mode().Perm() != 0o700 {
		t.Fatalf("kept log folder mode %v", d.Mode().Perm())
	}
	body, _ := os.ReadFile(s.endLog)
	if !strings.Contains(string(body), "installer install") {
		t.Fatalf("the log lost its lines: %q", body)
	}
	// Before any change: the other wording.
	if got := CrashText(false, ""); got != noChangeText {
		t.Fatalf("no change began: %q", got)
	}
}

func TestEngineKeepsOnlyTheLastFiveLogs(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "logs")
	for i := 0; i < 8; i++ {
		if _, err := keepStepLog(dir, []string{"line"}); err != nil {
			t.Fatal(err)
		}
	}
	names, _ := filepath.Glob(filepath.Join(dir, "setup-*.log"))
	if len(names) != keptLogs {
		t.Fatalf("kept %d logs", len(names))
	}
}

func TestEngineHandoverRepliesAfterReleaseAndEndsOnTtyDoneOrEngineExit(t *testing.T) {
	c := fakeEngine(t, "handover")
	if _, err := c.Initialize("1"); err != nil {
		t.Fatal(err)
	}
	_ = c.Run("setup.run", nil)
	ev := nextEvent(t, c, "request")
	if ev.Method != "tty.handover" {
		t.Fatalf("expected a hand-over, got %+v", ev)
	}
	finished := make(chan error, 1)
	go func() { finished <- (&handoverCommand{c: c, qid: ev.QID}).Run() }()
	select {
	case err := <-finished:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("the hand-over never ended on tty.done")
	}
	nextEvent(t, c, "done")

	// The engine dying during a hand-over also ends it (the screen is restored anyway).
	d := fakeEngine(t, "handover-die")
	_, _ = d.Initialize("1")
	_ = d.Run("setup.run", nil)
	ev = nextEvent(t, d, "request")
	go func() { finished <- (&handoverCommand{c: d, qid: ev.QID}).Run() }()
	select {
	case <-finished:
	case <-time.After(10 * time.Second):
		t.Fatal("an engine that died during the hand-over left the terminal released")
	}
}

// ---- the recorded fixture from the real engine ----

type fixtureLine struct {
	Dir string          `json:"dir"`
	Msg json.RawMessage `json:"msg"`
}

func TestEngineFixtureFromTheRealEngineParsesAndAnswersOnce(t *testing.T) {
	f, err := os.Open("testdata/engine-fixture.jsonl")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	c := newTestClient(engStarting)
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 8<<20)
	refused := 0
	type sentAnswer struct{ id, result string }
	var accepted []sentAnswer
	for sc.Scan() {
		var l fixtureLine
		if json.Unmarshal(sc.Bytes(), &l) != nil {
			t.Fatalf("fixture line: %s", sc.Text())
		}
		var m wireMessage
		if json.Unmarshal(l.Msg, &m) != nil {
			continue // a deliberately malformed line the test sent
		}
		if l.Dir == "out" {
			var id int
			_ = json.Unmarshal(m.ID, &id)
			switch m.Method {
			case "initialize":
				c.next = id - 1
				c.call("initialize", nil)
			case "setup.run", "update.run":
				c.next = id - 1
				c.state = engReady
				_ = c.Run(m.Method, nil)
			case "":
				var qid string
				if json.Unmarshal(m.ID, &qid) == nil && len(m.Result) > 0 {
					if c.Answer(qid, json.RawMessage(m.Result)) == errQuestionClosed {
						refused++
					} else {
						accepted = append(accepted, sentAnswer{qid, string(m.Result)})
					}
				}
			}
			continue
		}
		c.dispatch(l.Msg)
	}
	go c.finish(nil)
	kinds := map[string]int{}
	var results []string
	for ev := range c.events {
		kinds[ev.Kind+" "+ev.Method]++
		if ev.Kind == "done" {
			if ev.Err != nil || ev.Result == nil {
				t.Fatalf("done: %+v", ev)
			}
			results = append(results, ev.Result.Status)
		}
	}
	if kinds["request ui.menu"] < 5 || kinds["request tty.handover"] < 1 || kinds["notify ui.list"] < 20 || kinds["notify log.line"] < 20 {
		t.Fatalf("the recorded messages were not all understood: %v", kinds)
	}
	if strings.Join(results, ",") != "done,done,stopped,stopped" {
		t.Fatalf("run results: %v", results)
	}
	if refused < 3 { // the engine's probes (an unknown id, a stale digest, a duplicate) are never sent by this client
		t.Fatalf("only %d stale answers were refused", refused)
	}
	// The client's OWN outbound answers are exactly the recorded ones it accepted (the inbound progression is supported by
	// what this client really sent), and no question id left twice.
	seen := map[string]bool{}
	close(c.outq)
	var sent []sentAnswer
	for line := range c.outq {
		var m wireMessage
		_ = json.Unmarshal(line, &m)
		if m.Method == "" && len(m.Result) > 0 {
			if seen[string(m.ID)] {
				t.Fatalf("answer sent twice for %s", m.ID)
			}
			seen[string(m.ID)] = true
			var qid string
			_ = json.Unmarshal(m.ID, &qid)
			sent = append(sent, sentAnswer{qid, string(m.Result)})
		}
	}
	if len(sent) != len(accepted) || len(accepted) < 5 {
		t.Fatalf("the client sent %d answers; the recording accepted %d", len(sent), len(accepted))
	}
	for i := range sent {
		var x, y any
		_ = json.Unmarshal([]byte(sent[i].result), &x)
		_ = json.Unmarshal([]byte(accepted[i].result), &y)
		if sent[i].id != accepted[i].id || fmt.Sprint(x) != fmt.Sprint(y) {
			t.Fatalf("answer %d: client sent %v, recording has %v", i, sent[i], accepted[i])
		}
	}
}

// ---- the screens ----

func screenFor(t *testing.T) (Model, *EngineClient) {
	t.Helper()
	c := newTestClient(engRunning)
	m := NewModel(true)
	m, _ = m.openEngineScreen(c, "setup.run")
	return m, c
}

func feed(m Model, ev EngineEvent) Model {
	m, _ = m.engineEvent(engineEventMsg{ev: ev, ok: true})
	return m
}

func TestEngineScreenShowsTheEnginesScreenAndSanitisesIt(t *testing.T) {
	m, _ := screenFor(t)
	m = feed(m, EngineEvent{Kind: "notify", Method: "ui.step", Params: map[string]any{"step": 2.0, "name": "Project", "status": map[string]any{}}})
	m = feed(m, EngineEvent{Kind: "notify", Method: "ui.body", Params: map[string]any{"text": "Close every session.\x1b[31m first"}})
	m = feed(m, EngineEvent{Kind: "notify", Method: "ui.list", Params: map[string]any{"kind": "ok", "text": "Packages \x1b]0;evil\x07installed"}})
	view := strings.Join(m.engineView(30), "\n")
	for _, want := range []string{"step 2, Project", "Close every session.", "Packages", "installed"} {
		if !strings.Contains(view, want) {
			t.Fatalf("missing %q in\n%s", want, view)
		}
	}
	view = regexp.MustCompile("\x1b\\[[0-9;]*m").ReplaceAllString(view, "") // the theme's own styling is allowed
	if strings.ContainsAny(view, "\x1b\x07") || strings.Contains(view, "evil") {
		t.Fatalf("a control character reached the screen: %q", view)
	}
}

func TestEngineScreenAnswersEachQuestionOnceAndNeverTheStaleOne(t *testing.T) {
	m, c := screenFor(t)
	offer(c, "r1:3:abc")
	m = feed(m, EngineEvent{Kind: "request", Method: "ui.menu", QID: "r1:3:abc", Params: map[string]any{
		"title": "Install", "items": []any{"Install now", "Skip", "Quit"}, "default": 0.0}})
	mm, _ := m.engineKey("down")
	m = mm.(Model)
	mm, _ = m.engineKey("enter")
	m = mm.(Model)
	line := <-c.outq
	if !strings.Contains(string(line), `"id":"r1:3:abc"`) || !strings.Contains(string(line), `"index":1`) {
		t.Fatalf("answer: %s", line)
	}
	mm, _ = m.engineKey("enter") // nothing is open any more
	if len(c.outq) != 0 {
		t.Fatal("a second Enter sent a second answer")
	}
	// Toggles and the text prompt answer in the shapes the engine validates.
	offer(c, "r1:4")
	m = feed(mm.(Model), EngineEvent{Kind: "request", Method: "ui.toggles", QID: "r1:4", Params: map[string]any{"state": "11", "items": []any{"Codex", "Claude"}}})
	for _, k := range []string{"space", "enter"} {
		mm, _ = m.engineKey(k)
		m = mm.(Model)
	}
	if got := string(<-c.outq); !strings.Contains(got, `"state":"01"`) {
		t.Fatalf("toggles answer: %s", got)
	}
	offer(c, "r1:5")
	m = feed(m, EngineEvent{Kind: "request", Method: "ui.ask_text", QID: "r1:5", Params: map[string]any{"prompt": "Project path", "default": "/def"}})
	for _, k := range []string{"/", "a", "enter"} {
		mm, _ = m.engineKey(k)
		m = mm.(Model)
	}
	if got := string(<-c.outq); !strings.Contains(got, `"text":"/a"`) {
		t.Fatalf("text answer: %s", got)
	}
}

func TestEngineScreenCancelSaysWhatItIsDoing(t *testing.T) {
	m, _ := screenFor(t)
	m.eng.c.cmd = &exec.Cmd{} // no process: Cancel only signals when there is one
	mm, _ := m.engineKey("ctrl+c")
	m = mm.(Model)
	if !strings.Contains(strings.Join(m.engineView(20), "\n"), "Stopping.") {
		t.Fatal("cancel must show it is stopping")
	}
	m.eng.c.protect = true
	if !strings.Contains(strings.Join(m.engineView(20), "\n"), "Finishing the current change, then stopping.") {
		t.Fatal("inside a protected change the screen must say it is finishing it")
	}
}

// ---- the real engine (U2), when a CoCoLo folder is named ----

func TestEngineRealEngineHandshakeAndCancel(t *testing.T) {
	folder := os.Getenv("COCOLO_ENGINE_FOLDER")
	if folder == "" {
		t.Skip("set COCOLO_ENGINE_FOLDER to a CoCoLo folder with setup.sh --engine")
	}
	c, err := StartEngine(func(req, rep *os.File) *exec.Cmd { return engineCommand(folder, req, rep) })
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	rel, err := c.Initialize("1")
	if err != nil || rel == "" {
		t.Fatalf("initialize: %q %v", rel, err)
	}
	project := t.TempDir()
	if err := c.Run("setup.run", map[string]any{"project": project}); err != nil {
		t.Fatal(err)
	}
	nextEvent(t, c, "request") // the first question, a human's to answer
	c.Cancel()
	done := nextEvent(t, c, "done")
	if done.Result == nil || done.Result.Status != "stopped" || done.Result.Changed != "none" {
		t.Fatalf("cancelled run: %+v %v", done.Result, done.Err)
	}
	c.Shutdown()
	nextEvent(t, c, "exit")
}

// ---- U3a fix round 1: red-first tests for the review's findings ----

// newTestClient builds a client with no process and no goroutines of its own (the tests feed dispatch and read outq).
func newTestClient(state engineState) *EngineClient { return newEngineClient(state) }

func settleGoroutines(t *testing.T, base int) {
	t.Helper()
	deadline := time.Now().Add(8 * time.Second)
	for runtime.NumGoroutine() > base && time.Now().Before(deadline) {
		time.Sleep(50 * time.Millisecond)
	}
	if n := runtime.NumGoroutine(); n > base {
		buf := make([]byte, 1<<16)
		t.Fatalf("goroutines leaked: %d > %d\n%s", n, base, buf[:runtime.Stack(buf, true)])
	}
}

func TestU3aFixH1CloseLeavesNoGoroutinesAndNoDescriptors(t *testing.T) {
	base := runtime.NumGoroutine()
	c := fakeEngine(t, "ask")
	if _, err := c.Initialize("1"); err != nil {
		t.Fatal(err)
	}
	c.Close()
	c.Close() // idempotent
	if err := c.send(map[string]any{"id": 77, "method": "noop"}); err == nil {
		t.Fatal("a send after Close must be refused")
	}
	if _, err := c.w.Stat(); err == nil {
		t.Fatal("the request pipe is still open")
	}
	settleGoroutines(t, base)
	if _, err := c.r.Stat(); err == nil {
		t.Fatal("the reply pipe is still open")
	}
}

func TestU3aFixH1NormalEndAlsoReleasesEverything(t *testing.T) {
	base := runtime.NumGoroutine()
	c := fakeEngine(t, "ask")
	_, _ = c.Initialize("1")
	c.Shutdown()
	c.Close()
	settleGoroutines(t, base)
	if _, err := c.r.Stat(); err == nil {
		t.Fatal("the reply pipe is still open")
	}
}

func TestU3aFixH2TransportFailureLosesTheEngineAndClosesTheRequestPipe(t *testing.T) {
	old := engineWriteStall
	engineWriteStall = 300 * time.Millisecond
	defer func() { engineWriteStall = old }()
	c := fakeEngine(t, "deaf")
	big := strings.Repeat("x", 200<<10)
	for i := 0; i < 8; i++ {
		_ = c.send(map[string]any{"id": 2000 + i, "method": "noop", "params": map[string]any{"pad": big}})
	}
	deadline := time.Now().Add(10 * time.Second)
	for c.State() != engLost && c.State() != engClosed && time.Now().Before(deadline) {
		time.Sleep(20 * time.Millisecond)
	}
	if s := c.State(); s != engLost && s != engClosed {
		t.Fatalf("a failed write must end in the lost state, got %v", s)
	}
	if err := c.send(map[string]any{"id": 3000, "method": "noop"}); err == nil {
		t.Fatal("nothing may be queued once the engine is lost")
	}
	if _, err := c.w.Stat(); err == nil {
		t.Fatal("the request pipe must be closed once the engine is lost")
	}
	if err := c.Run("setup.run", nil); err != errEngineLost {
		t.Fatalf("a run on a lost engine: %v", err)
	}
	nextEvent(t, c, "exit")
}

func TestU3aFixH3HandoverCompletionCannotBeLost(t *testing.T) {
	c := newTestClient(engRunning)
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"r1:1","method":"tty.handover","params":{"qid":"r1:1"}}`))
	c.dispatch([]byte(`{"jsonrpc":"2.0","method":"tty.done","params":{}}`)) // already here before our Run looks
	done := make(chan error, 1)
	go func() { done <- (&handoverCommand{c: c, qid: "r1:1"}).Run() }()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("a tty.done that arrived early was consumed: the hand-over never ended")
	}
	// Two hand-overs in a row each end on their own completion.
	for _, q := range []string{"r1:2", "r1:3"} {
		c.dispatch([]byte(`{"jsonrpc":"2.0","id":"` + q + `","method":"tty.handover","params":{}}`))
		go func() { done <- (&handoverCommand{c: c, qid: q}).Run() }()
		time.Sleep(50 * time.Millisecond)
		select {
		case <-done:
			t.Fatal("a hand-over ended before its own tty.done")
		default:
		}
		c.dispatch([]byte(`{"jsonrpc":"2.0","method":"tty.done","params":{}}`))
		select {
		case <-done:
		case <-time.After(3 * time.Second):
			t.Fatalf("hand-over %s never ended", q)
		}
	}
}

func TestU3aFixH4ReaderNeverBlocksOnTheUIQueue(t *testing.T) {
	c := newTestClient(engRunning)
	// nobody reads the UI stream during the hand-over (its buffer is 16; 600 events follow)
	go c.dispatchAll(t, 600)
	done := make(chan error, 1)
	time.Sleep(100 * time.Millisecond)
	go func() { done <- (&handoverCommand{c: c, qid: "r1:1"}).Run() }()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("events queued behind a released UI blocked the hand-over's completion")
	}
	n := 0
	for ev := range c.eventsAfterDrain(t) {
		if ev.Kind == "notify" && ev.Method == "ui.body" {
			if int(ev.Params["n"].(float64)) != n {
				t.Fatalf("event order broken at %d", n)
			}
			n++
		}
	}
	if n != 600 {
		t.Fatalf("%d of 600 events survived", n)
	}
}

func TestU3aFixH5AnswersAreBoundToTheCurrentQuestion(t *testing.T) {
	ask := func(c *EngineClient, qid string) {
		c.dispatch([]byte(`{"jsonrpc":"2.0","id":"` + qid + `","method":"ui.pause","params":{}}`))
	}
	// cancel invalidates
	c := newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	ask(c, "q1")
	c.Cancel()
	if err := c.Answer("q1", map[string]any{}); err != errQuestionClosed {
		t.Fatalf("after cancel: %v", err)
	}
	// replacement invalidates
	c = newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	ask(c, "q1")
	ask(c, "q2")
	if err := c.Answer("q1", map[string]any{}); err != errQuestionClosed {
		t.Fatalf("after replacement: %v", err)
	}
	if err := c.Answer("q2", map[string]any{}); err != nil {
		t.Fatalf("the current question: %v", err)
	}
	// completion invalidates
	c = newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	ask(c, "q1")
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":1,"result":{"status":"done","changed":"none","project":"/p","providers":{},"summary":[]}}`))
	if err := c.Answer("q1", map[string]any{}); err != errQuestionClosed {
		t.Fatalf("after completion: %v", err)
	}
	// close invalidates
	c = newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	ask(c, "q1")
	c.Close()
	if err := c.Answer("q1", map[string]any{}); err == nil {
		t.Fatal("after close an answer was accepted")
	}
}

func TestU3aFixNilParamsAreAnEmptyObject(t *testing.T) {
	c := newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	if line := string(<-c.outq); !strings.Contains(line, `"params":{}`) {
		t.Fatalf("nil params went out as %s", line)
	}
}

func TestU3aFixM6OverlongAnswerIsRefusedLocallyAndRejectionRestoresTheQuestion(t *testing.T) {
	m, c := screenFor(t)
	offer(c, "r1:5")
	m = feed(m, EngineEvent{Kind: "request", Method: "ui.ask_text", QID: "r1:5", Params: map[string]any{"prompt": "Path"}})
	m.eng.q.text = strings.Repeat("x", 4097)
	mm, _ := m.engineKey("enter")
	m = mm.(Model)
	if len(c.outq) != 0 || m.eng.q == nil {
		t.Fatalf("an answer over 4096 characters must not leave, and the question must stay (sent=%d q=%v)", len(c.outq), m.eng.q)
	}
	if !strings.Contains(m.eng.notice, "4096") {
		t.Fatalf("the owner is told why: %q", m.eng.notice)
	}
	m.eng.q.text = "ok"
	mm, _ = m.engineKey("enter")
	m = mm.(Model)
	if len(c.outq) != 1 {
		t.Fatal("a valid answer was not sent")
	}
	m = feed(m, EngineEvent{Kind: "notify", Method: "ui.rejected", Params: map[string]any{"qid": "r1:5", "reason": "invalid"}})
	if m.eng.q == nil || m.eng.q.qid != "r1:5" {
		t.Fatal("an invalid rejection must bring the question back")
	}
	mm, _ = m.engineKey("enter")
	if len(c.outq) != 2 {
		t.Fatal("the restored question cannot be answered again")
	}
	// a rejection for some other id changes nothing
	m = feed(mm.(Model), EngineEvent{Kind: "notify", Method: "ui.rejected", Params: map[string]any{"qid": "zzz", "reason": "invalid"}})
	if m.eng.q != nil && m.eng.q.qid == "zzz" {
		t.Fatal("a foreign rejection restored a question")
	}
}

func offer(c *EngineClient, qid string) {
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"` + qid + `","method":"ui.pause","params":{}}`))
	for len(c.events) > 0 {
		<-c.events
	}
}

// dispatchAll plays a hand-over question, n ordered notifications and then tty.done, as the reader would.
func (c *EngineClient) dispatchAll(t *testing.T, n int) {
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"r1:1","method":"tty.handover","params":{"qid":"r1:1"}}`))
	for i := 0; i < n; i++ {
		c.dispatch([]byte(fmt.Sprintf(`{"jsonrpc":"2.0","method":"ui.body","params":{"n":%d}}`, i)))
	}
	c.dispatch([]byte(`{"jsonrpc":"2.0","method":"tty.done","params":{}}`))
}

// eventsAfterDrain ends the stream (the engine is gone) and returns everything the UI would still read.
func (c *EngineClient) eventsAfterDrain(t *testing.T) <-chan EngineEvent {
	go c.finish(nil)
	return c.Events()
}

// ---- U3a fix round 2 ----

func TestU3aFix2SpoolHasAByteBudgetAndOverflowLosesTheSessionPlainly(t *testing.T) {
	old := engineSpoolBytes
	engineSpoolBytes = 4 << 20
	defer func() { engineSpoolBytes = old }()
	c := newTestClient(engRunning) // nobody reads the UI stream
	big := strings.Repeat("x", 1<<20)
	line := []byte(`{"jsonrpc":"2.0","method":"ui.body","params":{"t":"` + big + `"}}`)
	for i := 0; i < 40; i++ {
		c.dispatch(line)
	}
	c.mu.Lock()
	held, state, over := c.spoolBytes, c.state, c.overflow
	c.mu.Unlock()
	if held > engineSpoolBytes {
		t.Fatalf("the spool holds %d bytes, over its budget %d", held, engineSpoolBytes)
	}
	if state != engLost || !over {
		t.Fatalf("overflow must mark the session lost (state %v, overflow %v)", state, over)
	}
	n := 0
	go c.finish(nil)
	var last EngineEvent
	for ev := range c.Events() {
		n++
		last = ev
	}
	if n > 40 || last.Kind != "exit" || last.Err == nil || !strings.Contains(last.Err.Error(), "too much") {
		t.Fatalf("the stream must end with a plain exit message (n=%d last=%+v)", n, last)
	}
}

func TestU3aFix2CancelLatchesAndAnswerIsAtomicWithCancel(t *testing.T) {
	c := newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	c.Cancel()
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"q9","method":"ui.pause","params":{}}`))
	if err := c.Answer("q9", map[string]any{}); err != errQuestionClosed {
		t.Fatalf("a question dispatched after cancel became answerable: %v", err)
	}
	// the next run is not affected
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":1,"result":{"status":"done","changed":"none","project":"/p","providers":{},"summary":[]}}`))
	_ = c.Run("setup.run", nil)
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"q10","method":"ui.pause","params":{}}`))
	if err := c.Answer("q10", map[string]any{}); err != nil {
		t.Fatalf("a new run's question: %v", err)
	}
	// cancel racing answers: whatever is queued after Cancel returns must not include an answer
	for i := 0; i < 200; i++ {
		c = newTestClient(engReady)
		_ = c.Run("setup.run", nil)
		<-c.outq
		c.dispatch([]byte(`{"jsonrpc":"2.0","id":"r","method":"ui.pause","params":{}}`))
		go c.Answer("r", map[string]any{})
		c.Cancel()
		c.mu.Lock() // Answer holds the lock across validate and queue, so after Cancel nothing can be added
		before := len(c.outq)
		c.mu.Unlock()
		time.Sleep(time.Millisecond)
		if len(c.outq) != before {
			t.Fatal("an answer was queued after cancel")
		}
		c.Close()
	}
}

func TestU3aFix2ReopenMatchesTheExactIdOrItsEightyCharacterEcho(t *testing.T) {
	c := newTestClient(engReady)
	_ = c.Run("setup.run", nil)
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"r1:10","method":"ui.pause","params":{}}`))
	if err := c.Answer("r1:10", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	if c.Reopen("r1:1") {
		t.Fatal("r1:1 reopened r1:10 (a prefix)")
	}
	if !c.Reopen("r1:10") {
		t.Fatal("the exact id must reopen")
	}
	long := "r1:" + strings.Repeat("a", 100)
	c.dispatch([]byte(`{"jsonrpc":"2.0","id":"` + long + `","method":"ui.pause","params":{}}`))
	_ = c.Answer(long, map[string]any{})
	if c.Reopen(long[:79]) || c.Reopen(long[:81]) {
		t.Fatal("only the exact 80-character echo may match")
	}
	if !c.Reopen(long[:80]) {
		t.Fatal("the engine's 80-character echo must reopen")
	}
}
