package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const chNote = "Line-by-line changes are not available yet in this version."

func chModel(t *testing.T, reply map[string]any) (Model, *FakeCore) {
	m, f := t2Model(t, func(f *FakeCore) { f.ChangesReply = reply })
	return key(key(m, "tab"), "c"), f
}

// CH-10: the recorded core replies (testdata/core-replies.json) show per-agent groups and plain counts.
func TestChRecordedReplyGroupsAndCounts(t *testing.T) {
	m := contractModel(t, "populated", nil)
	m.view = "changes"
	m = m.reload()
	all := screen(m, 120, 40)
	mustContain(t, "groups", all, "Changes · 3 files, 2 agents", "orchestrator", "model.go", "docs/new.md", "main.go",
		"Also ran 3 commands; files they changed are not listed.", "2 changes outside the project not listed.",
		"1 action could not be read.", "4 more files not shown.", "2 more agents not shown (files 9, commands 1, outside the project 0, unreadable 0).",
		"may be incomplete", "Moves by Codex list only the old name.")
	mustNotContain(t, "no git", all, "Recent commits", "worktree", "branch")
}

// CH-10: agents "unknown" shows the plain word and the note, never a list or a zero.
func TestChUnknownShowsNote(t *testing.T) {
	m, _ := chModel(t, map[string]any{"agents": "unknown", "note": chNote})
	all := screen(m, 120, 40)
	mustContain(t, "unknown", all, "unknown", chNote)
	mustNotContain(t, "unknown", all, "0 files", "0 agents")
}

// CH-10 (replaces TestR4_2c_SupersededDiffDropped): Enter shows the note and the screen never calls changes.diff,
// whether it lists, refreshes, clicks or presses Enter.
func TestChEnterShowsNote(t *testing.T) {
	m, f := chModel(t, nil)
	mustNotContain(t, "before Enter", screen(m, 120, 40), chNote)
	m = m.reload()
	m = key(m, "enter")
	mustContain(t, "after Enter", screen(m, 120, 40), chNote)
	m = m.reload()
	m.Render()
	for _, r := range m.st.regions {
		if r.key == "row" && r.idx == 1 {
			n, _ := m.click(r.x0+40, r.y)
			m = n.(Model)
			n, _ = m.click(r.x0+40, r.y)
			m = n.(Model)
		}
	}
	if has(f.Calls(), "changes.diff") || m.view != "changes" {
		t.Fatalf("a diff was asked for or the list was left: %q %v", m.view, f.Calls())
	}
}

// CH-10: an orchestrator row offers a plain open; a child row offers only the owner's copy, with the warning.
func TestChChildRowOffersOnlyOwnersCopy(t *testing.T) {
	m, _ := chModel(t, nil)
	m.w = 200
	if bar := strip(m.keyBar()); !strings.Contains(bar, "o open file") || strings.Contains(bar, "owner's copy") {
		t.Fatalf("orchestrator row bar: %s", bar)
	}
	mustNotContain(t, "orchestrator row", screen(m, 120, 40), "Open owner's copy")
	m.chSel = 3 // first file of the child agent
	m.w = 200
	if g := m.changeGroup(m.chSel); !g.IsChild() {
		t.Fatalf("row 3 should belong to a child, got %+v", g)
	}
	bar := strip(m.keyBar())
	if !strings.Contains(bar, "o open owner's copy (may differ)") || strings.Contains(bar, "o open file") {
		t.Fatalf("child row bar: %s", bar)
	}
	all := screen(m, 120, 40)
	mustContain(t, "child row", all, "Open owner's copy (may differ)")
	mustNotContain(t, "child row", all, "workspace")
	n, cmd := m.key(keyMsg("o"))
	if cmd == nil || n.(Model).view != "changes" {
		t.Fatal("o on a child row should run the verified opener on the owner's project")
	}
}

// CH-10: the opener root is always the owner's project root, never a child's workspace.
func TestChOpenUsesOnlyProjectRoot(t *testing.T) {
	m, _ := chModel(t, nil)
	m.chSel = 3
	if root := m.projectRoot(); root != "/no-local-project-may-be-read" {
		t.Fatalf("root %q", root)
	}
	for _, g := range m.changes.Groups {
		if g.IsChild() && g.ID == "" {
			t.Fatal("child has no unit id")
		}
	}
}

