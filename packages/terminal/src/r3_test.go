package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
)

// ---- a tiny core: answers every call with an empty result after a delay ----

type miniCore struct {
	path  string
	delay time.Duration
	hook  func(method string, id any, c net.Conn) bool // true = handled (no default reply)
	bytes atomic.Int64
	ln    net.Listener
}

func newMini(t *testing.T, delay time.Duration) *miniCore {
	t.Helper()
	dir, err := os.MkdirTemp("/tmp", "r3")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	mc := &miniCore{path: filepath.Join(dir, "m.sock"), delay: delay}
	mc.ln, err = net.Listen("unix", mc.path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { mc.ln.Close() })
	go func() {
		for {
			c, err := mc.ln.Accept()
			if err != nil {
				return
			}
			go mc.serve(c)
		}
	}()
	return mc
}

func (mc *miniCore) serve(c net.Conn) {
	defer c.Close()
	rd := bufio.NewReader(c)
	for {
		line, err := rd.ReadBytes('\n')
		if err != nil {
			return
		}
		mc.bytes.Add(int64(len(line)))
		var req struct {
			ID     any    `json:"id"`
			Method string `json:"method"`
		}
		_ = json.Unmarshal(line, &req)
		if mc.hook != nil && mc.hook(req.Method, req.ID, c) {
			continue
		}
		time.Sleep(mc.delay)
		b, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{}})
		c.Write(append(b, '\n'))
	}
}

func withTimeout(t *testing.T, d time.Duration) {
	old := opTimeout
	opTimeout = d
	t.Cleanup(func() { opTimeout = old })
}

// R3-1: one deadline covers the whole operation (the handshake and every call of a snapshot).
func TestR3_1_SnapshotOneDeadline(t *testing.T) {
	withTimeout(t, 400*time.Millisecond)
	mc := newMini(t, 150*time.Millisecond) // 7 replies would take about 1.05 s
	start := time.Now()
	c, err := DialCore(mc.path, "tok")
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	_, err = c.Snapshot(SnapOpts{})
	took := time.Since(start)
	if err == nil {
		t.Fatalf("a snapshot of 6 slow calls finished in %v with no error: each call got its own deadline", took)
	}
	if took > 650*time.Millisecond {
		t.Fatalf("operation took %v, want about 400 ms", took)
	}
}

// R3-2: waiting for the connection counts against the same deadline.
func TestR3_2_MutexWaitBounded(t *testing.T) {
	withTimeout(t, 300*time.Millisecond)
	mc := newMini(t, 0)
	c, err := DialCore(mc.path, "tok")
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	c.sem <- struct{}{} // an operation that never lets go
	var took time.Duration
	var cerr error
	within(t, 2*time.Second, "a call behind a stuck operation", func() {
		start := time.Now()
		_, cerr = c.call("state.get", nil)
		took = time.Since(start)
	})
	if cerr == nil || took > 500*time.Millisecond {
		t.Fatalf("err %v after %v: the wait for the connection is not bounded by the 300 ms deadline", cerr, took)
	}
}

// R3-3: two windows starting together cannot both take the lock.
func TestR3_3_LockIsAtomic(t *testing.T) {
	for round := 0; round < 15; round++ {
		dir := t.TempDir()
		p := Project{Name: "a", Path: fmt.Sprintf("/p/a%d", round)}
		var wins atomic.Int32
		var wg sync.WaitGroup
		start := make(chan struct{})
		for i := 0; i < 8; i++ {
			wg.Add(1)
			go func(pid int) {
				defer wg.Done()
				<-start
				if _, err := acquireLock(dir, p, pid, func(int) bool { return true }); err == nil {
					wins.Add(1)
				}
			}(1000 + i)
		}
		close(start)
		wg.Wait()
		if wins.Load() != 1 {
			t.Fatalf("round %d: %d windows hold the lock", round, wins.Load())
		}
	}
}

