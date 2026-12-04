package main

import (
	"bufio"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// FakeCore speaks the shipped core's JSON-RPC contract, pinned by
// testdata/core-replies.json. Activity uses calls/tail; changes uses agents (format 2)
// with nested commits and a diff string. Proposed=false deliberately simulates
// an older server missing optional reads (it is not the shipped core).
// Existing fixture inputs retain optional S33c extensions (worktree id,
// touched/attribution/counts/usage); the contract test exercises core-only rows.
type FakeCore struct {
	Path     string
	Token    string
	Scope    string
	Proposed bool

	mu           sync.Mutex
	ln           net.Listener
	conns        []net.Conn
	calls        []string
	Units        []map[string]any
	State        map[string]any
	Decisions    []map[string]any
	Queries      []map[string]any
	Health       []map[string]any
	Activity     map[string][]map[string]any
	Output       map[string][]string
	Groups       []map[string]any
	ChangesReply map[string]any // a recorded changes.list reply, served as it is
	confirms     map[string]string
}

const fakeToken = "owner-token"

var fakeNow = time.Date(2026, 11, 21, 14, 12, 0, 0, time.Local)

func nowEpoch(back time.Duration) float64 { return float64(fakeNow.Add(-back).Unix()) }

func newFakeCore(t *testing.T) *FakeCore {
	t.Helper()
	dir, err := os.MkdirTemp("/tmp", "cc")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	f := &FakeCore{Path: filepath.Join(dir, "o.sock"), Token: fakeToken, Scope: "owner", Proposed: true,
		Activity: map[string][]map[string]any{}, Output: map[string][]string{}}
	f.seed()
	f.Start(t)
	t.Cleanup(f.Stop)
	return f
}

func unit(id, kind, state, title, role, model, effort string, back time.Duration, last string) map[string]any {
	u := map[string]any{"id": id, "kind": kind, "state": state, "title": title, "role": role, "started": nowEpoch(back), "last": last,
		"extra": map[string]any{}}
	if model != "" {
		u["extra"] = map[string]any{"model": model, "effort": effort}
	}
	return u
}

func (f *FakeCore) seed() {
	f.Units = []map[string]any{
		unit("U-0150", "native", "running", "Build console B1 (UI-1)", "builder", "Sonnet", "high", 6*time.Minute, "edited 3 files"),
		unit("U-0151", "child", "running", "Review RT-18j runner diff", "verifier", "Codex", "high", 11*time.Minute, "pytest 41/60"),
		unit("U-0152", "child", "waiting", "Verify history_conflict", "verifier", "Claude", "med", 90*time.Second, "reading RESULT file"),
		unit("U-0153", "command", "running", "CI watch 0.8.41", "system", "", "", 4*time.Minute, "7 of 9 checks"),
		unit("U-0090", "child", "done", "Earlier review", "verifier", "Codex", "high", 3*time.Hour, "finished"),
		unit("U-0091", "command", "failed", "Earlier command", "system", "", "", 2*time.Hour, "exit 1"),
	}
	f.Units[0]["result"] = "reviews/041-u-0150/RESULT-builder.txt"
	f.State = map[string]any{"phase": "build", "session": "s-0412", "ctx": 140000, "window": 250000, "now": "Reading RELEASE-NOTES-0.3.4.md",
		"usage": map[string]any{"input": 84000, "output": 6000, "cached": 51000,
			"windows": []any{map[string]any{"label": "Claude", "pct": "unknown"}, map[string]any{"label": "Codex", "pct": 22}}},
		"cost": 1.25, "handoff_replies": 34}
	f.Decisions = []map[string]any{{"id": "D-1", "text": "push version/0.4.0 and open a draft PR for CI?",
		"reason":      "pushing is visible to others, so the orchestrator waits for you.",
		"options":     []any{"Yes, push and open", "Not now"},
		"why":         map[string]any{"Yes, push and open": "CI runs on the branch and you can review the draft PR.", "Not now": "Nothing is pushed; the orchestrator keeps working locally."},
		"recommended": "Yes, push and open"}}
	f.Queries = []map[string]any{
		{"id": "Q-0001", "text": "Go with the console for v1, and start CoBit B1.", "asked_at": nowEpoch(10 * time.Minute), "source": "owner", "state": "answered",
			"reply": "Understood. Launching a builder for B1."},
		{"id": "Q-0002", "text": "How is CI?", "asked_at": nowEpoch(7 * time.Minute), "source": "owner", "state": "answered",
			"reply": "B1 is running. While it works I am reading the release notes."},
	}
	f.Activity["U-0150"] = []map[string]any{
		{"at": "14:09:10", "text": "read PLAN-0.4.0-terminal.md"}, {"at": "14:09:27", "text": "edited theme.go (+14 -3)"}, {"at": "14:09:44", "text": "ran go test ./... (41 passed)"}}
	f.Output["U-0150"] = []string{"ok  \tcocolo-terminal-proto\t0.412s", "go vet: no issues", "wrote cobit.go"}
	f.Groups = []map[string]any{
		{"unit_id": "orchestrator", "role": "orchestrator", "name": "Tūī", "files": []any{
			map[string]any{"path": "model.go", "kind": "edited", "ts": 1795269540.0},
			map[string]any{"path": "theme.go", "kind": "edited", "ts": 1795269420.0},
			map[string]any{"path": "cobit.go", "kind": "written", "ts": 1795269660.0}},
			"commands": 3, "outside": 0, "unreadable": 0, "more": 0},
		{"unit_id": "U-0150", "role": "builder", "name": "Kōtare builder", "files": []any{
			map[string]any{"path": "orch/orch_runner.py", "kind": "edited", "ts": 1795269120.0},
			map[string]any{"path": "orch/tests/test_runner.py", "kind": "added", "ts": 1795269300.0}},
			"commands": 0, "outside": 1, "unreadable": 0, "more": 0},
	}
}

func (f *FakeCore) Start(t *testing.T) {
	ln, err := net.Listen("unix", f.Path)
	if err != nil {
		t.Fatal(err)
	}
	f.mu.Lock()
	f.ln = ln
	f.mu.Unlock()
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			f.mu.Lock()
			f.conns = append(f.conns, c)
			f.mu.Unlock()
			go f.serve(c)
		}
	}()
}

