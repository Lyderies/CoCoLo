"""The command that finishes an update, printed so it works as printed (SUW-3): with the project path, quoted."""
import re
import shlex

_BARE = re.compile(r"(?:bash |\./)?setup\.sh --update(?! ['\"/~])")


def update_command(project_root) -> str:
    return f"./setup.sh --update {shlex.quote(str(project_root))}"


def qualify(text, project_root):
    """Every bare `./setup.sh --update` (or `bash setup.sh --update`) in a message gets the project path."""
    if not isinstance(text, str) or project_root is None:
        return text
    command = update_command(project_root)
    return _BARE.sub(lambda match: command, text)


def qualify_reply(value, project_root):
    if project_root is None:
        return value
    if isinstance(value, str):
        return qualify(value, project_root)
    if isinstance(value, list):
        return [qualify_reply(item, project_root) for item in value]
    if isinstance(value, dict):
        return {key: qualify_reply(item, project_root) for key, item in value.items()}
    return value
