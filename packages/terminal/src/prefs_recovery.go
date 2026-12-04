package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	tea "charm.land/bubbletea/v2"
)

func filterChoices(values, allowed []string) []string {
	if values == nil {
		return nil
	}
	out := []string{}
	for _, v := range values {
		if includes(allowed, v) && !includes(out, v) {
			out = append(out, v)
		}
	}
	if len(values) > 0 && len(out) == 0 {
		return append([]string(nil), allowed...)
	}
	return out
}

func filterPrefs(p prefs) prefs {
	p.Panes = filterChoices(p.Panes, paneNames)
	p.Columns = filterChoices(p.Columns, columnNames)
	p.StatusItems = filterChoices(p.StatusItems, statusNames)
	if p.Density != "comfortable" && p.Density != "compact" {
		p.Density = ""
	}
	validTerminal := false
	for _, a := range terminalApps {
		validTerminal = validTerminal || p.TerminalApp == a.name
	}
	if !validTerminal {
		p.TerminalApp = ""
	}
	for k, v := range p.RoleBirds {
		if !includes(birdRoles, k) || !includes(birdNames, v) {
			delete(p.RoleBirds, k)
		}
	}
	for k, v := range p.FileViewers {
		if !includes([]string{"text", "markdown", "diff"}, k) || !includes([]string{"builtin", "system", "vscode"}, v) {
			delete(p.FileViewers, k)
		}
	}
	return p
}

func (m Model) currentViewer(kind string) string {
	p := m.renderPrefs()
	if v := p.FileViewers[kind]; v != "" {
		return v
	}
	if v := p.FileViewers["text"]; v != "" {
		return v
	}
	for i, v := range m.viewers() {
		if v.opener != "" && p.FileOpener == v.opener {
			return []string{"vscode", "system", "builtin"}[i]
		}
	}
	// Accept either platform's setup choice when preferences were moved between computers.
	if p.FileOpener == `open -a "Visual Studio Code"` || p.FileOpener == "code" {
		return "vscode"
	}
	if p.FileOpener == "open" || p.FileOpener == "xdg-open" {
		return "system"
	}
	return ""
}

const prefsRecoveryNotice = "~/.config/cocolo/prefs.json could not be read; keep defaults now and save, or open the file."

type damagedPrefsError struct{}

func (*damagedPrefsError) Error() string { return prefsRecoveryNotice }

func (m Model) offerPrefsRecovery() Model {
	if m.renderPrefs().damaged {
		m.view, m.settingsCur = "prefs_recovery", 0
	}
	return m
}

func (m Model) prefsRecoveryView(h int) []string {
	if m.renderPrefs().unreadable {
		return m.box("Preferences could not be read", m.th.PillKotare, []string{
			"The preferences file is unavailable. Its contents have been kept.",
			"Check that ~/.config/cocolo/prefs.json is a readable file you own.",
			"r Retry · d Use defaults for this session · q quit",
			clean(m.toast),
		}, m.w, h, false, true)
	}
	lines := m.wrapped(m.th.Attn, prefsRecoveryNotice)
	lines = append(lines, "")
	for i, label := range []string{"Keep defaults now and save (keeps a private copy)", "Open the file"} {
		mark := "  "
		if m.settingsCur == i {
			mark = "> "
		}
		lines = append(lines, m.th.Text.Render(mark+label))
		m.st.regions = append(m.st.regions, region{y: m.st.bodyTop + len(lines), x0: 1, x1: m.w - 1, key: "prefs_recovery", idx: i})
	}
	if m.toast != "" {
		lines = append(lines, m.th.Attn.Render(clean(m.toast)))
	}
	lines = append(lines, "↑↓ choose · Enter select · q quit")
	return m.box("Preferences need your choice", m.th.PillKotare, lines, m.w, h, false, true)
}

func (m Model) prefsRecoveryKey(s string) (tea.Model, tea.Cmd) {
	if s == "r" {
		path := m.prefsFile
		return m, func() tea.Msg {
			p := loadPrefs(path)
			return workMsg{gen: anyGen, fn: func(m Model) Model {
				m.st.prefs = &p
				if !p.damaged {
					m.sessionPrefsOnly = false
					m.view = "settings"
					m = m.applyPersonal()
				}
				return m
			}}
		}
	}
	if m.renderPrefs().unreadable && s == "d" {
		p := prefs{}
		m.st.prefs = &p
		m.sessionPrefsOnly = true
		m.view = "settings"
		m.toast = "Using defaults for this session. Preferences have not been saved."
		return m, nil
	}
	switch s {
	case "q":
		return m, tea.Quit
	case "up", "down", "j", "k":
		m.settingsCur = 1 - m.settingsCur
	case "enter":
		if m.st.saving {
			return m, nil
		}
		path := m.prefsFile
		if m.settingsCur == 1 {
			return m, func() tea.Msg {
				b, err := os.ReadFile(path)
				return workMsg{gen: anyGen, fn: func(m Model) Model {
					if err != nil {
						m.toast = "The preferences file could not be opened."
						return m
					}
					m.readerBack, m.readerTitle, m.readerScroll = "prefs_recovery", "~/.config/cocolo/prefs.json", 0
					m.readerLines = strings.Split(string(b), "\n")
					for i, line := range m.readerLines {
						m.readerLines[i] = clean(line)
					}
					m.view = "reader"
					return m
				}}
			}
		}
		m.st.saving = true
		return m, func() tea.Msg {
			p, err := recoverPrefs(path)
			return workMsg{gen: anyGen, fn: func(m Model) Model {
				defer m.nextSave()
				if err != nil {
					m.toast = "The preferences copy could not be kept safely; open the file and try again."
					return m
				}
				m.st.prefs = &p
				m = m.applyPersonal()
				m.view = "settings"
				m.settingsPage, m.settingsCur = "", 0
				m.toast, m.toastAt = "Defaults saved; setup is still pending. Press a from Home for setup. Your previous preferences are kept in a private copy beside the file.", m.ticks
				return m
			}}
		}
	}
	return m, nil
}

// Called only after the owner chooses recovery. The same process/folder locks serialize this
// with every normal save. Never follow a target link or touch another owner's file.
func recoverPrefs(path string) (prefs, error) {
	prefsMu.Lock()
	defer prefsMu.Unlock()
	dir, _, err := prepareDir(filepath.Dir(path))
	if err != nil {
		return prefs{}, err
	}
	unlock, err := lockDirOf(dir)
	if err != nil {
		return prefs{}, err
	}
	defer unlock()
	path = filepath.Join(dir, filepath.Base(path))
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return prefs{}, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return prefs{}, err
	}
	if !st.Mode().IsRegular() || ownerOf(st) != os.Getuid() {
		return prefs{}, fmt.Errorf("preferences are not your regular file")
	}
	// Another window may already have repaired the file while this choice was pending.
	if p := loadPrefs(path); !p.damaged {
		return p, nil
	}
	if err := f.Chmod(0600); err != nil {
		return prefs{}, err
	}
	copy, err := os.CreateTemp(dir, filepath.Base(path)+".damaged-*")
	if err != nil {
		return prefs{}, err
	}
	backup := copy.Name()
	_ = copy.Close()
	if err := os.Rename(path, backup); err != nil {
		_ = os.Remove(backup)
		return prefs{}, err
	}
	p := prefs{SetupDeferred: true}
	b, err := json.MarshalIndent(p, "", "  ")
	if err != nil {
		return prefs{}, err
	}
	if err = writeFileAtomic(path, append(b, '\n')); err != nil {
		_ = os.Rename(backup, path)
		return prefs{}, err
	}
	return p, nil
}
