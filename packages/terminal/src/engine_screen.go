package main

// ONE-EXE U3a: the setup/update screens driven by the engine's ui.* messages (the engine's JSON screen is a second Terminal
// class; this is its viewer). Flows that start a run (first run, normal start, update, reviewed) are U3b; this file shows one.

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	tea "charm.land/bubbletea/v2"
)

type engineEventMsg struct {
	ev EngineEvent
	ok bool
}

type engineHandoverDoneMsg struct{ err error }

// engineWait is the one command that reads the next event off the client; it is re-armed after every event.
func engineWait(c *EngineClient) tea.Cmd {
	return func() tea.Msg {
		ev, ok := <-c.Events()
		return engineEventMsg{ev: ev, ok: ok}
	}
}

type engineItem struct{ kind, text string }

type engineQuestion struct {
	qid, method, title, prompt, def string
	items                           []string
	cur                             int
	text                            string
	state                           []byte // toggles
	lines                           []string
	scroll                          int
	sent                            bool // answered; kept on screen until the engine moves on, restored on an `invalid` rejection
}

// engineAnswerLimit is the engine's own limit for a text answer (characters); enforced here so a long answer never strands the screen.
const engineAnswerLimit = 4096

type engineScreen struct {
	c          *EngineClient
	method     string
	prev       string
	step       int
	stepName   string
	stat       map[string]string
	body       []string
	items      []engineItem
	progress   string
	q          *engineQuestion
	log        []string
	began      bool
	result     *RunResult
	endText    string
	endLog     string
	ended      bool
	cancelling bool
	notice     string
	after      func(Model, *RunResult) (Model, tea.Cmd) // what happens when the owner leaves the finished screen
}

// engineLogDir is where the kept step logs go: a private folder in the account's state folder.
var engineLogDir = func() string { return filepath.Join(stateRoot(), "terminal-logs") }

const keptLogs = 5

// keepStepLog writes the sanitised step log to a private file (mode 0600, folder 0700) and keeps the last keptLogs runs.
func keepStepLog(dir string, lines []string) (string, error) {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", err
	}
	_ = os.Chmod(dir, 0o700)
	path := filepath.Join(dir, fmt.Sprintf("setup-%019d.log", time.Now().UnixNano()))
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return "", err
	}
	if _, err := f.WriteString(strings.Join(lines, "\n") + "\n"); err != nil {
		f.Close()
		return "", err
	}
	if err := f.Close(); err != nil {
		return "", err
	}
	names, _ := filepath.Glob(filepath.Join(dir, "setup-*.log"))
	sort.Strings(names)
	for len(names) > keptLogs {
		_ = os.Remove(names[0])
		names = names[1:]
	}
	return path, nil
}

// openEngineScreen shows a run's screens; the run itself was started by the caller with c.Run.
func (m Model) openEngineScreen(c *EngineClient, method string) (Model, tea.Cmd) {
	m.eng = &engineScreen{c: c, method: method, prev: m.view, stat: map[string]string{}}
	m.view = "engine"
	return m, engineWait(c)
}

func (s *engineScreen) finish(res *RunResult, err error) {
	s.ended = true
	s.q = nil
	s.progress = ""
	s.result = res
	failed := err != nil || (res != nil && res.Status != "done")
	if failed {
		path, _ := keepStepLog(engineLogDir(), s.log)
		s.endLog = path
	}
	switch {
	case err != nil:
		s.endText = CrashText(s.began, s.endLog)
	case res.Status == "done":
		s.endText = "Finished."
	default:
		s.endText = map[string]string{"stopped": "Stopped.", "failed": "Stopped with a problem."}[res.Status]
		if res.Changed != "none" {
			s.endText += " " + changedMaybeText
		}
		if s.endLog != "" {
			s.endText += " What ran is kept in " + s.endLog + "."
		}
	}
}

func estr(v any) string { s, _ := v.(string); return s }