// R3-4: the lock is keyed on the real path, so a link to the project shares its lock.
func TestR3_4_LockKeyedOnRealPath(t *testing.T) {
	dir, real := t.TempDir(), t.TempDir()
	link := filepath.Join(t.TempDir(), "alias")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	alive := func(pid int) bool { return pid == 10 }
	if _, err := acquireLock(dir, Project{Name: "p", Path: real}, 10, alive); err != nil {
		t.Fatal(err)
	}
	if _, err := acquireLock(dir, Project{Name: "p", Path: link}, 20, alive); err == nil {
		t.Fatal("the same folder under another name got its own lock")
	}
}

// R3-5: a holder is live only when the pid AND its start time match (a reused pid is not the window).
func TestR3_5_LockHolderStartTime(t *testing.T) {
	dir := t.TempDir()
	p := Project{Name: "p", Path: "/p/start"}
	alive := func(int) bool { return true }
	old := procStart
	defer func() { procStart = old }()
	_ = os.WriteFile(lockFileIn(dir, p), []byte("100 Mon Nov 17 10:00:00 2026\n"), 0o600)
	procStart = func(int) string { return "Fri Nov 21 09:00:00 2026" } // pid 100 is now a different process
	if _, err := acquireLock(dir, p, 200, alive); err != nil {
		t.Fatalf("a reused pid must not hold the lock: %v", err)
	}
	_ = os.WriteFile(lockFileIn(dir, p), []byte("100 Mon Nov 17 10:00:00 2026\n"), 0o600)
	procStart = func(int) string { return "Mon Nov 17 10:00:00 2026" }
	if _, err := acquireLock(dir, p, 300, alive); err == nil {
		t.Fatal("the real holder (same pid and start time) must keep the lock")
	}
}

// R3-6: the window started on the only discovered project takes the lock too.
func TestR3_6_SingleProjectTakesLock(t *testing.T) {
	root, _ := fixture(t, "solo")
	list := discoverProjects(root)
	dir := t.TempDir()
	alive := func(int) bool { return true }
	_, locked, err := lockForStart(dir, nil, list, 11, alive)
	if err != nil || !locked {
		t.Fatalf("locked %v err %v", locked, err)
	}
	if _, _, err := lockForStart(dir, nil, list, 12, alive); err == nil {
		t.Fatal("a second window for the only project must be refused")
	}
	two, _ := fixture(t, "a", "b")
	if _, locked, err := lockForStart(t.TempDir(), nil, discoverProjects(two), 13, alive); err != nil || locked {
		t.Fatalf("with a picker nothing is locked: %v %v", locked, err)
	}
}

// R3-7: a new window gets the socket and token file this one was started with, never the token.
func TestR3_7_NewWindowGetsConnectionFlags(t *testing.T) {
	var ran []string
	l := &osLauncher{lockDir: t.TempDir(), exe: "/bin/x", alive: func(pid int) bool { return pid == 4242 },
		forward: forwardFlags([]string{"--socket", "/s/core.sock", "--token-file", "/t/tok"})}
	// r4: the open counts once the new window reports back, so the fake plays that window
	l.run = func(name string, args ...string) error {
		ran = append(ran, args...)
		childStarts(t, l, Project{Name: "a", Path: "/p/a"}, 4242, strings.Join(args, " "))
		return nil
	}
	if _, err := l.Show(Project{Name: "a", Path: "/p/a"}, "Terminal"); err != nil {
		t.Fatal(err)
	}
	all := strings.Join(ran, " ")
	for _, want := range []string{"'--socket' '/s/core.sock'", "'--token-file' '/t/tok'"} {
		if !strings.Contains(all, want) {
			t.Fatalf("missing %s in %q", want, all)
		}
	}
}

// R3-7b: a project name with % or \ is passed as data to printf, not as its format.
func TestR3_7b_TitleNotAFormat(t *testing.T) {
	var ran []string
	l := &osLauncher{lockDir: t.TempDir(), exe: "/bin/x", alive: func(int) bool { return false },
		run: func(name string, args ...string) error { ran = append(ran, args...); return nil }}
	_, _ = l.Show(Project{Name: `100%d\n`, Path: "/p/x"}, "Terminal")
	if !strings.Contains(strings.Join(ran, " "), `printf '\\033]0;%s\\007' `) {
		t.Fatalf("title is part of the printf format: %q", ran)
	}
}

