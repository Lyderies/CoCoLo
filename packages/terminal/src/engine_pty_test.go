package main

// ONE-EXE U3a fix M7 / design section 7: the engine screen through a real tea.Program on a real pseudo-terminal. The terminal
// must be released (cooked mode, input given back) during a hand-over and be raw and ours again afterwards, after completion,
// cancellation and engine death, and be exactly as it was when the program ends.

import (
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
	"golang.org/x/sys/unix"
)

// ptyApp wraps the real Model for the test: the engine screen is on, only the engine's events drive it.
type ptyApp struct {
	m     Model
	c     *EngineClient
	probe *ptyProbe
}

// ptyProbe lets the test see what the program's model reached.
type ptyProbe struct {
	mu            sync.Mutex
	ended, onHome bool
}

func (p *ptyProbe) get() (bool, bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.ended, p.onHome
}

func (a ptyApp) Init() tea.Cmd { return engineWait(a.c) }
func (a ptyApp) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	n, cmd := a.m.Update(msg)
	if nm, ok := n.(Model); ok {
		a.m = nm
		a.probe.mu.Lock()
		if nm.eng != nil && nm.eng.ended {
			a.probe.ended = true
		}
		a.probe.onHome = nm.eng == nil && a.probe.ended
		a.probe.mu.Unlock()
	}
	return a, cmd
}
func (a ptyApp) View() tea.View { return a.m.View() }

func cooked(t *testing.T, f *os.File) bool {
	t.Helper()
	tm, err := ptyTermios(f)
	if err != nil {
		t.Fatal(err)
	}
	return tm.Lflag&unix.ICANON != 0 && tm.Lflag&unix.ECHO != 0
}

