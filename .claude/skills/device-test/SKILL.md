---
name: device-test
description: Test this 7thDroid working tree on the connected DroidDeck device - push it to the phone with LF line endings, run 7thdroid.sh inside a DroidDeck session (dry runs by default), read its install and launch logs, save and pull a redacted log bundle, and drive the app's window and a game launch with screenshots. Use when the user asks to test, try, deploy, sync or run 7thDroid on the device, phone or handheld, or to check its logs there.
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
| Task logs (last three runs each) | | `/root/.local/state/7thdroid/<task>.log*`: `install`, `install-ffnx`, `uninstall`, `backup`, `restore`, `steam-shortcut`, `save-logs` |
| Launch log | | `/root/.local/state/7thdroid/launch.log*` |
| Save-logs log | | `/root/.local/state/7thdroid/save-logs.log*` |
| Launch details (JSON) | | `/root/.local/state/7thdroid/launch-info.json*` (the readable block is at the top of `launch.log`) |
| Kept game and DroidDeck logs | | `/root/.local/state/7thdroid/game-logs/<time>/` (`game/`, `droiddeck/`, `meta.json`; three kept) |
| Install state | | `/root/.local/share/7thdroid/install.env` |
| Save logs bundles | `/sdcard/Documents/7thDroid Logs` | `/root/Storage/Documents/7thDroid Logs` |
| Backups | `/sdcard/Documents/7thDroid Backups` | `/root/Storage/Documents/7thDroid Backups` |

## status

1. `adb devices -l`: the device must be `device` (if not, see the adb skill).
2. `$CTL access`: `commands: true` is required for `run`; if false, ask the user to turn on
   Setup > Developer > Debugging tools (never toggle it yourself).
3. `$CTL state`: `appVersion` must be **0.6.9 or newer**; 0.8.0 is the current target and is
   proot-less by design (7thDroid uses the ARM64 DroidDeck-Proton build there). Check
   `session.phase`, `session.mode`. `guest`/`run`/`prefs` need a debug build with `agent.commands`
   on: on 0.8.0 enable Setup > Developer > Debugging tools, which the test device already has. A
   debuggable `.dev` package uses `export DROIDDECK_PACKAGE=com.droiddeck.launcher.dev` and must keep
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
2. Run it. With a task option the script runs that task, and it opens a window for its questions
   unless it is told not to: set `UI_MODE=none` and answer every question with an option
   (`--yes`, `--version`, `--source` ...), or it stops at the first question.

   ```bash
   $CTL guest --timeout 300 -- bash /root/Storage/Download/7thDroid-dev/7thdroid.sh --install --dry-run --yes --version stable 2>/dev/null > "<scratchpad>/run.json"
   python -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d['exitCode'], d['timedOut']); print(d['stdout']['text'][-6000:]); print(d['stderr']['text'][-3000:])" "<scratchpad>/run.json"
   ```

3. **The device is a test device: run whatever the test needs, with no permission asked.** That
   includes installs, updates, repairs, uninstalls, restores, backups, launching the game, and
   changes to the real library, profile, settings, controls presets and `install.env`. Dry runs are
   still the cheaper way to check a script's plan. A dry run rotates its task's log (three are kept),
   so when the last real log matters, copy it aside first (`guest -- cp ... /root/Storage/Download/`).
   Say what a test changed or started when reporting it.
4. Tasks that may take longer than 10 minutes (a fresh install, .NET, a game copy): start them
   detached and follow the log, since `guest` stops at 600 s:

   ```bash
   $CTL guest -- sh -c 'nohup setsid bash /root/Storage/Download/7thDroid-dev/7thdroid.sh <options> >/tmp/7thdroid-run.out 2>&1 & echo $!'
   $CTL guest --timeout 590 -- sh -c 'while kill -0 <pid> 2>/dev/null; do sleep 5; done; tail -n 40 /tmp/7thdroid-run.out'
   ```

   Run the waiting call in the background and keep the user informed; repeat it until the pid is
   gone. Check the task's log in `/root/.local/state/7thdroid/` (`install.log` for an install) for the full story.
5. Report the exit code, the `==>` steps it went through, and any warning or error lines.

## logs

- Install and launch logs directly:
  `$CTL guest -- sh -c 'ls -lt /root/.local/state/7thdroid; tail -n 80 /root/.local/state/7thdroid/install.log'`.
- The redacted bundle, the one users attach to reports:
  `$CTL guest --timeout 300 -- bash /root/Storage/Download/7thDroid-dev/7thdroid.sh --save-logs`, then
  `adb shell ls -t "/sdcard/Documents/7thDroid Logs"` and `adb pull "/sdcard/Documents/7thDroid Logs/<newest>.zip" "<scratchpad>"`;
  list it with `unzip -l`. Check that it really is redacted (no Steam account name, Steam ID, email,
  serial or IP address) whenever the redaction code changed.
