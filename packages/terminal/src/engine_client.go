package main

// ONE-EXE U3a: the engine client (ONE-2, ONE-7a, ONE-8, ONE-9, ONE-10, ONE-11, ONE-17).
//
// The terminal starts ONE long-lived Python engine per window (`/bin/bash <folder>/setup.sh --engine`) and talks to it over
// two pipes: descriptor 3 (the engine's requests in) and descriptor 4 (its replies and notifications out). Descriptors 0-2
// stay the real terminal. Protocol: JSON-RPC 2.0, one object per line
// (working note not published; see the CoCoLo decisions history).
// Recorded sample: testdata/engine-fixture.jsonl. This file is transport only: one reader goroutine that continuously
// dispatches by id (replies) and by method (the engine's requests and notifications), one writer goroutine behind a bounded
// queue (64 messages, a write stalled over 10 s = the engine is lost), explicit states, one mutating run at a time, mutating
// requests never retried, question ids single use. The only place that names python or setup.sh is engineCommand (ONE-17).

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	enginePortProtocol = 1
	engineQueueLimit   = 64
	engineLineCap      = 4 << 20 // the engine's own lines (a plan view) stay well under this
)

// Deadlines (variables only so tests can shorten them).
var (
	engineInitTimeout = 10 * time.Second
	engineWriteStall  = 10 * time.Second
)

// engineCommand is the ONLY place that builds the engine's command (ONE-17). The two pipes become descriptors 3 and 4.
func engineCommand(folder string, req, rep *os.File) *exec.Cmd {
	c := exec.Command("/bin/bash", folder+"/setup.sh", "--engine")
	c.Stdin, c.Stdout, c.Stderr = os.Stdin, os.Stdout, os.Stderr
	c.ExtraFiles = []*os.File{req, rep} // fd 3 = requests in (engine reads), fd 4 = replies out (engine writes)
	c.Env = envWithoutToken()
	return c
}

// legacyWizardCommand builds the command of the owner-run wizard (--setup-script with its reviewed arguments) when no engine is wired.
// It lives here so that this file alone names bash (ONE-17); the arguments begin with the wizard's full path.
func legacyWizardCommand(args []string) *exec.Cmd {
	c := exec.Command("/bin/bash", args...)
	c.Stdin, c.Stdout, c.Stderr = os.Stdin, os.Stdout, os.Stderr
	c.Env = envWithoutToken()
	return c
}

// engineScriptPresent says whether the folder has the engine's launcher; it is here so that this file alone names setup.sh.
func engineScriptPresent(folder string) bool {
	fi, err := os.Stat(filepath.Join(folder, "setup.sh"))
	return err == nil && !fi.IsDir()
}

type engineState int

const (
	engStarting engineState = iota
	engReady
	engRunning
	engHandover
	engClosed
	engLost
)

// EngineEvent is what the reader hands to the UI, in order. Kind: "request" (the engine asks; answer once with Answer),
// "notify", "done" (the run's final reply), "exit" (the engine is gone: Err says how).
type EngineEvent struct {
	Kind   string
	Method string
	QID    string
	Params map[string]any
	Result *RunResult
	Err    error
	size   int // the wire bytes this event holds in the spool
}

// RunResult is the final reply of a mutating run (`changed`: none | some | unknown).
type RunResult struct {
	Status    string   `json:"status"`
	Changed   string   `json:"changed"`
	Project   string   `json:"project"`
	Providers any      `json:"providers"`
	Summary   []string `json:"summary"`
}

// EngineError is a JSON-RPC error reply (data.code is the plain reason code).
type EngineError struct {
	Code    string
	Message string
	Action  string // a plain sentence for the owner (session refusals)
}

func (e *EngineError) Error() string { return e.Code + ": " + e.Message }

var (
	errEngineBusy     = errors.New("another run is in progress")
	errEngineNotReady = errors.New("the engine is not ready")
	errEngineLost     = errors.New("the engine is gone")
	errQuestionClosed = errors.New("that question is not open (stale, duplicate or unknown); nothing was sent")
)

