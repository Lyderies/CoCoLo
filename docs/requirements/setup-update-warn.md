# Setup update warning and rerun commands (0.8.75, decision 433)

| ID | Observable criterion |
|---|---|
| SUW-1 | A successful update (`--update`, and "Update this project" or "Update the install and walk through every step" in the menus) with a service hand-over never prints its own in-progress hand-over as "not finished"; the hand-over is completed. |
| SUW-2 | The "Update hand-over not finished" notice still shows when a hand-over really is left unfinished: the wizard when the final step fails, and status when a journal remains. |
| SUW-3 | Every printed rerun command for the update includes the project path, quoted for the shell (paths with spaces), so it works as printed: `./setup.sh --update PROJECT_PATH`. |
| SUW-4 | When an update stops, the summary says it stopped (which step and why, in one line), lists the later steps as "not run (update stopped)", never shows "skipped", "finished" or "all checks passed", and never says no project was chosen when one was. |
| SUW-5 | The refusal for files the orchestrator does not install lists the first unexpected files (and that more exist), so no installer has to be run to see them. |

## 0.8.75 merge review (Codex MED-3, decision 494): SUW-3 sites

| ID | Observable criterion |
|---|---|
| SUW-3a | The wizard's own rerun lines (hand-over did not finish before the install, the `--update` stop when the hand-over does not finish, and the install failure after a completed hand-over) print `./setup.sh --update PROJECT_PATH`, the path shell-quoted. |
| SUW-3b | Except for the provider result of a successful dispatch, every JSON reply the CLI prints for a command run with `--project-root` carries each bare `./setup.sh --update` / `bash setup.sh --update` (messages, refusals and their `next_step`) with that project's resolved path, shell-quoted. |
| SUW-3c | The status `bytecode` line (S13H-S9e) names the project path shell-quoted: `Run ./setup.sh --update PROJECT_PATH.` |
| SUW-3d | Qualification never rewrites text inside an existing quoted argument; a command that already names the project is left unchanged (0.8.75 merge confirm, LOW: a project folder named like `/tmp/setup.sh --update x`). |

### B2-5 and SUW-3b

The top-level result of a successful dispatch contains provider evidence.
Keep that complete subtree canonically equal to the stored result, even
when it quotes an update command. Qualify surrounding advice, nested
messages and refusals as before. Keep home redaction and reject any
submitted result that differs from the independent service read.