// R3-8: a window whose first dial fails keeps trying, with growing gaps.
func TestR3_8_RedialsWithBackoff(t *testing.T) {
	dials := 0
	m := NewModel(true)
	m.locked = true
	m.dial = func(Project) (Core, error) {
		dials++
		if dials == 1 {
			return nil, os.ErrNotExist
		}
		return &stubCore{}, nil
	}
	m = m.startProject(nil, "/p/solo", "")
	m = settle(m, m.drain())
	if dials != 1 || m.core != nil || !m.connFailed {
		t.Fatalf("dials %d core %v failed %v", dials, m.core, m.connFailed)
	}
	for i := 0; i < 5; i++ {
		m = send(m, tickMsg{})
	}
	if dials != 1 {
		t.Fatalf("retried after %d ticks: no backoff (%d dials)", 5, dials)
	}
	for i := 0; i < 40 && m.core == nil; i++ {
		m = send(m, tickMsg{})
	}
	if m.core == nil || dials != 2 {
		t.Fatalf("never reconnected: dials %d", dials)
	}
}

func sockInDir(t *testing.T, dir string) (string, net.Listener) {
	t.Helper()
	p := filepath.Join(dir, "c.sock")
	l, err := net.Listen("unix", p)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { l.Close() })
	return p, l
}

// R3-9: the token is not sent when the connected peer is another user.
func TestR3_9_PeerUserChecked(t *testing.T) {
	mc := newMini(t, 0)
	old := peerUID
	peerUID = func(net.Conn) (int, error) { return os.Getuid() + 1, nil }
	defer func() { peerUID = old }()
	if _, err := DialCore(mc.path, "SECRET"); err == nil {
		t.Fatal("dial to a foreign peer succeeded")
	}
	time.Sleep(50 * time.Millisecond)
	if n := mc.bytes.Load(); n != 0 {
		t.Fatalf("%d bytes (the token) reached a foreign peer", n)
	}
}

// R3-9b: every folder above the socket counts, not only the one that holds it.
func TestR3_9b_WholePathChecked(t *testing.T) {
	top, err := os.MkdirTemp("/tmp", "anc")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(top)
	shared := filepath.Join(top, "shared")
	_ = os.Mkdir(shared, 0o700)
	_ = os.Chmod(shared, 0o777) // anyone could replace what is inside
	mine := filepath.Join(shared, "mine")
	_ = os.Mkdir(mine, 0o700)
	sock, _ := sockInDir(t, mine)
	if err := validateSocket(sock, os.Getuid()); err == nil || !strings.Contains(err.Error(), "can be changed by other users") {
		t.Fatalf("a writable folder above the socket was accepted: %v", err)
	}
}

// R3-9c: the socket's own mode must not let others connect or replace it.
func TestR3_9c_SocketModeChecked(t *testing.T) {
	d, _ := os.MkdirTemp("/tmp", "md")
	defer os.RemoveAll(d)
	sock, _ := sockInDir(t, d)
	_ = os.Chmod(sock, 0o666)
	if err := validateSocket(sock, os.Getuid()); err == nil || !strings.Contains(err.Error(), "can be changed by other users") {
		t.Fatalf("a world-writable socket was accepted: %v", err)
	}
}

// R3-9d: a path too long for a unix socket is refused locally with a plain reason.
func TestR3_9d_LongPathRefused(t *testing.T) {
	err := validateSocket("/tmp/"+strings.Repeat("a", 120)+"/c.sock", os.Getuid())
	if err == nil || !strings.Contains(err.Error(), "too long") {
		t.Fatalf("long path: %v", err)
	}
}

