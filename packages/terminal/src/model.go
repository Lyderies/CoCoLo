package main

import (
	"fmt"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	tea "charm.land/bubbletea/v2"
	"charm.land/lipgloss/v2"
)

const (
	tickEvery      = 250 * time.Millisecond
	pollEvery      = 8 // ticks between core reads (2 s)
	idleBeforeOpen = time.Second
)

type tickMsg time.Time

// uiState is shared by every copy of the Model (a pointer): Render records
// the geometry it drew so mouse events can be hit-tested against it.
type uiState struct {
	bodyTop, maxScroll, maxUnitOff int
	inputTop, inputH, keyY         int
	navY                           int
	hits                           []rowHit // CoBit rows, y relative to bodyTop
	regions                        []region // clickable spots of the full-screen views (absolute y)
	reportMax                      int
	chOff, chMax                   int       // Changes window: first line shown and the largest first line
	queued                         []tea.Cmd // commands raised outside Update (connect), handed over by Update/Init
	prefs                          *prefs    // preferences loaded before the UI started (nil = read the file)
	probes                         probeResult
	seq                            seqCounter // read order: a read that started later is newer
	saving                         bool       // a preference save is running
	saveQ                          []tea.Cmd  // saves waiting for it, in order
}

// region is a clickable span on one screen row: a key to press, or a file path to open.
type region struct {
	y, x0, x1 int
	key, path string
	idx       int
}

type rowHit struct{ y0, y1, idx int }

type Model struct {
	goal                                                     *GoalData
	goalStep                                                 *GoalStep
	goalQuestions                                            []GoalQuestion
	goalReason                                               string
	goalLoaded                                               bool
	goalAbsent                                               bool
	goalChoiceFocus                                          bool
	goalChoice                                               int
	goalSel, goalQuestionSel, goalScroll, goalPart, goalItem int
	goalStepID, goalForm, goalText                           string
	routingDetails                                           bool
	sessionPrefsOnly                                         bool

	settingsReturn          string
	readerLines             []string
	readerTitle, readerBack string
	readerScroll            int
	forceNoMouse            bool

	th              Theme
	noColor         bool
	w, h            int
	ticks           int // 250 ms ticks since start
	lastKey         int // tick of last key
	input           string
	lines           []Line
	unitsUnknown    bool
	units           []Unit // active units from the core
	finished        int    // units that have finished
	state           State  // the core's state record
	health          []Finding
	dec             *Decision // the open decision, nil when none
	answeredID      string    // decision answered here, until the core confirms
	decSeen         int       // tick the open decision first appeared
	sent            []Line    // owner lines not yet in the core's query list
	detail          *UnitDetail
	changes         *Changes
	core            Core
	coreErr         string // plain reason the last read failed ("" = fine)
	firstRunRouting bool   // first run: the session opened; routing (returned providers only) comes next, then Home
	afterRun        bool   // the connect after an update/check/first run is in flight (its refusal replaces the gate)
	dial            func(Project) (Core, error)
	now             func() time.Time
	lastCopy        string                         // last text put on the clipboard (y)
	gen             int                            // project generation: results from an older one are dropped
	busy            int                            // core calls running off the UI loop (shows "working…")
	fetching        bool                           // the read slot is taken: a read, answer or ask is in flight (see syncSlot)
	reads           int                            // counted reads in flight
	muts            int                            // answers or asks in flight (at most one)
	mutQ            []func(Model) (Model, tea.Cmd) // answers or asks waiting for the one in flight
	connecting      bool                           // dialling the chosen project's core
	connFailed      bool                           // the last dial failed: it is retried with backoff
	connTries       int
	redialAt        int    // tick before which the dial is not retried
	appliedSeq      int64  // newest read already applied; older reads that land later are dropped
	modalID         string // the decision the open modal was opened for
	ensureKey       string
	retryAt         int            // tick before which a failed detail read is not tried again
	windows         WindowLauncher // opens or raises a project's own window (nil = switch in place)
	locked          bool           // this window is locked to its project: no switching
	focus           int            // 0 = input, 1 = units
	sel             int
	view            string // "home" | "details"
	modal           bool
	pending         bool // decision waiting for the owner
	decided         string
	cursor          int
	showWhy         bool
	owner           int
	compact         bool   // density: false = comfortable (default)
	mouse           bool   // mouse capture on (--no-mouse or Ctrl+O turns it off)
	scroll          int    // conversation lines scrolled up from the bottom
	unitOff         int    // first CoBit shown when the list is scrolled
	back            string // view to return to from Changes
	chSel           int    // selected file in Changes
	chScrolled      bool   // the owner scrolled the Changes list; the window no longer follows the selection
	chTop           int    // first content line shown while scrolled
	chNote          bool   // Enter was pressed on a file: show the core's not-available note
	toast           string
	toastAt         int       // tick the toast was set
	projects        []Project // projects with CoCoLo installed (the picker list)
	project         *Project  // the chosen project, nil before a choice
	pcur            int       // picker cursor
	prefsFile       string    // where "last_project" is saved ("" = nowhere)
	su              setupState
	routing         RoutingStore
	exists          func(string) bool   // app installed? (nil = look on disk)
	haveCLI         func(string) bool   // provider CLI installed? (nil = look on PATH)
	caps            map[string][]string // models each provider offers (nil = the built-in list)
	st              *uiState

	runCounts         *ReportCounts
	usageReport       *UsageReport
	capacity          *CapacityInfo
	reportScroll      int
	completed         []Unit
	control           *controlPrompt
	controlBusy       bool
	selectedID        string // detail identity survives active -> completed and reorder
	detailBack        string
	runSel            int
	install, settings *ScreenInfo
	wizard            *wizardLauncher
	fl                *flow // engine mode (U3b): the engine, its session and the flows; nil = the old wizard path
	gate              *sessionGate
	chosen            map[string]bool // providers setup.run reported (ONE-16); nil = no restriction
	eng               *engineScreen   // the engine run on screen (U3a); the client itself is held by the flows (U3b)
	wizardBusy        bool
	discover          func() []Project
	wizardNote        string
	installCur        int
	installDetails    bool
	settingsPage      string
	settingsCur       int
	coreRoutingChoice *Routing
	coreRoutingRaw    any
	coreRoutingReason string
	routingEditing    bool
}

// NewModel is a model with no core yet: empty screens until a core is attached.
func NewModel(noColor bool) Model {
	m := Model{noColor: noColor, w: 100, h: 30, view: "home", lastKey: -100, mouse: true, st: &uiState{}, now: time.Now}
	m.th = NewTheme(true, noColor)
	m.state = State{Ctx: -1, Window: -1, Input: -1, Output: -1, Cached: -1, HandoffReplies: -1}
	return m
}

// startProject sets the opening screen: --project opens that folder, one project opens
// directly, otherwise the picker (cursor on the last choice).
func (m Model) startProject(list []Project, flagPath, last string) Model {
	m.projects = list
	if flagPath != "" {
		absolute, err := filepath.Abs(flagPath)
		if err != nil {
			m.view = "picker"
			m.wizardNote = "The project path could not be made absolute. Supply the full project path."
			return m
		}
		p := newProject(absolute)
		m.project = &p
		return m.connect(p)
	}
	for i, p := range list {
		if p.Path == last {
			m.pcur = i
		}
	}
	if len(list) == 1 {
		m.project = &list[0]
		return m.connect(list[0])
	}
	if len(list) == 0 && m.fl != nil { // ONE-1: nothing set up yet: first-run setup through the engine
		m.fl.firstRun = true
		m.gate, m.view = &sessionGate{Kind: "starting", Text: "Getting ready to set up CoCoLo..."}, "gate"
		return m
	}
	m.view = "picker"
	if len(list) == 0 && m.wizard != nil {
		m.view = "install"
		m.installCur = 2
	}
	return m
}

func (m Model) projectRoot() string {
	if m.project == nil {
		return ""
	}
	return m.project.Path
}

func (m Model) projectName() string {
	if m.project == nil {
		return "no project"
	}
	return m.project.Name
}

func (m Model) choose(i int) Model {
	p := m.projects[i]
	if m.windows != nil {
		m.pcur = i
		return m.openWindow(p)
	}
	m.project, m.pcur, m.view = &p, i, "home"
	m = m.saveLast(p.Path)
	return m.connect(p)
}

// saveLast remembers the chosen project, off the UI goroutine; a failure is shown.
func (m Model) saveLast(path string) Model {
	return m.savePrefs(func(r map[string]any) { r["last_project"] = path }, func(p *prefs) { p.LastProject = path }, toastSaveErr)
}

func (m Model) pickerKey(s string) (tea.Model, tea.Cmd) {
	n := len(m.projects)
	switch s {
	case "up", "k":
		if n > 0 {
			m.pcur = (m.pcur + n - 1) % n
		}
	case "down", "j":
		if n > 0 {
			m.pcur = (m.pcur + 1) % n
		}
	case "enter":
		if n > 0 {
			m = m.choose(m.pcur)
		}
	case "esc":
		if m.project != nil {
			m.view = "home"
		}
	case "q":
		return m, tea.Quit
	}
	return m, nil
}

