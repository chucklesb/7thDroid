---
name: device-test
description: Test this 7thDroid working tree on the connected DroidDeck device - push it to the phone with LF line endings, run 7thdroid.sh inside a DroidDeck session (dry runs by default), read its install and launch logs, save and pull a redacted log bundle, and drive the app's window and a game launch with screenshots. Use when the user asks to test, try, deploy, sync or run 7thDroid on the device, phone or handheld, or to check its logs there.
---

# /device-test

Usage: `/device-test [status|sync|run|logs|launch] [-- <7thdroid.sh options>]`. With no action:
**status**, then **sync**, then a **run** of `--install --dry-run --yes`.

Commands run in bash on the development machine (WSL), with `adb` on PATH and a DroidDeck checkout for
its control tool (`CLAUDE.local.md` says where it is):

```bash
CTL="python3 $HOME/dev/refs/DroidDeck/tools/droiddeckctl"
```

`CLAUDE.local.md` (git-ignored) has this machine's device target: serial, device folder. Pass
`--serial` / `-s` when more than one device is connected.

| Where | Host / adb | Inside the session |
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
python3 .claude/skills/device-test/stage.py . "$STAGE"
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
   python3 -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d['exitCode'], d['timedOut']); print(d['stdout']['text'][-6000:]); print(d['stderr']['text'][-3000:])" "<scratchpad>/run.json"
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
python3 .claude/skills/device-test/scratch_home.py . "<scratchpad>/7thdroid-g1"   # needs GTK: run under xvfb-run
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
  python3 .claude/skills/device-test/navtest.py --serial <serial> \
    --trace /sdcard/Download/7thdroid-g1/trace.jsonl .claude/skills/device-test/nav-landscape.json
  adb pull /sdcard/Download/7thdroid-g1/shots "<scratchpad>"
  ```

  `nav-landscape.json` and `nav-portrait.json` (portrait stacks the Play buttons, one more Down) cover
  the tabs' first items, a choice popup and its return, tab memory, the right stick, both ends of
  Settings, a mod page and back, and two ▲ moves. `nav-keyboard.json` opens Catalogs, opens the
  on-screen keyboard, moves across its rows, types with A and the face buttons, uses LB/RB and both
  triggers, submits with R2 and closes with B. `nav-history.json` checks that B returns to the page
  it came from: a catalog page opened from an installed mod, and **View downloads** and back. It needs
  a home built with `scratch_home.py --history` (a catalog page for Mod 01 and a paused download).
  They expect a fresh scratch home and app: push it again and restart the app between runs. Delete
  the old `trace.jsonl` first.
- Touch: `$CTL input tap X Y` in session pixels (`state` → `session.output`), or Android taps
  (`adb shell input tap`, screen pixels) when DroidDeck's touch mode is **direct**; in **touchpad**
  mode a tap clicks wherever the pointer is.
- Screenshot after every step and Read it. The window's log is `/root/.local/state/7thdroid/7thdroid.log`.
- The installed tile: `$CTL ui click rail-desktop`, then `$CTL ui click --match "7thDroid Canary AppImage"`
  (or "7thDroid AppImage"). A test AppImage is built with `packaging/build-appimage.sh` (WSL has the
  tools).

- Holding a pad button across something else (a game exit, say): `$CTL input pad a --action down`, do the
  other thing, then `$CTL input pad a --action up`. `--hold MS` is for a press of a known length.

## lock the inputs (before any driven test)

A stray touch, button press or rotation changes the screen under a test. Before a test that drives the
app or the game, and after the device is ready:

```
.claude/skills/device-test/lock_input.sh --serial SERIAL on 900   # SECONDS, default 900
.claude/skills/device-test/lock_input.sh --serial SERIAL off      # when done, or let it expire
```

`on` freezes the rotation where it is and holds the touchscreen (`fts_ts`) and the pad (`Xbox Wireless
Controller`) with an exclusive grab from a small root helper (`inputhold.c`, built static for arm64 by
`build_inputhold.sh` on first use, using the repo's pinned nixpkgs). Android and DroidDeck see nothing
from those two devices; `droiddeckctl input ...`, the bot's guest-side pad and uinput injection still
work (checked: a held pad swallows injected events, and `input pad down` still moves the window). The
power button and volume keys stay free, so the device can still be switched off by hand. The grab ends
on its own after SECONDS, when the helper is killed, or at reboot, so a crashed test cannot leave the
device locked. Lock for a little longer than the run, and run `off` afterwards (it restores the
auto-rotate setting and prints how many events were swallowed, which shows whether someone touched the
device). Take it off to use the device by hand, for example to sign in to Steam. `status` shows the state.
The window tests under xvfb have no real input to block. A mirror such as scrcpy forwards the host's
mouse and keyboard, so start it with `--no-control` if one is open during a run.

## stress runs and crash hunting

For a fault that only shows now and then (a SIGSEGV in the window, say), run the app for a long time under
input that looks like a person's, and make sure a crash leaves evidence.

**Evidence.** The app enables `faulthandler` (all threads) on stderr at start, so a fatal signal leaves a
Python stack (and, on Python 3.14, a C stack) in the session's `session.log`. DroidDeck keeps each session's
stdout/stderr there, with `events.jsonl` (a `guest.exited` with `status` 139 is a SIGSEGV), `crash.log`
(Android's crash buffer) and `memory-pressure.log`, in
`/data/user/0/com.droiddeck.launcher/files/logs/<session>/` (root: `adb shell su -c ...`). Each session has its
own folder, so a restart does not lose it; `7thdroid.log` is emptied at every start. The app does not log page
changes unless Detailed logs is on (`ui-trace.jsonl`). Symbolize a GTK frame with the dbgsym package for the
device's exact version (`nm` on the unstripped library, and the matching GTK source for the function).

**Test the real thing: the tile and the real install.** Put the build in the Canary tile
(`build_tile.sh`, below; the build needs `FFNX_DIR=$PWD/assets/ffnx` here) and open it from Desktop or
with `$CTL run /usr/local/bin/droiddeck-appimage-run <the tile's folder under /opt/appimages>`: that is
the chain the user launches (`dbus-run-session`, `droiddeck-game-gpu`, `SEVENTHDROID_APPIMAGE=1`, `AppRun`,
`7thdroid.sh`), on the real prefix, workshop and settings. Do not stage the tree and run it from a stand-in
folder, and do not use a scratch home for a crash hunt: the user must be able to open the same tile and
repeat the run. Instrumentation is part of the build and the user can switch it on: turn on
**Settings > Debug > Detailed logs** and the app writes its UI trace to `ui-trace.jsonl` in its state folder
(`/root/.local/state/7thdroid/` in the guest), which `monkey.py` reads by default.
`SEVENTHDROID_UI_TRACE=<file>` still overrides it for scratch runs. Scratch homes (`scratch_home.py`) are only
for tests that need a fixed state, such as the layout checks.