// R3-10: a settings folder that is a link is never written through.
func TestR3_10_PrefsDirSymlinkRefused(t *testing.T) {
	base := t.TempDir()
	// r5: the person's own link to their own private folder is now accepted (owner decision, see
	// R4_1), so the refused link here points into a folder other users can change
	shared := filepath.Join(base, "shared")
	_ = os.Mkdir(shared, 0o777)
	_ = os.Chmod(shared, 0o777)
	target := filepath.Join(shared, "elsewhere")
	_ = os.Mkdir(target, 0o755)
	_ = os.Chmod(target, 0o755)
	link := filepath.Join(base, "cfg")
	_ = os.Symlink(target, link)
	err := writeFileAtomic(filepath.Join(link, "prefs.json"), []byte("{}"))
	if err == nil {
		t.Fatal("wrote through a symlinked settings folder")
	}
	if st, _ := os.Stat(target); st.Mode().Perm() != 0o755 {
		t.Fatalf("the linked folder's mode was changed to %v", st.Mode().Perm())
	}
	if es, _ := os.ReadDir(target); len(es) != 0 {
		t.Fatalf("files appeared in the linked folder: %v", es)
	}
}

// R3-10b: a failed save of the last project is shown, not swallowed.
func TestR3_10b_SaveErrorShown(t *testing.T) {
	root, _ := fixture(t, "alpha", "beta")
	blocker := filepath.Join(t.TempDir(), "file")
	_ = os.WriteFile(blocker, nil, 0o600)
	m := NewModel(true)
	m.prefsFile = filepath.Join(blocker, "prefs.json") // a folder cannot be made under a file
	m.dial = func(Project) (Core, error) { return &stubCore{}, nil }
	m = m.startProject(discoverProjects(root), "", "")
	m = key(m, "enter")
	mustContain(t, "toast", screen(m, 120, 40), "Could not save your settings")
}

// R3-11: the token file must be a regular, owner-only file and not a link.
func TestR3_11_TokenFileChecked(t *testing.T) {
	dir := t.TempDir()
	good := filepath.Join(dir, "tok")
	_ = os.WriteFile(good, []byte(" abc \n"), 0o600)
	if tok, err := readTokenFile(good, os.Getuid()); err != nil || tok != "abc" {
		t.Fatalf("good file: %q %v", tok, err)
	}
	open := filepath.Join(dir, "open")
	_ = os.WriteFile(open, []byte("abc"), 0o644)
	if _, err := readTokenFile(open, os.Getuid()); err == nil {
		t.Fatal("a group/world-readable token file was used")
	}
	link := filepath.Join(dir, "link")
	_ = os.Symlink(good, link)
	if _, err := readTokenFile(link, os.Getuid()); err == nil {
		t.Fatal("a linked token file was used")
	}
}

// R3-12: the file opened is the file checked: swapping a folder for a link in between is caught.
func TestR3_12_OpenByVerifiedDescriptor(t *testing.T) {
	root, outside := t.TempDir(), t.TempDir()
	_ = os.Mkdir(filepath.Join(root, "sub"), 0o755)
	_ = os.WriteFile(filepath.Join(root, "sub", "a.md"), []byte("inside"), 0o644)
	_ = os.WriteFile(filepath.Join(outside, "a.md"), []byte("OUTSIDE"), 0o644)
	view := filepath.Join(t.TempDir(), "view")
	// normal: a private copy of the verified bytes
	cp, err := openVerified(root, "sub/a.md", view)
	if err != nil {
		t.Fatal(err)
	}
	if b, _ := os.ReadFile(cp); string(b) != "inside" || strings.HasPrefix(cp, root) {
		t.Fatalf("copy %q holds %q", cp, b)
	}
	afterResolveHook = func() {
		_ = os.Rename(filepath.Join(root, "sub"), filepath.Join(root, "sub.old"))
		_ = os.Symlink(outside, filepath.Join(root, "sub"))
	}
	defer func() { afterResolveHook = nil }()
	if cp, err := openVerified(root, "sub/a.md", view); err == nil {
		b, _ := os.ReadFile(cp)
		t.Fatalf("a file swapped to outside the project was opened: %q", b)
	}
}

