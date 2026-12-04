package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
)

// Project discovery, read-only, copying the setup wizard's rules (cocolo-0.4.0):
//   - the list is the wizard's own "setup-projects" file, one absolute path per line, most
//     recently set up first (scripts/setup_wizard/effects.py projects_file, read_projects);
//   - it lives in <state root>/installer, a real folder of yours that only you can open
//     (effects.py projects_file); the state root is $XDG_STATE_HOME/codex-agents or
//     ~/.local/state/codex-agents (host_paths.py default_state_root), or the pre-0.8.10 macOS
//     folder while that is the only one (host_paths.py owner_state_root);
//   - a line counts when it is absolute, free of control characters and still holds an
//     install: .codex/orchestration/install-manifest.json is a file (steps.py project_choices,
//     flow.py pick_project).
//
// The installed CoCoLo version is the "version" in that manifest.

const manifestRel = ".codex/orchestration/install-manifest.json"

var controlRe = regexp.MustCompile("[\x00-\x1f\x7f]")

type Project struct {
	Name, Path, Version string
	LastUsed            time.Time // last Git activity in the project (zero when unknown)
}

func stateRoot() string {
	home, _ := os.UserHomeDir()
	def := filepath.Join(home, ".local", "state", "codex-agents")
	if x := os.Getenv("XDG_STATE_HOME"); filepath.IsAbs(x) {
		def = filepath.Join(filepath.Clean(x), "codex-agents")
	}
	legacy := filepath.Join(home, "Library", "Application Support", "codex-agents")
	if _, err := os.Lstat(legacy); err == nil {
		if _, err := os.Lstat(def); err != nil {
			return legacy
		}
	}
	return def
}

// projectsFile is the wizard's list, or "" when its folder is not a real owner-only folder.
func projectsFile(root string) string {
	dir := filepath.Join(root, "installer")
	fi, err := os.Lstat(dir)
	if err != nil || !fi.IsDir() || fi.Mode().Perm()&0o077 != 0 {
		return ""
	}
	if st, ok := fi.Sys().(*syscall.Stat_t); ok && int(st.Uid) != os.Getuid() {
		return ""
	}
	return filepath.Join(dir, "setup-projects")
}

// readProjects: the lines of the file; nothing from a symlink or a non-regular file.
func readProjects(path string) []string {
	fi, err := os.Lstat(path)
	if err != nil || !fi.Mode().IsRegular() {
		return nil
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	return strings.Split(strings.TrimSuffix(string(b), "\n"), "\n")
}

func hasInstall(folder string) bool {
	fi, err := os.Stat(filepath.Join(folder, manifestRel))
	return err == nil && fi.Mode().IsRegular()
}

func manifestVersion(folder string) string {
	b, err := os.ReadFile(filepath.Join(folder, manifestRel))
	if err != nil {
		return ""
	}
	var v struct {
		Version string `json:"version"`
	}
	_ = json.Unmarshal(b, &v)
	return v.Version
}

func newProject(folder string) Project {
	p := Project{Name: filepath.Base(folder), Path: folder, Version: manifestVersion(folder)}
	if fi, err := os.Stat(filepath.Join(folder, ".git", "index")); err == nil {
		p.LastUsed = fi.ModTime()
	}
	return p
}

// discoverProjects lists the projects CoCoLo is installed in, in the wizard's order.
func discoverProjects(root string) []Project {
	file := projectsFile(root)
	if file == "" {
		return nil
	}
	var out []Project
	seen := map[string]bool{}
	for _, l := range readProjects(file) {
		if !strings.HasPrefix(l, "/") || controlRe.MatchString(l) || seen[l] || !hasInstall(l) {
			continue
		}
		seen[l] = true
		out = append(out, newProject(l))
	}
	return out
}

func ago(t, now time.Time) string {
	if t.IsZero() {
		return "-"
	}
	d := now.Sub(t)
	switch {
	case d < time.Hour:
		return "just now"
	case d < 48*time.Hour:
		return fmt.Sprintf("%d h ago", int(d.Hours()))
	}
	return fmt.Sprintf("%d d ago", int(d.Hours()/24))
}
