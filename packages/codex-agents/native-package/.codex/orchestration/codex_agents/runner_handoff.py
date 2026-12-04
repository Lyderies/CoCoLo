"""Hand-off request text, validator and next-session parser."""
import os
import re
import stat

DEFAULT_TEMPLATE = """# Hand-off
## State
(what is done, what is in flight, key decisions)
## Open children
(COCOLO or native child ids still running, or none)
## Git state
(branch, clean or dirty, merges or rebases in progress)
## Next actions
(the first concrete steps for the next session)
## Verify first
(commands the next session runs before trusting this file)
next_provider: (optional installed provider id; inferred from next_model)
next_model: (installed model id)
next_effort: low|medium|high|xhigh|max
next_phase: (one line)
next_reason: (required only when next_model is opus)
"""


def request_text(path, policy, errors=None):
    tpl = policy.get("template") or DEFAULT_TEMPLATE
    limit = policy.get("max_handoff_tokens", 2500)
    lines = ["ORCH-HANDOFF-REQUEST",
             "Your context is large. Write a hand-off for your successor now, then stop; do not start new work.",
             "Write it as a NEW file at the path below (do not overwrite anything). Keep it under %d tokens." % limit,
             "PATH: %s" % path]
    if errors:
        lines.append("Your previous hand-off was rejected: " + "; ".join(errors) + ". Write a corrected one.")
    lines += ["Use exactly this template:", tpl]
    return "\n".join(lines)


def parse_next(text, policy):
    def field(name):
        m = re.search(r"^[ \t]*%s:[ \t]*(\S[^\n]*?)[ \t]*$" % name, text, re.M)
        if not m:
            return None
        v = m.group(1).strip()
        return None if v.startswith("(") and v.endswith(")") else v   # template placeholder = blank
    model = field('next_model') or policy['default_model']
    owners = [provider for provider, entry in policy.get('providers', {}).items() if model in entry['models']]
    provider = field('next_provider') or (owners[0] if len(owners) == 1 else policy['default_provider'])
    return {"provider": provider,
            "model": model,
            "effort": field("next_effort") or policy.get("default_effort", "medium"),
            "phase": field("next_phase"), "reason": field("next_reason")}


def read_handoff(path, policy):
    """(text, error). Regular files only (no symlink, FIFO, device), size capped, strict UTF-8; never blocks."""
    cap = policy.get("max_handoff_tokens", 2500) * 4
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None, "hand-off file was not written (or is a symlink)"
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "hand-off is not a regular file"
        data = os.read(fd, cap + 1)
    except OSError:
        return None, "hand-off file could not be read"
    finally:
        os.close(fd)
    if len(data) > cap:
        return None, "too long (limit %d tokens)" % policy.get("max_handoff_tokens", 2500)
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "hand-off is not valid UTF-8"


_NEXT_LINE = re.compile(r"^[ \t]*next_[a-z]+[ \t]*:", re.I)


def section_body(text, name):
    """Text under the heading `name` up to the next heading; template placeholders and next_* lines removed."""
    m = re.search(r"^#+[ \t]*%s\b[^\n]*\n" % re.escape(name), text, re.M | re.I)
    if not m:
        return None
    rest = text[m.end():]
    n = re.search(r"^#+\s", rest, re.M)
    lines = []
    for ln in (rest[:n.start()] if n else rest).splitlines():
        ln = ln.strip()
        if not ln or _NEXT_LINE.match(ln) or (ln.startswith("(") and ln.endswith(")")):
            continue
        lines.append(ln)
    return "\n".join(lines)


def validate(path, policy, existed_before):
    """List of problems (empty = valid)."""
    if existed_before:
        return ["file already existed; write a new file"]
    text, err = read_handoff(path, policy)
    if err:
        return [err]
    return validate_text(text, policy)


def validate_text(text, policy):
    """List of problems in hand-off text that has already been read (empty = valid). Every entry path runs this on
    the exact text it is about to consume."""
    errs = []
    for sec in policy.get("required_sections", []):
        body = section_body(text, sec)
        if body is None:
            errs.append("missing section: " + sec)
            continue
        low = sec.lower()
        if len(body) < (3 if low == "open children" else policy.get("min_section_chars", 8)):
            errs.append("section has no real content: " + sec)
        elif low == "git state" and not re.search(r"\b(branch|HEAD)\b", body, re.I):
            errs.append("git state must name a branch or HEAD")
    return errs + validate_next(text, policy)


def validate_next(text, policy):
    """Problems with the next session the hand-off names (provider, model, effort, opus reason). This is what an
    owner-supplied --handoff file must pass before a session is launched from it."""
    errs = []
    nxt = parse_next(text, policy)
    if any(len(nxt[name].encode()) > 160 for name in ('provider', 'model', 'effort')):
        errs.append('next selection exceeds the durable metadata bound')
    prov = (policy.get("providers") or {}).get(nxt["provider"])
    if not prov or not prov.get("enabled"):
        errs.append("provider not allowed: %s" % nxt["provider"])
    else:
        if nxt["model"] not in prov["models"]:
            errs.append("model not allowed: %s" % nxt["model"])
        if nxt["effort"] not in prov["efforts"]:
            errs.append("effort not allowed: %s" % nxt["effort"])
    if nxt["model"] in policy.get("models_requiring_reason", ["opus"]) and not nxt["reason"]:
        errs.append("opus needs a stated next_reason")
    return errs
