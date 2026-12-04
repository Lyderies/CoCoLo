package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"net"
	"os"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
)

type contractCase struct {
	Method  string         `json:"method"`
	Variant string         `json:"variant"`
	Params  map[string]any `json:"params"`
	Result  map[string]any `json:"result"`
	Error   map[string]any `json:"error"`
}

func coreContract(t *testing.T) []contractCase {
	t.Helper()
	b, err := os.ReadFile("testdata/core-replies.json")
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Cases []contractCase `json:"cases"`
	}
	if err := json.Unmarshal(b, &doc); err != nil {
		t.Fatal(err)
	}
	return doc.Cases
}
func contractModel(t *testing.T, variant string, override func(string, map[string]any)) Model {
	t.Helper()
	replies := map[string]contractCase{}
	for _, c := range coreContract(t) {
		if c.Variant == "populated" || c.Variant == "missing" {
			replies[c.Method] = c
		}
	}
	if variant == "unknown" {
		for _, c := range coreContract(t) {
			if c.Variant == variant {
				replies[c.Method] = c
			}
		}
	}
	a, b := net.Pipe()
	go func() {
		defer b.Close()
		sc := bufio.NewScanner(b)
		for sc.Scan() {
			var req struct {
				ID     any
				Method string
			}
			if json.Unmarshal(sc.Bytes(), &req) != nil {
				return
			}
			c, ok := replies[req.Method]
			if !ok {
				return
			}
			rep := map[string]any{"jsonrpc": "2.0", "id": req.ID}
			if c.Error != nil {
				rep["error"] = c.Error
			} else {
				if override != nil {
					override(req.Method, c.Result)
				}
				rep["result"] = c.Result
			}
			data, _ := json.Marshal(rep)
			if _, err := b.Write(append(data, '\n')); err != nil {
				return
			}
		}
	}()
	c := newClient("", fakeToken, protocolVersion)
	c.conn, c.rd = a, bufio.NewReader(a)
	t.Cleanup(func() { c.Close(); b.Close() })
	m := NewModel(true)
	m.core = c
	m.now = func() time.Time { return fakeNow }
	m.st.prefs = &prefs{}
	return m.reload()
}

// TERM-28.H1 / TERM-29.H1: acceptance uses captured replies, independently of FakeCore.
func TestRound2RealReplyShapes(t *testing.T) {
	m := contractModel(t, "populated", nil)
	m = key(key(t2Nav(m, 2), "enter"), "enter")
	mustContain(t, "real activity", screen(m, 120, 40), "contract tool call", "contract output")
	m.view = "changes"
	m = m.reload()
	mustContain(t, "real changes", screen(m, 120, 40), "Changes · 3 files, 2 agents", "model.go", "docs/new.md", "main.go", "edited", "written",
		"Also ran 3 commands; files they changed are not listed.", "2 changes outside the project not listed.", "1 action could not be read.",
		"4 more files not shown.", "2 more agents not shown (files 9, commands 1, outside the project 0, unreadable 0).", "may be incomplete")
	m = key(m, "enter")
	mustContain(t, "real note", screen(m, 120, 40), "Line-by-line changes are not available yet in this version.")
}

// TERM-3.H1b / TERM-28.H1b / TERM-29.H1b: all non-list wire values remain unknown.
func TestRound2UnknownLists(t *testing.T) {
	for _, bad := range []any{"unknown", nil, float64(42), map[string]any{"bad": true}} {
		t.Run(fmt.Sprintf("%T", bad), func(t *testing.T) {
			m := contractModel(t, "unknown", func(method string, r map[string]any) {
				switch method {
				case "units.list":
					r["units"] = bad
				case "changes.list":
					r["agents"] = bad
				}
			})
			mustContain(t, "unknown Home", screen(m, 120, 40), "unknown")
			mustNotContain(t, "unknown Home", screen(m, 120, 40), "0 finished")
			m = t2Nav(m, 2)
			mustContain(t, "unknown Runs", screen(m, 120, 40), "unknown")
			mustNotContain(t, "unknown Runs", screen(m, 120, 40), "0 active", "0 finished", "No runs reported")
			m.view = "changes"
			m = m.reload()
			mustContain(t, "unknown Changes", screen(m, 120, 40), "unknown")
			mustNotContain(t, "unknown Changes", screen(m, 120, 40), "0 files", "Recent commits")
		})
	}
	m := contractModel(t, "populated", func(method string, r map[string]any) {
		if method == "units.activity" {
			r["calls"] = "unknown"
			r["tail"] = "unknown"
		}
	})
	m = key(key(t2Nav(m, 2), "enter"), "enter")
	mustContain(t, "unknown activity", screen(m, 120, 40), "unknown")
	mustNotContain(t, "unknown activity", screen(m, 120, 40), "No tool calls recorded yet", "No output recorded")
}

