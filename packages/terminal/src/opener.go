package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	tea "charm.land/bubbletea/v2"
)

// prefs is the small user prefs file, ~/.config/cocolo/prefs.json.
type prefs struct {
	damaged       bool
	unreadable    bool
	SetupDeferred bool              `json:"setup_deferred,omitempty"`
	Panes         []string          `json:"panes,omitempty"`
	Columns       []string          `json:"columns,omitempty"`
	StatusItems   []string          `json:"status_items,omitempty"`
	Density       string            `json:"density,omitempty"`
	Colour        *bool             `json:"colour,omitempty"`
	Mouse         *bool             `json:"mouse,omitempty"`
	RoleBirds     map[string]string `json:"role_birds,omitempty"`
	FileViewers   map[string]string `json:"file_viewers,omitempty"`
	// FileOpener is a command line; the path is appended (or put where {path} is).
	// Example: open -a "Visual Studio Code"
	FileOpener string `json:"file_opener"`
	// LastProject is the project chosen last in the picker.
	LastProject string `json:"last_project"`
	// TerminalApp is the terminal app for new windows (setup).
	TerminalApp string `json:"terminal_app"`
	// SetupDone is set when first-run setup has been finished.
	SetupDone bool `json:"setup_done"`
	// RoutingProfile and RoutingCustom are the routing choice made in setup.
	RoutingProviders []string   `json:"routing_providers"`
	RoutingProfile   string     `json:"routing_profile"`
	RoutingCustom    []RouteRow `json:"routing_custom"`
	// ProviderModels replaces the built-in model list ({"Claude": [...], "Codex": [...]}, lightest
	// first); setup offers only these models.
	ProviderModels map[string][]string `json:"provider_models"`
}

func prefsPath() string {
	h, err := os.UserHomeDir()
	if err != nil {
		return ""
	}
	return filepath.Join(h, ".config", "cocolo", "prefs.json")
}

// Loading never changes damaged bytes. Recovery requires the owner's explicit choice.
func loadPrefs(path string) prefs {
	var p prefs
	if b, err := os.ReadFile(path); err == nil {
		var raw map[string]any
		if json.Unmarshal(b, &raw) != nil || raw == nil || json.Unmarshal(b, &p) != nil {
			return prefs{damaged: true}
		}
	} else if !os.IsNotExist(err) {
		return prefs{damaged: true, unreadable: true}
	}
	return filterPrefs(p)
}

// splitCommand splits a command line on spaces, honouring single and double quotes.
func splitCommand(s string) []string {
	var out []string
	var cur strings.Builder
	var q rune
	has := false
	for _, r := range s {
		switch {
		case q != 0:
			if r == q {
				q = 0
			} else {
				cur.WriteRune(r)
			}
		case r == '"' || r == '\'':
			q, has = r, true
		case r == ' ' || r == '\t':
			if has || cur.Len() > 0 {
				out = append(out, cur.String())
				cur.Reset()
				has = false
			}
		default:
			cur.WriteRune(r)
		}
	}
	if has || cur.Len() > 0 {
		out = append(out, cur.String())
	}
	return out
}

var vscodeApps = []string{"/Applications/Visual Studio Code.app"}

func appInstalled(p string) bool { _, err := os.Stat(p); return err == nil }

// openerCommand builds the command that opens path. Order: the prefs
// "file_opener"; then on macOS VS Code (when installed); then plain `open`
// (macOS) or `xdg-open`. label is the toast text.
func openerCommand(p prefs, goos string, exists func(string) bool, path string) (name string, args []string, label string) {
	var argv []string
	if f := splitCommand(p.FileOpener); len(f) > 0 {
		replaced := false
		for i, a := range f {
			if strings.Contains(a, "{path}") {
				f[i], replaced = strings.ReplaceAll(a, "{path}", path), true
			}
		}
		if !replaced {
			f = append(f, path)
		}
		argv = f
	} else if goos == "darwin" {
		argv = []string{"open", path}
		for _, a := range vscodeApps {
			if exists(a) {
				argv = []string{"open", "-a", "Visual Studio Code", path}
				break
			}
		}
	} else {
		argv = []string{"xdg-open", path}
	}
	return argv[0], argv[1:], openLabel(argv)
}

func openLabel(argv []string) string {
	for i, a := range argv {
		if a == "-a" && i+1 < len(argv) {
			app := argv[i+1]
			if app == "Visual Studio Code" {
				app = "VS Code"
			}
			return "Opened in " + app
		}
	}
	if filepath.Base(argv[0]) == "open" || argv[0] == "xdg-open" {
		return "Opened with the default app"
	}
	return "Opened with " + filepath.Base(argv[0])
}

// startCmd launches the opener process (tests replace it so no real app starts).
var startCmd = func(c *exec.Cmd) error { return c.Start() }

type openedMsg struct {
	reader []string
	title  string
	text   string
	err    error
}

// envWithoutToken is the environment for anything we start: the core token never reaches an
// editor, viewer or terminal window.
func envWithoutToken() []string {
	var out []string
	for _, e := range os.Environ() {
		if !strings.HasPrefix(e, "COCOLO_TOKEN=") {
			out = append(out, e)
		}
	}
	return out
}