func strs(v any) []string {
	var out []string
	if list, ok := v.([]any); ok {
		for _, x := range list {
			out = append(out, clean2(estr(x)))
		}
	}
	return out
}

// clean2 strips control characters again (the engine already did; Go never trusts it for the screen). Unlike clean it keeps
// model names and amounts: setup shows the owner's own routing.
func clean2(s string) string { return stripControl(strings.ReplaceAll(s, "\n", " ")) }

func (m Model) engineEvent(msg engineEventMsg) (Model, tea.Cmd) {
	s := m.eng
	if s == nil {
		return m, nil
	}
	ev := msg.ev
	if !msg.ok { // the stream is closed: the exit event already ended the screen
		return m, nil
	}
	next := engineWait(s.c)
	switch ev.Kind {
	case "exit":
		if !s.ended {
			s.finish(nil, errEngineLost)
		}
		return m, nil
	case "done":
		var res *RunResult = ev.Result
		s.finish(res, ev.Err)
	case "notify":
		s.notify(ev)
	case "request":
		if ev.Method == "tty.handover" {
			return m, tea.Sequence(tea.Exec(&handoverCommand{c: s.c, qid: ev.QID}, func(err error) tea.Msg { return engineHandoverDoneMsg{err} }), next)
		}
		s.ask(ev)
	}
	return m, next
}

func (s *engineScreen) notify(ev EngineEvent) {
	p := ev.Params
	switch ev.Method {
	case "ui.rejected", "log.line", "run.state": // these do not mean the engine moved past the answered question
	default:
		if s.q != nil && s.q.sent {
			s.q = nil
		}
	}
	switch ev.Method {
	case "ui.step":
		if n, ok := p["step"].(float64); ok {
			s.step = int(n)
		}
		s.stepName = clean2(estr(p["name"]))
		if st, ok := p["status"].(map[string]any); ok {
			for k, v := range st {
				s.stat[k] = estr(v)
			}
		}
	case "ui.reset":
		s.body, s.items = nil, nil
	case "ui.body":
		s.body = append(s.body, stripControl(estr(p["text"])))
	case "ui.list":
		s.items = append(s.items, engineItem{estr(p["kind"]), clean2(estr(p["text"]))})
	case "ui.progress":
		if estr(p["state"]) == "start" {
			s.progress = clean2(estr(p["label"]))
		} else {
			s.progress = ""
		}
	case "ui.rejected":
		reason := clean2(estr(p["reason"]))
		if s.q != nil && s.q.sent && reason == "invalid" && s.c.Reopen(estr(p["qid"])) {
			s.q.sent = false
			s.notice = "That answer was not accepted (invalid); the question is open again."
			return
		}
		s.notice = "An answer was not accepted (" + reason + ")."
	case "log.line":
		line := clean2(estr(p["text"]))
		s.log = append(s.log, line)
		if beganChange(line) {
			s.began = true
		}
	}
}

func (s *engineScreen) ask(ev EngineEvent) {
	p := ev.Params
	q := &engineQuestion{qid: ev.QID, method: ev.Method, title: clean2(estr(p["title"])), prompt: clean2(estr(p["prompt"])),
		def: clean2(estr(p["default"])), items: strs(p["items"])}
	switch ev.Method {
	case "ui.menu":
		if d, ok := p["default"].(float64); ok && int(d) >= 0 && int(d) < len(q.items) {
			q.cur = int(d)
		}
		q.def = ""
	case "ui.toggles":
		q.state = []byte(estr(p["state"]))
	case "ui.view_text":
		q.title = clean2(estr(p["title"]))
		q.lines = strings.Split(stripControlKeepNL(estr(p["text"])), "\n")
	case "ui.ask_text", "ui.pause":
	default: // something this program does not know: never guessed at; the run is stopped
		s.notice = "The engine asked for something this version cannot show. Stopping."
		s.c.Cancel()
		s.cancelling = true
		return
	}
	s.q = q
	s.notice = ""
}