type EngineClient struct {
	cmd    *exec.Cmd
	w, r   *os.File // our ends: w = requests to the engine, r = its replies
	outq   chan []byte
	events chan EngineEvent // the UI's ordered stream, fed by the pump from an unbounded spool
	quit   chan struct{}    // closed once by Close, loss or exit: the writer stops
	uiquit chan struct{}    // closed once by Close: the pump stops even if the UI is not reading
	gone   chan struct{}    // closed once when the engine is lost or has ended (the permanent termination broadcast)
	exited chan struct{}    // closed when the process is reaped and the exit event is spooled
	done   chan struct{}    // closed when the engine's output ended (the reader is finished)

	mu         sync.Mutex
	state      engineState
	next       int
	waiting    map[int]chan engineReply // our requests waiting for their reply
	curQ       string                   // the engine's one open question (single use); "" = none
	qRun       int                      // the run the open question belongs to
	lastAnswer string                   // the last question answered (restorable on an `invalid` rejection)
	answered   map[string]bool
	handovers  map[string]chan struct{} // per-hand-over completion, created when the engine asks
	runID      int                      // our id of the run in flight
	sentRuns   bool                     // a mutating request has been sent: never retried
	exitErr    error
	pid        int
	protect    bool // the engine said it is inside a protected change
	closing    bool
	sendClosed bool // no more requests leave (Close, loss, exit)

	spool      []EngineEvent
	spoolBytes int  // bytes held in the spool (budget: engineSpoolBytes)
	overflow   bool // the spool budget was exceeded: the session is lost and no more events are accepted
	cancelled  bool // Cancel was sent for the run in flight: nothing it asks afterwards is answerable
	spoolWake  chan struct{}
	spoolEnd   bool

	termOnce, quitOnce, uiOnce, goneOnce sync.Once
	wg                                   sync.WaitGroup // writer and pump
}

type engineReply struct {
	result json.RawMessage
	err    *EngineError
}

const engineSpoolLimit = 1 << 20 // ordered events held for a UI that is not reading (a released terminal); far above any real run

// engineSpoolBytes is the byte budget of the same spool (lines may be up to engineLineCap each, so a count alone is no bound).
// Variable only so tests can shorten it.
var engineSpoolBytes = 16 << 20

var errEngineFlood = errors.New("The engine sent far too much output while the terminal was released, so the session was stopped. Nothing more was accepted from it.")

// newEngineClient builds the client's state without starting a process; the pump (UI stream) is running.
func newEngineClient(state engineState) *EngineClient {
	c := &EngineClient{outq: make(chan []byte, engineQueueLimit), events: make(chan EngineEvent, 16), quit: make(chan struct{}),
		uiquit: make(chan struct{}), gone: make(chan struct{}), exited: make(chan struct{}), done: make(chan struct{}), state: state,
		waiting: map[int]chan engineReply{}, answered: map[string]bool{}, handovers: map[string]chan struct{}{},
		spoolWake: make(chan struct{}, 1)}
	c.wg.Add(1)
	go c.pump()
	return c
}

// StartEngine runs the engine command and the two goroutines. `command` builds the process from the pipe ends (engineCommand
// in production, a stand-in in tests).
func StartEngine(command func(req, rep *os.File) *exec.Cmd) (*EngineClient, error) {
	reqR, reqW, err := os.Pipe()
	if err != nil {
		return nil, err
	}
	repR, repW, err := os.Pipe()
	if err != nil {
		reqR.Close()
		reqW.Close()
		return nil, err
	}
	c := newEngineClient(engStarting)
	c.w, c.r = reqW, repR
	c.cmd = command(reqR, repW)
	if err := c.cmd.Start(); err != nil {
		reqR.Close()
		reqW.Close()
		repR.Close()
		repW.Close()
		c.uiOnce.Do(func() { close(c.uiquit) })
		c.wg.Wait()
		return nil, err
	}
	reqR.Close() // the child holds its own copies; EOF reaches it when we close reqW
	repW.Close()
	c.pid = c.cmd.Process.Pid
	c.wg.Add(1)
	go c.writer()
	go c.reader()
	go func() {
		err := c.cmd.Wait()
		<-c.done // everything the engine wrote is delivered first
		c.r.Close()
		c.finish(err)
	}()
	return c, nil
}