// CH-10: dropped-agent totals and unknown counts are plain text; an unreported count says nothing wrong.
func TestChDroppedAndUnreportedTotals(t *testing.T) {
	m, _ := chModel(t, map[string]any{"agents": []any{}, "note": chNote,
		"dropped_agents": map[string]any{"count": 1.0, "files": 1.0, "commands": 0.0, "outside": 0.0, "unreadable": 0.0}})
	mustContain(t, "dropped", screen(m, 120, 40), "Changes · 0 files, 0 agents", "1 more agent not shown (files 1, commands 0, outside the project 0, unreadable 0).")
	m, _ = chModel(t, map[string]any{"agents": []any{map[string]any{"unit_id": "orchestrator", "role": "orchestrator", "files": []any{}}}, "note": chNote,
		"dropped_agents": map[string]any{}})
	all := screen(m, 120, 40)
	mustContain(t, "unreported", all, "no files listed", "Some agents not shown (files unknown, commands unknown, outside the project unknown, unreadable unknown).")
	mustNotContain(t, "unreported", all, "-1", "more agents", "could not be read")
}

// CH-10: 80x24 fits, including a long path and every note.
func TestChFitsAt80x24(t *testing.T) {
	m, _ := chModel(t, map[string]any{"agents": []any{map[string]any{"unit_id": "U-1", "role": "builder", "name": "a very long builder name for the narrow screen",
		"files":    []any{map[string]any{"path": "some/very/deep/directory/tree/with/a-longish-file-name.go", "kind": "deleted", "ts": 1795269600.0}},
		"commands": 5.0, "outside": 2.0, "unreadable": 1.0, "more": 9.0}}, "note": chNote, "incomplete": true,
		"dropped_agents": map[string]any{"count": 3.0, "files": 4.0, "commands": 5.0, "outside": 0.0, "unreadable": 0.0}})
	m.w, m.h = 80, 24
	checkFits(t, m, 80, 24, "deleted", "a-longish-file-name.go")
}

// ---- fix round 1 (review findings H1, M2, M3, M4, follow-up) ----

// H1: a path with a Unicode control (U+202E, U+2028, ...) is dropped before retention, never repaired into
// another path, and the list says it may be incomplete.
func TestChUnicodeControlPathsAreDroppedNotRepaired(t *testing.T) {
	bad := []string{"a‮b.go", "line break.go", "zero​width.go", "nul\x00.go", "", "../up.go", "~/home.go", "/abs.go", "tab\t.go"}
	var files []any
	for _, p := range bad {
		files = append(files, map[string]any{"path": p, "kind": "edited", "ts": 1795269600.0})
	}
	files = append(files, map[string]any{"path": "good.go", "kind": "edited", "ts": 1795269600.0})
	m, _ := chModel(t, map[string]any{"agents": []any{map[string]any{"unit_id": "orchestrator", "role": "orchestrator", "files": files,
		"commands": 0.0, "outside": 0.0, "unreadable": 0.0, "more": 0.0}}, "note": chNote,
		"dropped_agents": map[string]any{"count": 0.0, "files": 0.0, "commands": 0.0, "outside": 0.0, "unreadable": 0.0}})
	all := screen(m, 120, 40)
	mustContain(t, "kept", all, "Changes · 1 file, 1 agent", "good.go", "may be incomplete")
	mustNotContain(t, "repaired", all, "ab.go", "linebreak.go", "zerowidth.go", "nul.go", "up.go", "home.go", "abs.go", "tab.go")
	for _, r := range all {
		if r == 0x202e || r == 0x2028 || r == 0x200b {
			t.Fatalf("a Unicode control reached the screen: %q", r)
		}
	}
}

func chManyFiles(n int) map[string]any {
	var files []any
	for i := 0; i < n; i++ {
		files = append(files, map[string]any{"path": "dir/file" + strings.Repeat("x", i%3) + string(rune('a'+i%26)) + ".go", "kind": "edited", "ts": 1795269600.0})
	}
	return map[string]any{"agents": []any{map[string]any{"unit_id": "orchestrator", "role": "orchestrator", "files": files,
		"commands": 3.0, "outside": 2.0, "unreadable": 1.0, "more": 4.0}}, "note": chNote,
		"dropped_agents": map[string]any{"count": 1.0, "files": 2.0, "commands": 3.0, "outside": 4.0, "unreadable": 5.0}}
}

// M2: with 200 files the Enter note and the Codex warning stay visible, and every count line can be scrolled to.
func TestChNoteAndCountsReachableWithManyFiles(t *testing.T) {
	m, _ := chModel(t, chManyFiles(200))
	m.chSel = 0
	m = key(m, "enter")
	all := screen(m, 120, 30)
	mustContain(t, "footer", all, chNote, "Moves by Codex list only the old name.")
	reached := false
	for i := 0; i < 40 && !reached; i++ {
		m = key(m, "pgdown")
		reached = strings.Contains(screen(m, 120, 30), "Also ran 3 commands")
	}
	if !reached {
		t.Fatal("the count lines cannot be scrolled to")
	}
	mustContain(t, "footer after scroll", screen(m, 120, 30), chNote, "Moves by Codex list only the old name.")
	m = key(m, "G")
	mustContain(t, "end", screen(m, 120, 30), "1 more agent not shown")
}

