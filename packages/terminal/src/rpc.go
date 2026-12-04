package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode"
	"unicode/utf8"
)

// RPCClient talks to the core API: JSON-RPC 2.0, one JSON object per line, over the core's unix socket.
// It performs the initialize handshake first, reconnects once when the core was restarted, and is safe
// for use from the UI loop and the poll command at the same time. Every whole operation (waiting for
// the connection, dialling, the handshake and every call of a snapshot) shares ONE deadline.
type RPCClient struct {
	socket, token, protocol string
	timeout                 time.Duration

	sem  chan struct{} // one operation at a time; waiting for it counts against the deadline
	cm   sync.Mutex    // guards conn, rd, closed (short holds only)
	conn net.Conn
	rd   *bufio.Reader
	next int

	closed bool // set by Close: a stale poll must not reconnect a client we left
}

const protocolVersion = "1.0"

// opTimeout bounds one whole core operation.
var opTimeout = 3 * time.Second

var errTooSlow = fmt.Errorf("the core took too long to answer (timeout)")

// DialCore connects, handshakes and returns a client; the error is a *CoreError or a transport error.
func DialCore(socket, token string) (*RPCClient, error) {
	return dialWithProtocol(socket, token, protocolVersion)
}

func newClient(socket, token, protocol string) *RPCClient {
	return &RPCClient{socket: socket, token: token, protocol: protocol, timeout: opTimeout, sem: make(chan struct{}, 1)}
}

func dialWithProtocol(socket, token, protocol string) (*RPCClient, error) {
	c := newClient(socket, token, protocol)
	dl, done, err := c.begin()
	if err != nil {
		return nil, err
	}
	defer done()
	if err := c.connect(dl); err != nil {
		return nil, err
	}
	return c, nil
}

// begin starts one operation: it waits for the connection to be free and returns the operation's
// single deadline, which started counting before the wait.
func (c *RPCClient) begin() (time.Time, func(), error) {
	dl := time.Now().Add(c.timeout)
	t := time.NewTimer(time.Until(dl))
	defer t.Stop()
	select {
	case c.sem <- struct{}{}:
		return dl, func() { <-c.sem }, nil
	case <-t.C:
		return dl, nil, errTooSlow
	}
}

func (c *RPCClient) isClosed() bool { c.cm.Lock(); defer c.cm.Unlock(); return c.closed }

func (c *RPCClient) connect(dl time.Time) error {
	if c.isClosed() {
		return fmt.Errorf("the connection was closed")
	}
	// the token is only ever sent over a connection to a socket we trust: every folder on the way
	// is checked, the connection is made to the resolved path, and the peer on the connected
	// descriptor is checked before the token leaves.
	real, err := trustedSocketPath(c.socket, os.Getuid())
	if err != nil {
		return err
	}
	if !time.Now().Before(dl) {
		return errTooSlow
	}
	conn, err := (&net.Dialer{Deadline: dl}).Dial("unix", real)
	if err != nil {
		return err
	}
	if uid, err := peerUID(conn); err != nil || uid != os.Getuid() {
		conn.Close()
		return fmt.Errorf("the core socket is served by another user, so the token was not sent")
	}
	c.cm.Lock()
	if c.closed {
		c.cm.Unlock()
		conn.Close()
		return fmt.Errorf("the connection was closed")
	}
	c.conn, c.rd = conn, bufio.NewReaderSize(conn, 1<<20)
	c.cm.Unlock()
	if _, _, err := c.roundTrip(dl, "initialize", map[string]any{"protocol": c.protocol, "token": c.token}); err != nil {
		c.drop()
		return err
	}
	return nil
}

func (c *RPCClient) drop() {
	c.cm.Lock()
	defer c.cm.Unlock()
	if c.conn != nil {
		c.conn.Close()
	}
	c.conn, c.rd = nil, nil
}

func (c *RPCClient) Close() error {
	c.cm.Lock()
	defer c.cm.Unlock()
	c.closed = true
	if c.conn != nil {
		c.conn.Close() // unblocks a read in flight
	}
	c.conn, c.rd = nil, nil
	return nil
}