// TERM-17.CONTRACT: recursively compare complete key sets and JSON types.
func jsonShape(v any) any {
	switch x := v.(type) {
	case map[string]any:
		out := map[string]any{}
		for k, v := range x {
			out[k] = jsonShape(v)
		}
		return out
	case []any:
		shapes := []any{}
		for _, v := range x {
			s := jsonShape(v)
			found := false
			for _, old := range shapes {
				found = found || reflect.DeepEqual(old, s)
			}
			if !found {
				shapes = append(shapes, s)
			}
		}
		return shapes
	default:
		return fmt.Sprintf("%T", v)
	}
}
func TestRound2FakeCoreContract(t *testing.T) {
	f := &FakeCore{Token: fakeToken, Scope: "owner", Proposed: true, Activity: map[string][]map[string]any{}, Output: map[string][]string{}}
	a, b := net.Pipe()
	go f.serve(b)
	t.Cleanup(func() { a.Close(); b.Close() })
	reader := bufio.NewReader(a)
	confirms := map[string]string{}
	requestID := 0
	for _, c := range coreContract(t) {
		t.Run(c.Method+"/"+c.Variant, func(t *testing.T) {
			f.mu.Lock()
			f.State = map[string]any{}
			switch c.Method {
			case "settings.get":
				f.State["settings_reply"] = c.Result
			case "clients.get":
				f.State["clients_reply"] = c.Result
			case "runs.list":
				f.State["runs_reply"] = c.Result
			case "state.get":
				f.State = asMap(c.Result["state"])
			case "usage.get":
				f.State["usage"] = c.Result["usage"]
				f.State["usage_reply"] = c.Result
			case "units.list":
				f.Units = nil
				f.State["units"] = c.Result["units"]
				for _, r := range asList(c.Result["units"]) {
					f.Units = append(f.Units, asMap(r))
				}
			case "decisions.list":
				f.Decisions = nil
				for _, r := range asList(c.Result["decisions"]) {
					f.Decisions = append(f.Decisions, asMap(r))
				}
			case "queries.list":
				f.Queries = nil
				for _, r := range asList(c.Result["queries"]) {
					f.Queries = append(f.Queries, asMap(r))
				}
			case "health.get":
				if _, ok := c.Result["capacity"]; ok {
					f.State["capacity_reply"] = c.Result
				}
				f.Health = nil
				for _, r := range asList(c.Result["findings"]) {
					f.Health = append(f.Health, asMap(r))
				}
			case "changes.list":
				f.ChangesReply = map[string]any{}
				for k, v := range c.Result {
					if k != "seq_at" {
						f.ChangesReply[k] = v
					}
				}
			case "units.activity":
				id := str(c.Params["id"])
				f.Activity[id] = []map[string]any{}
				f.Output[id] = []string{}
				if c.Variant == "unknown" {
					f.State["activity"] = "unknown"
				}
				for _, r := range asList(c.Result["calls"]) {
					f.Activity[id] = append(f.Activity[id], asMap(r))
				}
				for _, r := range asList(c.Result["tail"]) {
					f.Output[id] = append(f.Output[id], str(asMap(r)["text"]))
				}
			case "decision.answer":
				f.Decisions = []map[string]any{{"id": "D-contract", "options": []any{"Yes", "Later"}}}
			}
			params := map[string]any{}
			for k, v := range c.Params {
				params[k] = v
			}
			if c.Variant == "confirmed" {
				params["confirm_id"] = confirms[c.Method+":"+str(params["id"])]
			}
			f.mu.Unlock()
			requestID++
			request, err := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": requestID, "method": c.Method, "params": params})
			if err != nil {
				t.Fatal(err)
			}
			a.SetDeadline(time.Now().Add(time.Second))
			if _, err := a.Write(append(request, '\n')); err != nil {
				t.Fatal(err)
			}
			raw, err := reader.ReadBytes('\n')
			if err != nil {
				t.Fatal(err)
			}
			var wire map[string]any
			if err := json.Unmarshal(raw, &wire); err != nil {
				t.Fatal(err)
			}
			var actual, expected any
			if c.Error != nil {
				expected = c.Error
				actual = wire["error"]
			} else {
				expected = c.Result
				actual = wire["result"]
			}
			if c.Variant == "confirm" {
				confirms[c.Method+":"+str(params["id"])] = str(asMap(asMap(wire["error"])["data"])["confirm_id"])
			}

			if !reflect.DeepEqual(jsonShape(actual), jsonShape(expected)) {
				t.Errorf("CONTRACT %s: got %s; want keys/types of %v", c.Method, raw, jsonShape(expected))
			}
		})
	}
}