// pickerView: name, path, installed version and last used, one row per project.
func (m Model) pickerView(bodyH int) []string {
	if len(m.projects) == 0 {
		return m.box("Choose a project", m.th.PillKotare, []string{
			m.th.Text.Render("No project with CoCoLo installed was found."),
			"",
			m.th.Text.Render("To set one up, open a terminal in your CoCoLo folder and run: ./setup.sh /path/to/project"),
			m.th.Muted.Render("This screen never runs setup. Already installed? Start with: cocolo-terminal-proto --project /path/to/project"),
		}, m.w, bodyH, false, true)
	}
	now := time.Now()
	nameW := 8
	for _, p := range m.projects {
		nameW = max(nameW, len([]rune(p.Name)))
	}
	nameW = min(nameW, 28)
	lines := []string{m.th.Nav.Render(pad("  Name", nameW+2) + "  " + pad("Version", 9) + pad("Last used", 11) + "Path")}
	for i, p := range m.projects {
		mark, st := "  ", m.th.Text
		if i == m.pcur {
			mark, st = "▶ ", m.th.Tui
		}
		last := ""
		if m.prefsLast(p) {
			last = " (last chosen)"
		}
		lines = append(lines, st.Render(mark+pad(p.Name, nameW)+"  "+pad("v"+p.Version, 9)+pad(ago(p.LastUsed, now), 11)+p.Path+last))
	}
	return m.box("Choose a project (CoCoLo installed)", m.th.PillKotare, lines, m.w, bodyH, false, false)
}

func (m Model) prefsLast(p Project) bool {
	return m.prefsFile != "" && m.renderPrefs().LastProject == p.Path
}

func (m Model) Init() tea.Cmd {
	if m.fl != nil {
		return tea.Batch(tea.RequestBackgroundColor, tick(), m.fetchCmd(), m.drain(), m.fl.startCmd())
	}
	return tea.Batch(tea.RequestBackgroundColor, tick(), m.fetchCmd(), m.drain())
}

var tick = func() tea.Cmd { return tea.Tick(tickEvery, func(t time.Time) tea.Msg { return tickMsg(t) }) }

func (m Model) canOpenDecision() bool {
	return m.pending && !m.modal && m.control == nil && !m.controlBusy && m.input == "" && m.view == "home" &&
		time.Duration(m.ticks-m.lastKey)*tickEvery >= idleBeforeOpen &&
		time.Duration(m.ticks-m.decSeen)*tickEvery >= idleBeforeOpen
}

func (m Model) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	n, cmd := m.update(msg)
	nm, ok := n.(Model)
	if !ok {
		return n, cmd
	}
	nm, ec := nm.needDetail()
	if extra := nm.drain(); extra != nil || ec != nil {
		return nm, tea.Batch(cmd, ec, extra)
	}
	return nm, cmd
}

func (m Model) update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.PasteMsg:
		if m.view == "goal_form" {
			m.goalText = m.limitGoalInput(m.goalText + msg.Content)
			return m, nil
		}
		if m.textInputFocused() {
			m.input += stripControl(msg.Content)
		}
	case tea.WindowSizeMsg:
		m.w, m.h = msg.Width, msg.Height
	case tea.BackgroundColorMsg:
		m.th = NewTheme(msg.IsDark(), m.noColor)
		m = m.applyPersonal()
	case snapMsg:
		if msg.id != m.gen { // a read from a project we have left
			return m, nil
		}
		if msg.counted { // this read held the slot; other holders keep theirs
			m.reads = max(0, m.reads-1)
			m.syncSlot()
		}
		if msg.seq != 0 && msg.seq <= m.appliedSeq { // an older read that landed late
			return m, nil
		}
		if msg.seq > m.appliedSeq {
			m.appliedSeq = msg.seq
		}
		return m.apply(msg.snap, msg.err), nil
	case wizardProjectsMsg:
		if msg.gen != m.gen {
			return m, nil
		}
		m.projects = msg.projects
		if !m.locked {
			m = m.startProject(msg.projects, "", m.renderPrefs().LastProject)
			m.view = "install"
		}
		return m, nil
	case flowReadyMsg:
		if msg.err != nil && m.project == nil {
			m.gate, m.view = msg.err, "gate"
			return m, nil
		}
		return m, nil
	case engineEventMsg:
		return m.engineEvent(msg)
	case engineHandoverDoneMsg:
		return m, nil
	case wizardDoneMsg:
		m.wizardBusy = false
		m.view = "install"
		m.install = nil
		m.wizardNote = "The wizard finished. Refresh the checks before another install."
		if msg.failed {
			m.wizardNote = "The wizard stopped or was cancelled. Its reason is on the real terminal; refresh the checks before trying again."
		}
		if m.project != nil && m.dial != nil {
			m = m.connect(*m.project)
		}
		if msg.action == "setup" && m.discover != nil {
			discover, gen := m.discover, m.gen
			return m, func() tea.Msg { return wizardProjectsMsg{projects: discover(), gen: gen} }
		}
		return m, nil
	case workMsg:
		if msg.gen != m.gen && msg.gen != anyGen {
			return m, nil
		}
		m.busy = max(0, m.busy-1)
		return msg.fn(m), nil
	case connMsg:
		return m.onConn(msg)
	case tickMsg:
		m.ticks++
		// ONE-1/ONE-16: the first run starts once the Python-free preferences are done (view is no longer "setup").
		if m.fl != nil && m.fl.firstRun && m.project == nil && m.eng == nil && m.view != "setup" && m.gate != nil &&
			m.gate.Kind == "starting" && m.fl.isReady() {
			nm, cmd := m.startRun("setup.run", nil)
			return nm, tea.Batch(cmd, tick())
		}
		if m.canOpenDecision() {
			m.modal, m.cursor, m.showWhy = true, 0, false
			if m.dec != nil {
				m.modalID = m.dec.ID
			}
		}
		if m.core == nil && m.connFailed && !m.connecting && m.project != nil && m.dial != nil && m.ticks >= m.redialAt {
			return m.redial(), tea.Batch(tick(), m.drain())
		}
		if m.ticks%pollEvery == 0 && !m.fetching && m.core != nil {
			m, read := m.startRead()
			return m, tea.Batch(tick(), read)
		}
		return m, tick()
	case openedMsg:
		m.toast, m.toastAt = msg.text, m.ticks
		if msg.reader != nil {
			m.readerBack, m.view = m.view, "reader"
			m.readerLines = msg.reader
			m.readerTitle = msg.title
			m.readerScroll = 0
		}
	case tea.KeyPressMsg:
		m.lastKey = m.ticks
		return m.key(msg)
	case tea.MouseMsg:
		return m.mouseEvent(msg)
	}
	return m, nil
}

func (m Model) clock() string { return clockOf(m.now()) }

// options are the open decision's choices ("" text = none open).
func (m Model) options() []Option {
	if m.dec == nil {
		return nil
	}
	return m.dec.Options
}

