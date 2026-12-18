#!/bin/sh
# CoCoLo orchestration guard: owner rollback from a plain terminal (S53g, docs/troubleshooting.md).
#
#   sh scripts/enforce-rollback.sh /path/to/project
#
# Use it when every agent call is refused because the guard's interpreter or guard file is gone (for example after a
# Python upgrade) and setup cannot run. It needs no Python: it moves the project's local Claude settings that hold the
# guard hooks aside (nothing is deleted; the copy keeps any other local settings), then prints the admin step for a
# managed policy that names the guard. Run setup again afterwards to put the guard back. The guard refuses an agent
# that runs this script: only the owner, outside any agent session, rolls the guard back.
set -u

if [ "$#" -ne 1 ] || [ ! -d "$1" ]; then
    echo "usage: sh scripts/enforce-rollback.sh /path/to/project" >&2
    exit 2
fi
project=$1
settings="$project/.claude/settings.local.json"
marker="/enforce/guard-"
changed=0

if [ -f "$settings" ] && grep -q "$marker" "$settings"; then
    # Keep the backup out of commits before it is written: it names this machine's paths (setup adds the same line).
    common=$(git -C "$project" rev-parse --git-common-dir 2>/dev/null) || common=""
    if [ -n "$common" ]; then
        case "$common" in /*) ;; *) common="$project/$common" ;; esac
        exclude="$common/info/exclude"
        line="/.claude/settings.local.json.cocolo-off-*"
        if ! grep -qxF "$line" "$exclude" 2>/dev/null; then
            if [ -s "$exclude" ] && [ -n "$(tail -c 1 "$exclude")" ]; then printf '\n' >> "$exclude"; fi
            mkdir -p "$common/info" && printf '%s\n' "$line" >> "$exclude" || {
                echo "refused: $exclude cannot be written, so the backup could be committed" >&2
                exit 2
            }
        fi
    fi
    stamp=$(date +%Y%m%d-%H%M%S)
    backup="$settings.cocolo-off-$stamp"
    if [ -e "$backup" ]; then
        echo "refused: $backup already exists; try again in a second" >&2
        exit 2
    fi
    mv "$settings" "$backup" || exit 2
    echo "moved the guard hooks aside: $backup"
    echo "  (other local settings in it are kept there; copy them back after setup if you need them)"
    changed=1
else
    echo "no guard hooks in $settings"
fi

for managed in "${COCOLO_CLAUDE_MANAGED:-/Library/Application Support/ClaudeCode/managed-settings.json}" \
               "${COCOLO_CODEX_MANAGED:-/etc/codex/requirements.toml}"; do
    if [ -f "$managed" ] && grep -q "$marker" "$managed"; then
        echo "the managed policy names the guard; move it aside with admin rights:"
        echo "  sudo mv '$managed' '$managed.cocolo-off'"
        changed=1
    fi
done

if [ "$changed" -eq 1 ]; then
    echo "then run setup again (./setup.sh $project, Update the install) to put the guard back"
fi
exit 0
