package main

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// The terminal shows no money, ever (owner rule). The core's typed fields carry none; free text
// (replies, output tails, diffs, errors) is filtered here, at the presentation boundary, before it
// reaches a screen. A currency amount is replaced by a plain marker.
var moneyRE = regexp.MustCompile(`(?i)(?:-?(?:US|AU|CA|NZ)?-?[$€£¥₹]|\b(?:USD|EUR|GBP|JPY|AUD|CAD|NZD)\b)\s?-?\d[\d,_]*(?:\.\d+)?(?:\s?[kKmMbB]\b)?|\b\d[\d,_]*(?:\.\d+)?\s?(?:[$€£¥₹]|(?:USD|EUR|GBP|JPY|AUD|CAD|NZD)\b|dollars?\b|euros?\b|yen\b|pounds sterling\b|cents?\b|bucks\b)|\b(?:cost|costs|costing|price|spend|spent|billed|charged)\b[^\n]{0,12}\d[\d,]*\.\d{2}\b`)

const moneyMarker = "[amount hidden]"

var escRE = regexp.MustCompile(`\x{1b}\[[0-?]*[ -/]*[@-~]|\x{1b}\][^\x07\x{1b}]*(?:\x07|\x{1b}\\)?|\x{1b}[PX^_][^\x{1b}]*(?:\x{1b}\\)?|\x{1b}.?`)

// stripControl removes terminal escape sequences and control characters from text the core or a
// diff supplied, so it cannot move the cursor, write the clipboard or fake a prompt.
func stripControl(s string) string {
	if !strings.ContainsFunc(s, func(r rune) bool { return r < 0x20 || (r >= 0x7f && r <= 0x9f) }) {
		return s
	}
	s = escRE.ReplaceAllString(s, "")
	return strings.Map(func(r rune) rune {
		if r == '\t' {
			return ' '
		}
		if r < 0x20 || (r >= 0x7f && r <= 0x9f) {
			return -1
		}
		return r
	}, s)
}

// Model names are allowed in setup and F3's per-model usage table (decision 590).
// In other free text they are replaced.
var modelRE = regexp.MustCompile(`(?i)\b(?:claude-[\w.-]+|(?:claude[ -])?(?:opus|sonnet|haiku|fable)(?:[ -]\d[\w.]*)?|gpt-[\w.-]+|o[134]-(?:mini|pro|preview)|gemini-[\w.-]+|codex-[\w.-]+)\b`)

const modelMarker = "[model hidden]"

// clean is the presentation filter for free text: no control codes, no money, no model names.
func clean(s string) string {
	s = strings.NewReplacer("\r\n", " ", "\n", " ", "\r", " ").Replace(s)
	return modelRE.ReplaceAllString(moneyRE.ReplaceAllString(stripControl(s), moneyMarker), modelMarker)
}

func redactMoney(s string) string { return clean(s) }

func redactMoneyLines(in []string) []string {
	out := make([]string, len(in))
	for i, l := range in {
		out[i] = redactMoney(l)
	}
	return out
}