- Proton/Wine problems in FF7 or an installer: follow the droiddeckctl skill's diagnose steps;
  7thDroid's prefix is `/root/.local/share/Steam/steamapps/compatdata/<id from install.env>/pfx`.
  Its `applog*.txt` and `settings.xml` are in the workshop folder under `pfx/drive_c/7thDroid`
  (`seventh_workshop` in `lib/seventh_heaven.sh`), its installer log is
  `pfx/drive_c/7thdroid-7thHeaven-install.log`, and `FFNx.log`, `FFNx.toml` and `AppLoader.log` are
  in the game folder (`ff7_game_dir`). `lib/logs.sh` lists everything Save logs collects.

## probe scripts

`probe/` holds small helpers for throwaway device work: `grun.sh 'commands'` runs a shell snippet in a
tile-like `run` session and prints its output, `probe.sh` probes the session's screen and window, and
`cleanup.sh` kills the leftover Wine processes of a test launch. They use `/sdcard/Download/7thdroid-probe`
on the device.

## launch (the game on the device)

It starts FINAL FANTASY VII from the install on the device; launch it whenever a test needs the game.

- Run Play in a tile-like `run` session (`$CTL run /usr/bin/bash <tree>/7thdroid.sh --play --yes`,
  or the app tile), not inside a desktop session: in an LXQt desktop session the game runs with no
  visible window and the loader never initializes, so `AppLoader.log` stops at "AppLoader init log".
- **Play with mods** / **Play without mods** in the app is the path users take
  (`--play`, `--play --vanilla`; `--play --dry-run` only prints the plan). In game, `input pad b`
  (Circle) confirms and `input pad a` (Cross) cancels; `input pad y` opens the field menu.
- Under Steam (overlay and achievements): `$CTL start steam --wait --reuse --timeout 240`, then ask
  Steam for the **7thDroid** entry from inside the session:
  `$CTL guest -- droiddeck-steam-launch bigpicture "steam://rungameid/<id>"` (the id is
  `python3 lib/steam_shortcut.py gameid "$HOME/.local/share/7thdroid/7thDroid.sh" 7thDroid`), play
  from the app that opens, then read `launch.log`. The Play tab says "Steam overlay and achievements
  on" when the app sees it is under Steam. Quitting the app ends a Steam session opened this way
  (DroidDeck's **Return to launcher after a game**). The 0.8.0 agent has the `library` command (0.7.1
  does not).
- To end the game from a script, kill the `ff7_en.exe` process in the guest. The app comes back and
  restores `FFNx.toml`; `launch.log` then records exit status 1.

## app (the window, driven like a player would)

Run the deployed tree in a tile-like gamescope session. With no task option the script opens the app
(lib/app.py): **Play**, **Manage**, **Settings** and **Logs**. Tasks the app starts are real ones; a scratch
home (below) keeps a UI test away from the real install when that is wanted, but is not required:

```bash
$CTL run /usr/bin/bash /root/Storage/Download/7thDroid-dev/7thdroid.sh
$CTL wait ready --timeout 120
```

**Play with mods** starts FF7 through the mod loader with the current profile. It first prepares the game
the way 7th Heaven's first Play does. The game window covers the app; press Circle / the pad's B after
the opening credits, and the app comes back when the game exits. `--runtime-debug` writes
the loader's mod list to `log.txt` in the game folder.

A test may change the real library, profile, settings, controls presets or `install.env`. A scratch
home with a fake prefix and library is for tests that need a known starting state.

To exercise the app without touching the real install, build a scratch home with a fake prefix,
library and profile (`scratch_home.py`: twelve mods, every third inactive, Mod 01 with a preview, a
cached catalog), push it, and point every folder the app writes to into it:

```bash
python .claude/skills/device-test/scratch_home.py . "<scratchpad>/7thdroid-g1"   # needs GTK: run under xvfb-run
adb push "<scratchpad>/7thdroid-g1" /sdcard/Download/
G=/root/Storage/Download/7thdroid-g1
$CTL run /usr/bin/env HOME=$G XDG_DATA_HOME=$G/data XDG_STATE_HOME=$G/state XDG_CACHE_HOME=$G/cache \
  XDG_CONFIG_HOME=$G/config SEVENTHDROID_LOGS_DIR=$G/logs SEVENTHDROID_BACKUP_DIR=$G/backups \
  SEVENTHDROID_UI_TRACE=$G/trace.jsonl /usr/bin/bash /root/Storage/Download/7thDroid-dev/7thdroid.sh
```

Without `SEVENTHDROID_LOGS_DIR` and `SEVENTHDROID_BACKUP_DIR`, Save logs and Back up write to the real
`Documents` folder even from a scratch home.

