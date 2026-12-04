package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"syscall"
)

func ownerOf(st os.FileInfo) int {
	if sys, ok := st.Sys().(*syscall.Stat_t); ok {
		return int(sys.Uid)
	}
	return -1
}

// checkDirChain checks every folder on the way to dir before anything is created or written there.
// The path as given: every folder on it is checked like the real folders below, and a link is accepted when root owns it (the system's own, such as /var and /tmp
// on macOS) or when the person owns it and it leads to a folder they own that group and others
// cannot change (a dotfiles setup); a link owned by anyone else, or leading nowhere, is refused, and
// no part may be a file. The real folders: every one that exists, on the way to dir and on the way
// to each accepted link's target, belongs to uid or root and cannot be changed by group or others
// (a sticky shared folder like /tmp is fine). dir itself may be loose when it is ours and reached
// without a person's link: the writer tightens it to 0700.
func checkDirChain(dir string, uid int) error { _, _, err := dirChain(dir, uid); return err }

// dirChain is checkDirChain that also returns dir's real path ("" while it does not exist) and
// whether a link of the person's own is on the way.
func dirChain(dir string, uid int) (string, bool, error) {
	abs, err := filepath.Abs(dir)
	if err != nil {
		return "", false, err
	}
	deepest, viaLink := "", false
	var given []string
	for p := abs; ; p = filepath.Dir(p) {
		ls, err := os.Lstat(p)
		switch {
		case err == nil && ls.Mode()&os.ModeSymlink != 0:
			switch ownerOf(ls) {
			case 0:
			case uid:
				tgt, err := filepath.EvalSymlinks(p)
				if err != nil {
					return "", false, fmt.Errorf("a link on the way to the settings file leads nowhere, so nothing was written through it")
				}
				ts, err := os.Lstat(tgt)
				if err != nil || !ts.IsDir() || ownerOf(ts) != uid || ts.Mode().Perm()&0o022 != 0 {
					return "", false, fmt.Errorf("a link on the way to the settings file leads to a folder that is not yours alone, so nothing was written through it")
				}
				if err := realChain(tgt, uid, ""); err != nil {
					return "", false, err
				}
				viaLink = true
			default:
				return "", false, fmt.Errorf("a folder on the way to the settings file is a link that belongs to another user, so nothing was written through it")
			}
		case err == nil && !ls.IsDir():
			return "", false, fmt.Errorf("a part of the settings path is a file, not a folder")
		case err == nil:
			given = append(given, p) // a real folder on the path as given: checked after the links
		case err != nil && !os.IsNotExist(err):
			return "", false, err
		}
		if err == nil && deepest == "" {
			deepest = p
		}
		if p == filepath.Dir(p) {
			break
		}
	}
	// every folder on the path as given (above a link too) is held to the same rule as the real
	// ones: owned by uid or root and not changeable by group or others unless sticky; dir itself
	// may be loose when it is ours (the writer tightens it)
	for _, p := range given {
		ls, err := os.Lstat(p)
		if err != nil {
			return "", false, err
		}
		u := ownerOf(ls)
		if u != uid && u != 0 {
			return "", false, fmt.Errorf("a folder on the way to the settings file belongs to another user, so nothing was written there")
		}
		if ls.Mode().Perm()&0o022 != 0 && ls.Mode()&os.ModeSticky == 0 && !(p == abs && u == uid && !viaLink) {
			return "", false, fmt.Errorf("a folder on the way to the settings file can be changed by other users, so nothing was written there")
		}
	}
	real, err := filepath.EvalSymlinks(deepest)
	if err != nil {
		return "", false, err
	}
	realDir, _ := filepath.EvalSymlinks(abs) // "" while dir does not exist yet
	loosen := realDir
	if viaLink {
		loosen = "" // never tighten a folder reached through the person's own link
	}
	if err := realChain(real, uid, loosen); err != nil {
		return "", false, err
	}
	return realDir, viaLink, nil
}

// realChain checks a real (resolved) folder and every folder above it: owned by uid or root and not
// changeable by group or others unless sticky; allowLoose may be loose when it is ours.
func realChain(real string, uid int, allowLoose string) error {
	for d := real; ; d = filepath.Dir(d) {
		ds, err := os.Lstat(d)
		if err != nil {
			return err
		}
		u := ownerOf(ds)
		if u != uid && u != 0 {
			return fmt.Errorf("a folder on the way to the settings file belongs to another user, so nothing was written there")
		}
		loose := ds.Mode().Perm()&0o022 != 0 && ds.Mode()&os.ModeSticky == 0
		if loose && !(d == allowLoose && u == uid) {
			return fmt.Errorf("a folder on the way to the settings file can be changed by other users, so nothing was written there")
		}
		if d == filepath.Dir(d) {
			return nil
		}
	}
}