func (m Model) key(k tea.KeyPressMsg) (tea.Model, tea.Cmd) {
	s := k.String()
	if m.view == "engine" {
		return m.engineKey(s)
	}
	if m.view == "gate" {
		if s == "ctrl+c" {
			return m, tea.Quit
		}
		return m.gateKey(s)
	}
	if s == "ctrl+c" {
		return m, tea.Quit
	}
	if m.view == "prefs_recovery" {
		return m.prefsRecoveryKey(s)
	}
	if m.view == "reader" && m.readerBack == "prefs_recovery" {
		return m.readerKey(s)
	}
	if m.view == "settings" && m.settingsPage == "routing_saved" && !(k.Code >= tea.KeyF1 && k.Code <= tea.KeyF5) {
		return m.settingsKey(s)
	}
	if s == "ctrl+h" || s == "ctrl+s" {
		return m, nil
	}
	if s == "q" && !m.textInputFocused() && !m.modal && !m.qBack() {
		return m, tea.Quit
	}
	if s == "ctrl+o" {
		if m.prefsFile != "" {
			return m.userSetting("mouse", !m.mouse), nil
		}
		m.mouse = !m.mouse
		return m, nil
	}
	if m.control != nil {
		return m.controlKey(s)
	}
	if m.view == "setup" && k.Code == tea.KeyF5 && m.prefsFile != "" {
		m.settingsReturn = "setup"
		m.settingsPage = ""
		m.settingsCur = 0
		m.view = "settings"
		return m, nil
	}
	if m.view == "setup" {
		return m.setupKey(s)
	}
	if m.view == "goal_form" {
		return m.goalFormKey(k)
	}
	if m.view == "picker" {
		return m.pickerKey(s)
	}
	if m.view == "install" && m.wizard != nil && k.Mod == 0 && !(k.Code >= tea.KeyF1 && k.Code <= tea.KeyF5) {
		return m.installKey(s)
	}
	if m.view == "settings" && !m.modal && k.Mod == 0 && includes([]string{"up", "down", "k", "j", "home", "end", "pgup", "pgdown", "enter", "space", " ", "esc"}, s) {
		return m.settingsKey(s)
	}
	if !m.modal {
		if k.Code >= tea.KeyF1 && k.Code <= tea.KeyF5 {
			return m.navigateScreen(int(k.Code-tea.KeyF1) + 1), nil
		}
		if k.Code >= '1' && k.Code <= '5' && (k.Mod&tea.ModAlt != 0 || (k.Mod == 0 && !m.textInputFocused())) {
			return m.navigateScreen(int(k.Code - '0')), nil
		}
		if includes([]string{"goal", "goal_step", "decisions"}, m.view) {
			return m.goalKey(s)
		}
		if !m.textInputFocused() {
			switch s {
			case "a":
				return m.openSetup(), nil
			case "tab":
				if m.view == "home" { // CoBits keeps Tab's focus-toggle meaning.
					m.focus = 0
					return m, nil
				}
				if !m.locked {
					m.view = "picker"
				}
				return m, nil
			case "g":
				if m.view == "home" {
					m.view = "goal"
					m.goalScroll = 0
					return m, nil
				}
				m.back, m.view, m.changes = m.view, "changes", nil
				return m, nil
			case "c":
				if includes([]string{"home", "runs", "usage", "install", "settings", "help"}, m.view) {
					m.back, m.view, m.changes = m.view, "changes", nil
					return m, nil
				}
			case "?":
				m.view = "help"
				return m, nil
			}
		}
	}
	if m.modal && m.modalID != "" && (m.dec == nil || m.dec.ID != m.modalID) {
		m.modal = false // the decision this modal showed is gone or was replaced: nothing is answered by accident
		return m, nil
	}
	if m.modal {
		opts := m.options()
		if len(opts) == 0 {
			m.modal = false
			return m, nil
		}
		switch s {
		case "up":
			m.cursor = (m.cursor + len(opts) - 1) % len(opts)
		case "down":
			m.cursor = (m.cursor + 1) % len(opts)
		case "?":
			m.showWhy = !m.showWhy
		case "esc": // later: stays pending, hand-offs held
			m.modal = false
		case "enter":
			if m.cursor >= len(opts) {
				m.cursor = 0
			}
			return m.answer(opts[m.cursor])
		}
		return m, nil
	}
	if s == "ctrl+t" {
		if m.prefsFile != "" {
			return m.userSetting("density", densityName(!m.compact)), nil
		}
		m.compact = !m.compact
		return m, nil
	}
	if m.view == "help" {
		switch s {
		case "esc", "enter", "q", "f1":
			m.view = "home"
		}
		return m, nil
	}
	switch m.view {
	case "goal", "goal_step", "decisions":
		return m.goalKey(s)
	case "reader":
		return m.readerKey(s)
	case "runs":
		return m.runsKey(s)
	case "usage":
		switch s {
		case "esc":
			m.view = "home"
		case "up", "k":
			m.reportScroll = max(0, m.reportScroll-1)
		case "down", "j":
			m.reportScroll = min(m.st.reportMax, m.reportScroll+1)
		case "pgdown":
			m.reportScroll = min(m.st.reportMax, m.reportScroll+max(1, m.h-8))
		case "pgup":
			m.reportScroll = max(0, m.reportScroll-max(1, m.h-8))
		case "home":
			m.reportScroll = 0
		case "end":
			m.reportScroll = m.st.reportMax
		}
		return m, nil
	case "install", "settings":
		if s == "esc" {
			m.view = "home"
		}
		return m, nil
	case "details":
		switch s {
		case "c":
			if u, ok := m.selUnit(); ok {
				return m.requestControl("unit.cancel", u.ID)
			}
		case "esc", "q":
			m.view = m.detailBack
			if m.view == "" {
				m.view = "home"
			}
			m.selectedID = ""
		case "enter":
			m.view = "cobit"
		case "o":
			return m.openResult()
		case "y":
			return m.copyKey()
		case "z":
			if m.prefsFile != "" {
				return m.userSetting("density", densityName(!m.compact)), nil
			}
			m.compact = !m.compact
		}
		return m, nil
	case "cobit":
		switch s {
		case "c":
			if u, ok := m.selUnit(); ok {
				return m.requestControl("unit.cancel", u.ID)
			}
		case "esc", "q":
			m.view = "details"
		case "o":
			return m.openResult()
		case "y":
			return m.copyKey()
		case "m":
			if u, ok := m.selUnit(); ok {
				m.toast, m.toastAt = m.messageToast(u), m.ticks
			}
		}
		return m, nil
	case "changes":
		n := m.nChanges()
		switch s {
		case "esc", "q", "f2":
			m.view = m.back
			if m.view == "" || m.view == "changes" {
				m.view = "home"
			}
		case "up", "k":
			m.chSel, m.chNote, m.chScrolled = max(0, m.chSel-1), false, false
		case "down", "j":
			m.chSel, m.chNote, m.chScrolled = min(max(0, n-1), m.chSel+1), false, false
		case "pgup", "pgdown", "space", " ", "home", "g", "end", "G":
			m.Render() // refresh the window limits
			page := max(1, m.h-9)
			top := m.st.chOff
			switch s {
			case "pgup":
				top -= page
			case "pgdown", "space", " ":
				top += page
			case "home", "g":
				top = 0
			default:
				top = m.st.chMax
			}
			m.chTop, m.chScrolled = max(0, min(top, m.st.chMax)), true
		case "enter":
			if n > 0 {
				m.chNote = true // decision 697: no diff is fetched; Enter shows the note
			}
		case "y":
			return m.copyKey()
		case "o":
			return m.openFile(m.changeFile(m.chSel).Path)
		}
		return m, nil
	}
	if m.focus == 1 {
		methods := map[string]string{"p": "control.pause", "r": "control.resume", "h": "control.handoff", "s": "control.stop"}
		if method := methods[s]; method != "" {
			return m.requestControl(method, "")
		}
	}
	switch s {
	case "ctrl+d":
		if m.pending {
			m.modal, m.cursor, m.showWhy = true, 0, false
			if m.dec != nil {
				m.modalID = m.dec.ID
			}
		}
		if m.core == nil && m.connFailed && !m.connecting && m.project != nil && m.dial != nil && m.ticks >= m.redialAt {
			return m.redial(), tea.Batch(tick(), m.drain())
		}
	case "pgup", "pgdown":
		m.Render() // refresh the scroll limits
		if s == "pgup" {
			m.scroll = min(m.st.maxScroll, m.scroll+5)
		} else {
			m.scroll = max(0, m.scroll-5)
		}
	case "tab":
		m.focus = 1 - m.focus
	case "esc":
		m.focus = 0
	case "up":
		if m.focus == 1 && m.sel > 0 {
			m.sel--
		}
	case "down":
		if m.focus == 1 && m.sel < len(m.units)-1 {
			m.sel++
		}
	case "enter":
		if m.focus == 1 {
			if u, ok := m.selUnit(); ok {
				m = m.openUnit(u, "home")
			}
		} else if t := strings.TrimSpace(m.input); t != "" {
			return m.ask(t)
		}
	case "backspace":
		if r := []rune(m.input); len(r) > 0 && m.focus == 0 {
			m.input = string(r[:len(r)-1])
		}
	default:
		if m.focus == 1 && s == "z" {
			if m.prefsFile != "" {
				return m.userSetting("density", densityName(!m.compact)), nil
			}
			m.compact = !m.compact
		} else if m.focus == 1 && s == "y" {
			return m.copyKey()
		} else if m.focus == 1 && s == "c" {
			m.back, m.view, m.changes = "home", "changes", nil
		} else if m.focus == 1 && s == "d" {
			if u, ok := m.selUnit(); ok {
				m = m.openUnit(u, "home")
			}
		} else if m.focus == 0 && k.Text != "" {
			m.input += k.Text
		}
	}
	return m, nil
}

func (m Model) messageToast(u Unit) string {
	if ok, why := canMessage(u); !ok {
		return "Message is off: " + why
	}
	return "Sending a message to a native agent needs a core method that does not exist yet"
}

func (m Model) openResult() (tea.Model, tea.Cmd) {
	u, _ := m.selUnit()
	rp := resultPath(u)
	if rp == "" {
		m.toast, m.toastAt = "No result file for this CoBit", m.ticks
		return m, nil
	}
	return m.openFile(rp)
}

