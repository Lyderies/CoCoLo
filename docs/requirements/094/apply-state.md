# State preparation after choosing installation

D1412 permits preparation of private state only after the owner explicitly
chooses installation. `operate("install", ..., apply=True)` calls the shared
`_prepare_owner_state()` function before `check_target` makes the first guarded
Git call. The wizard may call that same function after the user chooses
installation and before its first Git call. Importing the installer does not
call it. Preview, verify and remove do not call it.

The function uses the existing owner-state selection and trusted parent and
private-directory preparation functions. When the selected default root has
never existed and no history witness survives, missing parents and the state
directory are created with mode 0700. Existing directories are checked, not
chmodded. The function creates no installer record, runner-session directory,
admission primary, history witness or learning database. The ordinary apply
steps still write their ownership records later.

Legacy-only selection creates no default directory. Legacy state is handled
separately by the approved move. Competing legacy and default roots refuse.
Invalid XDG settings retain the existing plain refusal messages. Unsafe paths
refuse before preparation. A missing primary state directory with any surviving
history witness refuses without creating directories or changing that witness.
Existing state passes through to the unchanged runner-session, admission and
audit checks, including refusal of corrupt or missing primary history.

No existing records are removed, overwritten or repaired by preparation.
Preparation grants no launch or activation authority and changes no guards.
Once installation has been chosen, newly prepared empty directories may remain
if a later target or package check refuses installation.

This change is limited to the installer and this document. No tests, lint,
installation, migration, staging or commits were run by this builder; the
primary owns validation and release work. Native R1 and R3 were reported red
at the first Git call before this change; no passing result is claimed here.
