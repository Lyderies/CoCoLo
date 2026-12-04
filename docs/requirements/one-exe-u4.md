# ONE-EXE U4 requirements

Authority: DESIGN-0.4.0-one-executable.md section 2.5 and owner decision ONE-A (one download per platform, `cocolo` at the top of the folder).
ONE-A: scripts/build_download_layout.py lays out ONE platform's download: the shipped files (not tests, reviews, build logs or requirement
notes) plus the catalogue-verified terminal at `<folder>/cocolo`, 0755, the very bytes the catalogue's digest names. The catalogue, the release
asset names and the private launch-copy names stay `cocolo-terminal-<target>` (terminal_release.py and terminal_launch_cleanup.py are
unchanged); the self check is by digest. The download holds exactly one terminal. A binary that is not the catalogue's, or a destination that is
not empty, writes nothing. The terminal repository's end-to-end tests (e2e_test.go) cover the program side.
