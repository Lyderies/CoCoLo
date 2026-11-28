#!/usr/bin/env python3
"""Scripted stand-in for `codex exec --json`, `codex exec resume --json` (one process per turn, prompt on stdin) and
`codex --version`. It emits real-shaped, coherent usage (RT-19k): per model call a rollout `token_usage_record`
(usage = that call, turn_token_usage = the turn so far, thread_token_usage = the thread so far) and a `token_count`
(last_token_usage = that call, total_token_usage = the thread, rate_limits), and `turn.completed.usage` = the turn.
per call < turn < thread; input includes cached, output includes reasoning, total_tokens = input + output.

Environment variables (tests vary them per run):
  FAKE_LOG        jsonl file; one line per process start (argv) and per prompt received (`--version` is not logged)
  CODEX_HOME      where the rollout file is written (sessions/YYYY/MM/DD/rollout-<ts>-<thread>.jsonl)
  FAKE_BASE/GROW  context (last_token_usage.input_tokens) of turn n is BASE + GROW*n
  FAKE_CALLS      model calls per turn (default 2); each call writes its records to the rollout
  FAKE_CALL_DELAY seconds before each call's records are written (default 0)
  FAKE_USED_PCT   plan window (primary) used_percent before any call (default 10); FAKE_PCT_STEP is added per call
                  of the thread (default 0); FAKE_USED_PCT2 the secondary window (default 5)
  FAKE_RESETS_AT  primary resets_at, epoch seconds (default 4102444800); secondary is one week later
  FAKE_PLAN       rate_limits.plan_type (default plus);  FAKE_RATE=0  no rate_limits at all
  FAKE_USAGE      none = turn.completed carries no usage;  FAKE_TURNDONE=thread = turn.completed usage is the thread
                  total (what a resume turn might report) instead of the turn's
  FAKE_BAD        cached | total | reasoning = the turn's usage (rollout turn_token_usage and turn.completed) breaks
                  that identity
  FAKE_LATE       seconds: the turn's rollout lines are written this long AFTER turn.completed
  FAKE_VERSION    what `--version` prints after "codex-cli " (default 0.169.0)
  FAKE_ROLLOUT    "0" = write no rollout (the adapter must fall back to turn.completed usage)
  FAKE_DELAY      seconds to wait before answering
  FAKE_FAIL       emit turn.failed instead of turn.completed
  FAKE_DIE        exit 5 without turn.completed
  FAKE_HANDOFF    good | none   (what to write when the prompt holds ORCH-HANDOFF-REQUEST)
  FAKE_NEXT_PROVIDER / FAKE_NEXT_MODEL / FAKE_NEXT_EFFORT  values written into the hand-off
  FAKE_LINGER     seconds the process stays alive after turn.completed (a leader that does not exit)
  FAKE_CHILD      1 = leave a descendant (sleep 120, same process group) behind; its pid is logged as {"child": pid}
  FAKE_NOREAD     1 = never read stdin (a process that does not consume its prompt)
  FAKE_USAGE_LIST 1 = turn.completed carries a list as usage (malformed stream)
  FAKE_STALE      1 = write the rollout for turn 1 only (later turns leave it stale)
  FAKE_HOLDER     1 = leave a descendant that keeps stdout open and ignores SIGTERM (sleep 60), before the turn
                  starts; its pid is logged as {"child": pid}
"""
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_agent  # noqa: E402

USAGE_KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens",
              "reasoning_output_tokens")


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def call_usage(ctx):
    return {"input_tokens": ctx, "cached_input_tokens": ctx - 1, "cache_write_input_tokens": 0,
            "output_tokens": 5, "reasoning_output_tokens": 1}


def plus(a, b):
    return {k: a.get(k, 0) + b.get(k, 0) for k in USAGE_KEYS}


def with_total(u):
    return dict(u, total_tokens=u["input_tokens"] + u["output_tokens"])