// Events is the ordered stream for the UI loop. It is closed after the final "exit" event (or when the client is closed).
func (c *EngineClient) Events() <-chan EngineEvent { return c.events }

func (c *EngineClient) State() engineState {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.state
}

// Protected reports whether the engine said it is finishing a protected change.
func (c *EngineClient) Protected() bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.protect
}

// emit appends to the ordered spool; it never blocks, so the reader and the lifecycle signals do not depend on the UI.
func (c *EngineClient) emit(ev EngineEvent) {
	c.mu.Lock()
	if c.overflow && ev.Kind != "exit" {
		c.mu.Unlock() // stopped accepting events
		return
	}
	over := ev.Kind != "exit" && (len(c.spool) >= engineSpoolLimit || c.spoolBytes+ev.size > engineSpoolBytes)
	if over {
		c.overflow = true
		c.spool, c.spoolBytes = nil, 0 // the stream is ended by the exit event below; it never grows past the budget
	} else {
		c.spool = append(c.spool, ev)
		c.spoolBytes += ev.size
	}
	c.mu.Unlock()
	if over {
		c.lose() // a flood no real engine produces: a protocol failure
		return
	}
	select {
	case c.spoolWake <- struct{}{}:
	default:
	}
}

func (c *EngineClient) endSpool() {
	c.mu.Lock()
	c.spoolEnd = true
	c.mu.Unlock()
	select {
	case c.spoolWake <- struct{}{}:
	default:
	}
}

// pump hands the spool to the UI in order; it stops after the last event or when the client is closed.
func (c *EngineClient) pump() {
	defer c.wg.Done()
	defer close(c.events)
	for {
		c.mu.Lock()
		var ev EngineEvent
		have := len(c.spool) > 0
		if have {
			ev = c.spool[0]
			c.spool[0] = EngineEvent{}
			c.spool = c.spool[1:]
			c.spoolBytes -= ev.size
		}
		end := c.spoolEnd
		c.mu.Unlock()
		switch {
		case have:
			select {
			case c.events <- ev:
			case <-c.uiquit:
				return
			}
		case end:
			return
		default:
			select {
			case <-c.spoolWake:
			case <-c.uiquit:
				return
			}
		}
	}
}

// invalidateLocked forgets the open question and the restorable one (cancel, replacement, completion, close).
func (c *EngineClient) invalidateLocked() {
	c.curQ, c.lastAnswer = "", ""
}

func (c *EngineClient) broadcastGone() {
	c.goneOnce.Do(func() { close(c.gone) })
}

// lose is the terminal lost state (a transport failure): nothing more is sent, the request pipe is closed, SIGTERM goes once,
// and the reader keeps draining the engine's replies until it ends (it is reaped after its own protected cleanup).
func (c *EngineClient) lose() {
	c.mu.Lock()
	if c.state == engClosed || c.state == engLost {
		c.mu.Unlock()
		return
	}
	c.state = engLost
	c.sendClosed = true
	c.invalidateLocked()
	c.mu.Unlock()
	c.broadcastGone()
	c.quitOnce.Do(func() { close(c.quit) })
	if c.w != nil {
		_ = c.w.Close()
	}
	c.terminate()
}

