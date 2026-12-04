package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"syscall"
	"testing"

	tea "charm.land/bubbletea/v2"
)

func s33eModel() Model {
	m := NewModel(true)
	m.view = "install"
	m.project = &Project{Name: "control", Path: "/control", Version: "0.4.0"}
	m.wizard = &wizardLauncher{script: "/reviewed/setup.sh"}
	m.install = &ScreenInfo{Available: true, Install: &InstallStatus{Installed: "0.4.0", Reviewed: "0.4.1", ControlProject: "/control", Gates: map[string]InstallGate{}}}
	for _, id := range installGateIDs {
		m.install.Install.Gates[id] = InstallGate{OK: true, Reason: "Checked by the reviewed installer."}
	}
	return m
}

// TERM-10/14: unknown, missing and failed gates must never enable reviewed install.
func TestS33eGatesAndControlOnly(t *testing.T) {
	m := s33eModel()
	if why := m.reviewedRefusal(); why != "" {
		t.Fatal(why)
	}
	for _, id := range installGateIDs {
		n := s33eModel()
		delete(n.install.Install.Gates, id)
		if n.reviewedRefusal() == "" {
			t.Fatalf("missing %s was accepted", id)
		}
		n.install.Install.Gates[id] = InstallGate{Reason: "A child is still running; wait for it to finish."}
		if !strings.Contains(n.reviewedRefusal(), "wait for it") {
			t.Fatalf("reason hidden: %s", n.reviewedRefusal())
		}
	}
	m.project.Path = "/other"
	if !strings.Contains(m.reviewedRefusal(), "control project") {
		t.Fatal("other project accepted")
	}
	m = s33eModel()
	m.install.Install.Reviewed = ""
	if m.reviewedRefusal() == "" {
		t.Fatal("unreviewed build accepted")
	}
	m = s33eModel()
	m.install = nil
	if m.reviewedRefusal() == "" {
		t.Fatal("missing evidence accepted")
	}
}

// TERM-11/12: commands are only wizard calls, with inherited files, never captured streams.
func TestS33eWizardTTYAndResume(t *testing.T) {
	for _, action := range []string{"update", "setup", "reviewed"} {
		t.Run(action, func(t *testing.T) {
			m := s33eModel()
			if action == "update" {
				m.install.Install.ControlProject = "/owner-control"
			}
			var captured *exec.Cmd
			var callback tea.ExecCallback
			m.wizard.exec = func(c *exec.Cmd, fn tea.ExecCallback) tea.Cmd {
				captured, callback = c, fn
				return func() tea.Msg { return nil }
			}
			n, cmd := m.launchWizard(action)
			if cmd == nil || captured == nil {
				t.Fatal("wizard not offered")
			}
			if captured.Path != "/bin/bash" || captured.Args[1] != "/reviewed/setup.sh" {
				t.Fatalf("not wizard: %v", captured.Args)
			}
			want := []string{"/bin/bash", "/reviewed/setup.sh"}
			if action == "update" {
				want = append(want, "--update", "/control")
			}
			if action == "reviewed" {
				want = append(want, "--reviewed-install", "/control")
			}
			if !reflect.DeepEqual(captured.Args, want) {
				t.Fatalf("%v != %v", captured.Args, want)
			}
			if captured.Stdin != os.Stdin || captured.Stdout != os.Stdout || captured.Stderr != os.Stderr {
				t.Fatal("real descriptors not handed over")
			}
			for _, v := range captured.Env {
				if strings.HasPrefix(v, "COCOLO_TOKEN=") {
					t.Fatal("API token inherited")
				}
			}
			for _, err := range []error{nil, errors.New("secret prompt output"), &exec.ExitError{}} {
				got, _ := n.Update(callback(err))
				after := got.(Model)
				if after.view != "install" || after.wizardBusy {
					t.Fatal("did not resume")
				}
				if strings.Contains(after.wizardNote, "secret") {
					t.Fatal("child output leaked")
				}
				if after.install != nil {
					t.Fatal("pre-wizard gate evidence retained")
				}
			}
		})
	}
}

func TestS33eF4ActionsAndFirstRun(t *testing.T) {
	m := s33eModel()
	text := screen(m, 120, 40)
	mustContain(t, "F4", text, "0.4.0", "0.4.1", "clean clone", "digest", "verdict", "suite", "child", "Update this project", "Reviewed install", "Set up another project")
	// The digits are action picks on F4, while Alt+digits retain screen navigation.
	got, _ := m.Update(tea.KeyPressMsg{Code: '3'})
	if got.(Model).installCur != 1 || got.(Model).view != "install" {
		t.Fatal("3 did not select reviewed install")
	}
	got, _ = m.Update(tea.KeyPressMsg{Code: '?'})
	if !got.(Model).installDetails {
		t.Fatal("details not opened")
	}
	m = NewModel(true)
	m.wizard = &wizardLauncher{script: "/reviewed/setup.sh"}
	m = m.startProject(nil, "", "")
	if m.view != "install" {
		t.Fatal("first run does not offer wizard setup")
	}
}