// redactSnapshot cleans every free-text field of a read before the model keeps it.
func redactSnapshot(s Snapshot) Snapshot {
	if r := s.RunCounts; r != nil {
		c := *r
		if r.Counts != nil {
			c.Counts = make(map[string]int, len(r.Counts))
			// Keep colliding sanitized keys separate: cleaning must never silently drop a count.
			keys := make([]string, 0, len(r.Counts))
			for k := range r.Counts {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			for _, k := range keys {
				name := clean(k)
				for suffix := 2; ; suffix++ {
					if _, exists := c.Counts[name]; !exists {
						break
					}
					name = fmt.Sprintf("%s (%d)", clean(k), suffix)
				}
				c.Counts[name] = r.Counts[k]
			}
		}
		c.Projection.AsOf, c.Projection.TimeBasis = clean(c.Projection.AsOf), clean(c.Projection.TimeBasis)
		s.RunCounts = &c
	}
	if r := s.UsageReport; r != nil {
		c := *r
		c.Since, c.Until = clean(r.Since), clean(r.Until)
		c.Projection.AsOf, c.Projection.TimeBasis = clean(c.Projection.AsOf), clean(c.Projection.TimeBasis)
		c.Models = append([]UsageModel(nil), r.Models...)
		for i := range c.Models {
			c.Models[i].Provider = clean(c.Models[i].Provider)
			c.Models[i].Model = moneyRE.ReplaceAllString(stripControl(c.Models[i].Model), moneyMarker)
		}
		s.UsageReport = &c
	}
	if capacity := s.Capacity; capacity != nil {
		c := *capacity
		c.Reason = clean(c.Reason)
		c.Rows = append([]CapacityRow(nil), capacity.Rows...)
		for i := range c.Rows {
			c.Rows[i].Name = clean(c.Rows[i].Name)
		}
		c.Bottlenecks = redactMoneyLines(capacity.Bottlenecks)
		c.Warnings = append([]Finding(nil), capacity.Warnings...)
		for i := range c.Warnings {
			c.Warnings[i].Text = clean(c.Warnings[i].Text)
			c.Warnings[i].Code = stripControl(c.Warnings[i].Code)
		}
		s.Capacity = &c
	}
	s.Completed = redactUnits(s.Completed)
	s.Install, s.Settings = redactScreen(s.Install), redactScreen(s.Settings)
	s.Units = redactUnits(s.Units)
	st := s.State
	st.Phase, st.Session, st.Now = clean(st.Phase), clean(st.Session), clean(st.Now)
	st.Windows = append([]UsageWindow(nil), st.Windows...)
	for i, w := range st.Windows {
		st.Windows[i].Label = clean(w.Label)
	}
	s.State = st
	convo := make([]Line, len(s.Convo))
	for i, l := range s.Convo {
		l.Text = redactMoney(l.Text)
		convo[i] = l
	}
	s.Convo = convo
	if d := s.Decision; d != nil {
		c := *d
		c.Text, c.Reason = redactMoney(c.Text), redactMoney(c.Reason) // the ID is the protocol value: kept as sent
		c.Options = make([]Option, len(d.Options))
		for i, o := range d.Options {
			o.Why = redactMoney(o.Why)
			o.Send = o.Text // what is sent back to the core is the original option, never the filtered text
			o.Text = redactMoney(o.Text)
			c.Options[i] = o
		}
		s.Decision = &c
	}
	if len(s.Health) > 0 {
		h := make([]Finding, len(s.Health))
		for i, f := range s.Health {
			f.Text, f.Code = redactMoney(f.Text), stripControl(f.Code)
			h[i] = f
		}
		s.Health = h
	}
	if d := s.Detail; d != nil {
		c := *d
		c.Output = redactMoneyLines(d.Output)
		c.Activity = make([]ActLine, len(d.Activity))
		for i, a := range d.Activity {
			a.Text, a.At = redactMoney(a.Text), stripControl(a.At)
			c.Activity[i] = a
		}
		s.Detail = &c
	}
	if ch := s.Changes; ch != nil {
		c := *ch
		c.Groups = make([]ChangeGroup, len(ch.Groups))
		for i, g := range ch.Groups {
			g.Name, g.Role, g.ID = cleanLabel(clean(g.Name)), cleanLabel(stripControl(g.Role)), cleanLabel(stripControl(g.ID))
			g.Files = append([]ChangeFile(nil), g.Files...)
			for j, f := range g.Files {
				g.Files[j].Path, g.Files[j].Kind, g.Files[j].When = f.Path, cleanLabel(stripControl(f.Kind)), cleanLabel(stripControl(f.When)) // paths were checked at parse; never altered
			}
			c.Groups[i] = g
		}
		c.Note = cleanLabel(clean(ch.Note))
		s.Changes = &c
	}
	return s
}

func redactUnits(in []Unit) []Unit {
	units := make([]Unit, len(in))
	for i, u := range in {
		u.Title, u.Last = clean(u.Title), clean(u.Last)
		u.State, u.ID, u.Kind, u.Role, u.Effort, u.Model, u.Result = stripControl(u.State), stripControl(u.ID), stripControl(u.Kind), stripControl(u.Role), stripControl(u.Effort), stripControl(u.Model), stripControl(u.Result)
		u.Parent, u.Session, u.Verdict = clean(u.Parent), clean(u.Session), clean(u.Verdict)
		u.Reqs = redactMoneyLines(u.Reqs)
		if u.Usage != nil {
			v := *u.Usage
			u.Usage = &v
		}
		units[i] = u
	}
	return units
}
func redactScreen(in *ScreenInfo) *ScreenInfo {
	if in == nil {
		return nil
	}
	out := *in
	out.Lines = redactMoneyLines(in.Lines)
	out.Clients = redactMoneyLines(in.Clients)
	return &out
}
