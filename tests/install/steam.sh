# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# The Steam entry, Play under Steam and how the app opens.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

the_steam_entry_and_play_under_steam() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
APP=$T/.local/share/7thdroid/7thDroid.sh
check "--steam-shortcut succeeds" bash -c "bash '$REPO/7thdroid.sh' --yes --steam-shortcut >'$T/out.log' 2>&1"
check "still one entry: adding again replaces it" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$APP")"
check "the entry shows 7thDroid's icon" test "$(shortcut_icons)" = "$T/.local/share/7thdroid/7thdroid.png"
check "the icon file is the bundled one" cmp -s "$T/.local/share/7thdroid/7thdroid.png" "$REPO/assets/7thdroid.png"
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
touch "$GAME/AF3DN.P" "$GAME/FFNx_steam_api.dll"
# FFNx.toml is written from FFNx's own default file at each launch, never from the file already there:
# a value a mod or an interrupted launch left behind must be gone afterwards.
printf 'renderer_backend = 0\nenable_steam_achievements = false\nenable_vsync = false\nenable_auto_run = false\nff7_fps_limiter = 1\n' > "$GAME/FFNx.toml.7thdroid-default"
printf 'renderer_backend = 0\nenable_steam_achievements = false\nenable_vsync = false\nenable_auto_run = false\nff7_fps_limiter = 3\n' > "$GAME/FFNx.toml"
printf '{"enable_auto_run": true, "enable_vsync": true, "renderer_backend": 3}' > "$T/.local/share/7thdroid/prefs.json"
: > "$STUB_LOG"
check "play under Steam" bash -c "SteamGameId=1 bash '$REPO/7thdroid.sh' --play --yes >'$T/play.log' 2>&1"
check "the game itself is started, in 7thDroid's prefix" grep -q $'^waitforexitandrun\t'"${CD##*/}"$'\tff7_en.exe' "$STUB_LOG"
check "7th Heaven is not started" bash -c "! grep -q '7th Heaven.exe' '$STUB_LOG'"
check "Steam Compatibility on under Steam" grep -qx 'enable_steam_achievements = true' "$GAME/FFNx.toml"
check "the app's settings are in FFNx.toml after the game" grep -qx 'enable_auto_run = true' "$GAME/FFNx.toml"
check "vsync is off, whatever an older version stored" grep -qx 'enable_vsync = false' "$GAME/FFNx.toml"
check "always Vulkan, whatever an older version stored" grep -qx 'renderer_backend = 5' "$GAME/FFNx.toml"
check "a stale value from the old file is gone" grep -qx 'ff7_fps_limiter = 1' "$GAME/FFNx.toml"
# Settings > Debug > Detailed logs: the loader's log, FFNx's traces and the whole environment.
# The game's command also shows how frames reach the screen: past gamescope's layer.
printf 'renderer_backend = 0\nenable_steam_achievements = false\nenable_vsync = false\nenable_auto_run = false\nff7_fps_limiter = 1\ntrace_all = false\ntrace_loaders = false\ntrace_renderer = false\nvertex_log = false\n' > "$GAME/FFNx.toml.7thdroid-default"
printf '{"ffnx_debug_logging": true}' > "$T/.local/share/7thdroid/prefs.json"
check "play with detailed logs" play
check "detailed logs ask for the loader's log" grep -q 'Loader debug log: ' "$T/play.log"
check "detailed logs say they are on" grep -q 'Detailed logs are on' "$T/play.log"
check "detailed logs show the game's command" grep -q 'Command: cd ' "$T/play.log"
check "the game skips gamescope's layer" grep -q 'Command: cd .*DISABLE_GAMESCOPE_WSI=1 vk_xwayland_wait_ready=true' "$T/play.log"
check "without Steam's overlay the game's preload is left alone" bash -c "! grep -q 'Command: cd .*LD_PRELOAD=' '$T/play.log'"
check "play with Steam's overlay kept for the game" bash -c "SEVENTHDROID_GAME_PRELOAD=/x/gameoverlayrenderer.so bash '$REPO/7thdroid.sh' --play --yes >'$T/play.log' 2>&1"
check "the game gets Steam's overlay back" grep -q 'Command: cd .* LD_PRELOAD=/x/gameoverlayrenderer.so .*ff7_en.exe' "$T/play.log"
check "detailed logs list the whole environment" grep -q 'Environment:.*every variable' "$T/.local/state/7thdroid/launch.log"
check "detailed logs switch the FFNx traces on" grep -qx 'trace_loaders = true' "$GAME/FFNx.toml"
check "detailed logs keep the flooding traces off" bash -c "grep -qx 'trace_all = false' '$GAME/FFNx.toml' && grep -qx 'trace_renderer = false' '$GAME/FFNx.toml' && grep -qx 'vertex_log = false' '$GAME/FFNx.toml'"
printf 'renderer_backend = 0\nenable_steam_achievements = false\nenable_vsync = false\nenable_auto_run = false\nff7_fps_limiter = 1\n' > "$GAME/FFNx.toml.7thdroid-default"
printf '{"enable_auto_run": true, "enable_vsync": true, "renderer_backend": 3}' > "$T/.local/share/7thdroid/prefs.json"
# The window is told when the game has the controller: after the last step before it, until it exits.
game_messages() { grep -E '^(game \||proton-run waitforexitandrun ff7_en.exe)' "$T/ui.log"; }
AROUND_THE_GAME=$(printf 'game | running: True\nproton-run waitforexitandrun ff7_en.exe\ngame | running: False')
ARGS=(--play --yes)
check "play in the window" windowed 7thdroid.sh
check "the window hears the game start and exit" test "$(game_messages)" = "$AROUND_THE_GAME"
STUB_GAME_STATUS=3 windowed 7thdroid.sh || true
check "a game that fails still reports its exit" test "$(game_messages)" = "$AROUND_THE_GAME"
ARGS=(--play --yes --dry-run)
check "a dry run in the window" windowed 7thdroid.sh
check "a dry run says nothing about a game" test -z "$(game_messages)"
# Under Steam, Play tags the game's window with the 7thDroid entry's id so it is shown (lib/steam_focus.py).
mkdir -p "$T/xshim"
for tool in xwininfo xprop; do
  printf '#!/bin/sh\necho "%s $*" >> "%s"\n' "$tool" "$T/x.log" > "$T/xshim/$tool"
  chmod +x "$T/xshim/$tool"