func TestS33eMissingSetupAndStaleEvidenceRefuse(t *testing.T) {
	m := s33eModel()
	calls := 0
	m.wizard.exec = func(*exec.Cmd, tea.ExecCallback) tea.Cmd { calls++; return nil }
	m.install.Install.Gates["owner_allowed"] = InstallGate{Reason: "The owner has not allowed this script."}
	n, cmd := m.launchWizard("reviewed")
	if calls != 0 || cmd != nil || !strings.Contains(n.wizardNote, "not allowed") {
		t.Fatal("reviewed gate bypass")
	}
	m = s33eModel()
	m.coreErr = "disconnected"
	if m.reviewedRefusal() == "" {
		t.Fatal("stale gate accepted")
	}
	m = s33eModel()
	m.wizard.script = ""
	n, cmd = m.launchWizard("update")
	if cmd != nil || !strings.Contains(n.wizardNote, "not configured") {
		t.Fatal("missing wizard did not explain")
	}
}

func TestS33eWizardFlagForwarding(t *testing.T) {
	got := forwardFlags([]string{"--setup-script", "/reviewed/setup.sh"})
	if !reflect.DeepEqual(got, []string{"--setup-script", "/reviewed/setup.sh"}) {
		t.Fatalf("project window loses wizard: %v", got)
	}
}

func TestS33eMousePicksInstallAction(t *testing.T) {
	m := s33eModel()
	_ = screen(m, 120, 40)
	for _, r := range m.st.regions {
		if r.key == "install-action" && r.idx == 2 {
			got, _ := m.Update(tea.MouseClickMsg{X: r.x0 + 1, Y: r.y, Button: tea.MouseLeft})
			if got.(Model).installCur != 2 {
				t.Fatal("mouse did not pick setup")
			}
			return
		}
	}
	t.Fatal("setup has no mouse region")
}

func TestS33eStructuredInstallReply(t *testing.T) {
	raw := map[string]any{"install": map[string]any{"installed": "0.4.0", "reviewed": "0.4.1", "control_project": "/control", "gates": map[string]any{"no_child": map[string]any{"ok": false, "reason": "A child is still running."}}}}
	status := parseInstallStatus(raw)
	m := s33eModel()
	m.install.Install = status
	m.installDetails = true
	mustContain(t, "core reply", screen(m, 120, 40), "0.4.1", "A child is still running.")
	raw["install"].(map[string]any)["gates"].(map[string]any)["no_child"].(map[string]any)["ok"] = "true"
	if parseInstallStatus(raw).Gates["no_child"].OK {
		t.Fatal("non-boolean gate accepted")
	}
}

// S33E-CLEANUP: picker-created windows retain the private binary lease even when
// the original supervised picker exits; a subsequent cleanup must not reap them.
func TestS33ePrivateBinaryLease(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "cocolo-terminal-test")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(dir, ".lease")
	if err := os.WriteFile(file, []byte("CoCoLo private terminal launch v1\n"), 0600); err != nil {
		t.Fatal(err)
	}
	binary := filepath.Join(dir, "cocolo-terminal-darwin-arm64")
	release, err := holdLaunchCopy(binary, root)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	fd, err := syscall.Open(file, syscall.O_RDWR, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer syscall.Close(fd)
	if err := syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB); err == nil {
		t.Fatal("active window did not retain lease")
	}
	release()
	if err := syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		t.Fatalf("lease not released: %v", err)
	}
	syscall.Flock(fd, syscall.LOCK_UN)
	// A normal installed binary must never open a sibling lease.
	done, err := holdLaunchCopy("/usr/local/bin/cocolo-terminal", root)
	if err != nil {
		t.Fatal(err)
	}
	done()
}

func TestS33eSetupRefreshesProjectPicker(t *testing.T) {
	m := NewModel(true)
	m.wizard = &wizardLauncher{script: "/reviewed/setup.sh"}
	m.discover = func() []Project { return []Project{{Name: "fresh", Path: "/fresh", Version: "0.4.1"}} }
	next, cmd := m.update(wizardDoneMsg{action: "setup"})
	if cmd == nil {
		t.Fatal("setup did not refresh the wizard project list")
	}
	next, _ = next.(Model).update(cmd())
	m = next.(Model)
	if len(m.projects) != 1 || m.project == nil || m.project.Path != "/fresh" {
		t.Fatal("new project not selected")
	}
}

func TestS33ePrivateBinaryLeaseResolvesTemporaryRoot(t *testing.T) {
	root := t.TempDir()
	actual := filepath.Join(root, "real")
	if err := os.Mkdir(actual, 0700); err != nil {
		t.Fatal(err)
	}
	alias := filepath.Join(root, "alias")
	if err := os.Symlink(actual, alias); err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(actual, "cocolo-terminal-test")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(dir, ".lease")
	if err := os.WriteFile(file, []byte("CoCoLo private terminal launch v1\n"), 0600); err != nil {
		t.Fatal(err)
	}
	release, err := holdLaunchCopy(filepath.Join(dir, "cocolo-terminal-darwin-arm64"), alias)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	fd, err := syscall.Open(file, syscall.O_RDWR, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer syscall.Close(fd)
	if err := syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB); err == nil {
		t.Fatal("aliased TMPDIR skipped the live-window lease")
	}
}

func TestS33eSmallF4AndDetailsScroll(t *testing.T) {
	m := s33eModel()
	m.install = nil
	mustContain(t, "small F4", screen(m, 80, 24), "Update this project", "Set up another project", "UNKNOWN")
	m = s33eModel()
	m.installDetails = true
	for i := 0; i < 80; i++ {
		m.install.Lines = append(m.install.Lines, fmt.Sprintf("Step %d: checked without secrets", i))
	}
	_ = screen(m, 80, 24)
	for i := 0; i < 25; i++ {
		m = key(m, "pgdown")
		_ = screen(m, 80, 24)
	}
	mustContain(t, "last detail", screen(m, 80, 24), "Step 79")
}
