---
name: device-test
description: Test this 7thDroid working tree on the connected DroidDeck device - push it to the phone with LF line endings, run 7thdroid.sh inside a DroidDeck session (dry runs by default), read its install and launch logs, save and pull a redacted log bundle, and check a 7th Heaven launch with screenshots. Use when the user asks to test, try, deploy, sync or run 7thDroid on the device, phone or handheld, or to check its logs there.
---

# /device-test

Usage: `/device-test [status|sync|run|logs|launch] [-- <7thdroid.sh options>]`. With no action:
**status**, then **sync**, then a **run** of `--install --dry-run --yes`.

This builds on the **droiddeckctl** and **adb** skills: load them for the command details,
safety rules and device notes. Every command below runs in Git Bash, with:

```bash
export MSYS_NO_PATHCONV=1     # keeps /root/... and /sdcard/... from becoming Windows paths
DD=C:/Users/coglesby/source/repos/DroidDeck
CTL="python $DD/tools/droiddeckctl"
```

`CLAUDE.local.md` (git-ignored) has this machine's device target: serial, device folder. Pass
`--serial` / `-s` when more than one device is connected.

| Where | Windows / adb | Inside the session |
|---|---|---|
| Deployed tree | `/sdcard/Download/7thDroid-dev` | `/root/Storage/Download/7thDroid-dev` |
| Install log (last runs) | | `/root/.local/state/7thdroid/install.log*` |
| Launch log | | `/root/.local/state/7thdroid/launch.log*` |
| Save-logs log | | `/root/.local/state/7thdroid/save-logs.log*` |
| Install state | | `/root/.local/share/7thdroid/install.env` |
| Save logs bundles | `/sdcard/Documents/7thDroid Logs` | `/root/Storage/Documents/7thDroid Logs` |
| Backups | `/sdcard/Documents/7thDroid Backups` | `/root/Storage/Documents/7thDroid Backups` |

## status

1. `adb devices -l`: the device must be `device` (if not, see the adb skill).
2. `$CTL access`: `commands: true` is required for `run`; if false, ask the user to turn on
   Setup > Developer > Debugging tools (never toggle it yourself).
3. `$CTL state`: `appVersion` must be **0.7.1** or older (0.6.9 minimum; 0.7.11 and current
   development builds are unsupported while "Run without proot" / "Zero copy presentation" are on),
   `session.phase`, `session.mode`. The stable 0.7.1 normally has debugging tools off, so
   `guest`/`run`/`prefs` need a build with `agent.commands` on: either enable Setup > Developer >
   Debugging tools on 0.7.1 itself, or use the debuggable `.dev` package
   (`export DROIDDECK_PACKAGE=com.droiddeck.launcher.dev`). A `.dev` session's prefs must keep
   `nativeUserland=false`, `zeroCopy.lxqt=false`, `zeroCopy.steam=false`. `$CTL access` reports
   `commands: true` when the current package can be driven.
4. What's deployed: `adb shell cat /sdcard/Download/7thDroid-dev/.deployed` (version, branch, commit,
   time) against `git log -1 --oneline` and `git status --short`.
5. What's installed: `$CTL guest -- cat /root/.local/share/7thdroid/install.env` (needs a session).

## sync

```bash
STAGE="<session scratchpad>/7thDroid-dev"
python .claude/skills/device-test/stage.py . "$STAGE"
adb push "$STAGE" /sdcard/Download/
adb shell cat /sdcard/Download/7thDroid-dev/.deployed
```

`stage.py` copies what git sees (tracked files plus untracked ones that aren't ignored, minus
`.claude/`), turns CRLF into LF (bash on the device fails on CRLF with `$'\r': command not found`),
and writes `.deployed`. It only ever empties a local folder named `7thDroid-dev`.

The push overwrites changed files but leaves files that were deleted or renamed locally on the
device. When that matters (a removed `lib/` file still being sourced, say), ask the user to delete
`Download/7thDroid-dev` on the device, or to approve a recursive delete of exactly that folder;
Claude Code's safety check blocks `rm -rf` through `adb shell` unasked. Don't touch the AppImages,
logs or anything else in Downloads.

## run

1. A session must be running: `$CTL state`; if `IDLE`, `$CTL start desktop --wait --timeout 240`
   (and `stop` it again at the end). If the user has a game or Steam session going, ask first.