// R3-13: control codes are removed from every field the core supplies.
func TestR3_13_EveryFieldStripped(t *testing.T) {
	esc := "\x1b[31mX\x1b]52;c;ZZ\x07"
	s := redactSnapshot(Snapshot{
		State:   State{Phase: esc, Session: esc, Now: esc, Windows: []UsageWindow{{Label: esc, Pct: 1}}},
		Units:   []Unit{{ID: "U", State: esc}},
		Health:  []Finding{{Code: esc, Text: "t"}},
		Detail:  &UnitDetail{Activity: []ActLine{{At: esc, Text: "a"}}},
		Changes: &Changes{Groups: []ChangeGroup{{Name: "g", Files: []ChangeFile{{Path: "p", Kind: esc, When: esc}}}}, Note: esc},
	})
	dump := fmt.Sprintf("%+v", s)
	if strings.ContainsRune(dump, 0x1b) || strings.ContainsRune(dump, 7) {
		t.Fatalf("control codes survived: %q", dump)
	}
}

// R3-14: an option with money is shown filtered but the core gets its original text back.
func TestR3_14_OptionFilteredShownOriginalSent(t *testing.T) {
	c := &stubCore{snap: Snapshot{Decision: &Decision{ID: "D-1", Text: "q", Options: []Option{{Text: "Pay $-4.20 now"}, {Text: "Wait"}}}}}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	m.modal, m.view = true, "home"
	all := screen(m, 120, 40)
	mustNotContain(t, "modal", all, "$-4.20")
	mustContain(t, "modal", all, "[amount hidden]")
	m = key(m, "enter")
	if len(c.answers) != 1 || c.answers[0] != "D-1:Pay $-4.20 now" {
		t.Fatalf("answers %v: the core must get the original option", c.answers)
	}
}

// R3-15: money forms with a sign or a word currency are hidden.
func TestR3_15_MoneyForms(t *testing.T) {
	for _, in := range []string{"cost $-4.20 today", "refund -$4.20", "paid 12 yen", "US$ -3", "about $ 5"} {
		if got := clean(in); strings.ContainsAny(got, "0123456789") {
			t.Fatalf("%q -> %q", in, got)
		}
	}
}

// R3-16: model names are removed from free text (they show only in setup).
func TestR3_16_NoModelNamesInFreeText(t *testing.T) {
	in := "switch to claude-opus-4-7 or gpt-5.1-codex; Sonnet 4.6 and gemini-2.5-pro and o3-mini"
	got := clean(in)
	for _, bad := range []string{"claude-opus", "gpt-5", "Sonnet", "gemini", "o3-mini"} {
		if strings.Contains(got, bad) {
			t.Fatalf("%q survived in %q", bad, got)
		}
	}
	s := redactSnapshot(Snapshot{Decision: &Decision{ID: "D", Text: "use claude-sonnet-4-6?", Options: []Option{{Text: "gpt-5.1"}}}})
	if strings.Contains(fmt.Sprintf("%+v", s.Decision), "claude-sonnet") {
		t.Fatalf("decision title keeps a model name: %+v", s.Decision)
	}
}

type seqCore struct {
	mu      sync.Mutex
	n       int
	entered chan struct{}
	gate    chan struct{}
}

func (s *seqCore) Snapshot(SnapOpts) (Snapshot, error) {
	s.mu.Lock()
	s.n++
	first := s.n == 1
	s.mu.Unlock()
	if first {
		close(s.entered)
		<-s.gate
		return Snapshot{Units: []Unit{{ID: "OLD", Kind: "child", State: "running", Title: "old"}}}, nil
	}
	return Snapshot{Units: []Unit{{ID: "NEW", Kind: "child", State: "running", Title: "new"}}}, nil
}
func (s *seqCore) AnswerDecision(string, string) error { return nil }
func (s *seqCore) Ask(string) error                    { return nil }
func (s *seqCore) Diff(string) ([]string, error)       { return nil, nil }
func (s *seqCore) Close() error                        { return nil }