func waitFor(t *testing.T, what string, ok func() bool) {
	t.Helper()
	deadline := time.Now().Add(15 * time.Second)
	for !ok() {
		if time.Now().After(deadline) {
			t.Fatalf("timed out: %s", what)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

type engPtyRun struct {
	master, slave *os.File
	p             *tea.Program
	probe         *ptyProbe
	done          chan ptyEnd
	got           string
	screen        *lockedBuf
}

type lockedBuf struct {
	mu sync.Mutex
	b  []byte
}

func (l *lockedBuf) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.b = append(l.b, p...)
	return len(p), nil
}

func (l *lockedBuf) has(s string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return strings.Contains(string(l.b), s)
}

type ptyEnd struct {
	final tea.Model
	err   error
}

func startPTY(t *testing.T, mode, gate, start string) (*engPtyRun, *EngineClient) {
	t.Helper()
	master, name, err := openPTY()
	if err != nil {
		t.Skipf("no pseudo-terminal here: %v", err)
	}
	slave, err := os.OpenFile(name, os.O_RDWR|0x20000 /*O_NOCTTY*/, 0)
	if err != nil {
		t.Fatal(err)
	}
	screen := &lockedBuf{}
	go io.Copy(screen, master) // the screen the program draws
	t.Cleanup(func() { slave.Close(); master.Close() })
	got := filepath.Join(t.TempDir(), "got")
	c, err := StartEngine(func(req, rep *os.File) *exec.Cmd {
		cmd := exec.Command(os.Args[0], "-test.run=TestEngineHelperProcess")
		cmd.Env = append(os.Environ(), "COCOLO_FAKE_ENGINE="+mode, "COCOLO_FAKE_GATE="+gate, "COCOLO_FAKE_START="+start, "COCOLO_FAKE_GOT="+got)
		cmd.Stdin, cmd.Stdout, cmd.Stderr = slave, slave, slave // the child shares the terminal, as the real engine does
		cmd.ExtraFiles = []*os.File{req, rep}
		return cmd
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(c.Close)
	if _, err := c.Initialize("1"); err != nil {
		t.Fatal(err)
	}
	m := NewModel(true)
	m.view = "home"
	if err := c.Run("setup.run", nil); err != nil {
		t.Fatal(err)
	}
	m, _ = m.openEngineScreen(c, "setup.run")
	probe := &ptyProbe{}
	p := tea.NewProgram(ptyApp{m: m, c: c, probe: probe}, tea.WithInput(slave), tea.WithOutput(slave), tea.WithWindowSize(100, 30))
	r := &engPtyRun{master: master, slave: slave, p: p, probe: probe, done: make(chan ptyEnd, 1), got: got, screen: screen}
	go func() { f, err := p.Run(); r.done <- ptyEnd{f, err} }()
	return r, c
}

func (r *engPtyRun) quit(t *testing.T) ptyEnd {
	t.Helper()
	r.p.Quit()
	select {
	case e := <-r.done:
		return e
	case <-time.After(15 * time.Second):
		t.Fatal("the program did not end")
	}
	return ptyEnd{}
}

func TestU3aPTYHandoverCompletionReleasesAndRestoresTheTerminal(t *testing.T) {
	dir := t.TempDir()
	gate, start := filepath.Join(dir, "gate"), filepath.Join(dir, "start")
	r, c := startPTY(t, "handover-gate", gate, start)
	waitFor(t, "the program owns the terminal (raw)", func() bool { return !cooked(t, r.slave) })
	if err := os.WriteFile(start, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "the terminal is released for the hand-over (cooked)", func() bool { return cooked(t, r.slave) })
	waitFor(t, "the client is in the hand-over", func() bool { return c.State() == engHandover })
	// exclusive input: the child writes to the terminal and reads a line typed there; the program must not take it
	waitFor(t, "the child printed on the shared terminal", func() bool { return r.screen.has("CHILD-HAS-THE-TERMINAL") })
	r.master.Write([]byte("secret-for-the-child\n"))
	waitFor(t, "the child received the whole line", func() bool {
		b, _ := os.ReadFile(r.got)
		return string(b) == "secret-for-the-child\n"
	})
	if err := os.WriteFile(gate, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "the terminal is ours again (raw) after tty.done", func() bool { return !cooked(t, r.slave) })
	// input works again: once the run's end is on screen, Enter returns from it.
	waitFor(t, "the run's end is on screen", func() bool { ended, _ := r.probe.get(); return ended })
	r.master.Write([]byte("\r"))
	waitFor(t, "Enter was read from the restored terminal", func() bool { _, home := r.probe.get(); return home })
	e := r.quit(t)
	if e.err != nil {
		t.Fatal(e.err)
	}
	if !cooked(t, r.slave) {
		t.Fatal("the terminal was not left as it was found")
	}
}

func TestU3aPTYCancellationDuringAHandoverRestoresTheTerminal(t *testing.T) {
	dir := t.TempDir()
	start := filepath.Join(dir, "start")
	r, c := startPTY(t, "handover-gate", filepath.Join(dir, "never"), start)
	waitFor(t, "raw", func() bool { return !cooked(t, r.slave) })
	_ = os.WriteFile(start, nil, 0o600)
	waitFor(t, "released", func() bool { return cooked(t, r.slave) && c.State() == engHandover })
	c.Cancel() // SIGTERM: the stand-in engine dies, as an engine does when it is cancelled
	waitFor(t, "raw again after the cancelled hand-over", func() bool { return !cooked(t, r.slave) })
	e := r.quit(t)
	if e.err != nil || !cooked(t, r.slave) {
		t.Fatalf("restore after cancellation: %v", e.err)
	}
}

func TestU3aPTYEngineDeathDuringAHandoverRestoresTheTerminal(t *testing.T) {
	r, c := startPTY(t, "handover-die", "", "")
	// the engine exits during the hand-over: the terminal must come back and the screen must show the end
	waitFor(t, "the engine is gone", func() bool { return c.State() == engClosed })
	time.Sleep(300 * time.Millisecond)
	waitFor(t, "raw again after the engine died", func() bool { return !cooked(t, r.slave) })
	e := r.quit(t)
	if e.err != nil || !cooked(t, r.slave) {
		t.Fatalf("restore after engine death: %v", e.err)
	}
	if app := e.final.(ptyApp); app.m.eng == nil || !app.m.eng.ended {
		t.Fatalf("the screen did not end honestly after the engine died: %+v", app.m.eng)
	}
}

func TestU3aPTYCtrlCCancelsThroughTheKeyboardAndRestores(t *testing.T) {
	r, c := startPTY(t, "ask", "", "")
	waitFor(t, "the question is up", func() bool { return !cooked(t, r.slave) && c.curQSnapshot() != "" })
	r.master.Write([]byte{3}) // Ctrl+C through the real terminal input
	waitFor(t, "the engine was stopped", func() bool { return c.State() == engClosed })
	e := r.quit(t)
	if e.err != nil || !cooked(t, r.slave) {
		t.Fatalf("restore after Ctrl+C: %v", e.err)
	}
}

func (c *EngineClient) curQSnapshot() string {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.curQ
}
