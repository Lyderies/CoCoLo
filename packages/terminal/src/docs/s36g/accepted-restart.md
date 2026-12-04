# Accepted restart requirements (decision 620)

- GL-25: preserve G0's eight tests except the authorized model token change; Home g opens Goal, c opens Changes, Runs c and detail c retain their meanings. Only key-bar snapshot lines may change.
- GL-25.SCREENS: Goal/Step/Decisions render in three colour modes, evidence-only green, no models/money, sanitized and labelled child content, selectable and scrollable at 80 columns.
- TERM-17.GOAL: actual core goal.get/steps/step/log and decisions.list projections; missing methods/records have plain recovery. No local goal reads/writes. All goal writes use the core, confirmation tokens bind the unchanged payload, no automatic mutation retry; queued means requested, never completed.
- GL-25.FLOWS: new text, pasted Markdown import, draft preview, approve/change/cancel, pause/resume/stop, Step checks/evidence/CoBits/log and inbox answers through the existing modal.
- TERM-35.619: unsupported routing initially offers a plain next step; technical saved data is available only on request and never becomes editable.
- TERM-20.619: damaged preferences do not claim setup complete; recovery remains explicit, preserves the original and does not force setup. Unreadable preferences offer retry and use-defaults-for-this-session actions beyond quit, without overwriting unreadable bytes.
- GL-25.INTERACTION: preserve the selected inbox question across polls, retain acknowledged answers for the session, reorder selected steps through goal.update step_order, and keep Step Tab focus inside the screen. The captured core rejects step-title edits; show a plain next step instead of inventing a writer.