func stripControlKeepNL(s string) string {
	return strings.Join(func() []string {
		var out []string
		for _, l := range strings.Split(s, "\n") {
			out = append(out, stripControl(l))
		}
		return out
	}(), "\n")
}

// engineKey handles keys while the engine screen is up.
func (m Model) engineKey(k string) (tea.Model, tea.Cmd) {
	s := m.eng
	if s == nil {
		m.view = "home"
		return m, nil
	}
	if k == "ctrl+c" {
		if s.ended {
			return m, tea.Quit
		}
		s.cancelling = true
		s.q = nil
		s.c.Cancel()
		return m, nil
	}
	if s.ended {
		if k == "enter" || k == "esc" || k == "q" {
			m.view, m.eng = s.prev, nil
			if m.view == "" || m.view == "engine" {
				m.view = "home"
			}
			if s.after != nil {
				return s.after(m, s.result)
			}
		}
		return m, nil
	}
	q := s.q
	if q == nil || q.sent { // an answered question waits for the engine (or its rejection)
		return m, nil
	}
	answer := func(result any) (tea.Model, tea.Cmd) {
		if err := s.c.Answer(q.qid, result); err == nil {
			q.sent = true
			s.notice = ""
		}
		return m, nil
	}
	switch q.method {
	case "ui.menu":
		switch k {
		case "up", "k":
			q.cur = (q.cur + len(q.items) - 1) % max(len(q.items), 1)
		case "down", "j":
			q.cur = (q.cur + 1) % max(len(q.items), 1)
		case "enter":
			return answer(map[string]any{"index": q.cur})
		}
	case "ui.pause":
		if k == "enter" {
			return answer(map[string]any{})
		}
	case "ui.ask_text":
		switch {
		case k == "enter":
			text := q.text
			if text == "" {
				text = q.def
			}
			if len([]rune(text)) > engineAnswerLimit {
				s.notice = fmt.Sprintf("That answer is longer than %d characters; shorten it.", engineAnswerLimit)
				return m, nil
			}
			return answer(map[string]any{"text": text})
		case k == "backspace":
			if r := []rune(q.text); len(r) > 0 {
				q.text = string(r[:len(r)-1])
			}
		case k == "space" && len([]rune(q.text)) < engineAnswerLimit:
			q.text += " "
		case len([]rune(k)) == 1 && len([]rune(q.text)) < engineAnswerLimit:
			q.text += stripControl(k)
		}
	case "ui.toggles":
		switch k {
		case "up", "k":
			q.cur = (q.cur + len(q.items) - 1) % max(len(q.items), 1)
		case "down", "j":
			q.cur = (q.cur + 1) % max(len(q.items), 1)
		case "space", " ":
			if q.cur < len(q.state) {
				if q.state[q.cur] == '1' {
					q.state[q.cur] = '0'
				} else {
					q.state[q.cur] = '1'
				}
			}
		case "enter":
			return answer(map[string]any{"state": string(q.state)})
		}
	case "ui.view_text":
		switch k {
		case "up", "k":
			q.scroll = max(q.scroll-1, 0)
		case "down", "j":
			q.scroll = min(q.scroll+1, max(len(q.lines)-1, 0))
		case "pgup":
			q.scroll = max(q.scroll-10, 0)
		case "pgdown":
			q.scroll = min(q.scroll+10, max(len(q.lines)-1, 0))
		case "q", "esc", "enter":
			return answer(map[string]any{})
		}
	}
	return m, nil
}