// roundTrip sends one request and reads its reply before dl; the caller holds the operation.
// sent says the request may have reached the core.
func (c *RPCClient) roundTrip(dl time.Time, method string, params map[string]any) (res map[string]any, sent bool, err error) {
	c.cm.Lock()
	conn, rd := c.conn, c.rd
	c.cm.Unlock()
	if conn == nil {
		return nil, false, fmt.Errorf("not connected")
	}
	c.next++
	req, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": c.next, "method": method, "params": params})
	if err := conn.SetDeadline(dl); err != nil {
		return nil, false, err
	}
	if _, err := conn.Write(append(req, '\n')); err != nil {
		return nil, true, err
	}
	line, err := readFrame(rd)
	if err != nil {
		return nil, true, err
	}
	var rep struct {
		ID      any            `json:"id"`
		JSONRPC string         `json:"jsonrpc"`
		Result  map[string]any `json:"result"`
		Error   *struct {
			Message string         `json:"message"`
			Data    map[string]any `json:"data"`
		} `json:"error"`
	}
	if err := json.Unmarshal(line, &rep); err != nil {
		return nil, true, fmt.Errorf("the core sent something unreadable")
	}
	if id, ok := rep.ID.(float64); rep.JSONRPC != "2.0" || !ok || id != float64(c.next) {
		return nil, true, fmt.Errorf("the core sent an answer that does not match the request")
	}
	if rep.Error != nil {
		code, _ := rep.Error.Data["code"].(string)
		return rep.Error.Data, true, &CoreError{Code: code, Text: strings.ReplaceAll(rep.Error.Message, c.token, "[token]")}
	}
	return rep.Result, true, nil
}

// call runs one method as one whole operation.
func (c *RPCClient) call(method string, params map[string]any) (map[string]any, error) {
	dl, done, err := c.begin()
	if err != nil {
		return nil, err
	}
	defer done()
	return c.callD(dl, method, params)
}

// callD runs one method inside an operation, reconnecting once if the connection died (a restarted
// core). Everything shares the operation's deadline dl.
func (c *RPCClient) callD(dl time.Time, method string, params map[string]any) (map[string]any, error) {
	if params == nil {
		params = map[string]any{}
	}
	for attempt := 0; ; attempt++ {
		if !time.Now().Before(dl) {
			return nil, errTooSlow
		}
		c.cm.Lock()
		have := c.conn != nil
		c.cm.Unlock()
		if !have {
			if err := c.connect(dl); err != nil {
				return nil, err
			}
		}
		res, sent, err := c.roundTrip(dl, method, params)
		_, isCore := err.(*CoreError)
		if err == nil || isCore {
			return res, err
		}
		c.drop()
		// only reads are retried: a lost reply to a write may mean it was applied
		if !idempotent(method) {
			if sent {
				return nil, &UncertainError{Err: err}
			}
			return nil, err
		}
		if attempt == 1 {
			return nil, err
		}
	}
}

// ---- Core ----

func (c *RPCClient) AnswerDecision(id, choice string) error {
	_, err := c.call("decision.answer", map[string]any{"id": id, "choice": choice})
	return err
}

func (c *RPCClient) Ask(text string) error {
	_, err := c.call("query.ask", map[string]any{"text": text, "mode": "forward"})
	return err
}