2. Run it. There is no terminal under `guest`, but there is a display, so the script opens its GTK
   window unless it is told not to: set `UI_MODE=none` and answer every question with an option
   (`--yes`, `--version`, `--copy-game` ...), or it stops at the first question.

   ```bash
   $CTL guest --timeout 300 -- bash /root/Storage/Download/7thDroid-dev/7thdroid.sh --install --dry-run --yes --version stable 2>/dev/null > "<scratchpad>/run.json"
   python -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d['exitCode'], d['timedOut']); print(d['stdout']['text'][-6000:]); print(d['stderr']['text'][-3000:])" "<scratchpad>/run.json"
   ```

3. **Dry runs (`--dry-run`) need no permission. Anything else does.** Even a dry run rotates
   `install.log` (three are kept), so a few dry runs push the user's last real install log out:
   when it may matter, copy it aside first (`guest -- cp ... /root/Storage/Download/`). This device
   has the user's real 7th Heaven install, with mods and saves. Ask before running `--install` (an update or
   repair), `--uninstall`, `--restore`, `--reinstall`, `--steam-shortcut` or `--backup`, and offer a
   `--backup` first before updates and uninstalls (the script offers one too unless `--no-backup`).
4. Tasks that may take longer than 10 minutes (a fresh install, .NET, a game copy): start them
   detached and follow the log, since `guest` stops at 600 s:

   ```bash
   $CTL guest -- sh -c 'nohup setsid bash /root/Storage/Download/7thDroid-dev/7thdroid.sh <options> >/tmp/7thdroid-run.out 2>&1 & echo $!'
   $CTL guest --timeout 590 -- sh -c 'while kill -0 <pid> 2>/dev/null; do sleep 5; done; tail -n 40 /tmp/7thdroid-run.out'
   ```

   Run the waiting call in the background and keep the user informed; repeat it until the pid is
   gone. Check `/root/.local/state/7thdroid/install.log` for the full story.
5. Report the exit code, the `==>` steps it went through, and any warning or error lines.

## logs

- Install and launch logs directly:
  `$CTL guest -- sh -c 'ls -lt /root/.local/state/7thdroid; tail -n 80 /root/.local/state/7thdroid/install.log'`.
- The redacted bundle, the one users attach to reports:
  `$CTL guest --timeout 300 -- bash /root/Storage/Download/7thDroid-dev/7thdroid.sh --save-logs`, then
  `adb shell ls -t "/sdcard/Documents/7thDroid Logs"` and `adb pull "/sdcard/Documents/7thDroid Logs/<newest>.tar" "<scratchpad>"`;
  list it with `tar tf`. Check that it really is redacted (no Steam account name, Steam ID, email,
  serial or IP address) whenever the redaction code changed.
- Proton/Wine problems in 7th Heaven or FF7: follow the droiddeckctl skill's diagnose steps; 7th
  Heaven's prefix is `/root/.local/share/Steam/steamapps/compatdata/<id from install.env>/pfx`.
  Its `applog*.txt` and `settings.xml` are in 7th Heaven's workshop folder (`seventh_workshop` in
  `lib/seventh_heaven.sh`), its installer log is `pfx/drive_c/7thdroid-7thHeaven-install.log`, and
  `FFNx.log`, `FFNx.toml` and `AppLoader.log` are in the game folder (`ff7_game_dir`). `lib/logs.sh`
  lists everything Save logs collects.

## launch (7th Heaven on the device)

Only when the user asks: it starts the user's real 7th Heaven.

- Through Steam (Steam copies of FF7): `$CTL start steam --wait --reuse --timeout 240`, then ask
  Steam for the **7th Heaven** play entry from inside the session:
  `$CTL guest -- droiddeck-steam-launch bigpicture "steam://rungameid/<id>"` (the id is
  `python3 lib/steam_shortcut.py gameid "$HOME/.local/share/7thdroid/7th Heaven.play.sh" "7th Heaven"`),
  `$CTL wait game --timeout 240`, a screenshot (Read it), `$CTL pacing --seconds 20` if the game is
  running, then `$CTL quit` and read `launch.log`. The stable 0.7.1 agent has no `library` command.
  In game, `input pad b` (Circle) confirms and `input pad a` (Cross) cancels; `input pad y` opens
  the field menu.
- Through 7thDroid's menu: the menu's launch sets FFNx options first, so it is the path users take.

## menu (the window, driven like a player would)

Run the deployed tree in a tile-like gamescope session. With `SEVENTHDROID_GUI_APP=1` and a display
it opens the Python app (lib/app.py): Play / Manage / Logs, plus Installed mods, Profiles, Catalogs
and, for a Steam copy, Play FINAL FANTASY VII with Steam. Without that variable
it opens the shell menu's window (lib/ui_gtk.py). Add `--dry-run` and every task the app starts is a
dry run:

