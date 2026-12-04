"""Normalized stream event context (RT-18)."""
def context_of(usage):
    """Context size of one response: input + cache creation + cache read."""
    if not isinstance(usage, dict):
        return 0
    return sum(v for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
               if isinstance((v := usage.get(k)), int))


def parse_event_context(event):
    """(message id, context) for a main-thread assistant event, else None."""
    if event.get("type") != "assistant" or event.get("parent_tool_use_id"):
        return None
    msg = event.get("message")
    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
        return None
    return msg.get("id"), context_of(msg["usage"])