func (f *FakeCore) Stop() {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.ln != nil {
		f.ln.Close()
		f.ln = nil
	}
	for _, c := range f.conns {
		c.Close()
	}
	f.conns = nil
	os.Remove(f.Path)
}

// Calls returns the method names served so far (TERM-17: reads go through the API only).
func (f *FakeCore) Calls() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]string{}, f.calls...)
}

func (f *FakeCore) ClearCalls() { f.mu.Lock(); f.calls = nil; f.mu.Unlock() }

func (f *FakeCore) Mutate(fn func(*FakeCore)) { f.mu.Lock(); defer f.mu.Unlock(); fn(f) }

type rpcErr struct {
	code string
	text string
}

var rpcNumber = map[string]int{"parse_error": -32700, "invalid_request": -32600, "method_not_found": -32601, "invalid_params": -32602, "internal_error": -32603}

func (f *FakeCore) serve(c net.Conn) {
	defer c.Close()
	sc := bufio.NewScanner(c)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	initialised, scope := false, ""
	for sc.Scan() {
		var req struct {
			ID     any            `json:"id"`
			Method string         `json:"method"`
			Params map[string]any `json:"params"`
		}
		reply := map[string]any{"jsonrpc": "2.0", "id": nil}
		if json.Unmarshal(sc.Bytes(), &req) != nil {
			reply["error"] = map[string]any{"code": -32700, "message": "the line is not valid JSON", "data": map[string]any{"code": "parse_error"}}
		} else {
			reply["id"] = req.ID
			f.mu.Lock()
			f.calls = append(f.calls, req.Method)
			res, e := f.handle(req.Method, req.Params, &initialised, &scope)
			f.mu.Unlock()
			if e != nil {
				num, ok := rpcNumber[e.code]
				if !ok {
					num = -32000
				}
				data := map[string]any{"code": e.code, "seq_at": 7}
				if e.code == "confirm_required" {
					data["confirm_id"] = res["confirm_id"]
					data["expires_in"] = res["expires_in"]
				}
				reply["error"] = map[string]any{"code": num, "message": e.text, "data": data}
			} else {
				res["seq_at"] = 7
				reply["result"] = res
			}
		}
		b, _ := json.Marshal(reply)
		c.Write(append(b, '\n'))
	}
}

var fakeScopes = map[string]int{"read": 0, "agent": 1, "confirm": 2, "owner": 3}