done
: > "$T/x.log"
check "play under Steam runs the focus watcher on the game display" bash -c "PATH='$T/xshim':\$PATH SteamGameId=1 SteamAppId=2816626776 STEAM_GAME_DISPLAY_0=:9 STUB_GAME_SECONDS=2 bash '$REPO/7thdroid.sh' --play --yes >'$T/play.log' 2>&1 && grep -q 'xwininfo -display :9 -root -children' '$T/x.log'"
check "the watcher is gone once the game ends" bash -c "! pgrep -f '[s]team_focus.py watch --display :9' >/dev/null"
check "the launch log says it stopped" grep -q 'Steam focus: stopped' "$T/.local/state/7thdroid/launch.log"
: > "$T/x.log"
check "no watcher without a Steam app id" bash -c "PATH='$T/xshim':\$PATH SteamGameId=1 STEAM_GAME_DISPLAY_0=:9 STUB_GAME_SECONDS=1 bash '$REPO/7thdroid.sh' --play --yes >'$T/play.log' 2>&1 && ! grep -q -- '-children' '$T/x.log'"
check "the launch log names the window" grep -q 'Window: 1280x720' "$T/.local/state/7thdroid/launch.log"
check "the launch log reads the screen from the game display" grep -q 'Screen: not detected (X display :9 did not answer)' "$T/.local/state/7thdroid/launch.log"
check "the launch log starts the launch details" grep -q 'Launch details (' "$T/.local/state/7thdroid/launch.log"
check "the details say how 7thDroid was started" grep -q 'Started from:  Steam' "$T/.local/state/7thdroid/launch.log"
check "the details list the profile" grep -q 'Profile:' "$T/.local/state/7thdroid/launch.log"
check "the details are also kept as JSON" test -s "$T/.local/state/7thdroid/launch-info.json"
printf 'an earlier launch\n' > "$GAME/FFNx.log"
check "play without Steam" play
check "the earlier launch's game log is kept before the game starts" bash -c "grep -q 'an earlier launch' '$T'/.local/state/7thdroid/game-logs/*/game/FFNx.log"
check "the earlier launch's details rotated with its log" test -s "$T/.local/state/7thdroid/launch-info.json.1"
check "Steam Compatibility off without Steam" grep -qx 'enable_steam_achievements = false' "$GAME/FFNx.toml"
check "the Steam launcher passes tasks on (dry run)" bash -c "bash '$APP' --play --dry-run --yes > '$T/play.log' 2>&1 && grep -q 'FINAL FANTASY VII was not started' '$T/play.log'"
cleanup
}
section "The Steam entry, and Play under Steam" the_steam_entry_and_play_under_steam

