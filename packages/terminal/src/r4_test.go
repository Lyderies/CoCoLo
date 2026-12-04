package main

// Fix round 4 (S33a confirm, RESULT-codex.md): one test group per open finding. R4-n numbers
// match docs/s33a-r4/STATUS.md and the RED-<n>.log files.

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
	"charm.land/lipgloss/v2"
)

func init() { launchReadyWait = 300 * time.Millisecond } // a fake window that never reports back fails fast

// ---------- R4-1: every folder on the way to the settings file is checked ----------

func TestR4_1_PrefsAncestorLinkRefused(t *testing.T) {
	base := t.TempDir()
	// r5 (owner: user-friendly first): a link the person made to their own private folder, as a
	// dotfiles setup does, is accepted; nothing on the way changes mode
	target := filepath.Join(base, "dotfiles")
	_ = os.Mkdir(target, 0o755)
	link := filepath.Join(base, "cfg")
	if err := os.Symlink(target, link); err != nil {
		t.Fatal(err)
	}
	if err := writeFileAtomic(filepath.Join(link, "cocolo", "prefs.json"), []byte("{}")); err != nil {
		t.Fatalf("a link to the person's own private folder was refused: %v", err)
	}
	if _, err := os.Stat(filepath.Join(target, "cocolo", "prefs.json")); err != nil {
		t.Fatalf("the file did not land in the linked folder: %v", err)
	}
	if err := updatePrefs(filepath.Join(link, "a", "b", "prefs.json"), func(r map[string]any) { r["x"] = 1.0 }); err != nil {
		t.Fatalf("saving three folders below the person's own link: %v", err)
	}
	if rawPrefs(t, filepath.Join(target, "a", "b", "prefs.json"))["x"] != 1.0 {
		t.Fatal("the save did not land in the linked folder")
	}
	if st, _ := os.Stat(target); st.Mode().Perm() != 0o755 {
		t.Fatalf("the linked folder's mode was changed to %v", st.Mode().Perm())
	}
	// the settings folder itself may be such a link; it stays a link
	own := filepath.Join(base, "own")
	_ = os.Mkdir(own, 0o700)
	dirLink := filepath.Join(base, "cocolo-link")
	_ = os.Symlink(own, dirLink)
	if err := updatePrefs(filepath.Join(dirLink, "prefs.json"), func(r map[string]any) { r["y"] = true }); err != nil {
		t.Fatalf("settings folder that is the person's own link: %v", err)
	}
	if st, _ := os.Lstat(dirLink); st.Mode()&os.ModeSymlink == 0 {
		t.Fatal("the link was replaced")
	}
	if rawPrefs(t, filepath.Join(own, "prefs.json"))["y"] != true {
		t.Fatal("the save did not land in the linked settings folder")
	}
	// a link to a folder other users can change is refused, and nothing appears there
	loose := filepath.Join(base, "loose")
	_ = os.Mkdir(loose, 0o777)
	_ = os.Chmod(loose, 0o777)
	looseLink := filepath.Join(base, "ll")
	_ = os.Symlink(loose, looseLink)
	if err := writeFileAtomic(filepath.Join(looseLink, "cocolo", "prefs.json"), []byte("{}")); err == nil {
		t.Fatal("wrote through a link to a folder other users can change")
	}
	if es, _ := os.ReadDir(loose); len(es) != 0 {
		t.Fatalf("folders or files appeared inside the loose folder: %v", es)
	}
	// a link that belongs to another user is refused (seen from another uid)
	if err := checkDirChain(filepath.Join(link, "cocolo"), os.Getuid()+1); err == nil || !strings.Contains(err.Error(), "link") {
		t.Fatalf("a link owned by someone else was accepted: %v", err)
	}
	shared := filepath.Join(base, "shared")
	_ = os.Mkdir(shared, 0o777)
	_ = os.Chmod(shared, 0o777)
	if err := writeFileAtomic(filepath.Join(shared, "cocolo", "prefs.json"), []byte("{}")); err == nil {
		t.Fatal("wrote below a folder other users can change")
	}
	// an ordinary private path still works (on macOS the temp folder sits below root-owned links)
	if err := writeFileAtomic(filepath.Join(base, "ok", "cocolo", "prefs.json"), []byte("{}")); err != nil {
		t.Fatalf("ordinary path refused: %v", err)
	}
}

// ---------- R4-2: one read at a time across mutations; superseded diffs are dropped ----------

type orderCore struct {
	mu         sync.Mutex
	log        []string
	snaps      int
	snap       Snapshot
	answerGate chan struct{}
}

func (o *orderCore) add(s string) { o.mu.Lock(); o.log = append(o.log, s); o.mu.Unlock() }
func (o *orderCore) logged() []string {
	o.mu.Lock()
	defer o.mu.Unlock()
	return append([]string(nil), o.log...)
}
func (o *orderCore) Snapshot(SnapOpts) (Snapshot, error) {
	o.mu.Lock()
	o.snaps++
	o.mu.Unlock()
	o.add("snap")
	return o.snap, nil
}
func (o *orderCore) nSnaps() int { o.mu.Lock(); defer o.mu.Unlock(); return o.snaps }
func (o *orderCore) AnswerDecision(string, string) error {
	o.add("answer-start")
	if o.answerGate != nil {
		<-o.answerGate
	}
	o.add("answer-end")
	return nil
}
func (o *orderCore) Ask(string) error              { o.add("ask"); return nil }
func (o *orderCore) Diff(string) ([]string, error) { return nil, nil }
func (o *orderCore) Close() error                  { return nil }