// R3-17: an older read that lands after a newer one (an ask's) does not overwrite it.
func TestR3_17_OlderReadDropped(t *testing.T) {
	c := &seqCore{entered: make(chan struct{}), gate: make(chan struct{})}
	m := stubModel(c)
	m.fetching = true
	poll := m.fetchCmd()
	var oldMsg tea.Msg
	done := make(chan struct{})
	go func() { oldMsg = poll(); close(done) }()
	<-c.entered // the poll's read has started (and is numbered) but is stuck
	n, cmd := m.ask("hello")
	m = n.(Model)
	m = settle(m, cmd) // the ask's read is newer and lands first
	if len(m.units) != 1 || m.units[0].ID != "NEW" {
		t.Fatalf("units %+v", m.units)
	}
	close(c.gate)
	<-done
	n, _ = m.Update(oldMsg)
	m = n.(Model)
	if len(m.units) != 1 || m.units[0].ID != "NEW" {
		t.Fatalf("the older read overwrote newer state: %+v", m.units)
	}
}

// R3-18: answering and asking take the in-flight slot, so no second read starts beside them.
func TestR3_18_MutationsHoldTheReadSlot(t *testing.T) {
	c := &stubCore{snap: Snapshot{Decision: &Decision{ID: "D", Text: "q", Options: []Option{{Text: "Go"}}}}}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	n, _ := m.answer(Option{Text: "Go"})
	if !n.(Model).fetching {
		t.Fatal("answer left the read slot free")
	}
	n, _ = m.ask("hi")
	if !n.(Model).fetching {
		t.Fatal("ask left the read slot free")
	}
}

// R3-19: a modal belongs to the decision it showed; a replacement closes it, Enter answers nothing.
func TestR3_19_ModalBoundToDecision(t *testing.T) {
	c := &stubCore{}
	m := stubModel(c)
	m = m.apply(Snapshot{Decision: &Decision{ID: "D1", Text: "one", Options: []Option{{Text: "A"}}}}, nil)
	m.modal, m.modalID = true, "D1"
	m = m.apply(Snapshot{Decision: &Decision{ID: "D2", Text: "two", Options: []Option{{Text: "Authorize replacement"}}}}, nil)
	if m.modal {
		t.Fatal("the modal stayed open on a replacement decision")
	}
	m.modal = true // even if it were shown again for the old one
	m = key(m, "enter")
	if len(c.answers) != 0 {
		t.Fatalf("Enter answered the replacement: %v", c.answers)
	}
}

func lostReplyCore(t *testing.T) *miniCore {
	mc := newMini(t, 0)
	mc.hook = func(method string, id any, c net.Conn) bool {
		if method == "decision.answer" || method == "query.ask" {
			c.Close() // the request arrived, the reply never does
			return true
		}
		return false
	}
	return mc
}

// R3-20: a lost reply to a change is reported as uncertain, never as refused.
func TestR3_20_LostReplyIsUncertain(t *testing.T) {
	mc := lostReplyCore(t)
	c, err := DialCore(mc.path, "tok")
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	if err := c.AnswerDecision("D", "Go"); err == nil {
		t.Fatal("expected an error")
	} else if _, ok := err.(*UncertainError); !ok {
		t.Fatalf("got %T %v, want an uncertain outcome", err, err)
	}
}

type lossyCore struct{ stubCore }

func (l *lossyCore) AnswerDecision(string, string) error { return &UncertainError{Err: os.ErrClosed} }
func (l *lossyCore) Ask(string) error                    { return &UncertainError{Err: os.ErrClosed} }

// R3-20b: the screen says it is not sure, and does not claim a refusal.
func TestR3_20b_UncertainToast(t *testing.T) {
	c := &lossyCore{stubCore{snap: Snapshot{Decision: &Decision{ID: "D", Text: "q", Options: []Option{{Text: "Go"}}}}}}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	m.modal = true
	m = key(m, "enter")
	all := screen(m, 120, 40)
	mustContain(t, "toast", all, "Not sure")
	mustNotContain(t, "toast", all, "not accepted")
	m = send(m, keyMsg("esc"))
	n, cmd := m.ask("hi")
	m = settle(n.(Model), cmd)
	mustContain(t, "toast", screen(m, 120, 40), "Not sure")
}

