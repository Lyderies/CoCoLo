#!/usr/bin/env python3
"""Scripted stand-in for `claude -p --input-format stream-json --output-format stream-json`.

Behaviour comes from environment variables so tests can vary it per run:
  FAKE_LOG           jsonl file; one line per start (argv, env) and per user message received
  FAKE_BASE/GROW     context of response n is BASE + GROW*n tokens (reported as cache_read)
  FAKE_FRESH_BASE    BASE of every session after the first one in FAKE_LOG (a session a hand-off or a crash
                     replacement started begins small, as a real new session does); unset = BASE for all
  FAKE_COST          cumulative total_cost_usd grows by this much per response
  FAKE_HANDOFF       good | none | bad | bad_then_good | opus_reasonless   (what to write on a hand-off request)
  FAKE_HANDOFF_DELAY seconds to wait before answering a hand-off request
  FAKE_NEXT_MODEL / FAKE_NEXT_EFFORT / FAKE_NEXT_REASON   values written into the hand-off
  FAKE_OPEN          text of the "Open children" section written into the hand-off (default: none)
  FAKE_DIE_AFTER     exit after this many responses (crash simulation)
  FAKE_EXIT          exit immediately with this code (failed start)
  FAKE_HOLDER        1 = leave a descendant that keeps stdout open and ignores SIGTERM (sleep 60); pid logged
                     as {"child": pid}
"""
import json
import os
import re
import sys
import time


def env(name, default):
    return os.environ.get(name, default)


def log(obj):
    path = os.environ.get("FAKE_LOG")
    if path:
        with open(path, "a") as fh:
            fh.write(json.dumps(obj) + "\n")


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def flag(name):
    a = sys.argv
    return a[a.index(name) + 1] if name in a else None


def good_handoff(model, effort, reason, with_git=True):
    parts = ["# Hand-off", "## State", "Toy state, nothing in flight.", "## Open children",
             env("FAKE_OPEN", "none")]
    if with_git:
        parts += ["## Git state", "branch main, clean"]
    parts += ["## Next actions", "Continue the toy task.", "## Verify first", "git status",
              "next_model: " + model, "next_effort: " + effort, "next_phase: toy"]
    if reason:
        parts.append("next_reason: " + reason)
    return "\n".join(parts) + "\n"


HOLDER = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); signal.signal(signal.SIGINT, "
          "signal.SIG_IGN); time.sleep(60)")


def spawn_holder():
    """A descendant in the same process group that inherits stdout (keeps the pipe open) and ignores SIGTERM."""
    import subprocess
    c = subprocess.Popen([sys.executable, "-c", HOLDER])
    log({"child": c.pid})


def earlier_starts():
    path = os.environ.get("FAKE_LOG")
    try:
        with open(path) as fh:
            return sum(1 for line in fh if '"start": true' in line)
    except (OSError, TypeError):
        return 0


def main():
    later = earlier_starts() > 0
    log({"start": True, "argv": sys.argv[1:], "effort_env": os.environ.get("CLAUDE_CODE_EFFORT_LEVEL"),
         "pid": os.getpid()})
    if os.environ.get("FAKE_EXIT"):
        sys.exit(int(os.environ["FAKE_EXIT"]))
    if os.environ.get("FAKE_HOLDER"):
        spawn_holder()
    model = flag("--model") or "unknown"
    sid = "sess-%d" % os.getpid()
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": model})
    n = 0
    requests = 0
    base, grow = int(env("FAKE_BASE", "20000")), int(env("FAKE_GROW", "1000"))
    if later and env("FAKE_FRESH_BASE", ""):
        base = int(env("FAKE_FRESH_BASE", ""))
    cost = 0.0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        content = msg["message"]["content"]
        text = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content)
        log({"user": text, "pid": os.getpid()})
        if "ORCH-HANDOFF-REQUEST" in text:
            requests += 1
            time.sleep(float(env("FAKE_HANDOFF_DELAY", "0")))
            mode = env("FAKE_HANDOFF", "good")
            m = re.search(r"^PATH: (.+)$", text, re.M)
            path = m.group(1).strip() if m else None
            nm, ne, nr = env("FAKE_NEXT_MODEL", "sonnet"), env("FAKE_NEXT_EFFORT", "medium"), env("FAKE_NEXT_REASON", "")
            if path and mode != "none":
                if mode == "bad" or (mode == "bad_then_good" and requests == 1):
                    body = good_handoff(nm, ne, nr, with_git=False)
                elif mode == "opus_reasonless":
                    body = good_handoff("opus", "high", "")
                else:
                    body = good_handoff(nm, ne, nr)
                with open(path, "w") as fh:
                    fh.write(body)
        n += 1
        cost += float(env("FAKE_COST", "0.01"))
        usage = {"input_tokens": 2, "cache_creation_input_tokens": 0,
                 "cache_read_input_tokens": base + grow * n - 2, "output_tokens": 5}
        ev = {"type": "assistant", "parent_tool_use_id": None, "session_id": sid,
              "message": {"id": "msg_%s_%d" % (sid, n), "model": model, "role": "assistant",
                          "content": [{"type": "text", "text": "ok %d" % n}], "usage": usage}}
        emit(ev)
        emit(ev)  # the real stream repeats a message id per content block
        if env('FAKE_PHASE_DONE', '') == '1':
            from pathlib import Path
            Path('.orch/PHASE_DONE').write_text('fake provider phase boundary')
        emit({"type": "result", "subtype": "success", "is_error": False, "session_id": sid,
              "total_cost_usd": round(cost, 6), "usage": usage})
        if env("FAKE_DIE_AFTER", "") and n >= int(env("FAKE_DIE_AFTER", "0")):
            sys.exit(3)


if __name__ == "__main__":
    main()