// prepareDir checks the way to dir, creates what is missing and checks again, so a link planted
// while the folders were made is still caught. It returns dir's real path, which every later step
// uses, and whether the person's own link is on the way.
func prepareDir(dir string) (string, bool, error) {
	if err := checkDirChain(dir, os.Getuid()); err != nil {
		return "", false, err
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", false, err
	}
	real, viaLink, err := dirChain(dir, os.Getuid())
	if err == nil && real == "" {
		err = fmt.Errorf("the settings folder could not be found after it was made")
	}
	return real, viaLink, err
}

// atomicWriteHook pauses a partial temporary-file write in crash tests only.
var atomicWriteHook func(path, temporary string)

// writeFileAtomic writes data to path privately and atomically: the directory is 0700, the file
// 0600, written to a temp file in the same directory and renamed over the target. A symlinked
// target is refused. Errors are returned, never swallowed.
func writeFileAtomic(path string, data []byte) error {
	dir, viaLink, err := prepareDir(filepath.Dir(path)) // the checked real folder: no link is followed below
	if err != nil {
		return err
	}
	path = filepath.Join(dir, filepath.Base(path))
	st, err := os.Lstat(dir)
	if err != nil {
		return err
	}
	if st.Mode()&os.ModeSymlink != 0 || !st.IsDir() {
		return fmt.Errorf("the settings folder is a link or not a folder; not writing through it")
	}
	if sys, ok := st.Sys().(*syscall.Stat_t); ok && int(sys.Uid) != os.Getuid() {
		return fmt.Errorf("the settings folder belongs to another user; not writing to it")
	}
	if st.Mode().Perm()&0o077 != 0 && !viaLink {
		if err := os.Chmod(dir, 0o700); err != nil {
			return err
		}
	}
	if st, err := os.Lstat(path); err == nil && st.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("%s is a symbolic link; not writing through it", filepath.Base(path))
	}
	tmp, err := os.CreateTemp(dir, ".prefs-*")
	if err != nil {
		return err
	}
	name := tmp.Name()
	fail := func(err error) error { tmp.Close(); os.Remove(name); return err }
	if err := tmp.Chmod(0o600); err != nil {
		return fail(err)
	}
	half := len(data) / 2
	if _, err := tmp.Write(data[:half]); err != nil {
		return fail(err)
	}
	if atomicWriteHook != nil {
		atomicWriteHook(path, name)
	}
	if _, err := tmp.Write(data[half:]); err != nil {
		return fail(err)
	}
	if err := tmp.Sync(); err != nil {
		return fail(err)
	}
	if err := tmp.Close(); err != nil {
		os.Remove(name)
		return err
	}
	if err := os.Rename(name, path); err != nil {
		os.Remove(name)
		return err
	}
	return nil
}

// prefsReadHook runs between the read and the write of updatePrefs (tests only).
var prefsReadHook func()

// prefsMu and a lock on the settings folder make each read-change-write one step, within this
// process and between CoCoLo windows, so two saves cannot both read the old file and lose a key.
var prefsMu sync.Mutex

// lockDirOf holds an exclusive lock on the folder itself (no extra file appears in it).
func lockDirOf(dir string) (func(), error) {
	fd, err := syscall.Open(dir, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(fd, syscall.LOCK_EX); err != nil {
		syscall.Close(fd)
		return nil, err
	}
	return func() { _ = syscall.Flock(fd, syscall.LOCK_UN); syscall.Close(fd) }, nil
}

// updatePrefs reads the prefs file (keeping every key), applies fn and writes it back atomically,
// as one step under the settings lock.
func updatePrefs(path string, fn func(map[string]any)) error {
	if path == "" {
		return nil
	}
	prefsMu.Lock()
	defer prefsMu.Unlock()
	dir, _, err := prepareDir(filepath.Dir(path))
	if err != nil {
		return err
	}
	unlock, err := lockDirOf(dir) // the real folder (a link of the person's own is resolved)
	if err != nil {
		return err
	}
	defer unlock()
	raw := map[string]any{}
	if b, err := os.ReadFile(filepath.Join(dir, filepath.Base(path))); err == nil {
		if err := json.Unmarshal(b, &raw); err != nil {
			return invalidPrefs(err)
		}
		if raw == nil {
			return invalidPrefs(nil)
		}
	} else if !os.IsNotExist(err) {
		return invalidPrefs(err)
	}
	if prefsReadHook != nil {
		prefsReadHook()
	}
	fn(raw)
	b, err := json.MarshalIndent(raw, "", "  ")
	if err != nil {
		return err
	}
	return writeFileAtomic(path, append(b, '\n'))
}

// saveLastProject sets "last_project" in the prefs file, keeping every other key.
func saveLastProject(path, project string) error {
	return updatePrefs(path, func(r map[string]any) { r["last_project"] = project })
}