func decisionCore() *orderCore {
	return &orderCore{snap: Snapshot{Decision: &Decision{ID: "D", Text: "q", Options: []Option{{Text: "Go"}}}},
		answerGate: make(chan struct{})}
}

func TestR4_2a_PollCompletionKeepsMutationSlot(t *testing.T) {
	oc := decisionCore()
	defer func() { defer func() { recover() }(); close(oc.answerGate) }()
	m := send(stubModel(oc), snapMsg{snap: oc.snap})
	m.ticks = pollEvery - 1
	n, pollCmd := m.Update(tickMsg{}) // a poll starts
	m = n.(Model)
	if !m.fetching {
		t.Fatal("setup: the poll did not take the read slot")
	}
	n, ansCmd := m.answer(Option{Text: "Go"})
	m = n.(Model)
	m = settle(m, pollCmd) // the poll lands while the answer is still with the core
	if !m.fetching {
		t.Fatal("the poll's completion released the slot the answer still holds")
	}
	before := oc.nSnaps()
	m.ticks = 2*pollEvery - 1
	m = send(m, tickMsg{})
	if oc.nSnaps() != before {
		t.Fatal("a new poll started beside the answer that is still in flight")
	}
	close(oc.answerGate)
	m = settle(m, ansCmd)
	if m.fetching {
		t.Fatal("the slot stayed taken after every operation finished")
	}
}

func TestR4_2b_MutationsRunOneAtATime(t *testing.T) {
	oc := decisionCore()
	gateOpen := false
	defer func() {
		if !gateOpen {
			close(oc.answerGate)
		}
	}()
	m := send(stubModel(oc), snapMsg{snap: oc.snap})
	n, ansCmd := m.answer(Option{Text: "Go"})
	m = n.(Model)
	n, askCmd := m.ask("hello")
	m = n.(Model)
	ansDone := make(chan tea.Msg, 1)
	go func() { ansDone <- ansCmd() }()
	for i := 0; i < 200 && len(oc.logged()) == 0; i++ {
		time.Sleep(5 * time.Millisecond)
	}
	var askMsg tea.Msg
	if askCmd != nil {
		ch := make(chan tea.Msg, 1)
		go func() { ch <- askCmd() }()
		select {
		case askMsg = <-ch:
		case <-time.After(300 * time.Millisecond):
		}
	}
	for _, e := range oc.logged() {
		if e == "ask" {
			t.Fatalf("the ask reached the core while the answer was still in flight: %v", oc.logged())
		}
	}
	close(oc.answerGate)
	gateOpen = true
	n, cmd := m.Update(<-ansDone)
	m = settle(n.(Model), cmd)
	if askMsg != nil {
		m = send(m, askMsg)
	}
	log := strings.Join(oc.logged(), ",")
	if !strings.Contains(log, "answer-end") || !strings.Contains(log, "ask") || strings.Index(log, "ask") < strings.Index(log, "answer-end") {
		t.Fatalf("the queued ask did not run after the answer: %s", log)
	}
	if m.fetching {
		t.Fatal("the slot stayed taken after both finished")
	}
	var you []string
	for _, l := range m.lines {
		if l.Who == "you" {
			you = append(you, l.Text)
		}
	}
	if strings.Join(you, "|") != "Go.|hello" {
		t.Fatalf("owner lines %v", you)
	}
}

type diffGateCore struct {
	stubCore
	gates map[string]chan struct{}
}

func (d *diffGateCore) Diff(p string) ([]string, error) {
	if g := d.gates[p]; g != nil {
		<-g
	}
	return []string{"diff of " + p}, nil
}

// ---------- R4-3: one identity per folder however it is spelled ----------

func TestR4_3_RelativeAndAbsoluteShareIdentity(t *testing.T) {
	dir := t.TempDir()
	real := filepath.Join(dir, "proj")
	_ = os.Mkdir(real, 0o755)
	t.Chdir(dir)
	want := lockFileIn("L", Project{Path: real})
	for _, rel := range []string{"proj", "./proj", "proj/", "../" + filepath.Base(dir) + "/proj"} {
		if got := lockFileIn("L", Project{Path: rel}); got != want {
			t.Fatalf("%q has another identity than %q", rel, real)
		}
	}
	if lockFileIn("L", Project{Path: "ghost/x"}) != lockFileIn("L", Project{Path: filepath.Join(dir, "ghost", "x")}) {
		t.Fatal("a folder that does not exist yet has two identities")
	}
}

// ---------- R4-4: a token that came only from the environment reaches new windows privately ----------

var handoffRe = regexp.MustCompile(`--token-handoff '([^']+)'`)

