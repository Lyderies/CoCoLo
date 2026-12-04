package main

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

// TERM-34: renaming a window cannot change which window is raised.
func TestS33dStableWindowIdentity(t *testing.T) {
	l, _ := fakeLauncher(t, true)
	p := Project{Name: "app", Path: "/work/one/app"}
	l.openWindow = func(ctx context.Context, name string, args ...string) (string, error) {
		childStarts(t, l, p, 4242, strings.Join(args, " "))
		return "841", nil
	}
	// Explicit fake replaces every native entry point.
	l.run = nil
	l.runIn = nil
	if _, err := l.Show(p, "Terminal"); err != nil {
		t.Fatal(err)
	}
	b, err := os.ReadFile(l.lockFile(p) + ".window")
	if err != nil || strings.TrimSpace(string(b)) != "841" {
		t.Fatalf("native id not saved: %q %v", b, err)
	}
	l.query = func(_ string, args ...string) (string, error) {
		script := strings.Join(args, " ")
		if strings.Contains(script, windowTitle(p)) || !strings.Contains(script, "id of w") || !strings.Contains(script, "841") {
			t.Errorf("raise uses title instead of native id: %s", script)
		}
		return "raised", nil
	}
	if res, err := l.Show(p, "Terminal"); err != nil || res != WindowRaised {
		t.Fatalf("raise: %v %v", res, err)
	}
	// Stale native identity must not leak into a new holder's session.
	_, err = acquireLock(l.lockDir, p, 9999, func(int) bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(filepath.Clean(l.lockFile(p) + ".window")); !os.IsNotExist(err) {
		t.Fatalf("old window id survived new holder: %v", err)
	}
}

func TestS33dNativeOpenDeadline(t *testing.T) {
	l, _ := fakeLauncher(t, false)
	l.run = nil
	l.openWindow = func(ctx context.Context, _ string, _ ...string) (string, error) { <-ctx.Done(); return "", ctx.Err() }
	started := time.Now()
	if _, err := l.Show(Project{Path: "/fake/project"}, "Terminal"); err == nil {
		t.Fatal("unconfirmed native open succeeded")
	}
	if time.Since(started) > launchReadyWait+200*time.Millisecond {
		t.Fatal("native open exceeded whole-operation deadline")
	}
}

// TERM-34.MED-5: focus changes cannot make the opener save another window's ID.
func TestS33dMED5CreatedWindowAndConfirmedRaise(t *testing.T) {
	script := openScript("Terminal", "fake command")
	if strings.Contains(script, "id of front window") || !strings.Contains(script, "tabs contains t") {
		t.Fatalf("ID is not derived from the returned tab: %s", script)
	}
	l, _ := fakeLauncher(t, false)
	l.run, l.query, l.runIn = nil, nil, nil
	p := Project{Name: "app", Path: "/work/one/app"}
	l.openWindow = func(_ context.Context, _ string, args ...string) (string, error) {
		childStarts(t, l, p, 4242, strings.Join(args, " "))
		return "841", nil
	}
	if _, err := l.Show(p, "Terminal"); err != nil {
		t.Fatal(err)
	}
	l.queryIn = func(_ context.Context, _ string, args ...string) (string, error) {
		s := strings.Join(args, " ")
		if !strings.Contains(s, `(id of w) as text is "841"`) {
			t.Fatalf("unmatched raise: %s", s)
		}
		return "none", nil
	}
	if res, err := l.Show(p, "Terminal"); err == nil || res == WindowRaised {
		t.Fatalf("false raise: %v %v", res, err)
	}
	l.queryIn = func(context.Context, string, ...string) (string, error) { return "raised", nil }
	if res, err := l.Show(p, "Terminal"); err != nil || res != WindowRaised {
		t.Fatalf("confirmed raise: %v %v", res, err)
	}
}

// TERM-34.LOW-1: no missing-ID or unsupported raise path reaches a real tool.
func TestS33dLOW1RealMissingIdentityAndGhostty(t *testing.T) {
	l, _ := fakeLauncher(t, false)
	l.run, l.query, l.openWindow = nil, nil, nil
	l.runIn = func(context.Context, string, ...string) error { t.Fatal("unexpected tool"); return nil }
	l.queryIn = func(context.Context, string, ...string) (string, error) { t.Fatal("unexpected query"); return "", nil }
	p := Project{Name: "app", Path: "/work/one/app"}
	if err := os.WriteFile(l.lockFile(p), []byte("4242\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := l.Show(p, "Terminal"); err == nil || !strings.Contains(err.Error(), "no saved stable window identifier") {
		t.Fatalf("missing ID: %v", err)
	}
	if err := os.WriteFile(l.lockFile(p)+".term", []byte("Ghostty\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := l.Show(p, "Ghostty"); err == nil || !strings.Contains(err.Error(), "raise not supported for Ghostty yet") {
		t.Fatalf("Ghostty: %v", err)
	}
	if !strings.Contains(windowTerminals["Ghostty"].note, "raise not supported for Ghostty yet") {
		t.Fatal("Ghostty open hides raise limitation")
	}
}

// TERM-34.LOW-2: old window metadata must not be attributed to a new ready holder.
func TestS33dLOW2WindowLaunchIdentity(t *testing.T) {
	l, _ := fakeLauncher(t, false)
	p := Project{Name: "app", Path: "/work/one/app"}
	l.run, l.query, l.runIn = nil, nil, nil
	l.openWindow = func(_ context.Context, _ string, args ...string) (string, error) {
		childStarts(t, l, p, 4242, strings.Join(args, " "))
		return "841", nil
	}
	if _, err := l.Show(p, "Terminal"); err != nil {
		t.Fatal(err)
	}
	// Simulate a new readiness record while stale metadata survives.
	if err := os.WriteFile(l.lockFile(p)+".ready", []byte(strings.Repeat("b", 32)), 0o600); err != nil {
		t.Fatal(err)
	}
	l.queryIn = func(context.Context, string, ...string) (string, error) {
		t.Fatal("stale identity reached tool")
		return "raised", nil
	}
	if result, err := l.Show(p, "Terminal"); err == nil || result == WindowRaised {
		t.Fatalf("old metadata accepted for new launch: %v %v", result, err)
	}
}

// TERM-34.LOW-2: serializing metadata cannot extend the whole-operation deadline.
func TestS33dLOW2GuardDeadline(t *testing.T) {
	l, _ := fakeLauncher(t, false)
	l.run, l.query, l.runIn = nil, nil, nil
	p := Project{Name: "app", Path: "/work/one/app"}
	l.openWindow = func(_ context.Context, _ string, args ...string) (string, error) {
		childStarts(t, l, p, 4242, strings.Join(args, " "))
		fd, err := syscall.Open(l.lockFile(p)+".guard", syscall.O_RDWR, 0)
		if err != nil {
			t.Fatal(err)
		}
		if err := syscall.Flock(fd, syscall.LOCK_EX); err != nil {
			t.Fatal(err)
		}
		// Bounded release ensures a broken implementation also finishes its red run.
		go func() {
			time.Sleep(launchReadyWait + 250*time.Millisecond)
			_ = syscall.Flock(fd, syscall.LOCK_UN)
			_ = syscall.Close(fd)
		}()
		return "841", nil
	}
	started := time.Now()
	result, err := l.Show(p, "Terminal")
	if err == nil || result == WindowOpened || time.Since(started) > launchReadyWait+150*time.Millisecond {
		t.Fatalf("guard wait escaped deadline: %v %v %s", result, err, time.Since(started))
	}
}