func (c *EngineClient) finish(waitErr error) {
	c.mu.Lock()
	if c.state == engClosed {
		c.mu.Unlock()
		return
	}
	c.state = engClosed
	c.sendClosed = true
	if c.overflow {
		waitErr = errEngineFlood
	}
	c.exitErr = waitErr
	c.invalidateLocked()
	for id, ch := range c.waiting {
		ch <- engineReply{err: &EngineError{Code: "engine_lost", Message: "the engine ended"}}
		delete(c.waiting, id)
	}
	c.mu.Unlock()
	c.broadcastGone()
	c.quitOnce.Do(func() { close(c.quit) })
	c.emit(EngineEvent{Kind: "exit", Err: waitErr})
	c.endSpool()
	if c.w != nil {
		_ = c.w.Close()
	}
	c.wg.Wait() // writer and pump
	close(c.exited)
}

// ---- sending: one bounded serialized writer ----

func (c *EngineClient) send(message map[string]any) error {
	c.mu.Lock()
	err := c.sendLocked(message)
	c.mu.Unlock()
	return c.finishSend(err)
}

// finishSend turns a full queue into the lost state (it needs the lock released).
func (c *EngineClient) finishSend(err error) error {
	if err == errEngineQueueFull {
		c.lose() // overflow is a protocol failure
		return errors.New("the engine did not read its requests; stopping it")
	}
	return err
}

var errEngineQueueFull = errors.New("queue full")

// sendLocked queues one message without blocking; the caller holds c.mu (so a check and the send are one step).
func (c *EngineClient) sendLocked(message map[string]any) error {
	message["jsonrpc"] = "2.0"
	line, err := json.Marshal(message)
	if err != nil {
		return err
	}
	if c.sendClosed {
		return errEngineLost
	}
	select {
	case c.outq <- append(line, '\n'):
		return nil
	default:
		return errEngineQueueFull
	}
}

func (c *EngineClient) writer() {
	defer c.wg.Done()
	for {
		select {
		case <-c.quit:
			return
		case line := <-c.outq:
			_ = c.w.SetWriteDeadline(time.Now().Add(engineWriteStall))
			if _, err := c.w.Write(line); err != nil {
				c.lose() // a write that cannot finish: the engine is lost
				return
			}
		}
	}
}

// terminate sends SIGTERM once (loss and close); Cancel signals on every call.
func (c *EngineClient) terminate() {
	c.termOnce.Do(c.kill)
}

func (c *EngineClient) kill() {
	if c.cmd != nil && c.cmd.Process != nil {
		_ = c.cmd.Process.Signal(syscall.SIGTERM)
	}
}

// ---- receiving: one reader that dispatches ----

func (c *EngineClient) reader() {
	defer close(c.done)
	rd := bufio.NewReaderSize(c.r, 64<<10)
	for {
		line, err := readLimitedLine(rd, engineLineCap)
		if len(line) > 0 {
			c.dispatch(line)
		}
		if err != nil {
			return
		}
	}
}

func readLimitedLine(rd *bufio.Reader, limit int) ([]byte, error) {
	var out []byte
	for {
		part, err := rd.ReadSlice('\n')
		if len(out)+len(part) > limit {
			out = nil // an oversize line is dropped whole
			for errors.Is(err, bufio.ErrBufferFull) {
				_, err = rd.ReadSlice('\n')
			}
			if err != nil {
				return nil, err
			}
			return nil, nil
		}
		out = append(out, part...)
		if errors.Is(err, bufio.ErrBufferFull) {
			continue
		}
		return bytes.TrimSpace(out), err
	}
}

type wireMessage struct {
	ID     json.RawMessage `json:"id"`
	Method string          `json:"method"`
	Params map[string]any  `json:"params"`
	Result json.RawMessage `json:"result"`
	Error  *struct {
		Code    int    `json:"code"`
		Message string `json:"message"`
		Data    struct {
			Code   string `json:"code"`
			Action string `json:"action"`
		} `json:"data"`
	} `json:"error"`
}