// R3-21: a reply whose id is only close to the request id (1.9 for 1) is not accepted.
func TestR3_21_FractionalIDRefused(t *testing.T) {
	mc := newMini(t, 0)
	mc.hook = func(method string, id any, c net.Conn) bool {
		f, _ := id.(float64)
		b, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": f + 0.9, "result": map[string]any{}})
		c.Write(append(b, '\n'))
		return true
	}
	if _, err := DialCore(mc.path, "tok"); err == nil {
		t.Fatal("a reply with id 1.9 was taken for the answer to request 1")
	}
}

// R3-22: with preferences cached, rendering, opening setup and saving never touch the file, so a
// stalled disk (a pipe that blocks on open) cannot freeze the UI.
func TestR3_22_NoFileIOOnUIGoroutine(t *testing.T) {
	root, _ := fixture(t, "alpha", "beta")
	fifo := filepath.Join(t.TempDir(), "prefs.json")
	if err := syscall.Mkfifo(fifo, 0o600); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { // release anything stuck on the pipe
		if f, err := os.OpenFile(fifo, os.O_RDWR, 0); err == nil {
			f.Close()
		}
	})
	m := NewModel(true)
	m.prefsFile = fifo
	m.st.prefs = &prefs{LastProject: "/x"}
	m.exists, m.haveCLI = func(string) bool { return true }, func(string) bool { return true }
	m.windows = &fakeWindows{}
	m = m.startProject(discoverProjects(root), "", "")
	within(t, 500*time.Millisecond, "picker render", func() { _ = screen(m, 120, 40) })
	within(t, 500*time.Millisecond, "open setup and step through", func() {
		n, _ := m.Update(keyMsg("a"))
		_ = n
		m = m.openSetup()
		for _, k := range []string{"enter", "enter", "enter"} {
			n, _ := m.Update(keyMsg(k))
			m = n.(Model)
		}
		_ = screen(m, 120, 40)
	})
}

// R3-23: an app or tool counts as installed only after the probe (a command) has reported.
func TestR3_23_ProbesOffUIGoroutine(t *testing.T) {
	bin := t.TempDir()
	_ = os.WriteFile(filepath.Join(bin, "claude"), []byte("#!/bin/sh\n"), 0o755)
	t.Setenv("PATH", bin)
	m := sized(t, 130, 44)
	m.prefsFile = filepath.Join(t.TempDir(), "p.json")
	m = m.openSetup() // commands are queued, not run
	if m.cliThere("claude") {
		t.Fatal("the PATH was searched on the UI goroutine")
	}
	m = settle(m, m.drain())
	if !m.cliThere("claude") || m.cliThere("codex") {
		t.Fatalf("probe results: claude %v codex %v", m.cliThere("claude"), m.cliThere("codex"))
	}
}

// R3-24: a provider the owner turned off stays off when the one they kept is gone.
func TestR3_24_ExclusionKept(t *testing.T) {
	m := sized(t, 130, 44)
	m.prefsFile = filepath.Join(t.TempDir(), "p.json")
	_ = writeFile(m.prefsFile, `{"routing_providers":["Claude"]}`)
	m.haveCLI = func(n string) bool { return n == "codex" }
	m.exists = func(string) bool { return false }
	m = m.openSetup()
	if m.su.on["Codex"] {
		t.Fatal("Codex was turned back on although the owner had left it out")
	}
}

// R3-25: the usage line says it covers the whole project, not the selected run.
func TestR3_25_UsageLabelledProjectWide(t *testing.T) {
	m := sized(t, 130, 44)
	mustContain(t, "cobit", strings.Join(enterCoBit(m, 0).plainLines(), "\n"), "whole project")
}
