package main

import (
	"context"
	"errors"
	"fmt"
	"strings"
)

// GoalCommand is deliberately separate from Core: older cores still support Home.
type GoalCore interface {
	GoalCommand(string, map[string]any, string) (ControlReply, error)
}

func (c *RPCClient) GoalCommand(method string, params map[string]any, confirm string) (ControlReply, error) {
	if !includes([]string{"goal.create", "goal.import", "goal.approve", "goal.update", "goal.pause", "goal.resume", "goal.stop"}, method) {
		return ControlReply{}, fmt.Errorf("this goal action is unavailable")
	}
	p := map[string]any{}
	for k, v := range params {
		if k != "confirm_id" {
			p[k] = v
		}
	}
	if confirm != "" {
		p["confirm_id"] = confirm
	}
	res, err := c.call(method, p)
	if ce, ok := err.(*CoreError); ok && ce.Code == "confirm_required" {
		token := str(res["confirm_id"])
		if token == "" {
			return ControlReply{}, fmt.Errorf("the core did not supply a confirmation")
		}
		return ControlReply{ConfirmID: token}, nil
	}
	if err != nil {
		return ControlReply{}, err
	}
	id := str(res["command_id"])
	if id == "" {
		return ControlReply{}, fmt.Errorf("the core did not report a goal request")
	}
	return ControlReply{CommandID: id}, nil
}

func parseGoalQuestions(rows []any) []GoalQuestion {
	qs := []GoalQuestion{}
	for _, v := range rows {
		r := asMap(v)
		q := GoalQuestion{ID: str(r["id"]), Text: str(r["text"]), Why: str(r["reason"]), Recommended: str(r["recommended"]), Asked: int64(goalNum(r["asked"]))}
		if index, ok := r["recommended"].(float64); ok && index == float64(int(index)) && index >= 0 && index < float64(len(asList(r["options"]))) {
			i := int(index)
			q.RecommendedIndex = &i
		} else if index, ok := r["recommended"].(int); ok && index >= 0 && index < len(asList(r["options"])) {
			q.RecommendedIndex = &index
		}
		if q.Asked == 0 {
			q.Asked = int64(goalNum(r["ts"]))
		}
		if a := asMap(r["answer"]); a != nil {
			q.Answered = str(a["choice"])
		} else if r["answer"] != nil {
			q.Answered = str(r["answer"])
		}
		for _, o := range asList(r["options"]) {
			if text, ok := o.(string); ok {
				q.Options = append(q.Options, text)
			} else {
				q.Options = append(q.Options, str(asMap(o)["text"]))
			}
		}
		qs = append(qs, q)
	}
	if len(qs) == 0 {
		return qs
	}
	return orderedQuestions(qs)
}
func parseGoalStep(raw map[string]any, checks map[string]GoalCheck) GoalStep {
	s := GoalStep{ID: str(raw["id"]), Title: str(raw["title"]), State: str(raw["state"]), Pct: goalNum(raw["pct"])}
	for _, v := range asList(raw["checks"]) {
		id := str(v)
		if id == "" {
			id = str(asMap(v)["id"])
		}
		c, ok := checks[id]
		if !ok {
			c = GoalCheck{ID: id, Text: "Check details unavailable"}
		}
		s.Checks = append(s.Checks, c)
	}
	for _, v := range asList(raw["evidence"]) {
		e := asMap(v)
		for i := range s.Checks {
			if s.Checks[i].ID == str(e["check"]) {
				row := strings.Join(strings.Fields(str(e["id"])+" "+str(e["ref"])+" "+str(e["source"])), " ")
				if row == "" {
					continue
				}
				if s.Checks[i].Evidence != "" {
					s.Checks[i].Evidence += ", "
				}
				s.Checks[i].Evidence += row
				s.Checks[i].Path = str(e["path"])
				if ref := str(e["ref"]); s.Checks[i].Path == "" && strings.Contains(ref, "/") && !strings.Contains(ref, "://") {
					s.Checks[i].Path = ref
				}
			}
		}
	}
	for _, v := range asList(raw["blocks"]) {
		b := asMap(v)
		text := strings.TrimSpace(str(b["kind"]) + " " + str(b["ref"]) + " · clears when: " + str(b["recheck"]))
		s.Blocks = append(s.Blocks, text)
	}
	s.Note = strings.Join(s.Blocks, "; ")
	for _, v := range asList(raw["units"]) {
		u := asMap(v)
		route := asMap(asMap(u["extra"])["route"])
		unit := GoalUnit{ID: str(u["id"]), Kind: str(u["task_kind"]), Provider: str(route["provider"]), Effort: str(route["effort"]), State: str(u["state"]), Author: str(asMap(u["extra"])["author_provider"]), Minutes: int(num(u["minutes"], -1))}
		s.Units = append(s.Units, unit)
		if strings.EqualFold(unit.State, "running") {
			s.CoBits++
		}
	}
	return s
}

