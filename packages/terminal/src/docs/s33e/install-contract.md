# F4 optional read contract

`install.get` is already the terminal's optional screen read. Current package core has no implementation.
A trusted read projection may return:

```json
{"lines":["Step log without secrets"],"install":{"installed":"0.4.0","reviewed":"0.4.1","control_project":"/canonical/control/project","gates":{"newer_version":{"ok":true,"reason":"Reviewed version 0.4.1 is newer than installed 0.4.0."},"clean_clone":{"ok":true,"reason":"The reviewed clone has no changes."},"digest":{"ok":true,"reason":"The build matches its recorded digest."},"verdict":{"ok":true,"reason":"The review is ready."},"suite":{"ok":true,"reason":"The required tests passed."},"no_child":{"ok":false,"reason":"One child is still running. Wait for it to finish."},"owner_allowed":{"ok":false,"reason":"The owner has not reviewed and allowed the install script."}}}}
```

Only JSON boolean true passes a gate. Every gate, a reviewed build and a matching control-project identity
are required. Missing method/data, a missing/false gate or a failed refresh closes reviewed install.
No executable/script path or secret is accepted from this reply. Display evidence is never authorization:
the wizard adapter independently rereads the actual reviewed installer's evidence immediately before use.
Nothing in a terminal/API request can supply owner script approval or a passphrase.

Decision 603 / round 2: `installed` and `reviewed` are canonical numeric major.minor.patch
versions (each component within uint64); the terminal compares them numerically and also requires
`gates.newer_version.ok` to be JSON true. Missing, unsupported, equal or older versions close
reviewed install even when digest and every other gate pass. Build digest identity never substitutes
for a version bump. The wizard's trusted `ReviewedStatus` separately carries `installed_version`,
`reviewed_version`, and the immutable `reviewed_build`; it repeats both checks before calling install.

Plain Update requires fresh authoritative control-project identity. On control it is refused with
“The control project updates only through a reviewed install” and directs the owner to action 3.
An ordinary project keeps the existing wizard `--update` handoff; missing/stale identity closes Update.
The optional `install.get` source remains unimplemented in the package, so this boundary remains
closed in production until the primary connects that read projection. No fallback local gate file exists.
