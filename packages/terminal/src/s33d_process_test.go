package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

// These children are only this test binary. They cannot launch a terminal.
func TestS33dLockChild(t *testing.T) {
	mode := os.Getenv("S33D_LOCK_CHILD")
	if mode == "" {
		return
	}
	path := os.Getenv("S33D_LOCK_PATH")
	switch mode {
	case "prefs-mid-write":
		atomicWriteHook = func(_, temporary string) {
			fmt.Println("partial " + temporary)
			_, _ = bufio.NewReader(os.Stdin).ReadString('\n')
		}
		if err := updatePrefs(path, func(raw map[string]any) { raw["partial"] = strings.Repeat("x", 8192) }); err != nil {
			t.Fatal(err)
		}
	case "prefs-probe", "project-probe":
		probe := filepath.Dir(path)
		flags := syscall.O_RDONLY
		if mode == "project-probe" {
			probe = lockFileIn(path, Project{Path: "/fake/project"}) + ".guard"
			flags = syscall.O_RDWR
		}
		fd, err := syscall.Open(probe, flags|syscall.O_NOFOLLOW, 0)
		if err != nil {
			t.Fatal(err)
		}
		defer syscall.Close(fd)
		err = syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB)
		if err != syscall.EWOULDBLOCK {
			t.Fatalf("protected section was bypassed: %v", err)
		}
		fmt.Println("blocked")

	case "prefs-held":
		prefsReadHook = func() { fmt.Println("held"); _, _ = bufio.NewReader(os.Stdin).ReadString('\n') }
		if err := updatePrefs(path, func(raw map[string]any) { raw["first"] = true }); err != nil {
			t.Fatal(err)
		}
	case "prefs-write":
		fmt.Println("started")
		if err := updatePrefs(path, func(raw map[string]any) { raw["second"] = true }); err != nil {
			t.Fatal(err)
		}
		fmt.Println("saved")
	case "project-held":
		release, err := acquireLock(path, Project{Path: "/fake/project"}, os.Getpid(), pidAlive)
		if err != nil {
			t.Fatal(err)
		}
		defer release()
		fmt.Println("held")
		_, _ = bufio.NewReader(os.Stdin).ReadString('\n')
	case "project-guard":
		err := withGuard(lockFileIn(path, Project{Path: "/fake/project"}), func() error {
			fmt.Println("held")
			_, _ = bufio.NewReader(os.Stdin).ReadString('\n')
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	case "project-try":
		release, err := acquireLock(path, Project{Path: "/fake/project"}, os.Getpid(), pidAlive)
		if err != nil {
			fmt.Println("refused")
			return
		}
		defer release()
		fmt.Println("acquired")
	}
}

type s33dChild struct {
	cmd   *exec.Cmd
	input interface{ Write([]byte) (int, error) }
	lines chan string
}

func startS33dChild(t *testing.T, mode, path string) *s33dChild {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	t.Cleanup(cancel)
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.CommandContext(ctx, exe, "-test.run=^TestS33dLockChild$")
	cmd.Env = append(os.Environ(), "S33D_LOCK_CHILD="+mode, "S33D_LOCK_PATH="+path)
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	cmd.Stderr = os.Stderr
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = cmd.Process.Kill(); _ = cmd.Wait() })
	child := &s33dChild{cmd: cmd, input: in, lines: make(chan string, 10)}
	go func() {
		scan := bufio.NewScanner(out)
		for scan.Scan() {
			child.lines <- scan.Text()
		}
		close(child.lines)
	}()
	return child
}
func (c *s33dChild) expect(t *testing.T, want string) {
	t.Helper()
	select {
	case line := <-c.lines:
		if !strings.Contains(line, want) {
			t.Fatalf("want %q got %q", want, line)
		}
	case <-time.After(3 * time.Second):
		t.Fatalf("child did not report %s", want)
	}
}

