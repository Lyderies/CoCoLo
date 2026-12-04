package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fixture copies the wizard's format: <state>/installer/setup-projects (owner-only folder,
// one absolute path per line) and each project's .codex/orchestration/install-manifest.json.
func fixture(t *testing.T, names ...string) (root string, paths []string) {
	t.Helper()
	base := t.TempDir()
	root = filepath.Join(base, "state", "codex-agents")
	inst := filepath.Join(root, "installer")
	if err := os.MkdirAll(inst, 0o700); err != nil {
		t.Fatal(err)
	}
	_ = os.Chmod(inst, 0o700)
	var lines []string
	for _, n := range names {
		p := filepath.Join(base, n)
		_ = os.MkdirAll(filepath.Join(p, ".codex", "orchestration"), 0o755)
		_ = os.WriteFile(filepath.Join(p, manifestRel), []byte(`{"files":{},"format":1,"version":"0.8.40"}`), 0o644)
		paths = append(paths, p)
		lines = append(lines, p)
	}
	lines = append(lines, "relative/path", filepath.Join(base, "gone"), "/bad\x01path")
	_ = os.WriteFile(filepath.Join(inst, "setup-projects"), []byte(strings.Join(lines, "\n")+"\n"), 0o600)
	return root, paths
}

func TestDiscoverProjects(t *testing.T) {
	root, paths := fixture(t, "alpha", "beta")
	got := discoverProjects(root)
	if len(got) != 2 || got[0].Path != paths[0] || got[1].Name != "beta" || got[0].Version != "0.8.40" {
		t.Fatalf("got %+v", got)
	}
	// a folder others can open is not trusted
	_ = os.Chmod(filepath.Join(root, "installer"), 0o755)
	if len(discoverProjects(root)) != 0 {
		t.Fatal("open folder should be refused")
	}
	if len(discoverProjects(filepath.Join(root, "nothing"))) != 0 {
		t.Fatal("missing state should find nothing")
	}
}

func TestPickerRenderAndSelect(t *testing.T) {
	root, paths := fixture(t, "alpha", "beta")
	pf := filepath.Join(t.TempDir(), "cfg", "prefs.json")
	m := sized(t, 160, 30)
	m.prefsFile = pf
	m = m.startProject(discoverProjects(root), "", paths[1])
	if m.view != "picker" || m.pcur != 1 {
		t.Fatalf("view %q cursor %d (want picker on last choice)", m.view, m.pcur)
	}
	all := strings.Join(m.plainLines(), "\n")
	for _, s := range []string{"alpha", "beta", "/var/", "v0.8.40", "Last used", "Enter open"} {
		if !strings.Contains(all, s) {
			t.Fatalf("picker missing %q:\n%s", s, all)
		}
	}
	m = key(m, "up")
	m = key(m, "enter")
	if m.view != "home" || m.projectName() != "alpha" {
		t.Fatalf("view %q project %q", m.view, m.projectName())
	}
	if !strings.Contains(strings.Join(m.plainLines(), "\n"), "alpha · s-0412") {
		t.Fatal("project name missing from status bar")
	}
	if loadPrefs(pf).LastProject != paths[0] {
		t.Fatal("last_project not saved")
	}
	m = key(key(key(m, "esc"), "f2"), "tab")
	if m.view != "picker" {
		t.Fatal("F3 should switch project")
	}
	// click: first click selects, second opens
	m.pcur = 0
	m.plainLines()
	y := m.st.bodyTop + 2 + 1
	m = click(m, 10, y)
	m = click(m, 10, y)
	if m.view != "home" || m.projectName() != "beta" {
		t.Fatalf("click: view %q project %q", m.view, m.projectName())
	}
}

func TestPickerSingleNoneAndFlag(t *testing.T) {
	root, paths := fixture(t, "solo")
	m := sized(t, 100, 30).startProject(discoverProjects(root), "", "")
	if m.view != "home" || m.projectName() != "solo" {
		t.Fatal("one project should open directly")
	}
	m = key(key(key(m, "esc"), "f2"), "tab")
	if m.view != "picker" {
		t.Fatal("switch-project key should open the picker")
	}
	none := sized(t, 100, 30).startProject(nil, "", "")
	all := strings.Join(none.plainLines(), "\n")
	if none.view != "picker" || !strings.Contains(all, "No project with CoCoLo installed") || !strings.Contains(all, "setup") {
		t.Fatalf("empty message:\n%s", all)
	}
	f := sized(t, 100, 30).startProject(nil, paths[0], "")
	if f.view != "home" || f.projectName() != "solo" || f.project.Version != "0.8.40" {
		t.Fatal("--project should open that folder")
	}
	if flagValue([]string{"--project", "/x"}, "--project") != "/x" || flagValue([]string{"--project=/y"}, "--project") != "/y" {
		t.Fatal("flagValue")
	}
}

func TestNoMoneyAndNoSprites(t *testing.T) {
	root, _ := fixture(t, "alpha", "beta")
	base := sized(t, 120, 40).startProject(discoverProjects(root), "", "")
	screens := []Model{base}
	h := key(base, "enter") // home
	screens = append(screens, h)
	screens = append(screens, enterCoBit(h, 0), key(enterCoBit(h, 0), "esc"))
	d := h
	d.modal = true
	screens = append(screens, d, key(d, "?"), key(key(h, "tab"), "?"), key(key(h, "tab"), "g"))
	for i, s := range screens {
		for _, w := range [][2]int{{80, 24}, {120, 40}} {
			s.w, s.h = w[0], w[1]
			if out := strings.Join(s.plainLines(), "\n"); strings.Contains(out, "$") {
				t.Fatalf("screen %d has a $:\n%s", i, out)
			}
		}
	}
	for _, f := range []string{"sprites.go", "preview.go", "cmd/spritegen"} {
		if _, err := os.Stat(f); err == nil {
			t.Fatalf("%s still exists", f)
		}
	}
	files, _ := filepath.Glob("*.go")
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		b, _ := os.ReadFile(f)
		if low := strings.ToLower(string(b)); strings.Contains(low, "sprite") && f != "projects.go" {
			t.Fatalf("%s mentions sprites", f)
		}
	}
	// the owner decision is not a model choice
	all := strings.ToLower(strings.Join(d.plainLines(), "\n"))
	for _, bad := range []string{"which model", "sonnet", "opus", "tokens go", "cost"} {
		if strings.Contains(all, bad) {
			t.Fatalf("decision mentions %q", bad)
		}
	}
	if !strings.Contains(all, "push version/0.4.0") || !strings.Contains(all, "not now") {
		t.Fatalf("decision text missing:\n%s", all)
	}
}