// answer sends the owner's choice to the core (decision.answer) and shows it at once; the core's
// next read confirms it, and a refusal brings the decision back with the reason. The core gets the
// option exactly as it sent it; the screen shows the filtered text.
func (m Model) answer(o Option) (tea.Model, tea.Cmd) {
	m.modal = false
	if m.core == nil || m.dec == nil {
		return m, nil
	}
	id, text, opts := m.dec.ID, o.Text, m.opts()
	send := o.Send
	if send == "" {
		send = o.Text
	}
	prevDecided := m.decided
	m.pending, m.answeredID, m.decided = false, id, text
	return m.beginMutation(func(m Model) (Model, tea.Cmd) {
		st := m.st
		return m.spawn(func(c Core) func(Model) Model {
			if err := c.AnswerDecision(id, send); err != nil {
				if _, lost := err.(*UncertainError); lost { // the reply was lost: it may have been applied
					return func(m Model) Model {
						m.toast, m.toastAt = "Not sure the answer arrived: reading the core to find out", m.ticks
						return m.endMutation().readToFindOut()
					}
				}
				return func(m Model) Model {
					m.pending, m.answeredID, m.decided = m.dec != nil, "", prevDecided
					m.toast, m.toastAt = "The answer was not accepted: "+plainReason(err), m.ticks
					return m.endMutation()
				}
			}
			sq := st.seq.Add(1)
			snap, err := c.Snapshot(opts)
			return func(m Model) Model {
				for i := range m.goalQuestions {
					if m.goalQuestions[i].ID == id {
						m.goalQuestions[i].Answered = text
					}
				}
				l := Line{"you", m.clock(), text + "."}
				m.lines, m.sent = append(m.lines, l), append(m.sent, l)
				m.scroll = 0
				m = m.endMutation()
				if sq <= m.appliedSeq { // a newer read already landed
					return m
				}
				m.appliedSeq = sq
				return m.apply(snap, err)
			}
		})
	})
}

// ask sends a typed line to the orchestrator (query.ask, forward); the reply arrives through the
// core's query list on a later read.
func (m Model) ask(t string) (tea.Model, tea.Cmd) {
	m.input, m.scroll = "", 0
	if m.core == nil {
		m.toast, m.toastAt = "Not connected to a core, so nothing was sent", m.ticks
		return m, nil
	}
	opts := m.opts()
	return m.beginMutation(func(m Model) (Model, tea.Cmd) {
		st := m.st
		return m.spawn(func(c Core) func(Model) Model {
			if err := c.Ask(t); err != nil {
				if _, lost := err.(*UncertainError); lost {
					return func(m Model) Model {
						m.toast, m.toastAt = "Not sure the message arrived: reading the core to find out", m.ticks
						return m.endMutation().readToFindOut()
					}
				}
				return func(m Model) Model {
					m.toast, m.toastAt = "The message was not sent: "+plainReason(err), m.ticks
					if m.input == "" {
						m.input = t
					}
					return m.endMutation()
				}
			}
			sq := st.seq.Add(1)
			snap, err := c.Snapshot(opts)
			return func(m Model) Model {
				l := Line{"you", m.clock(), redactMoney(t)}
				m.lines, m.sent = append(m.lines, l), append(m.sent, l)
				m = m.endMutation()
				if sq <= m.appliedSeq {
					return m
				}
				m.appliedSeq = sq
				return m.apply(snap, err)
			}
		})
	})
}

// ---- read slot ----
//
// Reading the core is admitted one at a time: a poll (or a read for a missing detail) starts only
// when no read and no answer or ask is in flight, and each completion releases only its own hold
// (reads and mutations are counted, so one finishing never frees another's slot). Answers and asks
// themselves run one at a time, in the order they were made: one made while another is in flight
// waits for it to finish.

func (m *Model) syncSlot() { m.fetching = m.reads+m.muts > 0 }

// startRead takes the slot for one counted read and returns its command.
func (m Model) startRead() (Model, tea.Cmd) {
	cmd := m.readCmd()
	if cmd == nil {
		return m, nil
	}
	m.reads++
	m.syncSlot()
	return m, cmd
}

// readToFindOut reads the core after a lost reply, unless the next answer or ask already will.
func (m Model) readToFindOut() Model {
	if m.fetching {
		return m
	}
	m, cmd := m.startRead()
	m.queue(cmd)
	return m
}

// beginMutation admits one answer or ask: start builds its command now, or when the one in flight
// has finished.
func (m Model) beginMutation(start func(Model) (Model, tea.Cmd)) (Model, tea.Cmd) {
	if m.muts > 0 {
		m.mutQ = append(append([]func(Model) (Model, tea.Cmd)(nil), m.mutQ...), start)
		return m, nil
	}
	m.muts++
	m.syncSlot()
	m, cmd := start(m)
	if cmd == nil { // nothing was sent (no core): release at once
		m = m.endMutation()
	}
	return m, cmd
}

// endMutation releases a finished answer's or ask's hold and starts the next one waiting.
func (m Model) endMutation() Model {
	m.muts = max(0, m.muts-1)
	m.syncSlot()
	if m.muts > 0 || len(m.mutQ) == 0 {
		return m
	}
	next := m.mutQ[0]
	m.mutQ = m.mutQ[1:]
	m, cmd := m.beginMutation(next)
	m.queue(cmd)
	return m
}

// ---------- rendering ----------

func (m Model) comfy() bool { return !m.compact }

func (m Model) gap() int {
	if m.compact {
		return 0
	}
	return 1
}

func (m Model) clipTo(s string, w int) string {
	return lipgloss.NewStyle().MaxWidth(w).Render(s)
}

func (m Model) clip(s string) string { return m.clipTo(s, m.w) }

func pad(s string, w int) string {
	if n := w - lipgloss.Width(s); n > 0 {
		return s + strings.Repeat(" ", n)
	}
	return s
}

// fitWords shortens s to width w on a word boundary, ending in an ellipsis.
func fitWords(s string, w int) string {
	if lipgloss.Width(s) <= w {
		return s
	}
	words := strings.Fields(s)
	for len(words) > 1 {
		words = words[:len(words)-1]
		if c := strings.Join(words, " ") + "…"; lipgloss.Width(c) <= w {
			return c
		}
	}
	r := []rune(s)
	if w < 2 {
		return ""
	}
	if len(r) > w-1 {
		r = r[:w-1]
	}
	return string(r) + "…"
}

// joinFit joins items while they fit in w; the last item is always kept.
func joinFit(items []string, sep string, w int) string {
	idx := fitIdx(items, lipgloss.Width(sep), w)
	out := make([]string, len(idx))
	for i, k := range idx {
		out[i] = items[k]
	}
	return strings.Join(out, sep)
}

// fitIdx returns the indexes joinFit keeps (the last item is always kept).
func fitIdx(items []string, sepW, w int) []int {
	if len(items) == 0 {
		return nil
	}
	last := len(items) - 1
	out := []int{}
	used := lipgloss.Width(items[last])
	for i, it := range items[:last] {
		if need := lipgloss.Width(it) + sepW; used+need <= w {
			out = append(out, i)
			used += need
		}
	}
	return append(out, last)
}

// box draws a thin rounded muted border with a title, 1 char of left/right
// padding and, when padV, one blank line at top and bottom. Content lines are
// padded to width; wrap re-flows long lines on word boundaries.
func (m Model) box(title string, ts lipgloss.Style, lines []string, w, h int, padV, wrap bool) []string {
	if w < 6 {
		w = 6
	}
	iw := w - 4
	b := m.th.Rule
	t := " " + fitWords(title, w-8) + " "
	top := b.Render("╭─") + ts.Render(t) + b.Render(strings.Repeat("─", max(0, w-3-lipgloss.Width(t)))+"╮")
	out := []string{top}
	row := func(s string) string {
		if lipgloss.Width(s) > iw {
			s = m.clipTo(s, iw)
		}
		return b.Render("│") + " " + pad(s, iw) + " " + b.Render("│")
	}
	var body []string
	for _, l := range lines {
		if wrap && lipgloss.Width(l) > iw {
			for _, p := range strings.Split(lipgloss.NewStyle().Width(iw).Render(l), "\n") {
				body = append(body, strings.TrimRight(p, " "))
			}
		} else {
			body = append(body, l)
		}
	}
	inner := h - 2
	if padV {
		inner -= 2
	}
	if inner < 1 {
		inner = 1
		padV = false
	}
	if len(body) > inner {
		body = body[:inner]
	}
	for len(body) < inner {
		body = append(body, "")
	}
	if padV {
		out = append(out, row(""))
	}
	for _, l := range body {
		out = append(out, row(l))
	}
	if padV {
		out = append(out, row(""))
	}
	out = append(out, b.Render("╰"+strings.Repeat("─", w-2)+"╯"))
	return out
}

func (m Model) View() tea.View {
	v := tea.NewView(m.Render())
	v.AltScreen = true
	if m.mouse {
		v.MouseMode = tea.MouseModeCellMotion
	}
	return v
}

func blanks(n int) []string { return make([]string, max(0, n)) }