func (c *EngineClient) dispatch(line []byte) {
	var m wireMessage
	if json.Unmarshal(line, &m) != nil {
		return // not ours to interpret: ignored, never fatal
	}
	hasID := len(m.ID) > 0 && string(m.ID) != "null"
	switch {
	case m.Method != "" && hasID: // the engine asks
		var qid string
		if json.Unmarshal(m.ID, &qid) != nil {
			return
		}
		c.mu.Lock()
		if c.cancelled || c.curQ == qid || c.answered[qid] { // after Cancel nothing is answerable; a repeated question is never shown twice
			c.mu.Unlock()
			return
		}
		c.curQ, c.qRun, c.lastAnswer = qid, c.runID, "" // a new question replaces any earlier one
		if m.Method == "tty.handover" {
			c.handovers[qid] = make(chan struct{}) // exists before the terminal is released, so its completion cannot be missed
		}
		c.mu.Unlock()
		c.emit(EngineEvent{Kind: "request", Method: m.Method, QID: qid, Params: m.Params, size: len(line)})
	case m.Method != "": // notification
		c.mu.Lock()
		switch m.Method {
		case "run.state":
			if s, _ := m.Params["state"].(string); s != "" {
				c.protect, _ = m.Params["protected"].(bool)
			}
		case "tty.done":
			c.completeHandoversLocked()
		}
		c.mu.Unlock()
		c.emit(EngineEvent{Kind: "notify", Method: m.Method, Params: m.Params, size: len(line)})
	case hasID: // a reply to us
		var id int
		if json.Unmarshal(m.ID, &id) != nil {
			return
		}
		reply := engineReply{result: m.Result}
		if m.Error != nil {
			reply.err = &EngineError{Code: m.Error.Data.Code, Message: m.Error.Message, Action: m.Error.Data.Action}
			if reply.err.Code == "" {
				reply.err.Code = fmt.Sprint(m.Error.Code)
			}
		}
		c.mu.Lock()
		ch, ok := c.waiting[id]
		delete(c.waiting, id)
		isRun := id == c.runID && ok
		c.mu.Unlock()
		if !ok {
			return
		}
		if isRun {
			c.runFinished(reply)
			return
		}
		ch <- reply
	}
}

// completeHandoversLocked ends every hand-over in flight (tty.done, or the run's final reply). The entries stay (closed) until
// their command has seen them, so a completion that comes first is never lost.
func (c *EngineClient) completeHandoversLocked() {
	for _, ch := range c.handovers {
		select {
		case <-ch:
		default:
			close(ch)
		}
	}
}

func (c *EngineClient) runFinished(reply engineReply) {
	c.mu.Lock()
	if c.state == engRunning || c.state == engHandover {
		c.state = engReady
	}
	c.runID = 0
	c.cancelled = false
	c.protect = false
	c.invalidateLocked()
	c.completeHandoversLocked()
	c.mu.Unlock()
	if reply.err != nil {
		c.emit(EngineEvent{Kind: "done", Err: reply.err, size: len(reply.err.Message) + 64})
		return
	}
	var res RunResult
	if err := json.Unmarshal(reply.result, &res); err != nil {
		c.emit(EngineEvent{Kind: "done", Err: err})
		return
	}
	c.emit(EngineEvent{Kind: "done", Result: &res})
}

// ---- calls ----

func (c *EngineClient) call(method string, params map[string]any) chan engineReply {
	if params == nil {
		params = map[string]any{}
	}
	c.mu.Lock()
	c.next++
	id := c.next
	ch := make(chan engineReply, 1)
	c.waiting[id] = ch
	c.mu.Unlock()
	if err := c.send(map[string]any{"id": id, "method": method, "params": params}); err != nil {
		ch <- engineReply{err: &EngineError{Code: "write_failed", Message: err.Error()}}
	}
	return ch
}