the_steam_entry_opens_the_7thdroid_tile_opened_last() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
# spaces in every path: the tiles folder and a tile's id
export SEVENTHDROID_TILES_DIR="$T/app images"
DATA=$T/.local/share/7thdroid
APP=$DATA/7thDroid.sh
VDF=$STEAM_ROOT/userdata/12345/config/shortcuts.vdf
tree_of() { printf '%s/%s/app/share/7thdroid\n' "$SEVENTHDROID_TILES_DIR" "$1"; }
# make_tree DIR VERSION - a copy of this working tree
make_tree() {
  mkdir -p "$1"
  [ -e "$1/7thdroid.sh" ] || cp -a "$REPO/7thdroid.sh" "$REPO/lib" "$REPO/assets" "$1/"
  printf '%s\n' "$2" > "$1/VERSION"
}
# make_tile ID VERSION BUILD - a tile whose AppRun records how it was called, then exits
make_tile() {
  local tree app
  tree=$(tree_of "$1") app=$SEVENTHDROID_TILES_DIR/$1/app
  make_tree "$tree" "$2"
  # shellcheck disable=SC2016 # $APPDIR and $* are for the AppRun to expand
  printf '#!/bin/bash\nprintf "%%s|%%s|%%s\\n" %q "$APPDIR" "$*" > %q\n' "$3" "$T/ran" > "$app/AppRun"
}
# Opening 7thDroid with no task, with a python3 that stands in for GTK and the window.
mkdir -p "$T/pyshim"
printf '#!/bin/sh\ncase "$*" in *app.py*) echo opened > "%s" ;; esac\nexit 0\n' "$T/opened" > "$T/pyshim/python3"
chmod +x "$T/pyshim/python3"
# shellcheck disable=SC2329 # run through check
open_tree() { rm -f "$T/opened"; PATH=$T/pyshim:$PATH DISPLAY=:99 bash "$1/7thdroid.sh" > "$T/open.log" 2>&1 && test -e "$T/opened"; }
entry_runs() { rm -f "$T/ran"; bash "$APP" "$@" > "$T/entry.log" 2>&1 && cat "$T/ran"; }
target() { cat "$DATA/steam-target"; }

STABLE=$(tree_of "7thdroid stable") CANARY=$(tree_of "7thdroid-canary")
make_tile "7thdroid stable" 9.0.0 stable
make_tile "7thdroid-canary" 9.1.0-beta.1 canary
check "Add to Steam from a tile" bash -c "bash '$STABLE/7thdroid.sh' --yes --steam-shortcut > '$T/out.log' 2>&1"
check "records the tile" test "$(target)" = "$STABLE"
check "and makes no copy" test ! -e "$DATA/7thdroid"
check "the recorded tile runs" test "$(entry_runs)" = "stable|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|"
check "an inherited APPDIR is not trusted" test "$(APPDIR=/somewhere/else entry_runs)" = "stable|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|"
check "arguments pass through" test "$(entry_runs --play --dry-run)" = "stable|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|--play --dry-run"
make_tile "7thdroid stable" 9.0.1 updated
check "a tile updated in place runs the new build" test "$(entry_runs)" = "updated|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|"

check "opening stable" open_tree "$STABLE"
check "keeps stable as the target" test "$(target)" = "$STABLE"
check "opening Canary" open_tree "$CANARY"
check "makes Canary the target" test "$(target)" = "$CANARY"
check "the entry runs Canary" test "$(entry_runs)" = "canary|$SEVENTHDROID_TILES_DIR/7thdroid-canary/app|"
make_tree "$T/other tree" 9.9.9
check "opening a tree that is not a tile" open_tree "$T/other tree"
check "leaves the target alone" test "$(target)" = "$CANARY"

