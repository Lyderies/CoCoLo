package main

import (
	"fmt"
	"strings"
	"time"
)

// Core is everything the terminal reads or does. Every screen goes through it (TERM-17); the real
// implementation is the JSON-RPC client in rpc.go, tests use the same client against fakecore_test.go.
type Core interface {
	Snapshot(opts SnapOpts) (Snapshot, error)
	AnswerDecision(id, choice string) error // decision.answer (owner scope)
	Ask(text string) error                  // query.ask, mode forward
	Close() error
}

// SnapOpts says which optional parts to fetch on top of the always-fetched ones.
type SnapOpts struct {
	GoalStep string

	DetailID string // fetch activity and output for this unit ("" = none)
	Changes  bool   // fetch the changes list
	Screen   string // optional screen read: runs, usage, install or settings
}

type ReportProjection struct{ AsOf, TimeBasis string }
type ReportCounts struct {
	Counts     map[string]int
	Projection ReportProjection
}
type UsageModel struct {
	Provider, Model                                         string
	Runs, Complete, Input, Output, CacheRead, CacheCreation int
}
type UsageReport struct {
	Since, Until string
	Models       []UsageModel
	Truncated    bool
	Unavailable  bool
	Partial      bool
	Projection   ReportProjection
}
type CapacityRow struct {
	Name        string
	Live, Limit int
	NoLimit     bool
}
type CapacityInfo struct {
	Known       bool
	Rows        []CapacityRow
	Bottlenecks []string
	Warnings    []Finding
	Reason      string
}

type Snapshot struct {
	GoalRead      bool
	GoalAbsent    bool // core reports unavailable/missing; read failures retain their own reason
	Goal          *GoalData
	GoalStep      *GoalStep
	GoalQuestions []GoalQuestion
	GoalReason    string

	RoutingRaw        any // Preserve unsupported saved shapes; nil never implies permission to replace them.
	RoutingReason     string
	Routing           *Routing
	RunCounts         *ReportCounts
	UsageReport       *UsageReport
	Capacity          *CapacityInfo
	UnitsUnknown      bool   // non-list wire value, distinct from a known empty list
	Units             []Unit // active units (not done, failed or cancelled), core order
	Finished          int    // units that have finished
	Completed         []Unit // retained for Runs and completed-run detail
	Install, Settings *ScreenInfo
	State             State
	Decision          *Decision // the oldest open decision, nil when none
	Convo             []Line
	Health            []Finding
	Detail            *UnitDetail
	Changes           *Changes
}

// ScreenInfo is an optional core-owned summary. Missing methods stay unavailable.
type ScreenInfo struct {
	Clients   []string
	Install   *InstallStatus
	Policy    *CoreSettings
	Available bool
	Lines     []string
}

// RunUsage is scoped to one unit; nil means the core has no run usage.
type RunUsage struct{ Input, Output, Cached int }

type State struct {
	Phase, Session, Now   string
	Ctx, Window           int // -1 = unknown
	Input, Output, Cached int // -1 = unknown
	Windows               []UsageWindow
	HandoffReplies        int // -1 = unknown
}

type UsageWindow struct {
	Label string
	Pct   int // -1 = unknown
}

type Decision struct {
	ID, Text, Reason string
	Options          []Option
}

type Finding struct{ Code, Text string }

type ActLine struct{ At, Text string }

type UnitDetail struct {
	CallsUnknown, TailUnknown bool
	ID                        string
	Activity                  []ActLine
	Output                    []string
	Available                 bool // false when the core has no activity method
}

// Decision 697 (CH-10): the Changes screen lists which files each agent changed, from the core's
// changes.list format 2. There is no diff, no commit, no worktree and no branch.
type ChangeFile struct {
	Path, Kind, When string
}

// ChangeGroup is one agent: the orchestrator or a child.
type ChangeGroup struct {
	ID, Role, Name                      string // ID is the unit id; "orchestrator" is the owner's own agent
	Files                               []ChangeFile
	Commands, Outside, Unreadable, More int // -1 = not reported
}

// IsChild is true for every agent but the orchestrator (a child's files are listed, never opened in its workspace).
func (g ChangeGroup) IsChild() bool { return g.ID != "orchestrator" && g.Role != "orchestrator" }

type Changes struct {
	Unknown    bool // agents was "unknown" or not a list
	Groups     []ChangeGroup
	Dropped    DroppedAgents
	Note       string // the core's own fixed text (DIFF_UNAVAILABLE)
	Incomplete bool
	Available  bool // false when the core has no changes method
}

// DroppedAgents are the totals of agents the core could not keep in the list (-1 = not reported).
type DroppedAgents struct{ Count, Files, Commands, Outside, Unreadable int }

func (c *Changes) files() []ChangeFile {
	if c == nil {
		return nil
	}
	var out []ChangeFile
	for _, g := range c.Groups {
		out = append(out, g.Files...)
	}
	return out
}

type Unit struct {
	ID, Kind, State, Title   string
	Role                     string // key of roleBirds ("" = unknown, shown as the mascot)
	Model, Effort            string
	Started                  time.Time // zero = unknown
	Last, Result             string
	Usage                    *RunUsage
	Reqs                     []string
	Parent, Session, Verdict string
}

type Line struct{ Who, At, Text string }

type Option struct {
	Text, Why   string // Text is what is shown (filtered)
	Send        string // the core's original option, sent back on answer ("" = Text)
	Recommended bool
}

// CoreError carries the core's error code and a plain reason for the owner.
type CoreError struct{ Code, Text string }

func (e *CoreError) Error() string { return e.Text }

func isMissing(err error) bool {
	ce, ok := err.(*CoreError)
	return ok && ce.Code == "method_not_found"
}

// plainReason turns a core or transport error into one plain sentence.
func plainReason(err error) string {
	if err == nil {
		return ""
	}
	if ce, ok := err.(*CoreError); ok {
		switch ce.Code {
		case "unauthorized":
			return "the core did not accept the token"
		case "forbidden":
			return "this token may not do that"
		case "version_mismatch":
			return "the core speaks a different version of the protocol"
		case "method_not_found":
			return "the core does not offer this yet"
		case "timeout":
			return "the core took too long to answer"
		}
		return clean(ce.Text)
	}
	s := err.Error()
	// plain words only: never a raw socket path or a Go error string
	switch {
	case strings.Contains(s, "i/o timeout") || strings.Contains(s, "deadline exceeded") || strings.Contains(s, "timeout"):
		return "the core took too long to answer"
	case strings.Contains(s, "permission denied") || strings.Contains(s, "operation not permitted"):
		return "this computer would not let the terminal reach the core"
	case strings.Contains(s, "too large") || strings.Contains(s, "does not match") || strings.Contains(s, "unreadable"):
		return "the core sent something the terminal could not use"
	}
	if strings.Contains(s, "no such file") || strings.Contains(s, "refused") || strings.Contains(s, "EOF") || strings.Contains(s, "broken pipe") || strings.Contains(s, "connection reset") {
		return "the core is not running or its socket cannot be reached"
	}
	return clean(s)
}

func (e *CoreError) String() string { return fmt.Sprintf("%s: %s", e.Code, e.Text) }

// UncertainError means a change (an answer, a message) was sent but its reply was lost, so the core
// may or may not have applied it. The terminal says so and reads the core again; it never claims
// the change was refused or that it was delivered.
type UncertainError struct{ Err error }

func (e *UncertainError) Error() string {
	return "the reply was lost, so it is not known whether the core received it"
}
func (e *UncertainError) Unwrap() error { return e.Err }
