"""The command that finishes an update, printed so it works as printed (SUW-3): with the project path, quoted."""
import re
import shlex

_WORD = r"""(?:'[^']*'|"(?:[^"\\]|\\.)*"|[^\s'"]+)+"""
# A command that already names a project consumes its whole shell word (so text inside the quotes is never
# looked at), as does any shell-quoted word; only a bare command is rewritten (SUW-3d).
_COMMAND = re.compile(r"(?P<quoted>(?<![^\s(])(?:'[^']*'|\"(?:[^\"\\]|\\.)*\")+)"
                      r"|(?<![\w/.'\"-])(?:bash |\./)?setup\.sh --update(?P<named> (?=['\"/~])" + _WORD + ")?")


def update_command(project_root) -> str:
    return f"./setup.sh --update {shlex.quote(str(project_root))}"


def qualify(text, project_root):
    """Every bare `./setup.sh --update` (or `bash setup.sh --update`) in a message gets the project path."""
    if not isinstance(text, str) or project_root is None:
        return text
    command = update_command(project_root)
    return _COMMAND.sub(lambda match: match.group(0) if match.group('quoted') or match.group('named') else command, text)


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