func (f *FakeCore) handle(method string, p map[string]any, init *bool, scope *string) (map[string]any, *rpcErr) {
	if method == "initialize" {
		proto, _ := p["protocol"].(string)
		if len(proto) < 2 || proto[:2] != "1." {
			return nil, &rpcErr{"version_mismatch", "this core speaks protocol 1.0"}
		}
		tok, _ := p["token"].(string)
		if tok != f.Token {
			return nil, &rpcErr{"unauthorized", "the token is not valid"}
		}
		*init, *scope = true, f.Scope
		return map[string]any{"protocol": "1.0", "features": []any{"events", "resume", "talk", "controls"}, "scope": f.Scope}, nil
	}
	if !*init {
		return nil, &rpcErr{"not_initialized", "call initialize first"}
	}
	need := func(level string) *rpcErr {
		if fakeScopes[*scope] < fakeScopes[level] {
			return &rpcErr{"forbidden", "this token may not call " + method}
		}
		return nil
	}
	get := func(k string) string { s, _ := p[k].(string); return s }
	state := func(k string) any {
		if v, ok := f.State[k]; ok {
			return v
		}
		return "unknown"
	}
	switch method {
	case "routing.get":
		return map[string]any{"routing": "unknown"}, nil
	case "routing.set":
		if e := need("owner"); e != nil {
			return nil, e
		}
		if get("confirm_id") == "" {
			if f.confirms == nil {
				f.confirms = map[string]string{}
			}
			f.confirms["routing"] = "routing-confirm"
			return map[string]any{"confirm_id": "routing-confirm", "expires_in": 60}, &rpcErr{"confirm_required", "repeat with confirmation"}
		}
		if f.confirms["routing"] != get("confirm_id") {
			return nil, &rpcErr{"confirm_invalid", "confirmation did not match"}
		}
		delete(f.confirms, "routing")
		return map[string]any{"outcome": "saved", "op_id": "fake-op"}, nil
	case "state.get":
		st := map[string]any{}
		for k, v := range f.State {
			st[k] = v
		}
		for _, k := range []string{"phase", "session", "ctx", "window", "now", "handoff_replies"} {
			if _, ok := st[k]; !ok {
				st[k] = "unknown"
			}
		}
		return map[string]any{"state": st}, nil
	case "runs.list":
		if r := asMap(f.State["runs_reply"]); r != nil {
			out := map[string]any{}
			for k, v := range r {
				out[k] = v
			}
			return out, nil
		}
		return nil, &rpcErr{"method_not_found", "unknown method"}
	case "usage.get":
		if r := asMap(f.State["usage_reply"]); r != nil {
			out := map[string]any{}
			for k, v := range r {
				out[k] = v
			}
			return out, nil
		}
		return map[string]any{"usage": state("usage")}, nil
	case "units.list":
		if v, ok := f.State["units"]; ok && v == "unknown" {
			return map[string]any{"units": "unknown"}, nil
		}
		return map[string]any{"units": nonNilRows(f.Units)}, nil
	case "units.get":
		for _, u := range f.Units {
			if u["id"] == get("id") {
				return map[string]any{"unit": u}, nil
			}
		}
		return nil, &rpcErr{"not_found", "no such unit"}
	case "decisions.list":
		return map[string]any{"decisions": nonNilRows(f.Decisions)}, nil
	case "queries.list":
		return map[string]any{"queries": nonNilRows(f.Queries)}, nil
	case "health.get":
		if p["include_capacity"] == true {
			if r := asMap(f.State["capacity_reply"]); r != nil {
				out := map[string]any{}
				for k, v := range r {
					out[k] = v
				}
				return out, nil
			}
		}
		return map[string]any{"findings": nonNilRows(f.Health)}, nil
	case "decision.answer":
		if e := need("owner"); e != nil {
			return nil, e
		}
		for _, d := range f.Decisions {
			if d["id"] != get("id") {
				continue
			}
			if _, done := d["answer"]; done {
				return nil, &rpcErr{"conflict", "the decision is already answered"}
			}
			ok := false
			for _, o := range d["options"].([]any) {
				ok = ok || o == get("choice")
			}
			if !ok {
				return nil, &rpcErr{"invalid_params", "choice is not one of the options"}
			}
			d["answer"] = get("choice")
			return map[string]any{"outcome": "answered", "op_id": "fake-op"}, nil
		}
		return nil, &rpcErr{"not_found", "no such decision"}
	case "control.pause", "control.resume", "control.handoff", "control.stop", "unit.cancel":
		level := "confirm"
		if method == "control.stop" {
			level = "owner"
		}
		if e := need(level); e != nil {
			return nil, e
		}
		key := method + ":" + get("id")
		if f.confirms == nil {
			f.confirms = map[string]string{}
		}
		if get("confirm_id") == "" {
			f.confirms[key] = "confirm:" + key
			return map[string]any{"confirm_id": f.confirms[key], "expires_in": 60}, &rpcErr{"confirm_required", "repeat with confirmation"}
		}
		if f.confirms[key] != get("confirm_id") {
			return nil, &rpcErr{"confirm_invalid", "confirmation did not match"}
		}
		delete(f.confirms, key)
		outcome := strings.TrimPrefix(method, "control.")
		if method == "unit.cancel" {
			outcome = "cancel"
		}
		return map[string]any{"command_id": "CMD-test", "state": "requested", "outcome": outcome + "_requested", "op_id": "fake-op"}, nil
	case "query.ask":
		if get("text") == "" {
			return nil, &rpcErr{"invalid_params", "text is required"}
		}
		if get("mode") == "forward" {
			if e := need("confirm"); e != nil {
				return nil, e
			}
		}
		id := "Q-" + string(rune('0'+len(f.Queries)+1))
		f.Queries = append(f.Queries, map[string]any{"id": id, "text": get("text"), "asked_at": nowEpoch(0), "source": "owner", "state": "queued"})
		return map[string]any{"answered_by": "queued", "query_id": id, "tokens_used": 0, "as_of": nowEpoch(0), "op_id": "fake-op"}, nil
	}
	if !f.Proposed {
		return nil, &rpcErr{"method_not_found", "unknown method"}
	}
	switch method {
	case "clients.get":
		if reply, ok := f.State["clients_reply"].(map[string]any); ok {
			copy := map[string]any{}
			for key, value := range reply {
				copy[key] = value
			}
			return copy, nil
		}
		return nil, &rpcErr{"method_not_found", "unknown method"}
	case "install.get", "settings.get":
		if method == "settings.get" {
			if reply, ok := f.State["settings_reply"].(map[string]any); ok {
				result := map[string]any{}
				for key, value := range reply {
					result[key] = value
				}
				return result, nil
			}
		}
		key := "install"
		if method == "settings.get" {
			key = "settings"
		}
		if lines, ok := f.State[key]; ok {
			return map[string]any{"lines": lines}, nil
		}
		return nil, &rpcErr{"method_not_found", "unknown method"}
	case "units.activity":
		id := get("id")
		var calls, tail any = "unknown", "unknown"
		if rows := f.Activity[id]; f.State["activity"] != "unknown" {
			shaped := []map[string]any{}
			for _, row := range rows {
				ts := row["ts"]
				if ts == nil {
					ts = fakeActivityTime(str(row["at"]))
				}
				shaped = append(shaped, map[string]any{"ts": ts, "kind": "tool", "text": row["text"]})
			}
			calls = shaped
		}
		if rows := f.Output[id]; f.State["activity"] != "unknown" {
			shaped := []map[string]any{}
			for _, text := range rows {
				shaped = append(shaped, map[string]any{"ts": nowEpoch(0), "kind": "output", "text": text})
			}
			tail = shaped
		}
		return map[string]any{"id": id, "as_of": nowEpoch(0), "calls": calls, "tail": tail}, nil
	case "changes.list":
		if f.ChangesReply != nil {
			return f.ChangesReply, nil
		}
		if v, ok := f.State["changes"]; ok && v == "unknown" {
			return map[string]any{"agents": "unknown", "note": diffUnavailable}, nil
		}
		agents := []map[string]any{}
		for _, g := range f.Groups {
			agents = append(agents, g)
		}
		return map[string]any{"agents": agents, "note": diffUnavailable, "as_of": nowEpoch(0),
			"dropped_agents": map[string]any{"count": 0, "files": 0, "commands": 0, "outside": 0, "unreadable": 0}}, nil
	case "changes.diff":
		// decision 697: the core's diff is off; the screen never asks (tests assert the call is absent)
		return map[string]any{"path": get("path"), "diff": "unknown", "truncated": false, "reason": diffUnavailable}, nil
	}
	return nil, &rpcErr{"method_not_found", "unknown method"}
}