var unsafeExt = map[string]bool{".app": true, ".command": true, ".terminal": true, ".tool": true, ".sh": true, ".pkg": true,
	".dmg": true, ".workflow": true, ".scpt": true, ".action": true, ".webloc": true, ".url": true, ".jar": true}

// safeOpenPath resolves a core-supplied path and allows only a regular, non-executable file inside
// the project root (symlinks resolved), never an app bundle or script type. The reason is plain.
func safeOpenPath(root, path string) (string, error) {
	if root == "" {
		return "", fmt.Errorf("no project is open, so the file was not opened")
	}
	if !filepath.IsAbs(path) {
		path = filepath.Join(root, path)
	}
	rr, err := filepath.EvalSymlinks(root)
	if err != nil {
		return "", fmt.Errorf("the project folder cannot be read")
	}
	real, err := filepath.EvalSymlinks(path)
	if err != nil {
		return "", fmt.Errorf("the file does not exist")
	}
	if rel, err := filepath.Rel(rr, real); err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("the file is outside the project, so it was not opened")
	}
	st, err := os.Stat(real)
	if err != nil || !st.Mode().IsRegular() {
		return "", fmt.Errorf("only regular files are opened")
	}
	if unsafeExt[strings.ToLower(filepath.Ext(real))] || st.Mode().Perm()&0o111 != 0 {
		return "", fmt.Errorf("programs and app bundles are never opened from here")
	}
	return real, nil
}

// afterResolveHook runs between resolving a path and opening it (tests swap files there).
var afterResolveHook func()

// maxViewBytes bounds the private copy made for a viewer.
const maxViewBytes = 32 << 20

// openVerified opens the file once, by descriptor, and checks the descriptor itself: a regular,
// non-executable file whose real location (asked of the kernel) is inside the project. What is
// handed to the viewer is a private read-only copy of those verified bytes, so the pathname can
// no longer be swapped between the check and the use.
func openVerified(root, path, viewDir string) (string, error) {
	real, err := safeOpenPath(root, path)
	if err != nil {
		return "", err
	}
	if afterResolveHook != nil {
		afterResolveHook()
	}
	f, err := os.OpenFile(real, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "", fmt.Errorf("the file changed while it was being opened, so it was not opened")
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Mode().Perm()&0o111 != 0 || st.Size() > maxViewBytes {
		return "", fmt.Errorf("only regular, non-executable files of a sensible size are opened")
	}
	at, err := fdPath(f.Fd())
	if err != nil {
		return "", fmt.Errorf("the file could not be verified, so it was not opened")
	}
	rr, err := filepath.EvalSymlinks(root)
	if err != nil {
		return "", fmt.Errorf("the project folder cannot be read")
	}
	if rel, err := filepath.Rel(rr, at); err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("the file is outside the project, so it was not opened")
	}
	if unsafeExt[strings.ToLower(filepath.Ext(at))] {
		return "", fmt.Errorf("programs and app bundles are never opened from here")
	}
	if err := os.MkdirAll(viewDir, 0o700); err != nil {
		return "", err
	}
	if es, err := os.ReadDir(viewDir); err == nil { // copies older than an hour go
		for _, e := range es {
			if fi, err := e.Info(); err == nil && time.Since(fi.ModTime()) > time.Hour {
				_ = os.RemoveAll(filepath.Join(viewDir, e.Name()))
			}
		}
	}
	d, err := os.MkdirTemp(viewDir, "v-")
	if err != nil {
		return "", err
	}
	out := filepath.Join(d, filepath.Base(at))
	w, err := os.OpenFile(out, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o400)
	if err != nil {
		return "", err
	}
	if _, err := io.Copy(w, io.LimitReader(f, maxViewBytes+1)); err != nil {
		w.Close()
		return "", err
	}
	if err := w.Close(); err != nil {
		return "", err
	}
	return out, nil
}

func viewDir() string {
	if p := prefsPath(); p != "" {
		return filepath.Join(filepath.Dir(p), "view")
	}
	return filepath.Join(os.TempDir(), "cocolo-view")
}

// openCmd opens a project file with the viewer chosen in setup, without blocking the UI.
func openCmd(goos, root, path string) tea.Cmd {
	return func() tea.Msg {
		safe, err := safeOpenPath(root, path)
		if err != nil {
			return openedMsg{text: "Not opened: " + err.Error(), err: err}
		}
		pf := loadPrefs(prefsPath())
		if strings.TrimSpace(pf.FileOpener) == "" {
			return openedMsg{text: "Choose a file viewer first (a outside the input, File viewer)", err: fmt.Errorf("no viewer")}
		}
		copyPath, err := openVerified(root, path, viewDir())
		if err != nil {
			return openedMsg{text: "Not opened: " + err.Error(), err: err}
		}
		name, args, label := openerCommand(pf, goos, appInstalled, copyPath)
		c := exec.Command(name, args...)
		c.Env = envWithoutToken()
		if err := startCmd(c); err != nil {
			return openedMsg{text: "Could not open " + filepath.Base(safe) + ": " + err.Error(), err: err}
		}
		go func() { _ = c.Wait() }()
		return openedMsg{text: label}
	}
}