// Initialize is the handshake: within 10 s, the release and protocol major must match (ONE-13 is the caller's check).
func (c *EngineClient) Initialize(release string) (engineRelease string, err error) {
	c.mu.Lock()
	if c.state != engStarting {
		c.mu.Unlock()
		return "", errEngineNotReady
	}
	c.mu.Unlock()
	ch := c.call("initialize", map[string]any{"protocol": enginePortProtocol, "release": release})
	select {
	case r := <-ch:
		if r.err != nil {
			return "", r.err
		}
		var out struct {
			Protocol int    `json:"protocol"`
			Release  string `json:"release"`
		}
		if err := json.Unmarshal(r.result, &out); err != nil || out.Protocol != enginePortProtocol {
			return "", fmt.Errorf("the engine speaks a different protocol (%d)", out.Protocol)
		}
		c.mu.Lock()
		if c.state == engStarting {
			c.state = engReady
		}
		c.mu.Unlock()
		return out.Release, nil
	case <-time.After(engineInitTimeout):
		c.lose()
		return "", errors.New("the engine did not start in 10 s")
	}
}

// Call is one non-mutating request (session.open, session.close) with its own deadline.
func (c *EngineClient) Call(method string, params map[string]any, timeout time.Duration) (json.RawMessage, error) {
	if c.State() == engClosed {
		return nil, errEngineLost
	}
	ch := c.call(method, params)
	select {
	case r := <-ch:
		if r.err != nil {
			return nil, r.err
		}
		return r.result, nil
	case <-time.After(timeout):
		return nil, errors.New("the engine did not answer in time")
	}
}

// Run sends ONE mutating request (setup.run, update.run, install.reviewed). It never retries: if the reply is lost the run
// ends as "unknown" (see CrashText), not as a second request. The final reply arrives as an EngineEvent of Kind "done".
func (c *EngineClient) Run(method string, params map[string]any) error {
	if params == nil {
		params = map[string]any{}
	}
	c.mu.Lock()
	switch {
	case c.state == engClosed || c.state == engLost:
		c.mu.Unlock()
		return errEngineLost
	case c.state == engStarting:
		c.mu.Unlock()
		return errEngineNotReady
	case c.state != engReady:
		c.mu.Unlock()
		return errEngineBusy
	}
	c.state = engRunning
	c.cancelled = false
	c.sentRuns = true
	c.next++
	id := c.next
	c.runID = id
	c.waiting[id] = make(chan engineReply, 1)
	c.mu.Unlock()
	return c.send(map[string]any{"id": id, "method": method, "params": params})
}

// Answer replies to the engine's CURRENT question once. Anything else (stale, duplicate, unknown, from an earlier run, after
// cancel, completion or close) is never sent.
func (c *EngineClient) Answer(qid string, result any) error {
	c.mu.Lock()
	live := c.state == engRunning || c.state == engHandover
	if !live || c.sendClosed || c.cancelled || qid == "" || c.curQ != qid || c.qRun != c.runID {
		c.mu.Unlock()
		return errQuestionClosed
	}
	// validate and queue under one lock hold: Cancel cannot slip between them
	err := c.sendLocked(map[string]any{"id": qid, "result": result})
	if err == nil {
		c.curQ = ""
		c.lastAnswer = qid
		c.answered[qid] = true
	}
	c.mu.Unlock()
	return c.finishSend(err)
}

// Reopen makes the question just answered answerable again, only when the engine rejected that answer as `invalid` (it keeps
// the question open). The id must match exactly, or be the engine's own 80-character truncation of it; never a prefix.
func (c *EngineClient) Reopen(qid string) bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	if qid == "" || c.lastAnswer == "" || c.curQ != "" || c.sendClosed || !echoesID(c.lastAnswer, qid) {
		return false
	}
	c.curQ = c.lastAnswer
	delete(c.answered, c.lastAnswer)
	c.lastAnswer = ""
	return true
}

// echoesID: qid is the id itself or its 80-character truncation (as the engine reports it).
func echoesID(id, qid string) bool {
	if qid == id {
		return true
	}
	if r := []rune(id); len(r) > 80 {
		return qid == string(r[:80])
	}
	return false
}

// Cancel is SIGTERM to the engine (ONE-9): latched inside a protected change, honoured when it has finished. Its open
// question can no longer be answered.
func (c *EngineClient) Cancel() {
	c.mu.Lock()
	if c.state == engRunning || c.state == engHandover {
		c.cancelled = true // latched until the run's final reply: later requests are not answerable
	}
	c.invalidateLocked()
	c.mu.Unlock()
	c.kill()
}