func (c *RPCClient) Snapshot(o SnapOpts) (Snapshot, error) {
	var s Snapshot
	until, done, err := c.begin()
	if err != nil {
		return s, err
	}
	defer done()
	call := func(m string, p map[string]any) (map[string]any, error) { return c.callD(until, m, p) }
	st, err := call("state.get", nil)
	if err != nil {
		return s, err
	}
	state := asMap(st["state"])
	s.State = parseState(state)
	if us, err := call("usage.get", nil); err == nil {
		s.State = mergeUsage(s.State, us["usage"])
		s.UsageReport = parseUsageReport(asMap(asMap(us["usage"])["extra"]))
		if us["usage"] == "unknown" {
			s.UsageReport = &UsageReport{Unavailable: true}
		}
		if s.UsageReport != nil {
			s.UsageReport.Projection = parseProjection(us)
		}
	} else if !isMissing(err) {
		return s, err
	}
	ul, err := call("units.list", nil)
	if err != nil {
		return s, err
	}
	_, knownUnits := ul["units"].([]any)
	s.UnitsUnknown = !knownUnits
	for _, r := range asList(ul["units"]) {
		u := parseUnit(asMap(r))
		switch u.State {
		case "done", "failed", "cancelled":
			s.Finished++
			s.Completed = append(s.Completed, u)
		default:
			s.Units = append(s.Units, u)
		}
	}
	dl, err := call("decisions.list", nil)
	if err != nil {
		return s, err
	}
	s.GoalQuestions = parseGoalQuestions(asList(dl["decisions"]))
	for _, r := range asList(dl["decisions"]) {
		if d := asMap(r); d["answer"] == nil {
			s.Decision = parseDecision(d)
			break
		}
	}
	ql, err := call("queries.list", nil)
	if err != nil {
		return s, err
	}
	s.Convo = parseConvo(asList(ql["queries"]))
	healthParams := map[string]any{}
	if o.Screen == "usage" || o.Screen == "settings" {
		healthParams["include_capacity"] = true
	}
	if h, err := call("health.get", healthParams); err == nil {
		if _, exists := h["capacity"]; exists && (o.Screen == "usage" || o.Screen == "settings") {
			s.Capacity = parseCapacity(h)
		}
		if _, known := h["findings"].([]any); !known {
			s.Health = append(s.Health, Finding{"health_unknown", "Health: unknown — the core did not provide readable findings."})
		}
		for _, r := range asList(h["findings"]) {
			f := asMap(r)
			s.Health = append(s.Health, Finding{str(f["code"]), str(f["text"])})
		}
	} else {
		s.Health = append(s.Health, Finding{"health_unknown", "Health: unknown — " + plainReason(err)})
		if o.Screen == "usage" || o.Screen == "settings" {
			s.Capacity = &CapacityInfo{}
		}
	}
	if o.Screen == "runs" {
		s.RunCounts = &ReportCounts{}
		r, err := call("runs.list", nil)
		if isMissing(err) {
			s.RunCounts = nil
		}
		if err == nil {
			s.RunCounts = parseReportCounts(r)
		}
	}
	if o.DetailID != "" {
		s.Detail = &UnitDetail{ID: o.DetailID}
		res, err := call("units.activity", map[string]any{"id": o.DetailID})
		switch {
		case err == nil:
			s.Detail.Available = true
			_, callsKnown := res["calls"].([]any)
			_, tailKnown := res["tail"].([]any)
			s.Detail.CallsUnknown, s.Detail.TailUnknown = !callsKnown, !tailKnown
			for _, a := range asList(res["calls"]) {
				m := asMap(a)
				s.Detail.Activity = append(s.Detail.Activity, ActLine{activityClock(m["ts"]), str(m["text"])})
			}
			for _, row := range asList(res["tail"]) {
				s.Detail.Output = append(s.Detail.Output, str(asMap(row)["text"]))
			}
		case isMissing(err):
		default:
			return s, err
		}
	}
	if o.Changes {
		s.Changes = &Changes{}
		res, err := call("changes.list", nil)
		switch {
		case err == nil:
			s.Changes.Available = true
			s.Changes.Note = str(res["note"])
			s.Changes.Incomplete = res["incomplete"] == true
			list, known := res["agents"].([]any)
			s.Changes.Unknown = !known
			for _, g := range list {
				gm := asMap(g)
				grp := ChangeGroup{ID: str(gm["unit_id"]), Role: str(gm["role"]), Name: str(gm["name"]),
					Commands: int(num(gm["commands"], -1)), Outside: int(num(gm["outside"], -1)),
					Unreadable: int(num(gm["unreadable"], -1)), More: int(num(gm["more"], -1))}
				for _, f := range asList(gm["files"]) {
					fm := asMap(f)
					if !validChangePath(str(fm["path"])) { // CH-6: dropped, never repaired into another path
						s.Changes.Incomplete = true
						continue
					}
					when := ""
					if ts := num(fm["ts"], -1); ts >= 0 {
						when = time.Unix(int64(ts), 0).Format("15:04")
					}
					grp.Files = append(grp.Files, ChangeFile{Path: str(fm["path"]), Kind: str(fm["kind"]), When: when})
				}
				s.Changes.Groups = append(s.Changes.Groups, grp)
			}
			dm := asMap(res["dropped_agents"])
			s.Changes.Dropped = DroppedAgents{int(num(dm["count"], -1)), int(num(dm["files"], -1)), int(num(dm["commands"], -1)), int(num(dm["outside"], -1)), int(num(dm["unreadable"], -1))}
		case isMissing(err):
		default:
			return s, err
		}
	}
	if o.Screen == "install" || o.Screen == "settings" {
		info := &ScreenInfo{}
		res, err := call(o.Screen+".get", nil)
		if err == nil {
			info.Available = true
			info.Lines = strList(res["lines"])
			if o.Screen == "install" {
				info.Install = parseInstallStatus(res)
			} else {
				info.Policy = parseCoreSettings(res["settings"])
			}
		} else if !isMissing(err) {
			return s, err
		}
		if o.Screen == "install" {
			clients, clientErr := call("clients.get", nil)
			if clientErr != nil && !isMissing(clientErr) {
				info.Clients = []string{"Clients: unknown · " + plainReason(clientErr)}
			} else if clientErr == nil {
				info.Clients = clientCheckLines(clients)
			}
			s.Install = info
		} else {
			s.Settings = info
		}
	}
	if o.Screen == "settings" {
		res, err := call("routing.get", nil)
		if err != nil {
			s.RoutingReason = "Saved routing is unknown: " + plainReason(err) + ". It is unchanged."
		} else {
			if value, ok := res["routing"].(string); !ok || value != "unknown" {
				s.RoutingRaw = res["routing"]
				if s.RoutingRaw == nil {
					s.RoutingReason = "The core did not report its saved routing. It is unchanged."
				}
			}
			s.Routing = parseRouting(res)
		}
	}

	if includes([]string{"goal", "goal_step", "decisions"}, o.Screen) {
		readGoalSnapshot(call, o, &s)
	}
	return s, nil
}