func TestR4_4_EnvOnlyTokenHandedOffPrivately(t *testing.T) {
	t.Setenv("COCOLO_TOKEN", "SECRET-ENV-TOKEN")
	t.Cleanup(func() { os.Unsetenv("COCOLO_TOKEN"); _ = dialFor(nil) })
	_ = dialFor(nil)
	p := Project{Name: "a", Path: t.TempDir()}
	l := newOSLauncher()
	l.lockDir, l.alive = t.TempDir(), func(pid int) bool { return pid == 4242 }
	l.query = func(string, ...string) (string, error) { return "", nil }
	var script, got, path string
	var takeErr error
	l.run = func(name string, args ...string) error {
		script = strings.Join(args, " ")
		mm := handoffRe.FindStringSubmatch(script)
		if mm == nil {
			return nil // no hand-off: the window would start without a token
		}
		path = mm[1]
		st, err := os.Lstat(path)
		dst, derr := os.Lstat(filepath.Dir(path))
		if err != nil || derr != nil || st.Mode().Perm() != 0o600 || dst.Mode().Perm() != 0o700 {
			t.Errorf("the hand-off file is not owner-only in an owner-only folder: %v %v", st, dst)
		}
		got, takeErr = takeHandoff(path, os.Getuid(), time.Now()) // what the new window does first
		childStarts(t, l, p, 4242, script)
		return nil
	}
	if res, err := l.Show(p, "Terminal"); err != nil || res != WindowOpened {
		t.Fatalf("the new window for an environment token was not opened: %v %v", res, err)
	}
	if strings.Contains(script, "SECRET") {
		t.Fatalf("the token itself is on the command line: %q", script)
	}
	if path == "" || takeErr != nil || got != "SECRET-ENV-TOKEN" {
		t.Fatalf("the new window did not get the token: path %q err %v got %q", path, takeErr, got)
	}
	if _, err := os.Lstat(path); err == nil {
		t.Fatal("the hand-off file is still there after the window read it")
	}
	if _, err := takeHandoff(path, os.Getuid(), time.Now()); err == nil {
		t.Fatal("a hand-off could be read twice")
	}
	// the child side: a window started with --token-handoff takes it at once
	dir := filepath.Join(t.TempDir(), "h")
	hp, err := makeHandoff(dir, "SECRET-ENV-TOKEN", time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	_ = dialFor([]string{"--token-handoff", hp})
	if _, err := os.Lstat(hp); err == nil {
		t.Fatal("the window started with a hand-off did not take (delete) it")
	}
	// refused: expired, readable by others, someone else's
	old, _ := makeHandoff(dir, "T", -time.Second)
	if _, err := takeHandoff(old, os.Getuid(), time.Now()); err == nil {
		t.Fatal("an expired hand-off was used")
	}
	if _, err := os.Lstat(old); err == nil {
		t.Fatal("an expired hand-off was left behind")
	}
	loose, _ := makeHandoff(dir, "T", time.Minute)
	_ = os.Chmod(loose, 0o644)
	if _, err := takeHandoff(loose, os.Getuid(), time.Now()); err == nil {
		t.Fatal("a hand-off others can read was used")
	}
	foreign, _ := makeHandoff(dir, "T", time.Minute)
	if _, err := takeHandoff(foreign, os.Getuid()+1, time.Now()); err == nil {
		t.Fatal("a hand-off owned by someone else was used")
	}
	// a window that never reports back leaves no hand-off behind
	l2 := newOSLauncher()
	l2.lockDir, l2.alive = t.TempDir(), func(int) bool { return false }
	l2.run = func(string, ...string) error { return nil }
	if _, err := l2.Show(p, "Terminal"); err == nil {
		t.Fatal("a window that never started was reported opened")
	}
	if es, _ := os.ReadDir(filepath.Join(l2.lockDir, "handoff")); len(es) != 0 {
		t.Fatalf("hand-off left behind: %v", es)
	}
	// with a token file the window is started (the file's name is forwarded, never the token)
	ran := 0
	os.Setenv("COCOLO_TOKEN", "SECRET-ENV-TOKEN")
	_ = dialFor([]string{"--token-file", filepath.Join(t.TempDir(), "tok")})
	l3 := newOSLauncher()
	l3.run = func(string, ...string) error { ran++; return nil }
	l3.lockDir, l3.alive = t.TempDir(), func(int) bool { return false }
	_, _ = l3.Show(Project{Name: "a", Path: t.TempDir()}, "Terminal")
	if ran == 0 {
		t.Fatal("with a token file the window must be started")
	}
}

// ---------- R4-5: a window counts as opened or raised only when that is confirmed ----------

var launchIDRe = regexp.MustCompile(`--launch-id '([0-9a-f]+)'`)

// childStarts plays the new window: the terminal it runs starts the CoCoLo process, which takes
// the project lock with the launch id it was given.
func childStarts(t *testing.T, l *osLauncher, p Project, pid int, script string) {
	t.Helper()
	mm := launchIDRe.FindStringSubmatch(script)
	if mm == nil {
		t.Fatalf("no launch id passed to the new window: %q", script)
	}
	if _, _, err := lockForStart(l.lockDir, []string{"--project", p.Path, "--launch-id", mm[1]}, nil, pid, l.alive); err != nil {
		t.Fatalf("child lock: %v", err)
	}
}

func fakeLauncher(t *testing.T, child bool) (*osLauncher, *[]string) {
	var ran []string
	l := &osLauncher{lockDir: t.TempDir(), exe: "/bin/x", alive: func(pid int) bool { return pid == 4242 },
		apps: func(string) bool { return true }}
	p := Project{Name: "app", Path: "/work/one/app"}
	l.run = func(name string, args ...string) error {
		ran = append(ran, strings.Join(args, " "))
		if child {
			childStarts(t, l, p, 4242, strings.Join(args, " "))
		}
		return nil
	}
	return l, &ran
}

func TestR4_5a_OpenNeedsChildReadiness(t *testing.T) {
	p := Project{Name: "app", Path: "/work/one/app"}
	l, _ := fakeLauncher(t, false)
	if res, err := l.Show(p, "Terminal"); err == nil || res == WindowOpened {
		t.Fatalf("reported opened although the new window never started: %v %v", res, err)
	} else if !strings.Contains(err.Error(), "did not") {
		t.Fatalf("not a plain reason: %v", err)
	}
	l, _ = fakeLauncher(t, true)
	if res, err := l.Show(p, "Terminal"); err != nil || res != WindowOpened {
		t.Fatalf("a window that started and reported back: %v %v", res, err)
	}
}

func TestR4_5b_UniqueWindowIdentity(t *testing.T) {
	a, b := Project{Name: "app", Path: "/work/one/app"}, Project{Name: "app", Path: "/work/two/app"}
	if windowTitle(a) == windowTitle(b) {
		t.Fatalf("two projects with the same folder name share the window title %q", windowTitle(a))
	}
	if !strings.Contains(windowTitle(a), "CoCoLo — app") {
		t.Fatalf("title %q", windowTitle(a))
	}
}

func TestR4_5c_RaiseNeedsConfirmedMatch(t *testing.T) {
	p := Project{Name: "app", Path: "/work/one/app"}
	l, _ := fakeLauncher(t, true)
	if _, err := l.Show(p, "Terminal"); err != nil {
		t.Fatal(err)
	}
	var script string
	l.query = func(name string, args ...string) (string, error) {
		script = strings.Join(args, " ")
		return "none\n", nil
	}
	if res, err := l.Show(p, "Terminal"); err == nil || res == WindowRaised {
		t.Fatalf("reported raised although no window matched: %v %v", res, err)
	}
	if !strings.Contains(script, asQuote(windowTitle(p))[1:len(asQuote(windowTitle(p)))-1]) {
		t.Fatalf("the raise does not look for the unique title: %q", script)
	}
	l.query = func(string, ...string) (string, error) { return "raised\n", nil }
	if res, err := l.Show(p, "Terminal"); err != nil || res != WindowRaised {
		t.Fatalf("confirmed raise: %v %v", res, err)
	}
}

// ---------- R4-6: the terminal chosen in setup is used, or refused plainly ----------

func TestR4_6_SelectedTerminalHonoured(t *testing.T) {
	p := Project{Name: "app", Path: "/work/one/app"}
	l, ran := fakeLauncher(t, true)
	if _, err := l.Show(p, "iTerm2"); err != nil {
		t.Fatalf("iTerm2: %v", err)
	}
	if len(*ran) != 1 || !strings.Contains((*ran)[0], `application id "com.googlecode.iterm2"`) || strings.Contains((*ran)[0], `application "Terminal"`) ||
		!strings.Contains((*ran)[0], "--project") {
		t.Fatalf("iTerm2 was chosen but the script is %q", *ran)
	}
	for _, term := range []string{"Kitty"} { // r5b: Ghostty opens (R5_7a), VS Code terminal uses Terminal for now (R5_7b)
		l, ran := fakeLauncher(t, true)
		_, err := l.Show(p, term)
		if err == nil || len(*ran) != 0 {
			t.Fatalf("%s: opened something else instead of refusing: %v %v", term, err, *ran)
		}
		if !strings.Contains(err.Error(), "setup") {
			t.Fatalf("%s: the refusal does not say what to do: %v", term, err)
		}
	}
	l, ran = fakeLauncher(t, true)
	l.apps = func(string) bool { return false }
	if _, err := l.Show(p, "iTerm2"); err == nil || len(*ran) != 0 || !strings.Contains(err.Error(), "not installed") {
		t.Fatalf("iTerm2 missing: %v %v", err, *ran)
	}
	l, ran = fakeLauncher(t, true)
	if _, err := l.Show(p, ""); err != nil || len(*ran) != 1 || !strings.Contains((*ran)[0], `application "Terminal"`) {
		t.Fatalf("no choice yet should use Terminal: %v %v", err, *ran)
	}
}

// ---------- R4-7: sign-in is reported honestly ----------

func TestR4_7_SignInNotClaimedFromPath(t *testing.T) {
	m, _, _ := setupModel(t)
	m = keys(m, "enter", "enter")
	if m.su.step != 2 {
		t.Fatalf("step %d", m.su.step)
	}
	all := screen(m, 130, 44)
	mustContain(t, "providers", all, "sign-in unknown")
	if strings.Contains(strings.ToLower(all), "signed in") {
		t.Fatalf("setup claims a sign-in it never checked:\n%s", all)
	}
}

// ---------- R4-8: routing rules kept; saved Custom checked; models from a replaceable list ----------

func toCustom(m Model) Model { return keys(toProfileStep(m), "down", "down", "down", "enter") }

func TestR4_8a_FixedRowsFallbackFixed(t *testing.T) {
	m, _, _ := setupModel(t)
	m = toCustom(m)
	for _, row := range []int{3, 6} { // Review, Security review
		m.su.row, m.su.col = row, 3
		before := m.su.rows[row].Fallback
		m = keys(m, "space")
		if m.su.rows[row].Fallback != before {
			t.Fatalf("%s: fallback changed to %q", m.su.rows[row].Task, m.su.rows[row].Fallback)
		}
		if !strings.Contains(m.su.msg, "fixed") {
			t.Fatalf("no reason given: %q", m.su.msg)
		}
	}
}

func savedCustom(t *testing.T, pf string, edit func([]RouteRow)) {
	rows := profileRows("Recommended")
	edit(rows)
	b, _ := json.Marshal(map[string]any{"routing_profile": "Custom", "routing_custom": rows})
	_ = os.MkdirAll(filepath.Dir(pf), 0o700)
	if err := os.WriteFile(pf, b, 0o600); err != nil {
		t.Fatal(err)
	}
}

func TestR4_8b_SavedCustomValidated(t *testing.T) {
	m, _, pf := setupModel(t)
	savedCustom(t, pf, func(r []RouteRow) { r[3].Provider = "Claude"; r[0].Model = "gpt-99" })
	m = key(toProfileStep(m.openSetup()), "enter") // the cursor starts on the saved profile, Custom
	if m.su.step != 4 {
		t.Fatalf("step %d", m.su.step)
	}
	if m.su.rows[3].Provider != otherProvider || m.su.rows[0].Model != "gpt-6.1-sol (build mode)" {
		t.Fatalf("a saved table that breaks the rules was used: %+v / %+v", m.su.rows[3], m.su.rows[0])
	}
	if !strings.Contains(m.su.msg, "saved custom table") {
		t.Fatalf("no plain notice: %q", m.su.msg)
	}
	// r5: a Review row naming a model no provider offers is refused too
	mr, _, pfr := setupModel(t)
	savedCustom(t, pfr, func(r []RouteRow) { r[3].Model = "foo-model" })
	mr = key(toProfileStep(mr.openSetup()), "enter")
	if mr.su.rows[3].Model == "foo-model" || !strings.Contains(mr.su.msg, "saved custom table") {
		t.Fatalf("an unknown Review model was used: %+v %q", mr.su.rows[3], mr.su.msg)
	}
	// a valid saved table is restored
	m2, _, pf2 := setupModel(t)
	savedCustom(t, pf2, func(r []RouteRow) { r[0] = RouteRow{r[0].Task, "Claude", "Sonnet", "high", "wait"} })
	m2 = key(toProfileStep(m2.openSetup()), "enter")
	if m2.su.rows[0].Provider != "Claude" || m2.su.rows[0].Model != "Sonnet" || m2.su.rows[0].Effort != "high" {
		t.Fatalf("a valid saved table was not restored: %+v", m2.su.rows[0])
	}
}

func TestR4_8c_ModelsFromReplaceableList(t *testing.T) {
	m, fr, _ := setupModel(t)
	m.caps = map[string][]string{"Claude": {"Sonnet"}, "Codex": {"gpt-test"}}
	m = toCustom(m.openSetup())
	m.su.row, m.su.col = 0, 1
	m = keys(m, "space")
	m = key(m, "enter")
	if len(fr.saved) != 1 {
		t.Fatalf("saved %d", len(fr.saved))
	}
	for _, r := range fr.saved[0].Rows {
		if r.Provider == otherProvider || r.Task == "Security review" {
			continue
		}
		for _, part := range strings.Split(r.Model, " or ") {
			base := strings.TrimSpace(strings.SplitN(part, " (", 2)[0])
			if base != "Sonnet" && base != "gpt-test" {
				t.Fatalf("row %q offers %q, which the provider list does not have", r.Task, part)
			}
		}
	}
	d, _, _ := setupModel(t)
	d = toCustom(d)
	mustContain(t, "custom", strings.Join(strings.Fields(screen(d, 130, 44)), " "), "built-in list")
}

func TestR4_8d_FinishRefusesBrokenTable(t *testing.T) {
	m, fr, _ := setupModel(t)
	m = toCustom(m)
	rows := append([]RouteRow(nil), m.su.rows...)
	rows[3].Provider = "Claude"
	m.su.rows = rows
	m = key(m, "enter")
	if len(fr.saved) != 0 || m.view != "setup" {
		t.Fatalf("a table that breaks the review rule was saved: %+v", fr.saved)
	}
	if !strings.Contains(m.su.msg, "Review") {
		t.Fatalf("no plain reason: %q", m.su.msg)
	}
	// r5: an unknown model on the Review row is refused as well
	m2, fr2, _ := setupModel(t)
	m2 = toCustom(m2)
	rows2 := append([]RouteRow(nil), m2.su.rows...)
	rows2[3].Model = "foo-model"
	m2.su.rows = rows2
	m2 = key(m2, "enter")
	if len(fr2.saved) != 0 || !strings.Contains(m2.su.msg, "Review") {
		t.Fatalf("a Review row with an unknown model was saved: %+v %q", fr2.saved, m2.su.msg)
	}
}

// R4-8e: with one provider off, every profile still fits the rules and is saved (the checks never
// block a table setup built itself), also with a longer model list.
func TestR4_8e_ProfilesSaveWithOneProvider(t *testing.T) {
	caps := map[string][]string{"Claude": {"Haiku", "Sonnet", "Opus"}, "Codex": {"gpt-a", "gpt-b", "gpt-c"}}
	for _, only := range []string{"claude", "codex"} {
		for i, name := range profileNames {
			m, fr, _ := setupModel(t)
			m.caps = caps
			m.haveCLI = func(n string) bool { return n == only }
			m = toProfileStep(m.openSetup())
			for j := 0; j < i; j++ {
				m = key(m, "down")
			}
			m = key(m, "enter")
			if name == "Custom" {
				m = key(m, "enter")
			}
			if len(fr.saved) != 1 {
				t.Fatalf("only %s, %s: not saved: %q", only, name, m.su.msg)
			}
			for _, r := range fr.saved[0].Rows {
				if r.Task == "Security review" && modelBase(r.Model) != strongest(caps, r.Provider) {
					t.Fatalf("only %s, %s: security review on %q", only, name, r.Model)
				}
			}
		}
	}
}

// ---------- R4-9: the narrow assertions the review named, made exact ----------

// The approved profiles (DRAFT-0.4.0-routing-profiles.md), written out here rather than read from
// the code. One wording normalised: the review rule reads "The other provider than the author" in
// every profile.
var draftProfiles = map[string][][5]string{
	"Recommended": {
		{"Code with a clear spec", "Codex", "gpt-6.1-sol (build mode)", "medium", "Claude Sonnet high; Local: later release"},
		{"Mechanical", "Codex or Claude", "gpt-6-luna or Haiku", "low", "the other of the two; Local: later release"},
		{"Research", "Claude", "Sonnet", "medium", "Codex gpt-6.1-sol medium"},
		{"Review", "The other provider than the author", "Sonnet or gpt-6.1-sol", "medium", "any third provider; else wait"},
		{"Planning / design", "Claude", "Sonnet", "high", "Codex gpt-6.1-sol high"},
		{"Unknown-cause or recurring bug", "Claude", "Opus (reason stated)", "high", "Codex gpt-6.1-sol high"},
		{"Security review", "Claude", "Opus (reason stated)", "high", "Codex gpt-6.1-sol high, by another provider than the author"},
		{"Orchestrator routine turn", "Claude", "Sonnet", "medium", "Codex gpt-6.1-sol medium"},
		{"Orchestrator planning", "Claude", "Opus (reason stated)", "high", "Sonnet high"},
	},
	"Economy": {
		{"Code with a clear spec", "Codex", "gpt-6-luna", "medium", "Claude Sonnet medium"},
		{"Mechanical", "Codex or Claude", "gpt-6-luna or Haiku", "low", "the other; Local: later release"},
		{"Research", "Claude", "Haiku", "medium", "Codex gpt-6-luna"},
		{"Review", "The other provider than the author", "Haiku or gpt-6-luna", "medium", "wait"},
		{"Planning / design", "Claude", "Sonnet", "medium", "Codex gpt-6.1-sol medium"},
		{"Unknown-cause or recurring bug", "Claude", "Sonnet", "high, then Opus once if it fails", "Codex gpt-6.1-sol high"},
		{"Security review", "Claude", "Opus (reason stated)", "medium", "Codex gpt-6.1-sol high"},
		{"Orchestrator routine turn", "Claude", "Haiku", "low", "Codex gpt-6-luna"},
		{"Orchestrator planning", "Claude", "Sonnet", "high", "Codex gpt-6.1-sol high"},
	},
	"Max quality": {
		{"Code with a clear spec", "Codex", "gpt-6.1-sol", "high", "Claude Sonnet high"},
		{"Mechanical", "Claude or Codex", "Sonnet or gpt-6.1-sol", "medium", "the other"},
		{"Research", "Claude", "Opus", "medium", "Codex gpt-6.1-sol high"},
		{"Review", "The other provider than the author", "top model there", "high", "wait"},
		{"Planning / design", "Claude", "Opus", "high", "Codex gpt-6.1-sol high"},
		{"Unknown-cause or recurring bug", "Claude", "Opus", "high", "Codex gpt-6.1-sol high"},
		{"Security review", "Claude", "Opus", "high", "Codex gpt-6.1-sol high"},
		{"Orchestrator routine turn", "Claude", "Sonnet", "high", "Codex gpt-6.1-sol medium"},
		{"Orchestrator planning", "Claude", "Opus", "high", "Sonnet high"},
	},
}

func TestR4_9a_SavedProfilesMatchApprovedDraft(t *testing.T) {
	for i, name := range []string{"Recommended", "Economy", "Max quality"} {
		m, fr, _ := setupModel(t)
		m = toProfileStep(m)
		for j := 0; j < i; j++ {
			m = key(m, "down")
		}
		m = key(m, "enter")
		if len(fr.saved) != 1 || fr.saved[0].Profile != name {
			t.Fatalf("%s: saved %+v", name, fr.saved)
		}
		var got [][5]string
		for _, r := range fr.saved[0].Rows {
			got = append(got, [5]string{r.Task, r.Provider, r.Model, r.Effort, r.Fallback})
		}
		if !reflect.DeepEqual(got, draftProfiles[name]) {
			t.Fatalf("%s: saved rows differ from the approved draft:\n got %v\nwant %v", name, got, draftProfiles[name])
		}
	}
}

func TestR4_9b_CustomEditsExact(t *testing.T) {
	m, _, _ := setupModel(t)
	m = toCustom(m)
	m = keys(m, "space")
	if r := m.su.rows[0]; r.Provider != "Claude" || r.Model != "Sonnet" {
		t.Fatalf("provider Codex -> Claude should bring Claude's middle model Sonnet: %+v", r)
	}
	m = keys(m, "right", "space")
	if r := m.su.rows[0]; r.Model != "Opus" || r.Provider != "Claude" {
		t.Fatalf("model after Sonnet should be Opus: %+v", r)
	}
	m = keys(m, "right", "space")
	if r := m.su.rows[0]; r.Effort != "high" {
		t.Fatalf("effort after medium should be high: %+v", r)
	}
	m = keys(m, "right", "space")
	if r := m.su.rows[0]; r.Fallback != "wait" {
		t.Fatalf("first fallback choice should be wait: %q", r.Fallback)
	}
	m = keys(m, "space")
	if r := m.su.rows[0]; r.Fallback != "Claude Haiku high" {
		t.Fatalf("second fallback choice: %q", r.Fallback)
	}
}

// squeeze joins a screen into one line of words, dropping box borders, so wrapped prose can be found.
func squeeze(s string) string {
	s = strings.NewReplacer("│", " ", "╭", " ", "╮", " ", "╰", " ", "╯", " ", "─", " ").Replace(s)
	return strings.Join(strings.Fields(s), " ")
}

func TestR4_9c_EverySetupViewFitsAndIsReadable(t *testing.T) {
	for _, sz := range [][2]int{{80, 24}, {130, 44}} {
		w, h := sz[0], sz[1]
		check := func(name string, m Model, want ...string) {
			t.Helper()
			lines := strings.Split(screen(m, w, h), "\n")
			if len(lines) != h {
				t.Fatalf("%s %dx%d: %d lines", name, w, h, len(lines))
			}
			for _, l := range lines {
				if lipgloss.Width(l) > w {
					t.Fatalf("%s %dx%d: line wider than the screen: %q", name, w, h, l)
				}
			}
			all := strings.Join(lines, "\n")
			mustContain(t, name+" keys", all, "Enter", "Esc")
			mustContain(t, name, squeeze(all), want...)
		}
		m, _, _ := setupModel(t)
		m.w, m.h = w, h
		check("terminal", m, "Terminal (macOS)", "iTerm2", "Ghostty", "VS Code terminal", "1 of 4")
		m = key(m, "enter")
		check("viewer", m, "VS Code", "System default", "Built-in reader", "2 of 4")
		m = key(m, "enter")
		check("providers", m, "Claude", "Codex", "Local", "3 of 4")
		m = key(m, "enter")
		check("profile", m, "Recommended", "Economy", "Max quality", "Custom", "4 of 4")
		m = key(m, "?")
		check("details", m, "Code with a clea", "Orchestrator pla", "Esc closes this view.",
			"the last 20% is kept for the orchestrator.", "Opus only with a stated reason.")
		m = key(m, "?")
		m = keys(m, "down", "down", "down", "enter")
		check("custom", m, "Code with a clea", "Orchestrator pla", "gpt-6.1-sol (build mode)")
		m.su.col = 3
		check("custom fallback", m, "Claude Sonnet high; Local: later release")
	}
}

func TestR4_9d_LayoutChecksTheIntendedView(t *testing.T) {
	for _, nc := range []bool{false, true} {
		for _, sz := range [][2]int{{80, 24}, {120, 40}} {
			for _, mode := range []string{"home", "details", "modal"} {
				m := seeded(t, nc)
				m.w, m.h = sz[0], sz[1]
				switch mode {
				case "details":
					m.view = "details"
				case "modal":
					m = advance(m, 5)
				}
				if (mode == "modal") != m.modal {
					t.Fatalf("%s %v: modal %v", mode, sz, m.modal)
				}
				out := m.Render()
				lines := strings.Split(out, "\n")
				if len(lines) != sz[1] {
					t.Errorf("%s %v nc=%v: %d lines, want %d", mode, sz, nc, len(lines), sz[1])
				}
				for _, l := range lines {
					if lipgloss.Width(l) > sz[0] {
						t.Errorf("%s %v: line too wide", mode, sz)
					}
				}
				plain := strings.Join(m.plainLines(), "\n")
				switch mode {
				case "home":
					mustContain(t, "home", plain, "╭─ CoBits ")
				case "details":
					mustContain(t, "details", plain, "Doing now")
				case "modal":
					mustContain(t, "modal", plain, m.dec.Options[0].Text)
				}
			}
		}
	}
}

func TestR4_9e_CoBitsOverflowScrolls(t *testing.T) {
	s := seeded(t, true)
	s.w, s.h = 80, 18
	for i := 0; len(s.units) < 12; i++ {
		u := s.units[i%4]
		u.ID = u.ID + "-" + string(rune('a'+i))
		s.units = append(s.units, u)
	}
	s.Render()
	if s.st.maxUnitOff == 0 {
		t.Fatal("twelve CoBits in an 18-line window must overflow the list")
	}
	y := -1
	for i, l := range s.plainLines() {
		if strings.Contains(l, "╭─ CoBits ") {
			y = i + 1
		}
	}
	n, _ := s.Update(tea.MouseWheelMsg{X: 5, Y: y, Button: tea.MouseWheelDown})
	if n.(Model).unitOff != 1 {
		t.Fatal("wheel over the CoBits box should scroll the list")
	}
}

// ---------- R4-10: preference saves are serialised and setup moves on only when saved ----------

func readBarrier(t *testing.T, n int) {
	var mu sync.Mutex
	arrived := 0
	all := make(chan struct{})
	prefsReadHook = func() {
		mu.Lock()
		arrived++
		if arrived == n {
			close(all)
		}
		mu.Unlock()
		select {
		case <-all:
		case <-time.After(300 * time.Millisecond):
		}
	}
	t.Cleanup(func() { prefsReadHook = nil })
}

func TestR4_10a_ConcurrentUpdatesKeepBothKeys(t *testing.T) {
	pf := filepath.Join(t.TempDir(), "cfg", "prefs.json")
	readBarrier(t, 2)
	var wg sync.WaitGroup
	for _, k := range []string{"a", "b"} {
		wg.Add(1)
		go func(k string) { defer wg.Done(); _ = updatePrefs(pf, func(r map[string]any) { r[k] = true }) }(k)
	}
	wg.Wait()
	raw := rawPrefs(t, pf)
	if raw["a"] != true || raw["b"] != true {
		t.Fatalf("a save was lost: %v", raw)
	}
}

// execAll runs every command at once (as Bubble Tea does) and returns their messages.
func execAll(cmds []tea.Cmd) []tea.Msg {
	var mu sync.Mutex
	var out []tea.Msg
	var wg sync.WaitGroup
	for _, c := range cmds {
		if c == nil {
			continue
		}
		wg.Add(1)
		go func(c tea.Cmd) {
			defer wg.Done()
			msg := c()
			if b, ok := msg.(tea.BatchMsg); ok {
				msgs := execAll(b)
				mu.Lock()
				out = append(out, msgs...)
				mu.Unlock()
				return
			}
			mu.Lock()
			out = append(out, msg)
			mu.Unlock()
		}(c)
	}
	wg.Wait()
	return out
}

func settleConcurrent(m Model, cmd tea.Cmd) Model {
	cmds := []tea.Cmd{cmd}
	for round := 0; round < 20 && len(cmds) > 0; round++ {
		var next []tea.Cmd
		for _, msg := range execAll(cmds) {
			switch msg.(type) {
			case workMsg, snapMsg, connMsg:
				n, c := m.Update(msg)
				m = n.(Model)
				next = append(next, c)
			}
		}
		cmds = next
	}
	return m
}

func TestR4_10b_ModelSavesSerialised(t *testing.T) {
	m := NewModel(true)
	m.prefsFile = filepath.Join(t.TempDir(), "cfg", "prefs.json")
	m.st.prefs = &prefs{}
	readBarrier(t, 2)
	m = m.savePrefs(func(r map[string]any) { r["terminal_app"] = "iTerm2" }, func(p *prefs) { p.TerminalApp = "iTerm2" }, nil)
	m = m.savePrefs(func(r map[string]any) { r["file_opener"] = "open" }, func(p *prefs) { p.FileOpener = "open" }, nil)
	m = m.saveLast("/p/one")
	m = m.saveLast("/p/two")
	m = settleConcurrent(m, m.drain())
	raw := rawPrefs(t, m.prefsFile)
	if raw["terminal_app"] != "iTerm2" || raw["file_opener"] != "open" || raw["last_project"] != "/p/two" {
		t.Fatalf("saves lost or out of order: %v", raw)
	}
	if p := m.prefsNow(); p.TerminalApp != "iTerm2" || p.FileOpener != "open" || p.LastProject != "/p/two" {
		t.Fatalf("cache: %+v", p)
	}
}

func TestR4_10c_SetupAdvancesAfterSave(t *testing.T) {
	m, _, _ := setupModel(t)
	n, cmd := m.Update(keyMsg("enter"))
	m = n.(Model)
	if m.su.step != 0 {
		t.Fatalf("setup moved to step %d before the choice was saved", m.su.step)
	}
	mustContain(t, "saving", screen(m, 130, 44), "Saving")
	m = settle(m, cmd)
	if m.su.step != 1 {
		t.Fatalf("after the save: step %d", m.su.step)
	}
}

// R4-9f: the red check for FIX-1 showed it cannot fail without the generation check (the read
// order hides it). Here the old project's read lands before the new project's first read, which
// only the generation check catches.
func TestR4_9f_OldReadBeforeNewProjectsFirstRead(t *testing.T) {
	root, paths := fixture(t, "alpha", "beta")
	a := &stubCore{snap: Snapshot{Units: []Unit{{ID: "U-A", Kind: "child", State: "running", Title: "Alpha unit"}}}}
	b := &stubCore{snap: Snapshot{Units: []Unit{{ID: "U-B", Kind: "child", State: "running", Title: "Beta unit"}}}}
	cores := map[string]Core{paths[0]: a, paths[1]: b}
	m := NewModel(true)
	m.dial = func(p Project) (Core, error) { return cores[p.Path], nil }
	m = m.startProject(discoverProjects(root), "", "")
	m = key(m, "enter") // alpha
	late := m.fetchCmd()()
	m = key(key(key(key(m, "esc"), "f2"), "tab"), "down")
	n, _ := m.Update(keyMsg("enter")) // beta chosen; its dial and first read have not run yet
	m = n.(Model)
	m = send(m, late)
	mustNotContain(t, "beta", screen(m, 120, 40), "Alpha unit")
	if len(m.units) != 0 {
		t.Fatalf("alpha's read was applied to beta: %+v", m.units)
	}
}
