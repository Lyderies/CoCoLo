package main

// F4 is a wizard wrapper. Core replies are display/gating evidence, never executable paths.
import (
	"errors"
	"fmt"
	"io/fs"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"

	"charm.land/lipgloss/v2"

	tea "charm.land/bubbletea/v2"
)

type InstallGate struct {
	OK     bool
	Reason string
}
type InstallStatus struct {
	Installed, Reviewed, ControlProject string
	Gates                               map[string]InstallGate
}

var installGateIDs = []string{"clean_clone", "digest", "verdict", "suite", "no_child", "owner_allowed", "newer_version"}
var installGateNames = map[string]string{
	"clean_clone": "clean clone", "digest": "digest matches", "verdict": "review verdict", "suite": "test suite", "no_child": "no child running", "owner_allowed": "owner allowed the install script", "newer_version": "reviewed version is newer",
}

type wizardLauncher struct {
	script string // explicitly supplied by the reviewed package launcher / owner, never by an API reply
	exec   func(*exec.Cmd, tea.ExecCallback) tea.Cmd
}
type wizardDoneMsg struct {
	failed bool
	action string
}
type wizardProjectsMsg struct {
	projects []Project
	gen      int
}

func (m Model) reviewedRefusal() string {
	if m.coreErr != "" {
		return "Install checks could not be refreshed. Wait for the core to reconnect."
	}
	if m.install == nil || !m.install.Available || m.install.Install == nil {
		return "The reviewed installer is not connected yet. The core has not supplied reviewed install checks."
	}
	s := m.install.Install
	// Compare the authoritative project identity, without reading local project files.
	if s.ControlProject == "" || m.project == nil || filepath.Clean(m.project.Path) != filepath.Clean(s.ControlProject) {
		return "Reviewed install is available for the control project only. Pick the control project first."
	}
	if s.Reviewed == "" {
		return "No reviewed build is available. Wait for a reviewed build with a newer version."
	}
	if !newerInstallVersion(s.Reviewed, s.Installed) {
		return "The reviewed version must be newer than the installed version. Equal, older or unknown versions cannot be installed."
	}
	for _, id := range installGateIDs {
		g, known := s.Gates[id]
		if !known || !g.OK {
			why := clean(g.Reason)
			if why == "" {
				why = "This check has not passed yet."
			}
			return installGateNames[id] + ": " + why
		}
	}
	return ""
}

func (m Model) launchWizard(action string) (Model, tea.Cmd) {
	if m.wizardBusy {
		return m, nil
	}
	if m.fl != nil { // engine mode: the same wizard flow, in this window's one engine
		switch action {
		case "update":
			if m.project == nil {
				m.wizardNote = "Choose an installed project before updating it."
				return m, nil
			}
			if why := m.updateRefusal(); why != "" {
				m.wizardNote = why
				return m, nil
			}
			return m.startRun("update.run", map[string]any{"project": m.project.Path})
		case "reviewed":
			return m.reviewedViaEngine()
		case "setup":
			return m.startRun("setup.run", nil)
		}
	}
	if m.wizard == nil || m.wizard.script == "" || !filepath.IsAbs(m.wizard.script) {
		m.wizardNote = "The setup wizard is not configured. Start CoCoLo through the reviewed package launcher, or supply --setup-script with its full setup.sh path."
		return m, nil
	}
	args := []string{m.wizard.script}
	switch action {
	case "update":
		if m.project == nil {
			m.wizardNote = "Choose an installed project before updating it."
			return m, nil
		}
		if !filepath.IsAbs(m.project.Path) {
			m.wizardNote = "Update needs an absolute project path. Restart with --project and the full project path."
			return m, nil
		}
		if why := m.updateRefusal(); why != "" {
			m.wizardNote = why
			return m, nil
		}
		args = append(args, "--update", m.project.Path)
	case "setup": // wizard owns the project picker, checks and every install step
	case "reviewed":
		if why := m.reviewedRefusal(); why != "" {
			m.wizardNote = why
			return m, nil
		}
		args = append(args, "--reviewed-install", m.project.Path)
	default:
		m.wizardNote = "That action is not available here."
		return m, nil
	}
	c := legacyWizardCommand(args)
	run := m.wizard.exec
	if run == nil {
		run = tea.ExecProcess
	}
	m.wizardBusy = true
	m.wizardNote = "The wizard uses your real terminal. Enter your passphrase only at its own prompt."
	return m, run(c, func(err error) tea.Msg { return wizardDoneMsg{failed: err != nil, action: action} })
}