// ---- model helpers shared by the tests ----

// liveModel dials the fake core and loads it once (as the terminal does at start).
func liveModel(t *testing.T, f *FakeCore, noColor bool) Model {
	t.Helper()
	c, err := DialCore(f.Path, f.Token)
	if err != nil {
		t.Fatalf("dial: %v", err)
	}
	t.Cleanup(func() { c.Close() })
	m := NewModel(noColor)
	m.core = c
	m.now = func() time.Time { return fakeNow }
	return m.reload()
}

// seeded is the model the prototype tests used (NewModel with its fake data), now loaded from a fake core.
func seeded(t *testing.T, noColor bool) Model { return liveModel(t, newFakeCore(t), noColor) }

func nonNilRows(rows []map[string]any) []map[string]any {
	if rows == nil {
		return []map[string]any{}
	}
	return rows
}
func fakeActivityTime(at string) float64 {
	layout := "15:04:05"
	if len(at) == 5 {
		layout = "15:04"
	}
	parsed, err := time.ParseInLocation(layout, at, fakeNow.Location())
	if err != nil {
		return nowEpoch(0)
	}
	return float64(time.Date(fakeNow.Year(), fakeNow.Month(), fakeNow.Day(), parsed.Hour(), parsed.Minute(), parsed.Second(), 0, fakeNow.Location()).Unix())
}

const diffUnavailable = "Line-by-line changes are not available yet in this version."
