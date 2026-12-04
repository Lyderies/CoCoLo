package main

// ONE-EXE U4 (fix round 1, M3 and M4): the built `cocolo` in a pty on a CLEAN account (no preferences at all) through a first run to an
// AUTHENTICATED Home, and the passphrase hand-over on the real pty. The engine is a bash stand-in that speaks the protocol; the core is a
// tiny python3 stand-in that refuses a wrong token. The hand-over is the program's real one: the terminal releases the screen, the
// stand-in reads the passphrase from the real terminal with echo off, and only then says tty.done.

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// fakeCore is a core API stand-in: it serves the unix socket, requires the session token in `initialize`, and answers reads.
const fakeCore = `import json, os, socket, sys, threading
path, token = sys.argv[1], sys.argv[2]
try:
    os.unlink(path)
except OSError:
    pass
srv = socket.socket(socket.AF_UNIX); srv.bind(path); os.chmod(path, 0o600); srv.listen(8)
open(path + ".ready", "w").write("1")
def serve(conn):
    authed = False
    for line in conn.makefile("r"):
        try:
            req = json.loads(line)
        except ValueError:
            continue
        m, ident = req.get("method"), req.get("id")
        if m == "initialize":
            authed = (req.get("params") or {}).get("token") == token
            reply = {"result": {"protocol": "1.0"}} if authed else {"error": {"code": -32001, "message": "bad token", "data": {"code": "unauthorized"}}}
        elif not authed:
            reply = {"error": {"code": -32001, "message": "not initialized", "data": {"code": "unauthorized"}}}
        elif m == "health.get":
            reply = {"result": {"findings": [{"code": "ok", "text": "Health: all clear"}]}}
        elif m == "decisions.list":
            reply = {"result": {"decisions": []}}
        elif m == "queries.list":
            reply = {"result": {"queries": []}}
        else:
            reply = {"result": {}}
        conn.sendall((json.dumps(dict(reply, jsonrpc="2.0", id=ident)) + "\n").encode())
while True:
    c, _ = srv.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
`

// firstRunEngine: a stand-in engine for a clean account. setup.run asks for the passphrase through a hand-over on the real terminal,
// then finishes; session.open then serves the fake core. $HANDOVER_FAILS makes the engine die inside the hand-over.
const firstRunEngine = `#!/bin/bash
here=$(dirname "$0")
echo started >> "$FAKE_LOG"
while IFS= read -r line <&3; do
  printf '%s\n' "$line" >> "$PROTO_LOG"
  id=$(printf '%s' "$line" | sed -E 's/.*"id":("?[^,}"]*"?).*/\1/')
  case "$line" in
  *'"method":"initialize"'*) printf '{"jsonrpc":"2.0","id":%s,"result":{"protocol":1,"release":"%s","engine_pid":1}}\n' "$id" "$(tr -d '\n' < "$here/packages/codex-agents/native-package/VERSION")" >&4;;
  *'"method":"session.open"'*)
    if [ -e "$HOME/project-ready" ]; then
      printf '{"jsonrpc":"2.0","id":%s,"result":{"version_case":"equal","release":"9.9.9","installed":"9.9.9","socket":"%s","session_id":"s1","token":"%s"}}\n' "$id" "$CORE_SOCKET" "$CORE_TOKEN" >&4
    else
      printf '{"jsonrpc":"2.0","id":%s,"result":{"version_case":"missing","action":"x","release":"9.9.9","installed":""}}\n' "$id" >&4
    fi;;
  *'"method":"setup.run"'*)
    runid=$id
    printf '{"jsonrpc":"2.0","method":"log.line","params":{"text":"12:00:00  installer install x: started"}}\n' >&4
    printf '{"jsonrpc":"2.0","id":"q1","method":"tty.handover","params":{"why":"passphrase","qid":"q1"}}\n' >&4
    IFS= read -r ack <&3; printf '%s\n' "$ack" >> "$PROTO_LOG"
    while IFS= read -r -t 0.5 junk </dev/tty; do :; done  # drop keys typed before the prompt
    printf 'Passphrase: ' >/dev/tty
    stty -echo </dev/tty; IFS= read -r secret </dev/tty; stty echo </dev/tty
    printf '%s' "$secret" | shasum -a 256 | cut -d' ' -f1 > "$HOME/secret-digest"
    if [ -n "$HANDOVER_FAILS" ]; then exit 9; fi
    printf '{"jsonrpc":"2.0","method":"tty.done","params":{"why":"passphrase"}}\n' >&4
    touch "$HOME/project-ready"
    printf '{"jsonrpc":"2.0","id":%s,"result":{"status":"done","changed":"some","project":"%s","providers":{},"summary":[]}}\n' "$runid" "$PROJECT" >&4;;
  *'"method":"session.close"'*) printf '{"jsonrpc":"2.0","id":%s,"result":{}}\n' "$id" >&4;;
  esac
done
`

const passphrase = "hunter2-correct-horse-9"