func (m Model) installKey(s string) (tea.Model, tea.Cmd) {
	switch s {
	case "up", "k":
		m.installCur = (m.installCur + 3) % 4
	case "down", "j":
		m.installCur = (m.installCur + 1) % 4
	case "1":
		m.installCur = 0
	case "3":
		m.installCur = 1
	case "4":
		m.installCur = 2
	case "2":
		m.wizardNote = "Recorded client checks refreshed. Run check-client from the owner terminal for live checks; no trial is enabled."
		return m, func() tea.Msg {
			if cmd := m.fetchCmd(); cmd != nil {
				return cmd()
			}
			return nil
		}
	case "?", "6":
		m.installDetails = !m.installDetails
		m.reportScroll = 0
	case "pgdown":
		m.reportScroll = min(m.st.reportMax, m.reportScroll+max(1, m.h-15))
	case "pgup":
		m.reportScroll = max(0, m.reportScroll-max(1, m.h-15))
	case "home":
		m.reportScroll = 0
	case "end":
		m.reportScroll = m.st.reportMax
	case "enter":
		if m.installCur == 3 {
			return m.installKey("2")
		}
		return m.launchWizard([]string{"update", "reviewed", "setup"}[m.installCur])
	case "tab":
		if !m.locked {
			m.view = "picker"
		}
	case "esc":
		if m.installDetails {
			m.installDetails = false
		} else {
			m.view = "home"
		}
	}
	return m, nil
}

func (m Model) installView(bodyH int) []string {
	if m.wizard == nil {
		return m.summaryView(bodyH)
	}
	wrap := func(lines []string) []string {
		var out []string
		for _, line := range lines {
			out = append(out, strings.Split(lipgloss.NewStyle().Width(max(1, m.w-4)).Render(line), "\n")...)
		}
		return out
	}
	s := (*InstallStatus)(nil)
	if m.install != nil {
		s = m.install.Install
	}
	installed, reviewed := "unknown", "unknown"
	if s != nil {
		installed, reviewed = clean(unknownText(s.Installed)), clean(unknownText(s.Reviewed))
	}
	prefix := []string{"Project: " + fitWords(clean(m.projectName()), 32) + " · Tab picks a project",
		"Installed: " + fitWords(installed, 16) + " · Available (reviewed): " + fitWords(reviewed, 16), ""}
	for i, label := range []string{"1 Update this project", "3 Reviewed install (control project only; gated)", "4 Set up another project", "2 Check clients (recorded results)"} {
		mark := "  "
		if i == m.installCur {
			mark = "> "
		}
		if m.st != nil {
			m.st.regions = append(m.st.regions, region{y: m.st.bodyTop + 1 + len(prefix), x0: 2, x1: m.w - 2, key: "install-action", idx: i})
		}
		prefix = append(prefix, mark+label)
	}
	prefix = append(prefix, "PgUp/PgDown scroll · ? details · Enter opens the real wizard", "")
	var lines []string
	if m.install != nil {
		if len(m.install.Clients) == 0 {
			lines = append(lines, "Clients: unknown. Run check-client from the owner terminal.")
		} else {
			lines = append(lines, m.install.Clients...)
		}
	}
	if m.wizardNote != "" {
		lines = append(lines, m.wizardNote, "")
	}
	if why := m.updateRefusalShown(); why != "" {
		lines = append(lines, why, "")
	}
	if s == nil {
		lines = append(lines, "The core does not report install gates yet.")
	}
	for _, id := range installGateIDs {
		g, known := InstallGate{}, false
		if s != nil {
			g, known = s.Gates[id]
		}
		status, why := "UNKNOWN", "The core has not supplied this check."
		if known {
			status = "NOT YET"
			why = clean(g.Reason)
			if g.OK {
				status = "ok"
			}
			if why == "" {
				why = "No further details reported."
			}
		}
		line := fmt.Sprintf("%s: %s", installGateNames[id], status)
		if m.installDetails || status != "ok" {
			line += " · " + why
		}
		lines = append(lines, line)
	}
	if why := m.reviewedRefusal(); why != "" {
		lines = append(lines, "Reviewed install unavailable: "+why)
	}
	lines = append(lines, "", "The wizard owns every setup step; signing stays at its prompt.",
		"5 Back up now: use the reviewed wizard's backup steps.")
	if m.installDetails && m.install != nil {
		lines = append(lines, redactMoneyLines(m.install.Lines)...)
	}
	lines = wrap(lines)
	room := max(1, bodyH-2-len(prefix))
	maximum := max(0, len(lines)-room)
	if m.st != nil {
		m.st.reportMax = maximum
	}
	off := min(max(0, m.reportScroll), maximum)
	return m.box("Install & update", m.th.PillKotare, append(prefix, lines[off:]...), m.w, bodyH, false, false)
}

func parseInstallStatus(res map[string]any) *InstallStatus {
	raw, ok := res["install"].(map[string]any)
	if !ok {
		return nil
	}
	s := &InstallStatus{Installed: str(raw["installed"]), Reviewed: str(raw["reviewed"]), ControlProject: str(raw["control_project"]), Gates: map[string]InstallGate{}}
	for id, v := range asMap(raw["gates"]) {
		g := asMap(v)
		s.Gates[id] = InstallGate{OK: g["ok"] == true, Reason: str(g["reason"])}
	}
	return s
}