```bash
$CTL run /usr/bin/env SEVENTHDROID_GUI_APP=1 /usr/bin/bash /root/Storage/Download/7thDroid-dev/7thdroid.sh --dry-run
$CTL wait ready --timeout 120
```

**Play FINAL FANTASY VII** in the app starts FF7 through AppWrapper with the current profile, without
opening 7th Heaven. It first prepares the game the way 7th Heaven's first Play does: the 2026/GOG
`ff7/workingdir` executables from `ff7/resources/ff7_1.02`, `direct/*` and `mods/Textures`, the 4 GB
patch (original kept as `.7thdroid-bak`), `ff7input.cfg` and the Steam app id. The game window covers
the app; press Circle / the pad's B after the opening credits, and the menu comes back when the game
exits. `--runtime-debug` writes AppWrapper's mod list to `log.txt` in the game folder.

**Installed mods** opens a mod's page with **Enable/Disable**, **Move up/Move down**, **Configure**
and **Remove**; **Sort by category** reorders the whole profile and **Import a mod** browses
Downloads for an `.iro`, `.zip`, `.7z` or folder mod and copies it into the library. Configure lists the mod's
`ConfigOption`s and saves the choice in the profile; a move that breaks an `OrderConstraints` entry
is refused with the constraint. Remove asks first, deletes the profile entry, the library entry and
the installed files, and leaves locked files in `PendingDelete`.

**Catalogs** lists the merged subscribed catalogs. **Subscriptions** adds, removes and refreshes
them; **Refresh catalogs** fetches each subscription once (on a worker, with a waiting page) and
keeps the last good cache when one fails. A mod's page shows its details and **Install**/**Update**;
the **Downloads** page shows a progress bar and **Cancel download**, and the menu stays usable while
it runs. Tests must not install into the user's real library without permission: use a scratch home
with a fake prefix and library, or restore the real `library.xml`, profile and `settings.xml`
afterwards.

**Profiles** creates, selects and deletes 7th Heaven profiles in the app; create starts an empty
profile and selects it, and the current profile can't be deleted. The current profile is what Play
loads. **Play FINAL FANTASY VII with Steam** asks Steam to start the **7th Heaven** play entry, so the
overlay and achievements apply; the app stays open. Launching that entry from Steam's library tests
the same path without the app.

To exercise the Installed page without touching the real library, push a scratch home and give it a
fake prefix, library and profile:

```bash
$CTL run /usr/bin/env HOME=/root/Storage/Download/7thdroid-m1 \
  XDG_DATA_HOME=/root/Storage/Download/7thdroid-m1/data \
  XDG_STATE_HOME=/root/Storage/Download/7thdroid-m1/state \
  XDG_CACHE_HOME=/root/Storage/Download/7thdroid-m1/cache \
  XDG_CONFIG_HOME=/root/Storage/Download/7thdroid-m1/config \
  SEVENTHDROID_GUI_APP=1 /usr/bin/bash /root/Storage/Download/7thDroid-dev/7thdroid.sh
```

- Controller: `$CTL input pad up|down|left|right` moves the focus, `a` selects, `lb`/`rb` switch tabs
  (menu: Play / Manage / Logs; tasks: Progress / Log), `input stick right 0 -1 --hold 600` scrolls.
  B does nothing. The pad is DroidDeck's virtual "Xbox 360 Controller", read from `/dev/input`.
- Touch: `$CTL input tap X Y` in session pixels (`state` → `session.output`), or Android taps
  (`adb shell input tap`, screen pixels) when DroidDeck's touch mode is **direct**; in **touchpad**
  mode a tap clicks wherever the pointer is.
- Screenshot after every step and Read it. The window's log is `/root/.local/state/7thdroid/ui.log`.
- The installed tile: `$CTL ui click rail-desktop`, then `$CTL ui click --match "7thDroid Canary AppImage"`
  (or "7thDroid AppImage"). A test AppImage is built with `packaging/build-appimage.sh` (WSL has the
  tools) and added with Desktop > Add (the + button) > AppImage > Choose file.

## Device notes

- Settings worth changing for a test, and restoring after: `$CTL prefs set session nativeUserland
  true|false --type bool` (Run without proot), `orientation 1 --type int` (portrait; `--type remove`
  for the default), `touch direct|touchpad`, `displayResolution.steam screen` (match screen for
  non-tile runs; tiles use `displayResolution.lxqt`). They apply from the next session.
- DroidDeck rotates a running session, but X11 programs keep their first size (letterboxed) until the
  next session; test portrait by starting the session in portrait.

## After

Stop any session you started (`$CTL stop`), say what was deployed (`.deployed`), what ran and the
result, with screenshot paths. Don't leave detached runs going without telling the user.