func (m Model) Render() string {
	w, h := m.w, m.h
	if w < 20 {
		w = 20
	}
	m.w = w
	st := m.st
	if st == nil {
		st = &uiState{}
		m.st = st
	}
	st.hits = nil
	st.regions = nil
	full := !m.modal && (m.control != nil || m.view == "runs" || m.view == "usage" || m.view == "install" || m.view == "settings" || m.view == "details" || m.view == "picker" || m.view == "setup" || m.view == "engine" || m.view == "gate" || m.view == "cobit" || m.view == "changes" || m.view == "reader" || m.view == "prefs_recovery" || includes([]string{"goal", "goal_step", "decisions", "goal_form"}, m.view))
	var rows, tail, ib []string
	if full {
		// full-screen views want the room: one header line, no input box
		rows = []string{" " + m.th.Wordmark(false)[0] + "   " + m.badge(m.roleBird("orch"), "orch")}
		tail = []string{m.statusBar(), m.keyBar()}
	} else {
		rows = m.header()
		if m.bigHeader() {
			rows = append(rows, blanks(m.gap())...)
		}
		tail = blanks(m.gap())
		ib = m.inputBox()
		tail = append(tail, ib...)
		tail = append(tail, m.statusBar(), m.keyBar())
	}
	st.navY = -1
	if m.view != "setup" && m.view != "picker" {
		st.navY = len(rows)
		rows = append(rows, m.screenBar())
	}
	bodyH := h - len(rows) - len(tail)
	if bodyH < 3 {
		bodyH = 3
	}
	st.bodyTop = len(rows)
	st.inputTop, st.inputH = len(rows)+bodyH+m.gap(), len(ib)
	st.keyY = len(rows) + bodyH + len(tail) - 1
	var body []string
	switch {
	case m.control != nil:
		body = m.controlView(bodyH)
	case m.view == "help" && !m.modal:
		body = m.help(bodyH)
	case full && m.view == "picker":
		body = m.pickerView(bodyH)
	case full && m.view == "reader":
		body = m.readerView(bodyH)
	case full && m.view == "setup":
		body = m.setupView(bodyH)
	case full && m.view == "engine":
		body = m.engineView(bodyH)
	case full && m.view == "gate":
		body = m.gateView(bodyH)
	case m.modal:
		body = m.decisionModal(bodyH)
	case full && m.view == "cobit":
		body = m.cobitView(bodyH)
	case full && m.view == "changes":
		body = m.changesView(bodyH)
	case includes([]string{"goal", "goal_step", "decisions", "goal_form"}, m.view):
		body = m.goalView(bodyH)
	case m.view == "runs":
		body = m.runsView(bodyH)
	case m.view == "usage":
		body = m.usageView(bodyH)
	case m.view == "install":
		body = m.installView(bodyH)
	case m.view == "settings":
		body = m.settingsView(bodyH)
	case m.view == "prefs_recovery":
		body = m.prefsRecoveryView(bodyH)
	case m.view == "details":
		body = m.details(bodyH)
	default:
		body = m.home(bodyH)
	}
	for len(body) < bodyH {
		body = append(body, "")
	}
	body = body[:bodyH]
	all := append(append(rows, body...), tail...)
	for i := range all {
		all[i] = m.clip(all[i])
	}
	return strings.Join(all, "\n")
}

func (m Model) bigHeader() bool { return m.comfy() && m.h >= 28 }

func (m Model) header() []string {
	if !m.bigHeader() {
		return []string{" " + m.th.Wordmark(false)[0] + "   " + m.badge(m.roleBird("orch"), "orch")}
	}
	var out []string
	for i, r := range m.th.Wordmark(true) {
		if i == 1 {
			r += "    " + m.badge(m.roleBird("orch"), "orch")
		}
		out = append(out, " "+r)
	}
	return append(out, " "+m.th.Underline(max(2, m.w-2)))
}

var spinFrames = []string{"⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"}

func (m Model) spin() string { return spinFrames[m.ticks%len(spinFrames)] }

// pulse alternates a bright and a dim marker for items waiting on the owner.
func (m Model) pulse() string {
	if m.ticks/2%2 == 0 {
		return m.th.Attn.Render("●")
	}
	return m.th.Muted.Render("○")
}

// convLines builds the conversation; birds adds the 2-row head gutter (only
// when the pane is tall enough, so short terminals keep their text rows).
func (m Model) convLines(iw int, _ bool) []string {
	var conv []string
	// The speaker is a bird badge (the owner is plain "you"); no pixel heads below 24x24.
	const whoW = 14
	indent := whoW + 1 + 5 + 2
	wrapW := max(10, iw-indent)
	if len(m.lines) == 0 {
		conv = append(conv, m.th.Muted.Render(m.emptyConvText()))
	}
	for i, l := range m.lines {
		if i > 0 && m.comfy() {
			conv = append(conv, "")
		}
		who := pad(m.badge(m.roleBird(l.Who), l.Who), whoW)
		if l.Who == "you" {
			who = pad(m.th.Kea.Render("you"), whoW)
		}
		prefix := who + " " + m.th.Muted.Render(l.At) + "  "
		for n, t := range strings.Split(lipgloss.NewStyle().Width(wrapW).Render(l.Text), "\n") {
			t = m.th.Text.Render(strings.TrimRight(t, " "))
			if n == 0 {
				conv = append(conv, prefix+t)
			} else {
				conv = append(conv, strings.Repeat(" ", indent)+t)
			}
		}
	}
	if m.comfy() {
		conv = append(conv, "")
	}
	if m.state.Now == "" {
		return conv
	}
	now := m.th.Kotare.Render("now  ") + " " + m.th.Kotare.Render(m.spin()) + " " + m.th.Text.Render(m.state.Now)
	return append(conv, now)
}

func (m Model) home(bodyH int) []string {
	if !m.paneOn("conversation") {
		if !m.paneOn("cobits") {
			return m.box("Home", m.th.PillKotare, []string{"No panes selected. F5 Settings adds panes."}, m.w, bodyH, false, true)
		}
		var lines []string
		for i, u := range m.units {
			y := len(lines) + 1
			lines = append(lines, m.unitRows(i, u, m.w-4, false)...)
			m.st.hits = append(m.st.hits, rowHit{y, y, i})
		}
		return m.box("CoBits", m.th.PillKotare, lines, m.w, bodyH, false, false)
	}
	if !m.paneOn("cobits") {
		return m.box("Conversation", m.th.PillKea, m.convLines(m.w-4, false), m.w, bodyH, false, true)
	}
	gap := m.gap()
	iw := m.w - 4
	convMin := 4
	if m.comfy() {
		convMin = 6
	}
	extras := 1 + len(m.alertBanners()) // finished line and API alert banners
	if m.pending && !m.modal {
		extras++
	}
	n := len(m.units)
	// Pick the roomiest unit layout that fits: padding + second line, then
	// padding, then neither.
	type cfg struct{ pad, two bool }
	cfgs := []cfg{{false, false}}
	if m.comfy() {
		cfgs = []cfg{{true, true}, {true, false}, {false, false}}
	}
	cap := max(3, bodyH-gap-convMin)
	c := cfgs[len(cfgs)-1]
	for _, x := range cfgs {
		per := 1
		if x.two {
			per = 2
		}
		want := 2 + n*per + extras
		if x.pad {
			want += 2
		}
		if want <= cap {
			c = x
			break
		}
	}
	per := 1
	if c.two {
		per = 2
	}
	inner := cap - 2
	if c.pad {
		inner -= 2
	}
	show, more := n, 0
	if n*per+extras > inner {
		show = (inner - (extras - 1) - 1) / per
		if show < 1 {
			show = 0
		}
		more = n - show
	}
	m.st.maxUnitOff = more
	off := min(max(0, m.unitOff), more)
	var ul []string
	for _, text := range m.alertBanners() {
		ul = append(ul, m.th.Attn.Render("Attention: "+text))
	}
	if m.pending && !m.modal {
		ul = append(ul, m.pulse()+" "+m.th.Attn.Render("Decision waiting for you: "+fitWords(m.dec.Text, max(20, iw-34))+" (Ctrl+D to answer)"))
	}
	type ulHit struct{ y0, y1, idx int }
	var uh2 []ulHit
	for i := off; i < off+show; i++ {
		y0 := len(ul)
		ul = append(ul, m.unitRows(i, m.units[i], iw, c.two)...)
		uh2 = append(uh2, ulHit{y0, len(ul) - 1, i})
	}
	fin := fmt.Sprintf("%d finished", m.finished)
	if m.unitsUnknown {
		fin = "unknown"
	}
	if m.coreErr != "" {
		fin = "core not reachable"
	}
	if more > 0 {
		fin = fmt.Sprintf("+%d more CoBits (wheel, z density), %s", more, fin)
	}
	if m.unitsUnknown {
		ul = append(ul, m.th.Muted.Render("unknown"))
	} else {
		ul = append(ul, m.th.PillDone.Render(m.th.Pill("DONE"))+" "+m.th.Muted.Render(fin))
	}
	uh := 2 + len(ul)
	if c.pad {
		uh += 2
	}
	if uh > cap {
		uh = cap
	}
	if show == 0 && uh < cap {
		uh = cap
	}
	convH := bodyH - gap - uh
	conv := m.convLines(iw, convH >= 12)
	cpad := m.comfy() && convH >= 8
	ci := convH - 2
	if cpad {
		ci -= 2
	}
	maxSc := 0
	if len(conv) > ci && ci > 0 {
		maxSc = len(conv) - ci
		sc := min(m.scroll, maxSc)
		end := len(conv) - sc
		conv = append([]string{}, conv[end-ci:end]...)
		if sc < maxSc && ci >= 3 {
			conv[0] = m.th.Muted.Render(fmt.Sprintf("↑ %d more above (wheel or PgUp)", end-ci+1))
		}
		if sc > 0 && ci >= 3 {
			conv[len(conv)-1] = m.th.Muted.Render(fmt.Sprintf("↓ %d newer lines (wheel or PgDn)", sc+1))
		}
	}
	m.st.maxScroll = maxSc
	out := m.box("Conversation", m.th.PillKea, conv, m.w, convH, cpad, false)
	out = append(out, blanks(gap)...)
	base := len(out) + 1
	if c.pad {
		base++
	}
	for _, h := range uh2 {
		m.st.hits = append(m.st.hits, rowHit{base + h.y0, base + h.y1, h.idx})
	}
	return append(out, m.box("CoBits", m.th.PillKotare, ul, m.w, uh, c.pad, false)...)
}