- Controller: `$CTL input pad up|down|left|right` moves the selection, `a` selects, `lb`/`rb` switch tabs
  (app: Play / Manage / Settings / Logs; tasks: Progress / Log), `input stick right 0 1 --hold 600`
  scrolls down. B goes back, and asks before exiting on a tab. The pad is DroidDeck's virtual "Xbox 360
  Controller", read from `/dev/input`. `input gamepad` (a uinput pad on the Android side) does not
  reach the app.
- Navigation runs: `navtest.py` plays a scenario (pad presses, stick holds, screenshots) in one
  `adb shell` and checks each step against the trace (`SEVENTHDROID_UI_TRACE`: page, selection,
  popup, scroll). Each press costs about a second, all of it in `content call`; the shell waits for
  the trace instead of sleeping. It stops at the first step whose page or selection is not the
  expected one, before later presses can land on a real task.

  ```bash
  python .claude/skills/device-test/navtest.py --serial <serial> \
    --trace /sdcard/Download/7thdroid-g1/trace.jsonl .claude/skills/device-test/nav-landscape.json
  adb pull /sdcard/Download/7thdroid-g1/shots "<scratchpad>"
  ```

  `nav-landscape.json` and `nav-portrait.json` (portrait stacks the Play buttons, one more Down) cover
  the tabs' first items, a choice popup and its return, tab memory, the right stick, both ends of
  Settings, a mod page and back, and two ▲ moves. `nav-keyboard.json` opens Catalogs, opens the
  on-screen keyboard, moves across its rows, types with A and the face buttons, uses LB/RB and both
  triggers, submits with R2 and closes with B. They expect a fresh scratch home and app: push it
  again and restart the app between runs. Delete the old `trace.jsonl` first.
- Touch: `$CTL input tap X Y` in session pixels (`state` → `session.output`), or Android taps
  (`adb shell input tap`, screen pixels) when DroidDeck's touch mode is **direct**; in **touchpad**
  mode a tap clicks wherever the pointer is.
- Screenshot after every step and Read it. The window's log is `/root/.local/state/7thdroid/7thdroid.log`.
- The installed tile: `$CTL ui click rail-desktop`, then `$CTL ui click --match "7thDroid Canary AppImage"`
  (or "7thDroid AppImage"). A test AppImage is built with `packaging/build-appimage.sh` (WSL has the
  tools).

## replacing the tile with a new build (no UI)

**Quick path: "put my changes in the tile so I can test them".** One command builds the working tree
(uncommitted work included) as a Canary AppImage in a staged copy, stops the session and swaps it into the
"7thDroid Canary" tile:

```bash
.claude/skills/device-test/build_tile.sh --serial 10.0.10.187:5555 keyboard.1   # LABEL: any name.N
```

The deployed tree (`sync`) is not the tile: it only runs through `droiddeckctl run`. Do this whenever the user
wants to try a change themselves, and say which build the tile holds. The steps behind it follow.

A tile is plain files in DroidDeck's rootfs (`opt/appimages/user/<id>/`: the unpacked image in `app/`,
beside `name`, `icon.png`, `comment`), and the device has root, so a new build goes in without the Add
dialog, which needs several clicks and a file picker:

```bash
$CTL stop                                   # nothing may be running from the tile
adb -s <serial> push dist/<build>.AppImage /sdcard/Download/    # optional: keeps the file with the others
python .claude/skills/device-test/replace_tile.py --serial <serial> "7thDroid Canary" dist/<build>.AppImage
```

`replace_tile.py` finds the tile by its `name`, unpacks the AppImage on this machine (unsquashfs), pushes
it as a tar, extracts it next to `app/` with the tile folder's owner and SELinux label, and swaps
the folders, which is what DroidDeck's own update does (`AppImageManager.replace`). The tile keeps its
id, name and icon, so open it from Desktop as before (`$CTL ui click --match "Open 7thDroid Canary"`);
the version in the window's header confirms the build. The tile's id still carries the first build's
file name, which does not matter. Adding a tile that does not exist yet, or removing one, still goes
through the Desktop page (Add, or the tile's own page > Remove; never the Desktop page's Uninstall).

## Device notes

- Settings worth changing for a test, and restoring after: `$CTL prefs set session nativeUserland
  true|false --type bool` (Run without proot), `orientation 1 --type int` (portrait; `--type remove`
  for the default), `touch direct|touchpad`, `displayResolution.steam screen` (match screen for
  non-tile runs; tiles use `displayResolution.lxqt`). They apply from the next session.
- DroidDeck rotates a running session, but X11 programs keep their first size (letterboxed) until the
  next session; test portrait by starting the session in portrait: `prefs set session orientation 1
  --type int` and `prefs set session displayResolution.portrait.steam screen` for a `run` session
  (without the second it stays 1280x800, letterboxed). Remove both with `--type remove` afterwards.

## After

Stop any session you started (`$CTL stop`), say what was deployed (`.deployed`), what ran and the
result, with screenshot paths. Don't leave detached runs going without telling the user.