// Reads share Snapshot's one operation deadline. Publish only a complete projection:
// Goal takes two RPCs; Step takes at most five, regardless of the step count.
func readGoalSnapshot(call func(string, map[string]any) (map[string]any, error), o SnapOpts, s *Snapshot) {
	if o.Screen == "decisions" {
		return
	}
	s.GoalRead = true
	fail := func(part string, err error) {
		s.GoalReason = part + " could not be read: " + plainReason(err)
		if errors.Is(err, context.DeadlineExceeded) {
			s.GoalReason += " (read deadline reached)"
		}
	}
	res, err := call("goal.get", nil)
	if err != nil {
		var ce *CoreError
		if errors.As(err, &ce) && includes([]string{"unavailable", "missing", "not_found"}, ce.Code) {
			s.GoalAbsent = true
		}
		fail("Goal", err)
		return
	}
	if goalIncomplete(res) {
		s.GoalReason = "The goal read is incomplete. Waiting for a complete core reply."
		return
	}
	raw := asMap(res["goal"])
	if str(raw["id"]) == "" {
		s.GoalReason = "The core has no readable goal."
		return
	}
	p, slots := asMap(res["progress"]), asMap(res["slots"])
	g := GoalData{ID: str(raw["id"]), Text: str(raw["text"]), State: str(raw["state"]), Iteration: goalNum(raw["iteration"]), ChecksDone: goalNum(p["checks_done"]), ChecksTotal: goalNum(p["checks_total"]), CoBits: goalNum(slots["used"]), CoBitCeiling: goalNum(slots["ceiling"]), NextStep: str(asMap(res["current_step"])["title"]), Questions: s.GoalQuestions}
	checks := map[string]GoalCheck{}
	for _, v := range asList(raw["checks"]) {
		r := asMap(v)
		id := str(r["id"])
		// Runner status alone cannot verify a step; both views require evidence rows.
		checks[id] = GoalCheck{ID: id, Text: str(r["text"]), Waiting: str(r["waiting"])}
	}
	steps, err := call("goal.steps", map[string]any{"goal_id": g.ID})
	if err != nil {
		fail("Steps", err)
		return
	}
	if _, ok := steps["steps"].([]any); !ok {
		s.GoalReason = "The core returned an unreadable step list."
		return
	}
	if goalIncomplete(steps) {
		s.GoalReason = "The step list is incomplete. Waiting for a complete core reply."
		return
	}
	for _, v := range asList(steps["steps"]) {
		g.Steps = append(g.Steps, parseGoalStep(asMap(v), checks))
	}
	var opened *GoalStep
	if o.GoalStep != "" {
		selected := -1
		for i, step := range g.Steps {
			if step.ID == o.GoalStep {
				selected = i
				break
			}
		}
		if selected >= 0 {
			detail, err := call("goal.step", map[string]any{"id": o.GoalStep})
			if err != nil {
				fail("Step evidence", err)
				return
			}
			if goalIncomplete(detail) {
				s.GoalReason = "The step evidence is incomplete. Waiting for a complete core reply."
				return
			}
			if str(asMap(detail["step"])["id"]) != o.GoalStep {
				s.GoalReason = "The core returned unreadable step details."
				return
			}
			// Share the same detailed projection, including absent evidence, in both views.
			step := parseGoalStep(asMap(detail["step"]), checks)
			g.Steps[selected] = step
			opened = &step
			logs, err := call("goal.log", map[string]any{"goal_id": g.ID, "limit": 200})
			if err != nil {
				fail("Step log", err)
				return
			}
			if goalIncomplete(logs) {
				s.GoalReason = "The step log is incomplete. Waiting for a complete core reply."
				return
			}
			if total := goalNum(logs["total"]); total > 200 {
				logs, err = call("goal.log", map[string]any{"goal_id": g.ID, "from": total - 200, "limit": 200})
				if err != nil {
					fail("Step log", err)
					return
				}
			}
			if goalIncomplete(logs) {
				s.GoalReason = "The step log is incomplete. Waiting for a complete core reply."
				return
			}
			for _, v := range asList(logs["rows"]) {
				r := asMap(v)
				if id := str(r["step"]); id == "" || id == o.GoalStep {
					opened.Log = append(opened.Log, str(r["text"]))
				}
			}
		} else {
			s.GoalReason = "This step is no longer available. Press Esc to choose another step."
		}
	}
	s.Goal, s.GoalStep = &g, opened
}

func goalIncomplete(r map[string]any) bool {
	incomplete, _ := r["incomplete"].(bool)
	return incomplete
}
func goalNum(v any) int {
	if n, ok := v.(int); ok {
		return n
	}
	return int(num(v, 0))
}
