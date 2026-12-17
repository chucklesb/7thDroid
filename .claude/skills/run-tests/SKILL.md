---
name: run-tests
description: Run 7thDroid's tests and lint on this machine - the Python suites, the window (GTK) tests under xvfb, tests/test_install.sh and shellcheck - through the Nix dev shell, which has GTK 3 for Python, xvfb-run and shellcheck. Use before committing, when a window test is skipped, or when shellcheck or GTK "is not installed".
---

# Running the tests

What to run when: while working, the unit tests (about 35 s, window tests included). Add
`tests/test_install.sh` when the change touches `7thdroid.sh`, `lib/*.sh`, install/backup/uninstall/launch
code or the tests themselves (about 40 s on 16 cores). CI runs everything on push to `master`, on pull
requests and on releases. New permanent tests are for what could lose data, break an install or a launch,
or leak into logs; check UI bug fixes on the device instead of adding a test for each.

WSL has no system GTK for Python or shellcheck. Both come from the flake's dev shell, so run
everything through `nix develop path:.` (`path:` reads the working tree, untracked files included):

```bash
# everything Python, window tests included (they are skipped without GTK and xvfb-run)
nix develop path:. -c sh -c 'DROIDDECK_SRC=/home/user/dev/refs/DroidDeck xvfb-run -a python3 -m unittest discover -s tests'
# one module
nix develop path:. -c sh -c 'xvfb-run -a python3 -m unittest tests.test_ui_nav'
# the end-to-end shell suite, sections in parallel (about 40 seconds on 16 cores, 75 on 4); --serial for debugging,
# --list and title patterns to run only some sections (see docs/BUILDING.md)
DROIDDECK_SRC=/home/user/dev/refs/DroidDeck bash tests/test_install.sh
# lint, as the tests workflow does
nix develop path:. -c shellcheck -x 7thdroid.sh lib/*.sh tests/test_install.sh tests/install/*.sh
```

Notes:

- Plain `python3 -m unittest discover -s tests` works without Nix; only the window tests skip.
- `tests/test_install.sh` needs `DROIDDECK_SRC` (the refs checkout), or it stops at once. It refuses to
  start while another run is going (a section starts a fake `steam` process).
- WSLg provides a real desktop, and GTK 3 connects to it even under `xvfb-run` unless
  `GDK_BACKEND=x11` is set. `tests/xvfb.py` handles this for the window tests; set it yourself when
  running any other GTK code here.
- shellcheck already reports SC2034 (`LOGS_FILE`, lib/logs.sh) and SC2153 (`SHORTCUTS_TOOL`,
  lib/status.sh); compare against a stash of the change before treating a count as new.
- The window tests only prove the page logic. Look at a new page on the device too (device-test skill).