rm -f "$DATA/steam-target"
check "no target file: stable before Canary" test "$(entry_runs)" = "updated|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|"
: > "$DATA/steam-target"
check "an empty target file: stable" test "$(entry_runs)" = "updated|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|"
printf '%s\n' "$T/gone/app/share/7thdroid" > "$DATA/steam-target"
check "a stale target: stable" test "$(entry_runs)" = "updated|$SEVENTHDROID_TILES_DIR/7thdroid stable/app|"
check "which does not rewrite the target" test "$(target)" = "$T/gone/app/share/7thdroid"
# shellcheck disable=SC2016 # the command substitution must reach the file as text
printf '$(touch %s)\n' "$T/sourced" > "$DATA/steam-target"
entry_runs > /dev/null
check "the target file is read as data" test ! -e "$T/sourced"
mv "$SEVENTHDROID_TILES_DIR/7thdroid stable" "$T/stable aside"
check "no stable tile: Canary" test "$(entry_runs)" = "canary|$SEVENTHDROID_TILES_DIR/7thdroid-canary/app|"
mv "$SEVENTHDROID_TILES_DIR/7thdroid-canary" "$T/canary aside"
entry_status=0
bash "$APP" > "$T/entry.out" 2> "$T/entry.err" || entry_status=$?
check "no tiles: the entry fails" test "$entry_status" = 1
check "and says why on stderr" grep -qF "7thDroid isn't installed any more" "$T/entry.err"
mv "$T/stable aside" "$SEVENTHDROID_TILES_DIR/7thdroid stable"
mv "$T/canary aside" "$SEVENTHDROID_TILES_DIR/7thdroid-canary"

check "Add to Steam from a checkout" bash -c "bash '$T/other tree/7thdroid.sh' --yes --steam-shortcut > '$T/out.log' 2>&1"
check "records the checkout" test "$(target)" = "$T/other tree"
check "and makes no copy either" test ! -e "$DATA/7thdroid"
check "the entry runs the checkout" bash -c "bash '$APP' --status | grep -q '\"version\": *\"9.9.9\"'"

# A launcher that differs from what this 7thDroid writes.
stale_launcher() {
  rm -f "$DATA/steam-target"
  printf '#!/bin/bash\nexit 3\n' > "$APP"
  cp "$APP" "$T/stale-launcher"
}
stale_launcher
vdf_before=$(md5sum < "$VDF")
check "opening a tile with a stale launcher" open_tree "$CANARY"
check "replaces the launcher" bash -c "! cmp -s '$APP' '$T/stale-launcher'"
check "which is executable" test -x "$APP"
check "records the tile it came from" test "$(target)" = "$CANARY"
check "leaves shortcuts.vdf byte-identical" test "$(md5sum < "$VDF")" = "$vdf_before"
check "and the entry runs the tile" test "$(entry_runs)" = "canary|$SEVENTHDROID_TILES_DIR/7thdroid-canary/app|"
touch -d 2001-01-01 "$APP"
cp "$APP" "$T/new-launcher"
check "opening it again" open_tree "$CANARY"
check "changes nothing in the launcher" bash -c "cmp -s '$APP' '$T/new-launcher' && test \$(date -r '$APP' +%Y) = 2001"
check "leaves no temporary files" test -z "$(find "$DATA" -maxdepth 1 \( -name '7thDroid.sh.*' -o -name 'steam-target.*' \))"

stale_launcher
# shellcheck disable=SC2016 # $last and $@ are for the stub to expand
printf '#!/bin/sh\nfor last; do :; done\ncase $last in */7thDroid.sh) exit 1 ;; esac\nexec %q "$@"\n' "$(command -v mv)" > "$T/pyshim/mv"
chmod +x "$T/pyshim/mv"
check "the app still opens when the launcher can't be written" open_tree "$CANARY"
check "the launcher is left as it was" cmp -s "$APP" "$T/stale-launcher"
check "no temporary launcher is left" test -z "$(find "$DATA" -maxdepth 1 -name '7thDroid.sh.*')"
rm -f "$T/pyshim/mv"

rm -f "$APP" "$DATA/steam-target"
check "opening a tile without a Steam launcher" open_tree "$CANARY"
check "creates no launcher" test ! -e "$APP"
check "and no target" test ! -e "$DATA/steam-target"
unset SEVENTHDROID_TILES_DIR
cleanup
}
section "The Steam entry opens the 7thDroid tile opened last" the_steam_entry_opens_the_7thdroid_tile_opened_last