func (m Model) unitRows(i int, u Unit, iw int, two bool) []string {
	return m.unitRows1(i, u, iw, two)
}

func (m Model) unitRows1(i int, u Unit, iw int, two bool) []string {
	if m.renderPrefs().Columns != nil {
		return m.customUnitRows(i, u, iw, two)
	}
	pst, label := m.pillFor(u)
	rawMark, mark := m.spin(), m.th.Kotare.Render(m.spin())
	state := u.State
	if state == "" {
		state = "state unknown"
	}
	if u.State == "waiting" {
		rawMark, mark, state = "●", m.pulse(), "waiting for you"
	}
	selected := m.focus == 1 && i == m.sel
	model := u.Kind // model names show only in setup
	dur := m.elapsedText(u)
	const modelW, durW = 8, 9
	pillW, pg := 0, 0
	if iw >= 60 {
		pillW, pg = 9, 2
	}
	tw := max(8, iw-4-2-modelW-2-durW-pillW-pg)
	title := fitWords(u.Title, tw)
	pillS, pillRaw := "", ""
	if pillW > 0 {
		pillRaw = "  " + pad(m.th.Pill(label), pillW)
		pillS = "  " + pst.Render(pad(m.th.Pill(label), pillW))
	}
	var first string
	if selected {
		bar := m.th.Bar.Render("▌")
		if m.th.NoColor {
			bar = ">"
		}
		body := " " + rawMark + " " + pad(title, tw) + "  " + pad(model, modelW) + pillRaw + "  " + pad(dur, durW)
		first = bar + m.th.Select.Width(iw-1).Render(body)
	} else {
		first = "  " + mark + " " + m.th.Text.Render(pad(title, tw)) + "  " + m.th.Muted.Render(pad(model, modelW)) + pillS + "  " + m.th.Muted.Render(pad(dur, durW))
	}
	if m.compact && iw >= 90 {
		first += " " + m.th.Muted.Render("last: "+fitWords(m.lastText(u), 24))
	}
	if !two {
		return []string{first}
	}
	return []string{first, "    " + m.badge(m.roleBird(u.Role), u.Role) + m.th.Muted.Render(" · "+state+" · last: "+m.lastText(u))}
}

func fmtDur(s int) string {
	if s < 60 {
		return fmt.Sprintf("%d s", s)
	}
	return fmt.Sprintf("%d m %02d s", s/60, s%60)
}

func (m Model) details(bodyH int) []string {
	u, ok := m.selUnit()
	if !ok {
		return m.box("CoBit", m.th.PillKotare, []string{m.th.Muted.Render("No CoBit selected.")}, m.w, bodyH, false, false)
	}
	what := u.Kind // model names show only in setup
	effort := u.Effort
	if effort == "" {
		effort = "none"
	}
	l := func(label, v string) string {
		return m.th.Nav.Render(fmt.Sprintf("%-10s", label)) + m.th.Text.Render(v)
	}
	state := u.State
	if state == "" {
		state = "unknown"
	}
	if e := m.elapsedSec(u); e >= 0 {
		state = fmt.Sprintf("%s for %s (started %s)", state, fmtDur(e), clockOf(u.Started))
	}
	lines := []string{
		l("CoBit", u.ID),
		l("What", what),
		l("Effort", effort),
		l("State", state),
		l("Doing now", m.lastText(u)),
		m.th.Nav.Render("Recent activity"),
	}
	act := m.activity(u.ID, 3)
	if len(act) == 0 {
		lines = append(lines, m.th.Muted.Render("  "+m.noActivityText()))
	}
	for _, a := range act {
		lines = append(lines, m.th.Muted.Render("  "+a))
	}
	res := "none recorded"
	if u.Result != "" {
		res = u.Result
	}
	lines = append(lines, l("Usage", m.runUsageText(u)), l("Project", "whole project: "+m.usageText()), l("Result", res),
		l("For", unknownText(strings.Join(u.Reqs, ", "))), l("Parent", unknownText(u.Parent)), l("Session", unknownText(u.Session)), l("Verdict", unknownText(u.Verdict)))
	return m.box(u.ID+"  "+u.Title, m.th.PillKotare, lines, m.w, bodyH, m.comfy() && len(lines)+4 <= bodyH, true)
}

func (m Model) decisionModal(bodyH int) []string {
	var out []string
	if m.view == "decisions" {
		out = append(out, m.th.Muted.Render("Child content · question from the core"))
	}
	if m.dec != nil && m.dec.Reason != "" {
		out = append(out, m.th.Text.Render("Why you are asked: "+m.dec.Reason))
	}
	out = append(out, "")
	for i, o := range m.options() {
		cur, st := "  ", m.th.Text
		if i == m.cursor {
			cur, st = "> ", m.th.Select
		}
		rec := ""
		if o.Recommended {
			rec = "  (recommended)"
		}
		out = append(out, st.Render(fmt.Sprintf("%s%d  %-28s%s", cur, i+1, o.Text, rec)))
		if (m.showWhy || i == m.cursor) && o.Why != "" {
			out = append(out, m.th.Muted.Render("       "+o.Why))
		}
	}
	if m.showWhy {
		out = append(out, "", m.th.Muted.Render("Details: asked by the orchestrator; your choice goes to the core and nothing else happens until you answer."))
	}
	out = append(out, "", m.th.Nav.Render("[?] details   [Up/Down] move   [Enter] choose   [Esc] later"))
	title := "Decision needed"
	if m.dec != nil {
		title += ": " + m.dec.Text
	}
	b := m.box(title, m.th.PillTui, out, m.w, bodyH, m.comfy() && len(out)+4 <= bodyH, true)
	return b
}

func (m Model) inputBox() []string {
	prompt := m.th.Nav.Render("> ")
	line := prompt + m.th.Text.Render(m.input) + "█"
	if m.focus == 1 {
		line = prompt + m.th.Muted.Render(m.input+" (CoBits focused; Esc to type)")
	}
	if m.compact {
		return []string{line}
	}
	return m.box("Type to the orchestrator, Enter to send", m.th.PillKea, []string{line}, m.w, 3, false, false)
}

func (m Model) contextPart() string {
	tok, win := m.state.Ctx, m.state.Window
	if tok < 0 {
		return m.th.Muted.Render("Context unknown")
	}
	st, label := m.th.ContextStyle(tok)
	if win <= 0 {
		return st.Render(fmt.Sprintf("Context %dk (window unknown) %s", tok/1000, label))
	}
	const barW = 10
	filled := min(barW, tok*barW/win)
	bar := strings.Repeat("#", filled) + strings.Repeat("-", barW-filled)
	return st.Render(fmt.Sprintf("Context %dk/%dk [%s] %s", tok/1000, win/1000, bar, label))
}

func (m Model) emptyConvText() string {
	if m.core == nil && m.locked {
		return "Not connected to the core yet. This window keeps trying; start the core and it will connect."
	}
	if m.core == nil {
		return "Not connected to a core. Start one, then pick the project again (Tab outside the input)."
	}
	return "Nothing has been said yet. Type below to talk to the orchestrator."
}