The real install may open on the setup page (when its FFNx build differs from the bundled one): screenshot
first, then Right and A choose **Later**.

**Input fast enough to matter.** Every input through DroidDeck's agent (`$CTL input`, `content call`, so also
`navtest.py`) costs about 1.06 s: Android starts its Java `content` tool each time. A guest program can make
its own pad instead: DroidDeck's fake-input layer (`LD_PRELOAD` `libfakeinput.so`, `FAKE_EVDEV_UINPUT=1`)
emulates `/dev/uinput` for guest programs, and the app finds the new pad at its next scan (every 2 s) and
reads it like the session's pad, at native speed. The program needs the app's `FAKE_EVDEV_*` and `LD_PRELOAD`
variables, which `/proc/<app pid>/environ` holds. Android-side taps still need the agent (about 1 s each).

**The tools** (in this folder; push them next to the scratch home, `/sdcard/Download/7thdroid-g1/`):

- `monkey.py`: a browsing bot that runs in the guest beside the app (needs the UI trace: Detailed logs on), with its
  own uinput pad. It runs errands like a person: open Installed mods or Browse catalogs, scroll to a mod,
  open it, glance or watch for up to 8 s, sometimes scroll it or open its catalog page, go back (sometimes
  one B too many), pick another; now and then wander the tabs. While browsing, A is only pressed on controls that open
  pages (`SAFE_FOCUS`), so a run is not derailed by an Uninstall or a long task. `--session` plays a
  settings session instead: Play with mods (ended after 8-20 s), review and change settings, play, review
  each mod's options in list order, play, and so on; the changes stay (the device is a test device).
  `--favour id,id` sends most Installed-mods picks to those mods. It logs every input, samples the app's memory every 20 inputs (resident, peak, heap, file, shared), checks that the app is alive, and ends with a summary of
  pages reached and A presses it skipped. Start it detached, since `guest` stops at 600 s:

  ```bash
  G=/root/Storage/Download/7thdroid-g1
  $CTL guest -- sh -c "nohup setsid python3 -I $G/monkey.py --minutes 20 --seed 41 \
    --log $G/monkey-41.log >$G/monkey-41.out 2>&1 & echo \$!"
  ```