add_to_steam_reaches_every_signed_in_client() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
APP=$T/.local/share/7thdroid/7thDroid.sh
ENTRY=$(printf '7thDroid\t%s' "$APP")
check "install adds the arm64 client's entry" test "$(shortcuts "$STEAM_ROOT")" = "$ENTRY"
check "and the x86_64 client's" test "$(shortcuts "$X64_ROOT")" = "$ENTRY"
check "the x86_64 entry has the same icon" test "$(shortcut_icons)" = "$T/.local/share/7thdroid/7thdroid.png"
check "the log names both clients" bash -c "grep -qF 'Added to Steam (arm64).' '$T/out.log' && grep -qF 'Added to Steam (x86_64).' '$T/out.log'"
check "status says it is in Steam" test "$(status | field steam_shortcut)" = True
# one client never signed in: it is skipped, not an error
rm -rf "$X64_ROOT/config/loginusers.vdf" "$X64_ROOT/userdata"
check "--steam-shortcut with one client signed in" bash -c "bash '$REPO/7thdroid.sh' --yes --steam-shortcut >'$T/out.log' 2>&1"
check "the other client's list is not created" test ! -e "$X64_ROOT/userdata/12345/config/shortcuts.vdf"
check "only the arm64 client is named" bash -c "grep -qF 'Added to Steam (arm64).' '$T/out.log' && ! grep -qF 'Steam (x86_64)' '$T/out.log'"
mkdir -p "$X64_ROOT/userdata/12345/config"
cp "$STEAM_ROOT/config/loginusers.vdf" "$X64_ROOT/config/loginusers.vdf"
check "--steam-shortcut with both signed in" bash -c "bash '$REPO/7thdroid.sh' --yes --steam-shortcut >'$T/out.log' 2>&1"
check "the x86_64 client has it now" test "$(shortcuts "$X64_ROOT")" = "$ENTRY"
check "and the arm64 client still has one entry" test "$(shortcuts "$STEAM_ROOT")" = "$ENTRY"
# a program running from the x86_64 client's folder counts as Steam running
mkdir -p "$X64_ROOT/ubuntu12_32"
printf '#!/bin/bash\nwhile :; do sleep 1; done\n' > "$X64_ROOT/ubuntu12_32/steam"
chmod +x "$X64_ROOT/ubuntu12_32/steam"
bash "$X64_ROOT/ubuntu12_32/steam" &
STEAM_PID=$!
x64_before=$(md5sum < "$X64_ROOT/userdata/12345/config/shortcuts.vdf")
bash "$REPO/7thdroid.sh" --yes --steam-shortcut > "$T/out.log" 2>&1 || true
kill "$STEAM_PID" 2>/dev/null; wait "$STEAM_PID" 2>/dev/null
check "waits for it to close" grep -qF 'Steam is running' "$T/out.log"
check "and leaves its list alone" test "$(md5sum < "$X64_ROOT/userdata/12345/config/shortcuts.vdf")" = "$x64_before"
ARGS=(--uninstall)
check "uninstall" windowed 7thdroid.sh yes yes yes
check "removes the arm64 entry" test -z "$(shortcuts "$STEAM_ROOT")"
check "and the x86_64 entry" test -z "$(shortcuts "$X64_ROOT")"
cleanup
}
section "Add to Steam reaches every signed-in Steam client" add_to_steam_reaches_every_signed_in_client

steam_running_the_steam_entry_waits_without_a_question() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
# DroidDeck only applies the prefix's Proton choice with Steam closed, so a first install comes before
check "first install succeeds" installer
rm -f "$STEAM_ROOT/userdata/12345/config/shortcuts.vdf"
printf 'icon' > "$T/other.png"
python3 "$REPO/lib/steam_shortcut.py" add "$DD_BIN/droiddeck-steam-shortcuts" "Another game" "$T/other.sh" "$T" "$T/other.png" "$STEAM_ROOT" >/dev/null
VDF=$STEAM_ROOT/userdata/12345/config/shortcuts.vdf
vdf_before=$(md5sum < "$VDF")
# a process named steam, as steam_running looks for
printf '#!/bin/bash\nwhile :; do sleep 1; done\n' > "$T/steam"
chmod +x "$T/steam"
"$T/steam" &
STEAM_PID=$!
check "update with Steam running succeeds" installer
kill "$STEAM_PID" 2>/dev/null; wait "$STEAM_PID" 2>/dev/null
check "says how to add it later" grep -qF 'Add it later with Manage > Add to Steam' "$T/out.log"
check "Steam's list is left alone" test "$(md5sum < "$VDF")" = "$vdf_before"
check "it can be added later" bash -c "bash '$REPO/7thdroid.sh' --yes --steam-shortcut >'$T/out.log' 2>&1"
check "one entry for 7thDroid, beside the other game" test "$(shortcuts)" = "$(printf 'Another game\t%s\n7thDroid\t%s' "$T/other.sh" "$T/.local/share/7thdroid/7thDroid.sh")"
check "the new entry names 7thDroid's icon" grep -qxF "$T/.local/share/7thdroid/7thdroid.png" <(shortcut_icons)
cleanup
}
section -x "Steam running: the Steam entry waits, without a question" steam_running_the_steam_entry_waits_without_a_question
