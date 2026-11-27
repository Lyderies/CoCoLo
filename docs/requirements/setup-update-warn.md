# Setup update warning and rerun commands (0.8.75, decision 433)

| ID | Observable criterion |
|---|---|
| SUW-1 | A successful update (`--update`, and "Update this project" or "Update the install and walk through every step" in the menus) with a service hand-over never prints its own in-progress hand-over as "not finished"; the hand-over is completed. |
| SUW-2 | The "Update hand-over not finished" notice still shows when a hand-over really is left unfinished: the wizard when the final step fails, and status when a journal remains. |
| SUW-3 | Every printed rerun command for the update includes the project path, quoted for the shell (paths with spaces), so it works as printed: `./setup.sh --update PROJECT_PATH`. |
| SUW-4 | When an update stops, the summary says it stopped (which step and why, in one line), lists the later steps as "not run (update stopped)", never shows "skipped", "finished" or "all checks passed", and never says no project was chosen when one was. |
| SUW-5 | The refusal for files the orchestrator does not install lists the first unexpected files (and that more exist), so no installer has to be run to see them. |