func (m Model) statusBar() string {
	if m.toast != "" && m.ticks-m.toastAt < 16 {
		return " " + m.th.Attn.Render(clean(m.toast))
	}
	parts := []string{}
	if m.statusOn("context") {
		parts = append(parts, m.contextPart())
	}
	if n := m.state.HandoffReplies; n >= 0 && m.statusOn("handoff") {
		parts = append(parts, m.th.Orch.Render(fmt.Sprintf("Hand-off ~%d", n)))
	}
	sess := m.state.Session
	if sess == "" || sess == "unknown" {
		sess = "session unknown"
	}
	if m.statusOn("session") {
		parts = append(parts, m.th.Muted.Render(m.projectName()+" · "+sess))
	}
	if len(m.state.Windows) == 0 && m.statusOn("windows") {
		parts = append(parts, m.th.Muted.Render("windows unknown"))
	}
	for _, w := range m.state.Windows {
		if !m.statusOn("windows") {
			continue
		}
		if w.Pct < 0 {
			parts = append(parts, m.th.Muted.Render(w.Label+" unknown"))
		} else {
			parts = append(parts, m.th.Muted.Render(fmt.Sprintf("%s %d%%", w.Label, w.Pct)))
		}
	}
	if st := m.state; st.Input >= 0 && st.Output >= 0 && m.statusOn("tokens") {
		parts = append(parts, m.th.Muted.Render("tokens "+kTokens(st.Input+st.Output)))
	} else if m.statusOn("tokens") {
		parts = append(parts, m.th.Muted.Render("tokens unknown"))
	}
	if len(m.health) > 0 && m.statusOn("health") {
		parts = append(parts, m.th.Attn.Render("Health: "+m.health[0].Text))
	}
	if m.coreErr != "" {
		parts = append([]string{m.th.Attn.Render(m.coreErr)}, parts...)
	}
	if m.busy > 0 || m.connecting {
		parts = append([]string{m.th.Attn.Render("working…")}, parts...)
	}
	if !m.mouse {
		parts = append(parts, m.th.Attn.Render("Mouse off: select text normally"))
	}
	return " " + joinFit(parts, m.th.Muted.Render(" │ "), m.w-1)
}

type kitem struct{ label, key string } // key "" = label only, not clickable

func (m Model) qBack() bool {
	switch m.view {
	case "details", "cobit", "changes", "help", "reader", "goal", "goal_step", "decisions", "goal_form":
		return true
	}
	return false
}

func (m Model) mouseLabel() string {
	if m.mouse {
		return "Ctrl+O mouse: on"
	}
	return "Ctrl+O mouse: off"
}

func (m Model) keyItems() []kitem {
	mode := "comfy"
	if m.compact {
		mode = "compact"
	}
	mouse := kitem{m.mouseLabel(), "ctrl+o"}
	quit := kitem{"Ctrl+C quit", ""}
	switch {
	case m.control != nil:
		return []kitem{{"Enter confirm", "enter"}, {"Esc back", "esc"}, {"q quit / Ctrl+C", "q"}}
	case m.modal:
		return []kitem{{"↑↓ move", ""}, {"Enter choose", "enter"}, {"? details", "?"}, {"Esc later", "esc"}, mouse, quit}
	case includes([]string{"goal", "goal_step", "decisions", "goal_form"}, m.view):
		return m.goalKeyItems()
	case m.view == "prefs_recovery":
		if m.renderPrefs().unreadable {
			return []kitem{{"r Retry", "r"}, {"d defaults this session", "d"}, {"q quit", "q"}}
		}
		return []kitem{{"↑↓ choose", ""}, {"Enter select", "enter"}, {"q quit", "q"}}
	case m.view == "setup":
		return m.setupKeyItems()
	case m.view == "install" && m.wizard != nil:
		return []kitem{{"↑↓ move", ""}, {"Enter open wizard", "enter"}, {"? details", "?"}, {"Tab pick", "tab"}, {"Esc back", "esc"}, quit}
	case m.view == "picker":
		k := []kitem{{"↑↓ move", ""}, {"Enter open", "enter"}}
		if m.project != nil {
			k = append(k, kitem{"Esc back", "esc"})
		}
		return append(k, mouse, kitem{"q quit / Ctrl+C", "q"})
	case m.textInputFocused():
		return []kitem{{"Enter send", "enter"}, {"Tab CoBits", "tab"}, {"Ctrl+T density: " + mode, "ctrl+t"}, mouse, {"Ctrl+D decision", "ctrl+d"}, quit}
	}
	// Put navigation first so the shortcuts remain visible without a mouse.
	k := []kitem{{"? help", "?"}, {"Tab pick", "tab"}, {"a setup", "a"}}
	if m.locked {
		k = []kitem{{"? help", "?"}, {"a setup", "a"}}
	}
	if m.view == "home" && m.focus == 1 {
		k = []kitem{{"? help", "?"}, {"Tab type", "tab"}, {"a setup", "a"}}
	}
	if m.qBack() {
		k = append([]kitem{{"q back", "q"}}, k...)
	}
	if m.view == "home" {
		k = append(k, kitem{"g Goal", "g"})
	}
	if includes([]string{"details", "cobit", "changes", "help", "reader"}, m.view) {
		k = append(k, kitem{"g changes", "g"})
	} else {
		k = append(k, kitem{"c changes", "c"})
	}
	switch {
	case m.view == "help":
		k = append(k, kitem{"Esc back", "esc"}, mouse)
	case m.view == "runs":
		k = append(k, kitem{"↑↓ select", ""}, kitem{"Enter details", "enter"}, kitem{"Esc Home", "esc"})
	case m.view == "usage" || m.view == "install" || m.view == "settings":
		k = append(k, kitem{"F1–F5 / 1–5 screens", ""}, kitem{"Esc Home", "esc"})
	case m.view == "details":
		k = append(k, kitem{"Enter open CoBit", "enter"}, kitem{"Esc back", "esc"}, kitem{"c cancel", "c"}, kitem{"o open result", "o"}, kitem{"y copy", "y"}, kitem{"z density: " + mode, "z"}, mouse)
	case m.view == "cobit":
		msg := kitem{"m Message (off)", "m"}
		if u, has := m.selUnit(); has {
			if ok, _ := canMessage(u); ok {
				msg = kitem{"m Message", "m"}
			}
		}
		k = append(k, kitem{"Esc back", "esc"}, msg, kitem{"c cancel", "c"}, kitem{"o open result", "o"}, kitem{"y copy", "y"}, mouse)
	case m.view == "changes":
		open := "o open file"
		if m.nChanges() > 0 && m.changeGroup(m.chSel).IsChild() {
			open = "o open owner's copy (may differ)"
		}
		k = append(k, kitem{"↑↓ select", ""}, kitem{"Enter note", "enter"}, kitem{open, "o"}, kitem{"y copy", "y"}, kitem{"Esc back", "esc"}, mouse)
	case m.focus == 1:
		k = append(k, kitem{"Enter/d details", "d"}, kitem{"z density", "z"}, kitem{"c changes", "c"}, kitem{"p pause", "p"}, kitem{"r resume", "r"}, kitem{"h hand off", "h"}, kitem{"s stop", "s"}, kitem{"↑↓ select", ""}, kitem{"y copy", "y"}, kitem{"Esc type", "esc"}, mouse, kitem{"Ctrl+D decision", "ctrl+d"})
	}
	if m.qBack() {
		return append(k, quit)
	}
	return append(k, kitem{"q quit / Ctrl+C", "q"})
}

// shownKeyItems are the key-bar items that fit the width, in order.
func (m Model) shownKeyItems() []kitem {
	all := m.keyItems()
	labels := make([]string, len(all))
	for i, k := range all {
		labels[i] = k.label
	}
	var out []kitem
	for _, i := range fitIdx(labels, 3, m.w-1) {
		out = append(out, all[i])
	}
	return out
}

func (m Model) keyBar() string {
	var labels []string
	for _, k := range m.shownKeyItems() {
		labels = append(labels, k.label)
	}
	return " " + m.th.Nav.Render(strings.Join(labels, "   "))
}

func (m Model) help(bodyH int) []string {
	t := func(s string) string { return m.th.Text.Render(s) }
	lines := []string{
		m.th.Nav.Render("Keys"),
		t("  F1 Home   F2 Runs & data   F3 Usage & health   F4 Install & update   F5 Settings"),
		t("  1–5 switch screens without text focus; Alt+1–5 also works. On macOS use fn for F-keys."),
		t("  CoBits focused: p pause, r resume, h hand off, s stop. In details: c cancel (confirmed)."),
		t("  Tab toggles input / CoBits; on other screens Tab picks a project. Esc returns to input. Up/Down select."),
		t("  Enter send, or open details    d details    z or Ctrl+T density    PgUp/PgDn scroll the conversation"),
		t("  Outside input: ? help, q back in sub-views / quit at top level, Home: g Goal, c Changes; a setup. Ctrl+C always quits."),
		t("  Ctrl+D answers a decision; Esc back or later."),
		t("  In details: Enter opens the CoBit view (m message, o open result).  c on Home or Runs shows Changes:"),
		t("  Changes lists the files each agent changed (no line-by-line diff yet; Enter says so).  o opens a file in your editor (a child's file opens the owner's copy, which may differ) (prefs.json file_opener)."),
		"",
		m.th.Nav.Render("Mouse"),
		t("  Click a CoBit to select it, click it again to open details. Click the input box to type."),
		t("  Click a pick-list option to choose it; click [Esc] later or outside the list to postpone."),
		t("  Click a path to open it in your editor; click a file row to select it, again for the note."),
		t("  Click any key-bar item. The wheel scrolls the conversation, or the CoBits list over it."),
		"",
		m.th.Nav.Render("Selecting text"),
		t("  Mouse capture blocks normal copy. Hold Option (macOS) or Shift to select text,"),
		t("  or press Ctrl+O to turn the mouse off (start with --no-mouse to keep it off)."),
	}
	return m.box("Help", m.th.PillKotare, lines, m.w, bodyH, m.comfy() && len(lines)+4 <= bodyH, true)
}