def rate_limits(pct):
    reset = int(os.environ.get("FAKE_RESETS_AT", "4102444800"))
    return {"limit_id": "codex", "limit_name": None,
            "primary": {"used_percent": pct, "window_minutes": 300, "resets_at": reset},
            "secondary": {"used_percent": float(os.environ.get("FAKE_USED_PCT2", "5")), "window_minutes": 10080,
                          "resets_at": reset + 7 * 86400},
            "credits": {"has_credits": False, "unlimited": False, "balance": None},
            "plan_type": os.environ.get("FAKE_PLAN", "plus"), "spend_control_reached": False,
            "rate_limit_reached_type": None}


def num(name, default):
    v = float(os.environ.get(name, default))
    return int(v) if v == int(v) else v


def break_usage(u, mode):
    """The turn's usage with one identity broken (FAKE_BAD)."""
    u = dict(u)
    if mode == "cached":
        u["cached_input_tokens"] = u["input_tokens"] + 1
    elif mode == "reasoning":
        u["reasoning_output_tokens"] = u["output_tokens"] + 3
    elif mode == "total":
        u["total_tokens"] = u["input_tokens"] + u["output_tokens"] + 7
    return u


def main():
    argv = sys.argv[1:]
    if argv[:1] == ["--version"]:
        print("codex-cli " + os.environ.get("FAKE_VERSION", "0.169.0"))
        return
    fake_agent.log({"start": True, "argv": argv, "pid": os.getpid(), "cwd": os.getcwd()})
    if argv[:1] != ["exec"]:
        sys.exit(2)
    resume = argv[1:2] == ["resume"]
    thread = None
    if resume:
        rest = argv[2:]
        # `exec resume [flags] <thread_id> -` : the id is the positional before "-"
        thread = rest[rest.index("-") - 1] if "-" in rest else None
    else:
        thread = "01face00-0000-7000-8000-%012d" % os.getpid()
    if os.environ.get("FAKE_NOREAD"):
        time.sleep(120)
    prompt = sys.stdin.read()
    fake_agent.log({"user": prompt, "pid": os.getpid(), "resume": resume, "thread": thread})
    home = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")
    os.makedirs(home, exist_ok=True)
    counter = os.path.join(home, "fake_turns_%s" % thread)
    n = (int(open(counter).read()) if os.path.exists(counter) else 0) + 1
    open(counter, "w").write(str(n))
    tfile = os.path.join(home, "fake_thread_%s.json" % thread)       # running sums of the thread
    tstate = json.load(open(tfile)) if os.path.exists(tfile) else {"calls": 0, "usage": {}}
    if os.environ.get("FAKE_HOLDER"):
        fake_agent.spawn_holder()
    if not resume:
        emit({"type": "thread.started", "thread_id": thread})
    emit({"type": "turn.started"})
    time.sleep(float(os.environ.get("FAKE_DELAY", "0")))
    if os.environ.get("FAKE_DIE"):
        sys.exit(5)
    if "ORCH-HANDOFF-REQUEST" in prompt and os.environ.get("FAKE_HANDOFF", "good") != "none":
        m = re.search(r"^PATH: (.+)$", prompt, re.M)
        if m:
            body = fake_agent.good_handoff(os.environ.get("FAKE_NEXT_MODEL", "sonnet"),
                                           os.environ.get("FAKE_NEXT_EFFORT", "medium"), "")
            body += "next_provider: %s\n" % os.environ.get("FAKE_NEXT_PROVIDER", "claude")
            with open(m.group(1).strip(), "w") as fh:
                fh.write(body)
    emit({"type": "item.completed", "item": {"id": "item_%d_a" % n, "type": "reasoning", "text": "thinking"}})
    emit({"type": "item.completed", "item": {"id": "item_%d_b" % n, "type": "command_execution",
                                             "command": "ls", "aggregated_output": "", "exit_code": 0}})
    emit({"type": "item.completed", "item": {"id": "item_%d_c" % n, "type": "agent_message", "text": "codex ok %d" % n}})
    ctx = int(os.environ.get("FAKE_BASE", "20000")) + int(os.environ.get("FAKE_GROW", "1000")) * n
    turn_id = "01fake-turn-%s-%d" % (thread[-12:], n)
    write_rollout = os.environ.get("FAKE_ROLLOUT", "1") != "0" and not (os.environ.get("FAKE_STALE") and n > 1)
    late = float(os.environ.get("FAKE_LATE", "0"))
    path = None
    if write_rollout:
        d = os.path.join(home, "sessions", "2026", "11", "21")
        os.makedirs(d, exist_ok=True)
        hit = glob.glob(os.path.join(home, "sessions", "*", "*", "*", "rollout-*-%s.jsonl" % thread))
        path = hit[0] if hit else os.path.join(d, "rollout-2026-11-21T00-00-00-%s.jsonl" % thread)
    held, turn_sum = [], {}
    calls = int(os.environ.get("FAKE_CALLS", "2"))
    for i in range(calls):
        time.sleep(float(os.environ.get("FAKE_CALL_DELAY", "0")))
        one = call_usage(ctx)
        turn_sum = plus(turn_sum, one)
        tstate["usage"] = plus(tstate["usage"], one)
        tstate["calls"] += 1
        last = i == calls - 1
        turn_rec = with_total(turn_sum)
        if last and os.environ.get("FAKE_BAD"):
            turn_rec = break_usage(turn_rec, os.environ["FAKE_BAD"])
        lines = []
        if not os.path.exists(path or "/nonexistent") and path:
            lines.append({"type": "session_meta", "payload": {"id": thread}})
        lines.append({"type": "token_usage_record", "payload": {
            "thread_id": thread, "turn_id": turn_id, "response_id": "resp-%d-%d" % (n, i + 1),
            "usage": with_total(one), "turn_token_usage": turn_rec,
            "thread_token_usage": with_total(tstate["usage"])}})
        payload = {"type": "token_count", "info": {
            "total_token_usage": with_total(tstate["usage"]), "last_token_usage": with_total(one),
            "last_usage_includes_reasoning": True, "model_context_window": 258400}}
        if os.environ.get("FAKE_RATE", "1") != "0":
            pct = num("FAKE_USED_PCT", "10") + num("FAKE_PCT_STEP", "0") * tstate["calls"]
            payload["rate_limits"] = rate_limits(pct)
        lines.append({"type": "event_msg", "payload": payload})
        if last:
            lines.append({"type": "event_msg", "payload": {"type": "task_complete", "turn_id": turn_id,
                                                           "duration_ms": 1, "last_agent_message": "codex ok %d" % n}})
        if write_rollout:
            if late:
                held += lines
            else:
                with open(path, "a") as fh:
                    fh.write("".join(json.dumps(x) + "\n" for x in lines))
    with open(tfile, "w") as fh:
        json.dump(tstate, fh)
    if os.environ.get("FAKE_FAIL"):
        emit({"type": "turn.failed", "error": {"message": "model refused"}})
        sys.exit(1)
    if os.environ.get("FAKE_CHILD"):
        import subprocess
        c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdout=subprocess.DEVNULL)
        fake_agent.log({"child": c.pid})
    usage = dict(turn_sum)
    if os.environ.get("FAKE_TURNDONE") == "thread":
        usage = dict(tstate["usage"])
    if os.environ.get("FAKE_BAD") == "cached":
        usage = break_usage(usage, "cached")
    elif os.environ.get("FAKE_BAD") == "reasoning":
        usage = break_usage(usage, "reasoning")
    elif os.environ.get("FAKE_BAD") == "total":
        usage = break_usage(with_total(usage), "total")
    done = {"type": "turn.completed"}
    if os.environ.get("FAKE_USAGE") != "none":
        done["usage"] = [usage] if os.environ.get("FAKE_USAGE_LIST") else usage
    emit(done)
    if held:
        time.sleep(late)
        with open(path, "a") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in held))
    if os.environ.get("FAKE_LINGER"):
        time.sleep(float(os.environ["FAKE_LINGER"]))


if __name__ == "__main__":
    main()