// engineView draws the screen: step strip, the engine's body and list, then the open question or the end text.
func (m Model) engineView(h int) []string {
	s := m.eng
	w := max(m.w-6, 20)
	var out []string
	if s == nil {
		return []string{"  No run is open."}
	}
	title := "Setup"
	if s.method == "update.run" {
		title = "Update"
	} else if s.method == "install.reviewed" {
		title = "Reviewed install"
	}
	if s.stepName != "" {
		title += ": step " + fmt.Sprint(s.step) + ", " + s.stepName
	}
	out = append(out, "  "+m.th.Nav.Render(title), "")
	for _, b := range s.body {
		for _, l := range wrapWords(b, w) {
			out = append(out, "  "+m.th.Text.Render(l))
		}
		out = append(out, "")
	}
	for _, it := range s.items {
		out = append(out, "  "+m.engineMark(it))
	}
	if s.progress != "" {
		out = append(out, "", "  "+m.th.Attn.Render(m.spin()+" "+s.progress))
	}
	switch {
	case s.ended:
		out = append(out, "")
		style := m.th.Verified
		if s.result == nil || s.result.Status != "done" {
			style = m.th.Danger
		}
		for _, l := range wrapWords(s.endText, w) {
			out = append(out, "  "+style.Render(l))
		}
		if s.result != nil {
			for _, l := range s.result.Summary {
				for _, wl := range wrapWords(clean2(l), w-2) {
					out = append(out, "    "+m.th.Muted.Render(wl))
				}
			}
		}
		out = append(out, "", "  "+m.th.Muted.Render("Enter returns."))
	case s.cancelling:
		text := "Stopping."
		if s.c.Protected() {
			text = "Finishing the current change, then stopping."
		}
		out = append(out, "", "  "+m.th.Attn.Render(text))
	case s.q != nil:
		out = append(out, "")
		out = append(out, m.engineQuestionView(s.q, w)...)
	}
	if s.notice != "" {
		out = append(out, "", "  "+m.th.Attn.Render(s.notice))
	}
	if len(out) > h { // the newest lines matter most while running
		out = out[len(out)-h:]
	}
	return out
}

func (m Model) engineMark(it engineItem) string {
	switch it.kind {
	case "ok":
		return m.th.Verified.Render("OK   ") + it.text
	case "fail":
		return m.th.Danger.Render("FAIL ") + it.text
	case "warn", "skip":
		return m.th.Attn.Render(strings.ToUpper(it.kind)+"  ") + it.text
	case "sub", "cmd":
		return "     " + m.th.Muted.Render(it.text)
	case "heading":
		return m.th.Nav.Render(it.text)
	case "plain":
		return it.text
	}
	return m.th.Model.Render("-    ") + it.text
}

func (m Model) engineQuestionView(q *engineQuestion, w int) []string {
	var out []string
	row := func(sel bool, text string) string {
		if sel {
			return "  " + m.th.Select.Render("> "+text)
		}
		return "    " + text
	}
	switch q.method {
	case "ui.menu":
		for i, it := range q.items {
			out = append(out, row(i == q.cur, it))
		}
		out = append(out, "", "  "+m.th.Muted.Render("Up/Down move   Enter select   Ctrl+C stop"))
	case "ui.toggles":
		for i, it := range q.items {
			mark := "[ ] "
			if i < len(q.state) && q.state[i] == '1' {
				mark = "[x] "
			}
			out = append(out, row(i == q.cur, mark+it))
		}
		out = append(out, "", "  "+m.th.Muted.Render("Up/Down move   Space toggle   Enter accept"))
	case "ui.ask_text":
		for _, l := range wrapWords(q.prompt, w) {
			out = append(out, "  "+m.th.Text.Render(l))
		}
		if q.def != "" {
			out = append(out, "  "+m.th.Muted.Render("["+q.def+"]"))
		}
		out = append(out, "  > "+q.text+"_")
	case "ui.pause":
		out = append(out, row(true, "Continue"))
	case "ui.view_text":
		out = append(out, "  "+m.th.Nav.Render(q.title))
		end := min(q.scroll+12, len(q.lines))
		for _, l := range q.lines[min(q.scroll, len(q.lines)):end] {
			out = append(out, "    "+l)
		}
		out = append(out, "", "  "+m.th.Muted.Render("Up/Down scroll   PageUp/PageDown page   Enter back"))
	}
	return out
}