// TERM-2.M1/L2: real key codes and no mouse, without changing old assertions.
func TestRound2ScreenKeys(t *testing.T) {
	for _, mode := range []string{"function", "plain", "alt"} {
		t.Run(mode, func(t *testing.T) {
			m, _ := t2Model(t, nil)
			m.mouse = false
			m.focus = 1
			for i, want := range screenViews {
				var k tea.KeyPressMsg
				switch mode {
				case "function":
					k = tea.KeyPressMsg{Code: tea.KeyF1 + rune(i)}
				case "plain":
					k = tea.KeyPressMsg{Code: '1' + rune(i), Text: fmt.Sprint(i + 1)}
				case "alt":
					k = tea.KeyPressMsg{Code: '1' + rune(i), Mod: tea.ModAlt}
				}
				m = send(m, k)
				if m.view != want {
					t.Fatalf("--no-mouse %s %d: got %s want %s", mode, i+1, m.view, want)
				}
				m.focus = 1
			}
		})
	}
	m, _ := t2Model(t, nil)
	m.input = "draft"
	m = key(m, "2")
	if m.view != "home" || m.input != "draft2" {
		t.Fatal("plain number stole text input")
	}
	for _, view := range []string{"picker", "setup"} {
		for _, k := range []tea.KeyPressMsg{{Code: tea.KeyF2}, {Code: '2', Text: "2"}, {Code: '2', Mod: tea.ModAlt}} {
			m, _ := t2Model(t, nil)
			if view == "setup" {
				m = m.openSetup()
			} else {
				m.view = view
			}
			m = send(m, k)
			if m.view != view {
				t.Fatalf("%s focus escaped via %v", view, k)
			}
		}
	}
	m, _ = t2Model(t, nil)
	mustContain(t, "plan bar", m.screenBar(), "F1 Home", "F2 Runs & data", "F3 Usage & health", "F4 Install & update", "F5 Settings")
}

// UI-12.M2 / TERM-2.L3: pin action/confirmation flow and visible screen-specific meanings.
func TestRound2ControlsAndBarClicks(t *testing.T) {
	for _, tc := range []struct{ key, method, label string }{{"p", "control.pause", "Pause"}, {"r", "control.resume", "Resume"}, {"h", "control.handoff", "Hand off"}, {"s", "control.stop", "Stop"}} {
		t.Run(tc.method, func(t *testing.T) {
			m, f := t2Model(t, nil)
			m.focus = 1
			f.ClearCalls()
			mustContain(t, "controls bar", strings.Join(func() []string {
				var a []string
				for _, k := range m.keyItems() {
					a = append(a, k.label)
				}
				return a
			}(), " "), "p pause", "r resume", "h hand off", "s stop")
			m = key(m, tc.key)
			mustContain(t, "confirmation", screen(m, 120, 40), tc.label, "Enter confirm")
			if strings.Count(strings.Join(f.Calls(), ","), tc.method) != 1 {
				t.Fatal("initial control was not core first")
			}
			m = key(m, "enter")
			if tc.key == "s" {
				if strings.Count(strings.Join(f.Calls(), ","), tc.method) != 1 || m.control == nil {
					t.Fatal("stop sent after only one Enter")
				}
				m = key(m, "enter")
			}
			if strings.Count(strings.Join(f.Calls(), ","), tc.method) != 2 || m.control != nil {
				t.Fatal("confirmed control must make exactly two matching calls")
			}
			mustContain(t, "requested", screen(m, 120, 40), "Requested; waiting for the runner")
		})
	}
	m, _ := t2Model(t, nil)
	m.w, m.h = 120, 40
	for i, want := range screenViews {
		m.Render()
		r := m.screenRegions()[i]
		m = send(m, tea.MouseClickMsg{X: r[0], Y: m.st.navY, Button: tea.MouseLeft})
		if m.view != want {
			t.Fatalf("bar click %d: %s", i, m.view)
		}
	}
	for _, view := range []string{"runs", "details", "cobit"} {
		m.view = view
		labels := ""
		for _, k := range m.keyItems() {
			labels += k.label + " "
		}
		meaning := "c cancel"
		if view == "runs" {
			meaning = "c changes"
		}
		mustContain(t, view+" c meaning", labels, meaning)
	}
}