// ---- parsing: a missing or "unknown" value stays unknown (-1 or ""), never a guess ----

func activityClock(v any) string {
	if ts, ok := v.(float64); ok {
		return time.Unix(int64(ts), 0).Format("15:04:05")
	}
	return "unknown"
}

func asMap(v any) map[string]any { m, _ := v.(map[string]any); return m }
func asList(v any) []any         { l, _ := v.([]any); return l }
func str(v any) string           { s, _ := v.(string); return s }

func num(v any, unknown int) float64 {
	if f, ok := v.(float64); ok {
		return f
	}
	return float64(unknown)
}

func strList(v any) []string {
	var out []string
	for _, x := range asList(v) {
		out = append(out, str(x))
	}
	return out
}

func parseState(m map[string]any) State {
	s := State{Ctx: int(num(m["ctx"], -1)), Window: int(num(m["window"], -1)), HandoffReplies: int(num(m["handoff_replies"], -1)),
		Input: -1, Output: -1, Cached: -1, Phase: str(m["phase"]), Session: str(m["session"]), Now: str(m["now"])}
	if s.Session == "unknown" {
		s.Session = ""
	}
	return s
}

func mergeUsage(s State, v any) State {
	u := asMap(v)
	if u == nil {
		return s
	}
	s.Input, s.Output, s.Cached = int(num(u["input"], -1)), int(num(u["output"], -1)), int(num(u["cached"], -1))
	for _, w := range asList(u["windows"]) {
		wm := asMap(w)
		s.Windows = append(s.Windows, UsageWindow{str(wm["label"]), int(num(wm["pct"], -1))})
	}
	return s
}