var escRe = regexp.MustCompile("\x1b\\[[0-9;?<>=]*[ -/]*[@-~]")

func (m Model) plainLines() []string {
	return strings.Split(escRe.ReplaceAllString(m.Render(), ""), "\n")
}

// ---------- mouse ----------

func (m Model) mouseEvent(msg tea.MouseMsg) (tea.Model, tea.Cmd) {
	if !m.mouse {
		return m, nil
	}
	mo := msg.Mouse()
	switch msg.(type) {
	case tea.MouseWheelMsg:
		return m.wheel(mo)
	case tea.MouseClickMsg:
		if mo.Button == tea.MouseLeft {
			return m.click(mo.X, mo.Y)
		}
	}
	return m, nil
}

func (m Model) wheel(mo tea.Mouse) (tea.Model, tea.Cmd) {
	if m.modal {
		return m, nil
	}
	switch m.view {
	case "reader":
		if mo.Button == tea.MouseWheelUp {
			return m.readerKey("up")
		}
		return m.readerKey("down")
	case "settings":
		if mo.Button == tea.MouseWheelUp {
			return m.settingsKey("up")
		}
		return m.settingsKey("down")
	case "usage":
		m.Render()
		if mo.Button == tea.MouseWheelUp {
			m.reportScroll = max(0, m.reportScroll-3)
		} else if mo.Button == tea.MouseWheelDown {
			m.reportScroll = min(m.st.reportMax, m.reportScroll+3)
		}
		return m, nil
	case "changes":
		if mo.Button == tea.MouseWheelUp {
			m.chSel, m.chScrolled = max(0, m.chSel-1), false
		} else if mo.Button == tea.MouseWheelDown {
			m.chSel, m.chScrolled = min(max(0, m.nChanges()-1), m.chSel+1), false
		}
		return m, nil
	}
	if m.view != "home" {
		return m, nil
	}
	lines := m.plainLines()
	d := 0
	switch mo.Button {
	case tea.MouseWheelUp:
		d = 1
	case tea.MouseWheelDown:
		d = -1
	default:
		return m, nil
	}
	top := -1
	for i, l := range lines {
		if strings.Contains(l, "╭─ CoBits ") {
			top = i
			break
		}
	}
	if top >= 0 && mo.Y >= top && mo.Y < m.st.inputTop {
		m.unitOff = min(max(0, m.unitOff-d), m.st.maxUnitOff)
	} else {
		m.scroll = min(max(0, m.scroll+3*d), m.st.maxScroll)
	}
	return m, nil
}

func keyMsg(s string) tea.KeyPressMsg {
	switch s {
	case "enter":
		return tea.KeyPressMsg{Code: tea.KeyEnter}
	case "esc":
		return tea.KeyPressMsg{Code: tea.KeyEscape}
	case "tab":
		return tea.KeyPressMsg{Code: tea.KeyTab}
	case "f1":
		return tea.KeyPressMsg{Code: tea.KeyF1}
	case "f2":
		return tea.KeyPressMsg{Code: tea.KeyF2}
	case "f3":
		return tea.KeyPressMsg{Code: tea.KeyF3}
	case "f4":
		return tea.KeyPressMsg{Code: tea.KeyF4}
	case "f5":
		return tea.KeyPressMsg{Code: tea.KeyF5}
	case "pgup":
		return tea.KeyPressMsg{Code: tea.KeyPgUp}
	case "pgdown":
		return tea.KeyPressMsg{Code: tea.KeyPgDown}
	case "up":
		return tea.KeyPressMsg{Code: tea.KeyUp}
	case "down":
		return tea.KeyPressMsg{Code: tea.KeyDown}
	case "ctrl+t", "ctrl+d", "ctrl+o", "ctrl+g", "ctrl+p", "ctrl+h", "ctrl+s":
		return tea.KeyPressMsg{Code: rune(s[5]), Mod: tea.ModCtrl}
	}
	return tea.KeyPressMsg{Code: rune(s[0]), Text: s}
}

func (m Model) click(x, y int) (tea.Model, tea.Cmd) {
	lines := m.plainLines() // also refreshes m.st
	st := m.st
	if y == st.navY && !m.modal && m.control == nil {
		for i, r := range m.screenRegions() {
			if x >= r[0] && x < r[1] {
				if i >= len(screenViews) {
					m.focus = 1 // An explicit navigation click preserves the draft.
					return m.key(keyMsg([]string{"?", "q"}[i-len(screenViews)]))
				}
				return m.navigateScreen(i + 1), nil
			}
		}
		return m, nil
	}
	if y == st.keyY {
		pos := 1
		for _, k := range m.shownKeyItems() {
			wd := lipgloss.Width(k.label)
			if x >= pos && x < pos+wd {
				if k.key == "" {
					return m, nil
				}
				return m.key(keyMsg(k.key))
			}
			pos += wd + 3
		}
		return m, nil
	}
	if m.control != nil {
		return m, nil
	}
	if m.modal {
		for i, o := range m.options() {
			if y < len(lines) && strings.Contains(lines[y], fmt.Sprintf("%d  %s", i+1, o.Text)) {
				m.cursor = i
				return m.key(keyMsg("enter"))
			}
		}
		if y < len(lines) {
			if c := strings.Index(lines[y], "[Esc] later"); c >= 0 {
				if x0 := lipgloss.Width(lines[y][:c]); x >= x0 && x < x0+11 {
					return m.key(keyMsg("esc"))
				}
			}
		}
		if y < st.bodyTop { // outside the list (header area)
			return m.key(keyMsg("esc"))
		}
		return m, nil
	}
	switch m.view {
	case "setup":
		return m.setupClick(y)
	case "prefs_recovery":
		for _, r := range st.regions {
			if r.key == "prefs_recovery" && y == r.y && x >= r.x0 && x < r.x1 {
				if m.settingsCur == r.idx {
					return m.prefsRecoveryKey("enter")
				}
				m.settingsCur = r.idx
				return m, nil
			}
		}
		return m, nil
	case "picker":
		i := y - st.bodyTop - 2 // box border + column heading
		if i >= 0 && i < len(m.projects) {
			if m.pcur == i {
				return m.key(keyMsg("enter"))
			}
			m.pcur = i
		}
		return m, nil
	case "settings":
		for _, r := range st.regions {
			if r.key == "setting" && y == r.y && x >= r.x0 && x < r.x1 {
				if m.settingsCur == r.idx {
					return m.settingsKey("enter")
				}
				m.settingsCur = r.idx
				return m, nil
			}
		}
		return m, nil
	case "install":
		for _, r := range st.regions {
			if r.key == "install-action" && y == r.y && x >= r.x0 && x < r.x1 {
				if m.installCur == r.idx {
					return m.installKey("enter")
				}
				m.installCur = r.idx
				return m, nil
			}
		}
		return m, nil
	case "runs":
		for _, r := range st.regions {
			if r.key == "run" && y == r.y {
				if m.runSel == r.idx {
					return m.runsKey("enter")
				}
				m.runSel = r.idx
				return m, nil
			}
		}
		return m, nil
	case "details":
		if y >= st.bodyTop && y < st.keyY {
			return m.key(keyMsg("enter"))
		}
		return m, nil
	case "cobit", "changes":
		// a path first (open), then the row/action it sits on
		for _, r := range st.regions {
			if y == r.y && x >= r.x0 && x < r.x1 && r.path != "" {
				return m.openFile(r.path)
			}
		}
		for _, r := range st.regions {
			if y == r.y && x >= r.x0 && x < r.x1 && r.path == "" {
				if r.key == "row" {
					if m.chSel == r.idx {
						return m.key(keyMsg("enter"))
					}
					m.chSel, m.chNote, m.chScrolled = r.idx, false, false
					return m, nil
				}
				return m.key(keyMsg(r.key))
			}
		}
		return m, nil
	}
	if m.view != "home" {
		return m, nil
	}
	if y >= st.inputTop && y < st.inputTop+st.inputH {
		m.focus = 0
		return m, nil
	}
	for _, h := range st.hits {
		if y >= st.bodyTop+h.y0 && y <= st.bodyTop+h.y1 {
			if m.focus == 1 && m.sel == h.idx {
				m = m.openUnit(m.units[h.idx], "home")
			} else {
				m.focus, m.sel = 1, h.idx
			}
			return m, nil
		}
	}
	return m, nil
}