// Numeric package versions only; absent or unsupported evidence closes install.
func newerInstallVersion(reviewed, installed string) bool {
	parse := func(v string) ([]uint64, bool) {
		parts := strings.Split(v, ".")
		if len(parts) != 3 {
			return nil, false
		}
		numbers := make([]uint64, 3)
		for i, part := range parts {
			if part == "" || (len(part) > 1 && part[0] == '0') {
				return nil, false
			}
			for _, c := range part {
				if c < '0' || c > '9' {
					return nil, false
				}
			}
			n, err := strconv.ParseUint(part, 10, 64)
			if err != nil {
				return nil, false
			}
			numbers[i] = n
		}
		return numbers, true
	}
	r, rok := parse(reviewed)
	i, iok := parse(installed)
	if !rok || !iok {
		return false
	}
	for k := range r {
		if r[k] != i[k] {
			return r[k] > i[k]
		}
	}
	return false
}

// controlAnswer is F4's one decision (F4-ONE, decision 825): whether this window's project is the control project, and whether
// that is known. The core's own install read decides when it exists; otherwise the engine's session.open answer for this same
// project (the 'older' gate has no core). Neither, or the two disagreeing, is unknown.
// Paths are compared after resolving symlinks (resolvedPath), as the engine's Path.resolve() does; a path that cannot be
// resolved makes the answer unknown (fail closed). Every decision (key handling, startRun) uses this one.
func (m Model) controlAnswer() (control, known bool) {
	return m.controlAnswerBy(resolvedPath)
}

// controlAnswerBy is controlAnswer with the path reading passed in: resolvedPath for decisions; lexicalPath only for the
// install screen's text (TERM-17: rendering reads no files), where the decision itself is taken again on Enter.
func (m Model) controlAnswerBy(resolve func(string) (string, bool)) (control, known bool) {
	if m.project == nil {
		return false, false
	}
	here, ok := resolve(m.project.Path)
	if !ok {
		return false, false
	}
	core, coreKnown := false, false
	if m.install != nil && m.install.Available && m.install.Install != nil && m.install.Install.ControlProject != "" {
		if m.coreErr != "" {
			return false, false // a core read that could not be refreshed is not trusted, nor overridden
		}
		named, ok := resolve(m.install.Install.ControlProject)
		if !ok {
			return false, false
		}
		core, coreKnown = here == named, true
	}
	eng, engKnown := false, false
	if g := m.gate; g != nil && g.Control != nil && g.Project != "" {
		if given, ok := resolve(g.Project); ok && given == here {
			eng, engKnown = *g.Control, true
		}
	}
	switch {
	case coreKnown && engKnown && core != eng:
		return false, false
	case coreKnown:
		return core, true
	case engKnown:
		return eng, true
	}
	return false, false
}

// updateUnknownText is F4's refusal when the control project cannot be identified (decisions 603, 607, 834): S33e's sentence,
// then the plain way to update a project that is not the control project. A real engine has no trusted control-project record
// yet, so at the 'older' gate this is what the owner sees.
const updateUnknownText = "The control project identity could not be checked, so Update is closed here and nothing was changed. " +
	"If this is not the control project, update it from the CoCoLo folder with ./setup.sh --update and this project's path; " +
	"the control project updates only through a reviewed install."

// resolvedPath is Python's Path.resolve() (non-strict): the absolute path with every symlink of its existing part resolved and
// any missing tail kept as written. Any error other than a missing component (a loop, no permission, a file in the middle)
// is reported as not resolvable (ok false), and callers fail closed.
func resolvedPath(p string) (string, bool) {
	abs, err := filepath.Abs(p)
	if err != nil {
		return "", false
	}
	cur, rest := abs, ""
	for {
		real, err := filepath.EvalSymlinks(cur)
		if err == nil {
			return filepath.Join(real, rest), true
		}
		if !errors.Is(err, fs.ErrNotExist) {
			return "", false
		}
		parent := filepath.Dir(cur)
		if parent == cur {
			return abs, true
		}
		rest = filepath.Join(filepath.Base(cur), rest)
		cur = parent
	}
}

// lexicalPath is the install screen's path reading: cleaned only, no file reads (TERM-17).
func lexicalPath(p string) (string, bool) { return filepath.Clean(p), true }

func (m Model) updateRefusal() string { return m.updateRefusalBy(resolvedPath) }

// updateRefusalShown is the install screen's line: the same rule without reading files (TERM-17). Enter decides with
// updateRefusal (symlinks resolved), so a symlinked control project is still refused there, with its own note.
func (m Model) updateRefusalShown() string { return m.updateRefusalBy(lexicalPath) }

func (m Model) updateRefusalBy(resolve func(string) (string, bool)) string {
	ctl, known := m.controlAnswerBy(resolve)
	if !known {
		return updateUnknownText
	}
	if ctl {
		return "The control project updates only through a reviewed install. Choose 3 Reviewed install."
	}
	return ""
}