// M3: a click on a child's path only selects; opening is the labelled action; orchestrator rows keep direct open.
func TestChChildClickSelectsOnly(t *testing.T) {
	m, _ := chModel(t, nil)
	m.chSel = 0
	m.Render()
	for _, r := range m.st.regions {
		if r.path != "" && r.idx >= 3 {
			t.Fatalf("a child row has a direct-open region: %+v", r)
		}
	}
	var row region
	for _, r := range m.st.regions {
		if r.key == "row" && r.idx == 3 {
			row = r
		}
	}
	n, cmd := m.click(row.x0+2, row.y)
	m = n.(Model)
	if cmd != nil || m.chSel != 3 {
		t.Fatalf("a click on a child path opened it or did not select: cmd=%v sel=%d", cmd != nil, m.chSel)
	}
	m.Render()
	var act region
	for _, r := range m.st.regions {
		if r.key == "o" {
			act = r
		}
	}
	if act.x1 == 0 {
		t.Fatal("no labelled owner's-copy action recorded")
	}
	if _, cmd := m.click(act.x0+2, act.y); cmd == nil {
		t.Fatal("the labelled action should open the owner's copy")
	}
}

// M4: every reported omission total is shown; unknown stays unknown, never zero.
func TestChDroppedTotalsShowAllAndUnknown(t *testing.T) {
	m, _ := chModel(t, map[string]any{"agents": []any{}, "note": chNote,
		"dropped_agents": map[string]any{"count": 2.0, "files": 9.0, "commands": 1.0, "outside": 3.0, "unreadable": 4.0}})
	mustContain(t, "all totals", screen(m, 120, 40), "2 more agents not shown (files 9, commands 1, outside the project 3, unreadable 4).")
	m, _ = chModel(t, map[string]any{"agents": []any{}, "note": chNote, "dropped_agents": map[string]any{"count": 1.0, "files": 5.0}})
	all := screen(m, 120, 40)
	mustContain(t, "unknown", all, "1 more agent not shown (files 5, commands unknown, outside the project unknown, unreadable unknown).")
}

// Follow-up: the verified opener really reads the owner's project, not any other root.
func TestChOpenReadsOwnersProjectFile(t *testing.T) {
	root, dir := t.TempDir(), t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "a.go"), []byte("OWNER COPY\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	m, _ := chModel(t, map[string]any{"agents": []any{map[string]any{"unit_id": "U-9", "role": "builder", "files": []any{map[string]any{"path": "a.go", "kind": "edited", "ts": 1795269600.0}},
		"commands": 0.0, "outside": 0.0, "unreadable": 0.0, "more": 0.0}}, "note": chNote,
		"dropped_agents": map[string]any{"count": 0.0, "files": 0.0, "commands": 0.0, "outside": 0.0, "unreadable": 0.0}})
	m.project = &Project{Name: "p", Path: root}
	m.prefsFile = filepath.Join(dir, "prefs.json")
	m.st.prefs = &prefs{FileViewers: map[string]string{"text": "builtin"}}
	_, cmd := m.key(keyMsg("o"))
	if cmd == nil {
		t.Fatal("no open command")
	}
	msg, ok := cmd().(openedMsg)
	if !ok || strings.Join(msg.reader, "\n") != "OWNER COPY\n" {
		t.Fatalf("the owner's copy was not read: %+v", msg)
	}
}

// M4 at 80 columns: every dropped total is fully visible (wrapped, not clipped).
func TestChDroppedTotalsFullyVisibleAt80(t *testing.T) {
	m, _ := chModel(t, map[string]any{"agents": []any{}, "note": chNote,
		"dropped_agents": map[string]any{"count": 2.0, "files": 9.0, "commands": 1.0, "outside": 3.0, "unreadable": 4.0}})
	m.w, m.h = 80, 24
	flat := strings.Join(strings.Fields(strings.NewReplacer("│", " ").Replace(strings.Join(m.plainLines(), "\n"))), " ")
	for _, want := range []string{"2 more agents not shown", "files 9,", "commands 1,", "outside the project 3,", "unreadable 4)."} {
		if !strings.Contains(flat, want) {
			t.Fatalf("%q clipped at 80 columns:\n%s", want, flat)
		}
	}
}