type lostControlCore struct {
	Core
	calls int
}

func (c *lostControlCore) Control(string, string, string) (ControlReply, error) {
	c.calls++
	return ControlReply{}, &UncertainError{Err: fmt.Errorf("lost fixture reply")}
}
func TestRound2LostControlReply(t *testing.T) {
	m, _ := t2Model(t, nil)
	c := &lostControlCore{Core: m.core}
	m.core = c
	m.focus = 1
	m = key(m, "p")
	mustContain(t, "lost reply", screen(m, 120, 40), "reply was lost", "unknown whether this action was requested")
	m = key(m, "enter")
	if c.calls != 1 {
		t.Fatal("lost control was retried")
	}
}

// TERM-17.CONTRACT: every literal RPC method and every selected screen read
// must have been captured; adding a terminal method cannot silently bypass it.
func TestRound2ContractMethodCoverage(t *testing.T) {
	captured := map[string]bool{}
	for _, c := range coreContract(t) {
		captured[c.Method] = true
	}
	called := map[string]bool{"initialize": true, "install.get": true, "settings.get": true}
	for _, file := range []string{"rpc.go", "controls.go"} {
		tree, err := parser.ParseFile(token.NewFileSet(), file, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		ast.Inspect(tree, func(n ast.Node) bool {
			call, ok := n.(*ast.CallExpr)
			if !ok || len(call.Args) == 0 {
				return true
			}
			name := ""
			switch x := call.Fun.(type) {
			case *ast.Ident:
				name = x.Name
			case *ast.SelectorExpr:
				name = x.Sel.Name
			}
			if name == "call" || name == "callD" || name == "roundTrip" {
				if lit, ok := call.Args[0].(*ast.BasicLit); ok && lit.Kind == token.STRING {
					method, _ := strconv.Unquote(lit.Value)
					called[method] = true
				}
			}
			return true
		})
	}
	for _, method := range []string{"control.pause", "control.resume", "control.handoff", "control.stop", "unit.cancel"} {
		called[method] = true
	}
	for method := range called {
		if !captured[method] {
			t.Errorf("terminal method %s has no real-core capture", method)
		}
	}
	for method := range captured {
		if !called[method] {
			t.Errorf("capture %s is not registered as a terminal method", method)
		}
	}
}
func TestRound2EmptyListsStayKnown(t *testing.T) {
	m := contractModel(t, "populated", func(method string, r map[string]any) {
		switch method {
		case "units.list":
			r["units"] = []any{}
		case "changes.list":
			r["agents"] = []any{}
		}
	})
	m = t2Nav(m, 2)
	mustContain(t, "known empty Runs", screen(m, 120, 40), "0 active", "0 finished", "No runs reported")
	m.view = "changes"
	m = m.reload()
	mustContain(t, "known empty Changes", screen(m, 120, 40), "0 files, 0 agents")
	m = contractModel(t, "populated", func(method string, r map[string]any) {
		if method == "units.activity" {
			r["calls"] = []any{}
			r["tail"] = []any{}
		}
	})
	m = key(key(t2Nav(m, 2), "enter"), "enter")
	mustContain(t, "known empty calls", screen(m, 120, 40), "No tool calls recorded yet.")
}