func parseUnit(m map[string]any) Unit {
	x := asMap(m["extra"])
	u := Unit{ID: str(m["id"]), Kind: str(m["kind"]), State: str(m["state"]), Title: str(m["title"]), Role: str(m["role"]),
		Model: str(x["model"]), Effort: str(x["effort"]), Last: str(m["last"]), Result: str(m["result"])}
	u.Reqs = strList(x["reqs"])
	u.Parent, u.Session, u.Verdict = str(x["parent"]), str(x["session"]), str(x["verdict"])
	if usage := asMap(m["usage"]); usage != nil {
		u.Usage = &RunUsage{Input: int(num(usage["input"], -1)), Output: int(num(usage["output"], -1)), Cached: int(num(usage["cached"], -1))}
	}
	if f, ok := m["started"].(float64); ok && f > 0 {
		u.Started = time.Unix(int64(f), 0)
	}
	return u
}

func parseDecision(m map[string]any) *Decision {
	d := &Decision{ID: str(m["id"]), Text: str(m["text"]), Reason: str(m["reason"])}
	if d.Text == "" {
		d.Text = str(m["question"])
	}
	why, rec := asMap(m["why"]), str(m["recommended"])
	for _, o := range asList(m["options"]) {
		t := str(o)
		d.Options = append(d.Options, Option{Text: t, Why: str(why[t]), Recommended: t == rec})
	}
	return d
}

func parseConvo(qs []any) []Line {
	type q struct {
		at   float64
		l    Line
		repl string
	}
	var rows []q
	for _, r := range qs {
		m := asMap(r)
		at := num(m["asked_at"], 0)
		rows = append(rows, q{at, Line{"you", clockOf(time.Unix(int64(at), 0)), str(m["text"])}, str(m["reply"])})
	}
	sort.SliceStable(rows, func(i, j int) bool { return rows[i].at < rows[j].at })
	var out []Line
	for _, r := range rows {
		out = append(out, r.l)
		if strings.TrimSpace(r.repl) != "" {
			out = append(out, Line{"orch", r.l.At, r.repl})
		}
	}
	return out
}

// maxFrame bounds one reply line.
const maxFrame = 1 << 20

func readFrame(r *bufio.Reader) ([]byte, error) {
	var out []byte
	for {
		chunk, err := r.ReadSlice('\n')
		out = append(out, chunk...)
		if len(out) > maxFrame {
			return nil, fmt.Errorf("the core sent a reply that is too large")
		}
		if err == nil {
			return out, nil
		}
		if err != bufio.ErrBufferFull {
			if err == io.EOF && len(out) > 0 {
				return nil, io.ErrUnexpectedEOF
			}
			return nil, err
		}
	}
}

func idempotent(method string) bool {
	switch method {
	case "query.ask", "decision.answer", "unit.cancel", "control.pause", "control.resume", "control.handoff", "control.stop",
		"goal.create", "goal.import", "goal.approve", "goal.update", "goal.pause", "goal.resume", "goal.stop":
		return false
	}
	return true
}

// peerUID is replaceable so tests can present a foreign peer.
var peerUID = peerUIDOf

// maxSocketPath is below the unix socket path limit of every platform we run on.
const maxSocketPath = 100

// validateSocket refuses a socket the token must not be sent to (see trustedSocketPath).
func validateSocket(path string, uid int) error { _, err := trustedSocketPath(path, uid); return err }

