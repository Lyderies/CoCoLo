package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"

	"golang.org/x/sys/unix"
)

// Every window using a supervised private binary holds a shared lease, including
// windows opened by the picker. The Python supervisor/next start reaps only when
// all windows have released it. Normal installed binaries need no lease.
func holdLaunchCopy(exe, root string) (func(), error) {
	noop := func() {}
	dir := filepath.Dir(exe)
	name := filepath.Base(exe)
	valid := false
	for _, target := range []string{"darwin-amd64", "darwin-arm64", "linux-amd64", "linux-arm64"} {
		valid = valid || name == "cocolo-terminal-"+target
	}
	if !valid || !strings.HasPrefix(filepath.Base(dir), "cocolo-terminal-") {
		return noop, nil
	}
	actualRoot, err := filepath.EvalSymlinks(root)
	if err != nil {
		return nil, fmt.Errorf("the temporary launch folder cannot be resolved")
	}
	actualParent, err := filepath.EvalSymlinks(filepath.Dir(dir))
	if err != nil || actualParent != actualRoot {
		return noop, nil
	}
	folder, err := os.OpenFile(dir, os.O_RDONLY|syscall.O_DIRECTORY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return nil, fmt.Errorf("the private terminal launch folder cannot be opened")
	}
	defer folder.Close()
	st, err := folder.Stat()
	if err != nil || !st.IsDir() || st.Mode().Perm() != 0700 {
		return nil, fmt.Errorf("the private terminal launch folder is not owner-only")
	}
	if stat, ok := st.Sys().(*syscall.Stat_t); !ok || int(stat.Uid) != os.Getuid() {
		return nil, fmt.Errorf("the private terminal launch folder belongs to another user")
	}
	// Open relative to the verified directory (the syscall differs on older Go
	// platforms; the supported Darwin/Linux builds provide Openat through x/sys).
	fd, err := unix.Openat(int(folder.Fd()), ".lease", unix.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, fmt.Errorf("the private terminal launch lease cannot be opened")
	}
	f := os.NewFile(uintptr(fd), ".lease")
	fail := func() (func(), error) {
		f.Close()
		return nil, fmt.Errorf("the private terminal launch lease is invalid")
	}
	st, err = f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Mode().Perm() != 0600 {
		return fail()
	}
	if stat, ok := st.Sys().(*syscall.Stat_t); !ok || int(stat.Uid) != os.Getuid() {
		return fail()
	}
	if err := syscall.Flock(fd, syscall.LOCK_SH|syscall.LOCK_NB); err != nil {
		return fail()
	}
	b, err := io.ReadAll(io.LimitReader(f, 64))
	if err != nil || string(b) != "CoCoLo private terminal launch v1\n" {
		return fail()
	}
	// The supervisor passes one non-CLOEXEC lease through to this process.
	// Our independent shared lease is now held; descendants must not retain its copy.
	if inherited, err := strconv.Atoi(os.Getenv("COCOLO_TERMINAL_LEASE_FD")); err == nil && inherited > 2 {
		var inheritedStat, heldStat unix.Stat_t
		if unix.Fstat(inherited, &inheritedStat) == nil && unix.Fstat(fd, &heldStat) == nil && inheritedStat.Dev == heldStat.Dev && inheritedStat.Ino == heldStat.Ino {
			if _, err := unix.FcntlInt(uintptr(inherited), unix.F_SETFD, unix.FD_CLOEXEC); err != nil {
				return fail()
			}
		}
	}
	var once sync.Once
	return func() { once.Do(func() { _ = f.Close() }) }, nil
}