- `stress_preview.py`: a scripted loop run in place of the app (same process, `app.App()`), opening and
  leaving mod and catalog pages with random stays; repetitive, but needs no trace and no pad.
- `popup_stress.py`: opens choice popups with long lists in the real app window, scrolls them and closes them within
  a random 20-600 ms, which is mid-way through GTK 3's overlay-scrollbar fade. A build that destroys a scrolled window
  mid-fade leaves a timer behind that fires on freed memory; with `MALLOC_PERTURB_=165` the unfixed build dies within
  about 25 cycles, and a fixed one runs 1000 (about 14 minutes). Start it with `$CTL run` in place of the app:
  `env MALLOC_PERTURB_=165 python3 -I popup_stress.py <the tile's lib folder> --cycles 1000`, with stderr in a file.
- `make_gif.py`: writes a synthetic animated GIF (default 1200x1200, 170 frames, 50 ms) for a scratch home;
  `scratch_home.py <repo> <dest> <file>` makes it Mod 01's preview.

**One bot run per app start.** The app attaches to the first test pad it sees. When a bot ends (or is killed) its
pad goes away, and a second bot's pad is never picked up: the new bot's presses do nothing. Restart the app
(`$CTL stop`, open the tile, `wait ready`) before each bot run.

**Fresh install.** To start from nothing, stop the session and delete the prefix
(`.../linuxfs/root/.local/share/Steam/steamapps/compatdata/2843694199`), `~/.local/share/7thdroid` and
`~/.local/state/7thdroid` through `adb shell su -c`. Anything made again through su must be chowned to the app's
uid (`stat -c %u:%g` of `.local/share/Steam`), or the guest cannot write to it. To seed Detailed logs, put
`{"ffnx_debug_logging": true}` in `~/.local/share/7thdroid/prefs.json` with that owner and mode 600. Open the tile:
setup runs from the pad (A through the disclaimer, the Steam copy, "Don't restore") and takes about ten minutes; FFNx
is installed with the game. A wipe this way leaves the catalog and preview caches in `~/.cache/7thdroid`. Mods come from Downloads > Browse catalogs: in the search box
`droiddeckctl input key A --mod CTRL` selects the text and `input text` replaces it; check the page in the trace after
each step, because a blind key sequence drifts. A profile that lacks a mod's prerequisites shows a "Play with mods?"
page; the bot presses "Play anyway".

Kill a host-side bot by pid or with `pgrep -f -x`: `pkill -f "monkey.py"` from a shell whose own command line
holds the pattern kills that shell too.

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
python3 .claude/skills/device-test/replace_tile.py --serial <serial> "7thDroid Canary" dist/<build>.AppImage
```

`replace_tile.py` finds the tile by its `name`, unpacks the AppImage on this machine (unsquashfs), pushes
it as a tar, extracts it next to `app/` with the tile folder's owner and SELinux label, and swaps
the folders, which is what DroidDeck's own update does (`AppImageManager.replace`). The tile keeps its
id, name and icon, so open it from Desktop as before (`$CTL ui click --match "Open 7thDroid Canary"`);
the version in the window's header confirms the build. The tile's id still carries the first build's
file name, which does not matter. Adding a tile that does not exist yet, or removing one, still goes
through the Desktop page (Add, or the tile's own page > Remove; never the Desktop page's Uninstall).

## the same build behind the Steam entry

The Steam entry runs the tile opened most recently (`~/.local/share/7thdroid/steam-target` names it), so a
build from `build_tile.sh` is already behind it. If another tile was opened since, open the Canary tile once.
The version in the window's header confirms the build.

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
