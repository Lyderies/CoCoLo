package main

import (
	"fmt"
	"net"
	"unsafe"

	"golang.org/x/sys/unix"
)

// peerUIDOf is the user id of the process serving the connected unix socket (LOCAL_PEERCRED).
func peerUIDOf(c net.Conn) (int, error) {
	uc, ok := c.(*net.UnixConn)
	if !ok {
		return -1, fmt.Errorf("not a unix connection")
	}
	raw, err := uc.SyscallConn()
	if err != nil {
		return -1, err
	}
	uid := -1
	var gerr error
	if err := raw.Control(func(fd uintptr) {
		x, e := unix.GetsockoptXucred(int(fd), unix.SOL_LOCAL, unix.LOCAL_PEERCRED)
		if e != nil {
			gerr = e
			return
		}
		uid = int(x.Uid)
	}); err != nil {
		return -1, err
	}
	return uid, gerr
}

// fdPath is the path the open file descriptor really refers to.
func fdPath(fd uintptr) (string, error) {
	buf := make([]byte, 1024)
	if _, _, e := unix.Syscall(unix.SYS_FCNTL, fd, uintptr(unix.F_GETPATH), uintptr(unsafe.Pointer(&buf[0]))); e != 0 {
		return "", e
	}
	for i, b := range buf {
		if b == 0 {
			return string(buf[:i]), nil
		}
	}
	return string(buf), nil
}
