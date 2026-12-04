package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"

	tea "charm.land/bubbletea/v2"
)

func fileType(path string) string {
	switch strings.ToLower(filepath.Ext(path)) {
	case ".md", ".markdown":
		return "markdown"
	case ".diff", ".patch":
		return "diff"
	}
	return "text"
}

// The UI supplies its cached preferences. Only the command reads a verified private copy.
func (m Model) openFile(path string) (tea.Model, tea.Cmd) {
	pf, root := m.renderPrefs(), m.projectRoot()
	dir := filepath.Join(filepath.Dir(m.prefsFile), "view")
	return m, func() tea.Msg {
		viewer := pf.FileViewers[fileType(path)]
		if viewer == "" {
			viewer = pf.FileViewers["text"]
		}
		if viewer == "" {
			return openCmd(runtime.GOOS, root, path)()
		}
		copyPath, err := openVerified(root, path, dir)
		if err != nil {
			return openedMsg{text: "Not opened: " + plainReason(err), err: err}
		}
		if viewer == "builtin" {
			defer os.Remove(filepath.Dir(copyPath))
			defer os.Remove(copyPath)
			b, err := os.ReadFile(copyPath)
			if err != nil {
				return openedMsg{text: "The reader could not load that file.", err: err}
			}
			lines := strings.Split(string(b), "\n")
			for i, l := range lines {
				lines[i] = clean(l)
			}
			return openedMsg{text: "Opened in the built-in reader", reader: lines, title: clean(filepath.Base(path))}
		}
		choice := prefs{FileOpener: "open"}
		if runtime.GOOS != "darwin" {
			choice.FileOpener = "xdg-open"
		}
		if viewer == "vscode" {
			choice.FileOpener = `open -a "Visual Studio Code"`
			if runtime.GOOS != "darwin" {
				choice.FileOpener = "code"
			}
		}
		if viewer != "system" && viewer != "vscode" {
			return openedMsg{text: "That viewer is unavailable. Choose a viewer in F5 Settings.", err: fmt.Errorf("unknown viewer")}
		}
		name, args, label := openerCommand(choice, runtime.GOOS, func(string) bool { return false }, copyPath)
		c := exec.Command(name, args...)
		c.Env = envWithoutToken()
		if err := startCmd(c); err != nil {
			return openedMsg{text: "The chosen viewer could not be opened.", err: err}
		}
		go func() { _ = c.Wait() }()
		return openedMsg{text: label}
	}
}
func (m Model) readerKey(s string) (tea.Model, tea.Cmd) {
	page := max(1, m.h-7)
	maximum := max(0, len(m.readerLines)-page)
	switch s {
	case "esc", "q":
		m.view = m.readerBack
	case "up", "k":
		m.readerScroll = max(0, m.readerScroll-1)
	case "down", "j":
		m.readerScroll = min(maximum, m.readerScroll+1)
	case "pgup":
		m.readerScroll = max(0, m.readerScroll-page)
	case "pgdown", "space", " ":
		m.readerScroll = min(maximum, m.readerScroll+page)
	case "home":
		m.readerScroll = 0
	case "end":
		m.readerScroll = maximum
	}
	return m, nil
}
func (m Model) readerView(h int) []string {
	off := min(m.readerScroll, max(0, len(m.readerLines)-1))
	lines := append([]string{"↑↓ / PgUp PgDown scroll · Esc back"}, m.readerLines[off:]...)
	return m.box("Reader · "+m.readerTitle, m.th.PillKotare, lines, m.w, h, false, true)
}
