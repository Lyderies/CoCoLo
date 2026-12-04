# S26 read-only children in containers

Authority: PLAN-0.4.0-v2.md S26 (4.8), matrix 3c M3-3, GA-5/11 and CN-1..5; SW-1 reduced RS-C custody; PP-2; owner decision 927.
Base: feat/s26, 601207c0e0ee1e3e07caca9b166a38ced90e8f07 (0.8.83). Worktree only; no commit, install, podman, provider call, full run or affected run.

- **S26-DISPATCH**: With reviewed container configuration enabled, both read-only provider dispatches use installed adapter-owned in-image commands, stdin task delivery, labelled read-only containers, and distinct fail-closed per-run proxy networks; bridge results remain recordable.
- **S26-GONE**: Container custody and its run network are released only after podman and the host cgroup prove gone; a populated cgroup keeps custody through stop retries.
- **S26-ORPHAN**: HM-1 removes an engine container with no live launch intent, respects the canonical project/label/name boundary, and leaves live containers alone.
- **S26-REFUSAL**: Missing podman refuses with a plain reason and no host-process fallback; read-only dispatch cannot enable writable workspaces and failed launches release networks only after known cleanup.
- **S26-OFF**: The shipped reviewed source switch remains SETTINGS = None, independent of child environment, preserving process mode until IP-C.

The primary-only `scripts/probe_s26_container.py` must exercise real podman with temporary state and scratch workspace, installed adapter command options and harmless in-container fake executables, then prove labels, per-run networks, stdin delivery, denied reader writes, OS death and a live orphan removed by HM-1. It must clean every owned container, run network, proxy and egress network. It must never sign in, change the owner's project, use persistent owner state or change SETTINGS.

The source switch is reviewed code, not an environment flag or user/project JSON setting. Activation requires IP-C, S29a, the reviewed image and real Mac/Linux/provider evidence. The separate write branch is outside this unit. C5 billing-probe custody remains S27b as explicitly scheduled by the plan; it is not silently activated here.

Merge bar: no HIGH findings; MED findings on these requirements fixed; LOW/new work recorded for follow-up. No existing test assertion is changed or removed.