// TERM-34 inherited: separate processes serialize prefs read-change-write; a killed
// writer drops its OS lock and leaves the last complete file usable.
func TestS33dPrefsProcessesAndCrash(t *testing.T) {
	for _, crash := range []bool{false, true} {
		t.Run(fmt.Sprint(crash), func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "prefs.json")
			if err := writeFileAtomic(path, []byte(`{"kept":true}`)); err != nil {
				t.Fatal(err)
			}
			first := startS33dChild(t, "prefs-held", path)
			first.expect(t, "held")
			second := startS33dChild(t, "prefs-write", path)
			second.expect(t, "started")
			select {
			case line := <-second.lines:
				t.Fatalf("writer bypassed lock: %s", line)
			case <-time.After(75 * time.Millisecond):
			}
			if crash {
				_ = first.cmd.Process.Kill()
				_ = first.cmd.Wait()
			} else {
				_, _ = first.input.Write([]byte("continue\n"))
				if err := first.cmd.Wait(); err != nil {
					t.Fatal(err)
				}
			}
			second.expect(t, "saved")
			if err := second.cmd.Wait(); err != nil {
				t.Fatal(err)
			}
			raw := rawPrefs(t, path)
			if raw["kept"] != true || raw["second"] != true || (!crash && raw["first"] != true) || (crash && raw["first"] != nil) {
				t.Fatalf("incomplete or lost prefs: %v", raw)
			}
		})
	}
}

func TestS33dProjectProcessesAndCrash(t *testing.T) {
	dir := t.TempDir()
	holder := startS33dChild(t, "project-held", dir)
	holder.expect(t, "held")
	other := startS33dChild(t, "project-try", dir)
	other.expect(t, "refused")
	if err := other.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
	_ = holder.cmd.Process.Kill()
	_ = holder.cmd.Wait()
	next := startS33dChild(t, "project-try", dir)
	next.expect(t, "acquired")
	if err := next.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
	// A crash while inside the guard must release flock too.
	guard := startS33dChild(t, "project-guard", dir)
	guard.expect(t, "held")
	waiting := startS33dChild(t, "project-try", dir)
	select {
	case line := <-waiting.lines:
		t.Fatalf("guard bypassed: %s", line)
	case <-time.After(75 * time.Millisecond):
	}
	_ = guard.cmd.Process.Kill()
	_ = guard.cmd.Wait()
	waiting.expect(t, "acquired")
	if err := waiting.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
}

// TERM-34.LOW-3: kill after a partial temp-file write; the published file stays complete.
func TestS33dLOW3PartialWriteCrashAndContention(t *testing.T) {
	path := filepath.Join(t.TempDir(), "prefs.json")
	if err := writeFileAtomic(path, []byte(`{"kept":true}`)); err != nil {
		t.Fatal(err)
	}
	child := startS33dChild(t, "prefs-mid-write", path)
	var temporary string
	select {
	case line := <-child.lines:
		if !strings.HasPrefix(line, "partial ") {
			t.Fatalf("did not reach partial write: %s", line)
		}
		temporary = strings.TrimPrefix(line, "partial ")
	case <-time.After(3 * time.Second):
		t.Fatal("partial writer never reported")
	}
	st, err := os.Stat(temporary)
	if err != nil || st.Size() == 0 || st.Size() >= 8192 {
		t.Fatalf("not a partial write: %v %v", st, err)
	}
	if rawPrefs(t, path)["kept"] != true {
		t.Fatal("published prefs changed during partial write")
	}
	probe := startS33dChild(t, "prefs-probe", path)
	probe.expect(t, "blocked")
	if err := probe.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
	_ = child.cmd.Process.Kill()
	_ = child.cmd.Wait()
	next := startS33dChild(t, "prefs-write", path)
	next.expect(t, "started")
	next.expect(t, "saved")
	if err := next.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
	raw := rawPrefs(t, path)
	if raw["kept"] != true || raw["second"] != true || raw["partial"] != nil {
		t.Fatalf("partial data published after crash: %v", raw)
	}
	dir := t.TempDir()
	guard := startS33dChild(t, "project-guard", dir)
	guard.expect(t, "held")
	projectProbe := startS33dChild(t, "project-probe", dir)
	projectProbe.expect(t, "blocked")
	if err := projectProbe.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
	_ = guard.cmd.Process.Kill()
	_ = guard.cmd.Wait()
	takeover := startS33dChild(t, "project-try", dir)
	takeover.expect(t, "acquired")
	if err := takeover.cmd.Wait(); err != nil {
		t.Fatal(err)
	}
}