// cleanAccount: an e2e folder whose account has NO preferences at all (no setup_done), a project folder and a running fake core.
func cleanAccount(t *testing.T, extra ...string) (folder string, env []string, proj string) {
	t.Helper()
	py, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("no python3 for the core stand-in")
	}
	folder, env = e2eFolder(t, firstRunEngine, false)
	home := filepath.Dir(folder)
	os.RemoveAll(filepath.Join(home, ".config")) // clean account: nothing set up, nothing remembered
	proj = t.TempDir()
	short, err := os.MkdirTemp("/tmp", "cc")
	if err != nil {
		t.Skip("no short temp folder for a unix socket")
	}
	t.Cleanup(func() { os.RemoveAll(short) })
	sock := filepath.Join(short, "c.sock")
	core := exec.Command(py, "-c", fakeCore, sock, "tok-"+t.Name())
	if err := core.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = core.Process.Kill(); _, _ = core.Process.Wait() })
	for i := 0; i < 100; i++ {
		if _, err := os.Stat(sock + ".ready"); err == nil {
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	env = append(env, "PROTO_LOG="+filepath.Join(home, "protocol.log"), "CORE_SOCKET="+sock, "CORE_TOKEN=tok-"+t.Name(), "PROJECT="+proj)
	return folder, append(env, extra...), proj
}

func secretDigest() string {
	sum := sha256.Sum256([]byte(passphrase))
	return hex.EncodeToString(sum[:])
}

// grepTree reports the files under dir whose bytes contain s.
func grepTree(dir, s string) (hits []string) {
	_ = filepath.Walk(dir, func(p string, fi os.FileInfo, err error) error {
		if err == nil && fi.Mode().IsRegular() && fi.Size() < 8<<20 {
			if b, _ := os.ReadFile(p); strings.Contains(string(b), s) {
				hits = append(hits, p)
			}
		}
		return nil
	})
	return hits
}

func TestE2EFirstRunOnACleanAccountReachesAuthenticatedHomeThroughTheRealPassphraseHandover(t *testing.T) {
	folder, env, _ := cleanAccount(t)
	home := filepath.Dir(folder)
	p := runCocolo(t, folder, env)
	driveFirstRunToThePassphrase(t, p)
	p.type_(passphrase + "\r")
	p.waitFor(t, "Enter returns", 30*time.Second) // the finished run's screen
	p.type_("\r")
	p.waitFor(t, "all clear", 60*time.Second) // the project opened again with a fresh session; the core answered a read with the token
	tail := p.text()[max(len(p.text())-1500, 0):]
	if strings.Contains(tail, "core not reachable") {
		t.Fatalf("Home is not authenticated:\n%s", tail)
	}
	if got, _ := os.ReadFile(filepath.Join(home, "secret-digest")); strings.TrimSpace(string(got)) != secretDigest() {
		t.Fatalf("the engine did not receive the passphrase from the real terminal: %q", got)
	}
	p.type_("\x03")
	p.wait(t, 20*time.Second)
	if strings.Contains(p.raw(), passphrase) {
		t.Fatal("the passphrase was echoed to the screen")
	}
	if hits := grepTree(home, passphrase); len(hits) != 0 {
		t.Fatalf("the passphrase is in the protocol or logs: %v", hits)
	}
	if proto, _ := os.ReadFile(filepath.Join(home, "protocol.log")); !strings.Contains(string(proto), `"id":"q1"`) {
		t.Fatalf("the hand-over was never answered on the protocol:\n%s", proto)
	}
}

func TestE2EAnEngineThatDiesInsidePassphraseHandoverLeavesTheTerminalRestored(t *testing.T) {
	folder, env, _ := cleanAccount(t, "HANDOVER_FAILS=1")
	home := filepath.Dir(folder)
	p := runCocolo(t, folder, env)
	driveFirstRunToThePassphrase(t, p)
	released := strings.LastIndex(p.raw(), "\x1b[?1049l")
	p.type_(passphrase + "\r")
	p.waitFor(t, "Some changes may have completed", 30*time.Second)
	if back := strings.LastIndex(p.raw(), "\x1b[?1049h"); back < released || back < strings.LastIndex(p.raw(), "Passphrase:") {
		t.Fatal("the screen was not taken back after the failed hand-over")
	}
	p.type_("\x03")
	p.wait(t, 15*time.Second) // the keyboard works again: the program ends on Ctrl+C
	if hits := grepTree(home, passphrase); len(hits) != 0 || strings.Contains(p.raw(), passphrase) {
		t.Fatalf("the passphrase leaked: %v", hits)
	}
}

// driveFirstRunToThePassphrase walks a clean account's first run: preferences, then the setup run until the engine's passphrase prompt.
func driveFirstRunToThePassphrase(t *testing.T, p *ptyRun) {
	t.Helper()
	end := time.Now().Add(60 * time.Second)
	for time.Now().Before(end) {
		if strings.Contains(p.raw(), "Passphrase:") {
			return
		}
		p.type_("\r") // accept each first-run preference as offered
		time.Sleep(400 * time.Millisecond)
	}
	t.Fatalf("never reached the passphrase prompt; screen:\n%s", p.text())
}
