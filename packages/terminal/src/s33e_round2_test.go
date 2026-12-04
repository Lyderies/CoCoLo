package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"

	tea "charm.land/bubbletea/v2"
	"golang.org/x/sys/unix"
)

// TERM-14.R2.CONTROL: even a candidate setup script must never update control.
func TestS33eR2ControlUpdate(t *testing.T) {
	m := s33eModel()
	calls := 0
	m.wizard.exec = func(*exec.Cmd, tea.ExecCallback) tea.Cmd { calls++; return func() tea.Msg { return nil } }
	n, cmd := m.launchWizard("update")
	if cmd != nil || calls != 0 || !strings.Contains(n.wizardNote, "The control project updates only through a reviewed install") {
		t.Fatalf("plain control update escaped: calls=%d note=%q", calls, n.wizardNote)
	}
	mustContain(t, "control update screen", screen(n, 120, 40), "3 Reviewed install", "The control project updates only through a reviewed install")
	m.project.Path = "/ordinary"
	_, cmd = m.launchWizard("update")
	if cmd == nil || calls != 1 {
		t.Fatal("ordinary project lost wizard update")
	}
	for _, missing := range []bool{false, true} {
		n = m
		if missing {
			n.install = nil
		} else {
			n.coreErr = "disconnected"
		}
		_, cmd = n.launchWizard("update")
		if cmd != nil || calls != 1 {
			t.Fatal("unknown/stale control identity allowed an update")
		}
	}
}

// TERM-14.R2.VERSION: a passed digest gate cannot authorize an equal version.
func TestS33eR2NewerVersion(t *testing.T) {
	for _, version := range []string{"0.4.0", "0.3.99", "", "invalid", "0.4.0+newdigest"} {
		m := s33eModel()
		m.install.Install.Reviewed = version
		if why := m.reviewedRefusal(); !strings.Contains(why, "newer") {
			t.Errorf("%q accepted or reason hidden: %q", version, why)
		}
	}
	m := s33eModel()
	m.install.Install.Installed = ""
	if !strings.Contains(m.reviewedRefusal(), "newer") {
		t.Fatal("unknown installed version accepted")
	}
	m = s33eModel()
	delete(m.install.Install.Gates, "newer_version")
	if m.reviewedRefusal() == "" {
		t.Fatal("missing authoritative newer-version gate accepted")
	}
	m = s33eModel()
	m.install.Install.Installed, m.install.Install.Reviewed = "0.4.9", "0.4.10"
	if why := m.reviewedRefusal(); why != "" {
		t.Fatal("numeric version ordering: " + why)
	}
}

// TERM-11.R2.ABSOLUTE: startup paths and every wizard update target are absolute.
func TestS33eR2AbsoluteProject(t *testing.T) {
	m := NewModel(true).startProject(nil, "relative-project", "")
	if m.project == nil || !filepath.IsAbs(m.project.Path) {
		t.Fatal("relative --project retained")
	}
	m = s33eModel()
	m.project.Path = "relative-project"
	m.wizard.exec = func(*exec.Cmd, tea.ExecCallback) tea.Cmd { t.Fatal("relative update reached wizard"); return nil }
	n, cmd := m.launchWizard("update")
	if cmd != nil || !strings.Contains(n.wizardNote, "absolute") {
		t.Fatal("relative update not explained")
	}
}

// TERM-14.R2.DISCONNECTED: the absent installer must not be advertised as available.
func TestS33eR2DisconnectedInstaller(t *testing.T) {
	m := s33eModel()
	m.install = nil
	if why := m.reviewedRefusal(); !strings.Contains(why, "not connected yet") {
		t.Fatal(why)
	}
}

// S33E-CLEANUP.R2.CLOEXEC: inspect descriptor flags, never execute a child/tool.
func TestS33eR2InheritedLeaseCloseOnExec(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "cocolo-terminal-round2")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	lease := filepath.Join(dir, ".lease")
	if err := os.WriteFile(lease, []byte("CoCoLo private terminal launch v1\n"), 0600); err != nil {
		t.Fatal(err)
	}
	fd, err := syscall.Open(lease, syscall.O_RDONLY, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer syscall.Close(fd)
	t.Setenv("COCOLO_TERMINAL_LEASE_FD", strconv.Itoa(fd))
	release, err := holdLaunchCopy(filepath.Join(dir, "cocolo-terminal-darwin-arm64"), root)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	flags, err := unix.FcntlInt(uintptr(fd), unix.F_GETFD, 0)
	if err != nil || flags&unix.FD_CLOEXEC == 0 {
		t.Fatal("inherited lease remains open across wizard exec")
	}
}
