package main

import (
	"sync/atomic"

	tea "charm.land/bubbletea/v2"
)

// anyGen marks a workMsg that applies whatever project is open (a preference save, a probe).
const anyGen = -1

// Preferences and installed-app checks touch the disk. The UI goroutine never does that: the
// terminal loads preferences once before the UI starts and keeps them in uiState.prefs; saves and
// probes run as commands and hand their result back through a workMsg.

type seqCounter = atomic.Int64

// prefsNow is the cached preferences (loaded before the UI started and updated after each save).
// A model without a cache (tests) reads the file.
func (m Model) prefsNow() prefs {
	if m.st != nil && m.st.prefs != nil {
		return *m.st.prefs
	}
	return loadPrefs(m.prefsFile)
}

// savePrefs writes the preference change off the UI goroutine. apply mirrors the change into the
// cache. When the write has finished, done runs in Update with the error (nil = saved). Saves run
// one at a time in the order they were asked for: the next starts when the last has finished, so
// a later choice always lands last and none is lost.
func (m Model) savePrefs(fn func(map[string]any), apply func(*prefs), done func(Model, error) Model) Model {
	if m.sessionPrefsOnly {
		m.toast, m.toastAt = "Using defaults for this session. Retry reading preferences before saving.", m.ticks
		return m
	}
	if m.renderPrefs().damaged {
		return m.offerPrefsRecovery()
	}
	path := m.prefsFile
	cmd := func() tea.Msg {
		err := updatePrefs(path, fn)
		return workMsg{gen: anyGen, fn: func(m Model) Model {
			defer m.nextSave()
			if _, damaged := err.(*damagedPrefsError); damaged {
				p := m.renderPrefs()
				p.damaged, p.SetupDone = true, false
				m.st.prefs = &p
			}
			if err == nil && m.st != nil && m.st.prefs != nil && apply != nil {
				p := *m.st.prefs
				apply(&p)
				m.st.prefs = &p
			}
			if done != nil {
				return done(m, err).offerPrefsRecovery()
			}
			return m.offerPrefsRecovery()
		}}
	}
	if m.st.saving {
		m.st.saveQ = append(m.st.saveQ, cmd)
		return m
	}
	m.st.saving = true
	m.queue(cmd)
	return m
}

// nextSave starts the next waiting save, or marks saving as done.
func (m Model) nextSave() {
	if len(m.st.saveQ) == 0 {
		m.st.saving = false
		return
	}
	next := m.st.saveQ[0]
	m.st.saveQ = m.st.saveQ[1:]
	m.queue(next)
}

// toastSaveErr tells the owner a preference could not be saved.
func toastSaveErr(m Model, err error) Model {
	if err != nil {
		m.toast, m.toastAt = "Could not save your settings: "+plainReason(err), m.ticks
	}
	return m
}

// probe results (installed apps and command-line tools) are looked up off the UI goroutine.
type probeResult map[string]bool

func (m Model) probeCmd() tea.Cmd {
	return func() tea.Msg {
		res := probeResult{}
		for _, t := range terminalApps {
			if t.bundle != "" {
				res["app:"+t.bundle] = appByBundle(t.bundle)
			}
		}
		for _, a := range vscodeApps {
			res["app:"+a] = appInstalled(a)
		}
		for _, n := range []string{"claude", "codex"} {
			res["cli:"+n] = cliOnPath(n)
		}
		return workMsg{gen: anyGen, fn: func(m Model) Model {
			m.st.probes = res
			if m.view == "setup" && !m.su.touched {
				m = m.initProviders()
			}
			return m
		}}
	}
}

// renderPrefs never reads storage. Runtime preferences are loaded at startup;
// a model without that cache has no presentation preferences yet.
func (m Model) renderPrefs() prefs {
	if m.st != nil && m.st.prefs != nil {
		return *m.st.prefs
	}
	return prefs{}
}