// trustedSocketPath checks the whole way to the socket and returns the resolved path to dial: the
// path is short enough, the socket is a socket owned by uid that others cannot write to, no part
// of the given path is a link owned by someone else, and every real folder above it is owned by
// uid or root and cannot be changed by group or others (a sticky shared folder like /tmp is fine
// because only the owner can replace what is inside). Reasons are plain and never hold the token.
func trustedSocketPath(path string, uid int) (string, error) {
	if len(path) > maxSocketPath {
		return "", fmt.Errorf("the core socket path is too long for a unix socket, so the token was not sent")
	}
	owner := func(st os.FileInfo) (int, bool) {
		sys, ok := st.Sys().(*syscall.Stat_t)
		if !ok {
			return 0, false
		}
		return int(sys.Uid), true
	}
	st, err := os.Lstat(path)
	if err != nil {
		return "", err
	}
	switch {
	case st.Mode()&os.ModeSymlink != 0:
		return "", fmt.Errorf("the core socket is a symbolic link, so the token was not sent")
	case st.Mode()&os.ModeSocket == 0:
		return "", fmt.Errorf("the core socket path is not a socket, so the token was not sent")
	}
	if u, ok := owner(st); ok && u != uid {
		return "", fmt.Errorf("the core socket belongs to another user, so the token was not sent")
	}
	if st.Mode().Perm()&0o022 != 0 {
		return "", fmt.Errorf("the core socket can be changed by other users, so the token was not sent")
	}
	// every part of the path as given: a link must belong to us or to root
	for p := filepath.Dir(path); p != "/" && p != "." && p != filepath.Dir(p); p = filepath.Dir(p) {
		ls, err := os.Lstat(p)
		if err != nil {
			return "", err
		}
		if ls.Mode()&os.ModeSymlink != 0 {
			if u, ok := owner(ls); ok && u != uid && u != 0 {
				return "", fmt.Errorf("a folder on the way to the core socket is a link owned by another user, so the token was not sent")
			}
		}
	}
	real, err := filepath.EvalSymlinks(path)
	if err != nil {
		return "", err
	}
	if len(real) > maxSocketPath {
		return "", fmt.Errorf("the core socket path is too long for a unix socket, so the token was not sent")
	}
	for i, dir := 0, filepath.Dir(real); ; i, dir = i+1, filepath.Dir(dir) {
		ds, err := os.Lstat(dir)
		if err != nil {
			return "", err
		}
		u, ok := owner(ds)
		if ok && u != uid && u != 0 {
			return "", fmt.Errorf("a folder holding the core socket belongs to another user, so the token was not sent")
		}
		writable := ds.Mode().Perm()&0o022 != 0
		if writable && !(i > 0 && ds.Mode()&os.ModeSticky != 0) {
			return "", fmt.Errorf("a folder holding the core socket can be changed by other users, so the token was not sent")
		}
		if dir == "/" || dir == filepath.Dir(dir) {
			break
		}
	}
	return real, nil
}

func (c *RPCClient) RoutingSet(r Routing, confirm string) (ControlReply, error) {
	p := map[string]any{"profile": r.Profile, "providers": r.Providers, "rows": r.Rows}
	if confirm != "" {
		p["confirm_id"] = confirm
	}
	res, err := c.call("routing.set", p)
	if ce, ok := err.(*CoreError); ok && ce.Code == "confirm_required" {
		id := str(res["confirm_id"])
		if id == "" {
			return ControlReply{}, fmt.Errorf("the core did not supply a confirmation")
		}
		return ControlReply{ConfirmID: id}, nil
	}
	if err != nil {
		return ControlReply{}, err
	}
	if str(res["outcome"]) != "saved" {
		return ControlReply{}, fmt.Errorf("the core did not confirm that routing was saved")
	}
	return ControlReply{}, nil
}

// validChangePath is the CH-6 path rule, string only: non-empty, valid UTF-8, at most 1024 bytes, no character in the
// Unicode categories Cc, Cf, Cs, Zl or Zp, no "~" start, no ".." part and not absolute.
func validChangePath(p string) bool {
	if p == "" || len(p) > 1024 || !utf8.ValidString(p) || strings.HasPrefix(p, "~") || strings.HasPrefix(p, "/") {
		return false
	}
	for _, r := range p {
		if unicode.Is(unicode.Cc, r) || unicode.Is(unicode.Cf, r) || unicode.Is(unicode.Cs, r) || unicode.Is(unicode.Zl, r) || unicode.Is(unicode.Zp, r) {
			return false
		}
	}
	for _, part := range strings.Split(p, "/") {
		if part == ".." {
			return false
		}
	}
	return true
}

// cleanLabel is for names and words shown next to files (never a path): controls and invisible format characters go.
func cleanLabel(s string) string {
	return strings.Map(func(r rune) rune {
		if unicode.Is(unicode.Cc, r) || unicode.Is(unicode.Cf, r) || unicode.Is(unicode.Cs, r) || unicode.Is(unicode.Zl, r) || unicode.Is(unicode.Zp, r) {
			return -1
		}
		return r
	}, s)
}