// Shutdown asks an idle engine to end; with a run in flight it cancels instead.
func (c *EngineClient) Shutdown() {
	c.mu.Lock()
	idle := c.state == engReady
	c.closing = true
	c.mu.Unlock()
	if idle {
		_ = c.send(map[string]any{"id": c.nextID(), "method": "shutdown"})
		return
	}
	c.Cancel()
}

func (c *EngineClient) nextID() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.next++
	return c.next
}

var engineCloseWait = 30 * time.Second

// Close ends the session and is safe to repeat: later sends are refused, the writer and the stream stop, the request pipe is
// closed, SIGTERM goes once, and it waits (bounded) for the engine to finish its own protected cleanup, so the reply pipe is
// drained and closed and nothing is left behind.
func (c *EngineClient) Close() {
	c.mu.Lock()
	c.closing = true
	c.sendClosed = true
	c.invalidateLocked()
	c.mu.Unlock()
	c.quitOnce.Do(func() { close(c.quit) })
	c.uiOnce.Do(func() { close(c.uiquit) })
	if c.w != nil {
		_ = c.w.Close()
	}
	if c.cmd == nil || c.cmd.Process == nil {
		c.wg.Wait()
		return
	}
	c.terminate()
	select {
	case <-c.exited:
	case <-time.After(engineCloseWait):
	}
	c.wg.Wait()
}

// ---- tty hand-over (ONE-8) ----

// handoverCommand is the tea.ExecCommand that runs while the terminal is released: it replies to the engine's
// tty.handover (after the release), then waits for THIS hand-over's completion (tty.done, the run's end) or the engine's end.
// The completion state was created when the engine asked, so nothing can be lost between the reply and the wait. Bubble Tea
// restores the screen and input when Run returns, so the terminal is restored on every exit, including an engine failure.
type handoverCommand struct {
	c   *EngineClient
	qid string
}

func (h *handoverCommand) SetStdin(io.Reader)  {}
func (h *handoverCommand) SetStdout(io.Writer) {}
func (h *handoverCommand) SetStderr(io.Writer) {}

func (h *handoverCommand) Run() error {
	c := h.c
	c.mu.Lock()
	finished, ok := c.handovers[h.qid]
	if c.state == engRunning {
		c.state = engHandover
	}
	c.mu.Unlock()
	defer func() {
		c.mu.Lock()
		delete(c.handovers, h.qid)
		if c.state == engHandover {
			c.state = engRunning
		}
		c.mu.Unlock()
	}()
	if !ok {
		return errQuestionClosed
	}
	if err := c.Answer(h.qid, map[string]any{}); err != nil {
		return err
	}
	select {
	case <-finished:
	case <-c.gone:
	}
	return nil
}

// ---- honest failure text and the kept step log (ONE-10) ----

const (
	changedMaybeText = "Some changes may have completed; check this project before continuing."
	noChangeText     = "Setup stopped before it changed anything."
)

// persistingOps are the in-process operations that can change things (the step log names each as "<kind> <op> ...: started").
var persistingOps = []string{"installer ", "nested ", "git ", "cli ", "handoff "}

// beganChange reports whether a step-log line says a change-capable operation started.
func beganChange(line string) bool {
	if !strings.Contains(line, ": started") {
		return false
	}
	body := line
	if i := strings.Index(line, "  "); i >= 0 && i < 12 { // "HH:MM:SS  op ..."
		body = strings.TrimSpace(line[i:])
	}
	for _, p := range persistingOps {
		if strings.HasPrefix(body, p) {
			return true
		}
	}
	return false
}

// CrashText is what the owner reads when the engine ended without its final reply (or with a failed one).
func CrashText(changeBegan bool, logPath string) string {
	text := noChangeText
	if changeBegan {
		text = changedMaybeText
	}
	if logPath != "" {
		text += " What ran is kept in " + logPath + "."
	}
	return text
}
