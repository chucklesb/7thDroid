#!/bin/bash
# End-to-end runs of 7thdroid.sh against fixture trees. DroidDeck's own Python helpers come from a
# DroidDeck checkout (DROIDDECK_SRC); tests/stubs/droiddeck-proton-run stands in for running Wine.
set -u
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DROIDDECK_SRC=${DROIDDECK_SRC:-}
DD_BIN=$DROIDDECK_SRC/tools/linuxfs/overlay/usr/local/bin
[ -n "$DROIDDECK_SRC" ] && [ -f "$DD_BIN/steam-compatibility" ] \
  || { echo "Set DROIDDECK_SRC to a DroidDeck checkout (https://github.com/Droid-Deck/DroidDeck)." >&2; exit 2; }
FAILED=0 PASSED=0
# No real window: only "windowed" runs get one, the stub.
unset DISPLAY WAYLAND_DISPLAY SEVENTHDROID_UI
# GTK falls back to wayland-0 with both unset; this keeps anything that reaches it off the desktop.
export GDK_BACKEND=x11
unset SEVENTHDROID_LOADER SEVENTHDROID_LOADER_DLL

pass() { PASSED=$((PASSED + 1)); printf '  ok   %s\n' "$1"; }
fail() { FAILED=$((FAILED + 1)); printf '  FAIL %s\n' "$1"; }
check() { local name=$1; shift; if "$@"; then pass "$name"; else fail "$name"; fi; }

# Removes the current fixture home, which is always a mktemp directory. KEEP=1 leaves it for debugging.
cleanup() {
  [ -n "${KEEP:-}" ] && { echo "  kept $T"; return; }
  case ${T:-} in
    "${TMPDIR:-/tmp}"/tmp.?*) rm -rf -- "$T" ;;
  esac
}

# fixture NAME -> sets T (a fresh fake home) and the environment 7thdroid.sh reads
fixture() {
  T=$(mktemp -d)
  export HOME=$T XDG_CONFIG_HOME=$T/.config XDG_DATA_HOME=$T/.local/share XDG_CACHE_HOME=$T/.cache XDG_STATE_HOME=$T/.local/state
  export STEAM_ROOT=$T/.local/share/Steam STUB_LOG=$T/stub.log
  export DROIDDECK_PROTON_RUN=$REPO/tests/stubs/droiddeck-proton-run
  export DROIDDECK_INNOEXTRACT=$T/none DROIDDECK_MSITOOLS=$T/none
  export DROIDDECK_APPS_DIR=$T/opt/droiddeck-apps
  export DROIDDECK_BIN=$DD_BIN DROIDDECK_PROTON_EXTRA=$REPO/tests/stubs/droiddeck-proton-extra
  # A developer's local assets/ffnx must not change what these tests exercise.
  export SEVENTHDROID_FFNX_DIR=$T/ffnx-bundle
  export SEVENTHDROID_BACKUP_DIR=$T/backups SEVENTHDROID_LOGS_DIR=$T/logs DROIDDECK_LOG_DIR=$T/ddlogs REDACT_ROOT=$T
  unset STUB_PROTON_EXTRA_FAIL DROIDDECK_STEAM_SHORTCUTS STUB_INNO_LAYOUT
  mkdir -p "$STEAM_ROOT/steamapps" "$DROIDDECK_APPS_DIR" "$STEAM_ROOT/config" "$STEAM_ROOT/userdata/12345/config"
  cp "$REPO/tests/fixtures/config.vdf" "$STEAM_ROOT/config/config.vdf"
  printf '"users"\n{\n\t"76561197960278073"\n\t{\n\t\t"MostRecent"\t"1"\n\t}\n}\n' > "$STEAM_ROOT/config/loginusers.vdf"
  # downloads are cached by the tests, so none touches the network
  mkdir -p "$XDG_CACHE_HOME/7thdroid"
  : > "$STUB_LOG"
  if [ "${1:-}" = no-proton ]; then
    python3 "$DD_BIN/steam-compatibility" "$STEAM_ROOT" > /dev/null
  else
    droiddeck_proton
  fi
}

# A DroidDeck-Proton build, registered by DroidDeck's steam-compatibility as on a device.
droiddeck_proton() {
  python3 -c 'import os, sys; sys.path.insert(0, sys.argv[1]); from fake_proton import make_tool; make_tool(sys.argv[2], "DroidDeck-Proton-11-11.9"); os.makedirs(os.path.join(sys.argv[2], "DroidDeck-Proton-11-11.9", "files", "bin-arm64"))' \
    "$REPO/tests/stubs" "$STEAM_ROOT/compatibilitytools.d"
  python3 "$DD_BIN/steam-compatibility" "$STEAM_ROOT" > /dev/null
}

# The same version's x86-64 build, which DroidDeck marks by its Wine layout.
x86_64_proton() {
  python3 -c 'import os, sys; sys.path.insert(0, sys.argv[1]); from fake_proton import make_tool; folder = make_tool(sys.argv[2], "DroidDeck-Proton-11-11.9 x86-64"); os.makedirs(os.path.join(folder, "files", "lib", "wine", "x86_64-unix"))' \
    "$REPO/tests/stubs" "$STEAM_ROOT/compatibilitytools.d"
  python3 "$DD_BIN/steam-compatibility" "$STEAM_ROOT" > /dev/null
}

# The tool droiddeck-proton-run would use for PREFIX.
proton_for() { python3 "$REPO/lib/proton_tool.py" chosen "$DD_BIN" "$STEAM_ROOT" "$1"; }

# The build directory 7thDroid asked DroidDeck to use for PREFIX.
pinned_dir() {
  python3 -c 'import json, sys
games = json.load(open(sys.argv[1]))["games"]
print(games.get(sys.argv[2], {}).get("dir", ""))' "$T/.local/share/droiddeck-compat/games.json" "$1"
}

# 7thDroid's prefix for this fixture home
own_prefix() {
  printf '%s/steamapps/compatdata/%s\n' "$STEAM_ROOT" \
    "$(python3 "$REPO/lib/steam_shortcut.py" appid "$T/.local/share/7thdroid/7th Heaven.sh" "7th Heaven")"
}

# A checksum of every prefix but 7thDroid's, to show none was touched.
other_prefixes() {
  find "$STEAM_ROOT/steamapps/compatdata" "$T/sd/steamapps/compatdata" -mindepth 1 -path "$(own_prefix)" -prune -o -print 2>/dev/null \
    | sort | while IFS= read -r f; do printf '%s ' "$f"; [ -f "$f" ] && md5sum < "$f" || echo; done | md5sum
}

steam_game() { # LIBRARY APPID INSTALLDIR EXE
  mkdir -p "$1/steamapps/common/$3" "$1/steamapps/compatdata/$2/pfx/drive_c/users/steamuser/Documents"
  touch "$1/steamapps/common/$3/$4"
  printf 'WINE REGISTRY Version 2\n' > "$1/steamapps/compatdata/$2/pfx/system.reg"
  printf 'WINE REGISTRY Version 2\n\n#arch=win64\n' > "$1/steamapps/compatdata/$2/pfx/user.reg"
  printf '"AppState"\n{\n\t"appid"\t\t"%s"\n\t"StateFlags"\t\t"4"\n\t"installdir"\t\t"%s"\n}\n' "$2" "$3" > "$1/steamapps/appmanifest_$2.acf"
}

installer() { bash "$REPO/7thdroid.sh" --install --yes --version stable "$@" > "$T/out.log" 2>&1; }
settings() { cat "$1/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"; }
status() { bash "$REPO/7thdroid.sh" --status; }
field() { python3 -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1]))' "$1"; }

# ffnx_bundle_fixture VARIANT [TAG] - a minimal extracted FFNx bundle in this fixture's home.
ffnx_bundle_fixture() {
  local variant=$1 tag=${2:-1.25.2} dir=$SEVENTHDROID_FFNX_DIR/$1
  mkdir -p "$dir/shaders"
  case $variant in
    FFNx-FF7_1998) echo 'bundled 1998 driver' > "$dir/FFNx.dll" ;;
    FFNx-Steam) echo 'bundled steam driver' > "$dir/AF3DN.P" ;;
  esac
  echo 'bundled api' > "$dir/FFNx_steam_api.dll"
  echo 'bundled shader' > "$dir/shaders/a.bin"
  echo 'bundled debug symbols' > "$dir/FFNx.pdb"
  printf 'renderer_backend = 0\nbundle_key = true\n' > "$dir/FFNx.toml"
  printf '{"tag":"%s"}\n' "$tag" > "$SEVENTHDROID_FFNX_DIR/version.json"
}

# ffnx_bundles - both variants, for a Play dry run in a fixture that has no FFNx yet.
ffnx_bundles() { ffnx_bundle_fixture FFNx-FF7_1998; ffnx_bundle_fixture FFNx-Steam; }

# old_ffnx DIR - FFNx 1.24 as 7th Heaven 4.5 installed it on the first Play: steam_api.dll, not
# FFNx_steam_api.dll.
old_ffnx() {
  rm -f "$1/FFNx_steam_api.dll"
  echo old > "$1/AF3DN.P"
  touch "$1/steam_api.dll"
  printf 'renderer_backend = 5\nenable_steam_achievements = false\n' > "$1/FFNx.toml"
  ffnx_bundle_fixture FFNx-Steam
}

# play [OPTION...] - Play, as the app starts it
play() { bash "$REPO/7thdroid.sh" --play --yes "$@" > "$T/play.log" 2>&1; }
# shortcuts -> "name<TAB>exe" for every non-Steam game in Steam's library
shortcuts() {
  python3 -c '
import runpy, sys
tool = runpy.run_path(sys.argv[1])
for item in tool["parse"](open(sys.argv[2], "rb").read())["shortcuts"].values():
    assert item["tags"] == {}, item
    print(item["AppName"] + "\t" + item["Exe"].strip(chr(34)))
' "$DD_BIN/droiddeck-steam-shortcuts" "$STEAM_ROOT/userdata/12345/config/shortcuts.vdf"
}

# zip_names FILE -> the entries of a log bundle, one per line
shortcut_icons() {
  python3 -c '
import runpy, sys
tool = runpy.run_path(sys.argv[1])
for item in tool["parse"](open(sys.argv[2], "rb").read())["shortcuts"].values():
    print(item["icon"])
' "$DD_BIN/droiddeck-steam-shortcuts" "$STEAM_ROOT/userdata/12345/config/shortcuts.vdf"
}

zip_names() { python3 -c 'import sys, zipfile; print("\n".join(zipfile.ZipFile(sys.argv[1]).namelist()))' "$1"; }
# tar_names FILE -> the entries of a backup, one per line
tar_names() { python3 -c 'import sys, tarfile; print("\n".join(tarfile.open(sys.argv[1]).getnames()))' "$1"; }
backups() { find "$T/backups" -maxdepth 1 -name '7thDroid-*.tar' 2>/dev/null | sort; }
# has_entries NAME... - each NAME is an entry of the backup listed in NAMES
has_entries() { local n; for n in "$@"; do grep -qxF "$n" <<< "$NAMES" || return 1; done; }
# lacks_prefix PREFIX NAMES - no entry starts with PREFIX
lacks_prefix() { ! grep -q "^$1" <<< "$2"; }

# zip_text FILE -> every entry of a log bundle, name line then contents, for searching
zip_text() { python3 -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    for n in z.namelist():
        print("== " + n)
        print(z.read(n).decode("utf-8", "replace"))' "$1"; }
log_bundles() { find "$T/logs" -maxdepth 1 -name '7thDroid-logs-*.zip' 2>/dev/null | sort; }

# windowed SCRIPT ANSWER... -> runs SCRIPT (with ARGS) as a task of the app: no terminal, the window stub
windowed() {
  local script=$1
  shift
  printf '%s\n' "$@" > "$T/answers"
  rm -f "$T/answers.n"
  : > "$T/ui.log"
  SEVENTHDROID_UI_HELPER=$REPO/tests/stubs/ui-helper STUB_UI_LOG=$T/ui.log STUB_UI_ANSWERS=$T/answers SEVENTHDROID_APPIMAGE=1 \
    timeout 300 bash "$REPO/$script" "${ARGS[@]}" < /dev/null > "$T/out.log" 2>&1
}

# windowed_start SCRIPT ANSWER... -> the pid of the same kind of run, in a session of its own like
# the app gives a task, so stop_task can stop it and everything it started.
windowed_start() {
  local script=$1 pidfile=$T/task.pid
  shift
  printf '%s\n' "$@" > "$T/answers"
  rm -f "$T/answers.n" "$pidfile"
  : > "$T/ui.log"
  # shellcheck disable=SC2016 # $$ and $1 expand in the inner bash
  SEVENTHDROID_UI_HELPER=$REPO/tests/stubs/ui-helper STUB_UI_LOG=$T/ui.log STUB_UI_ANSWERS=$T/answers SEVENTHDROID_APPIMAGE=1 \
    setsid bash -c 'echo $$ > "$1"; shift; exec bash "$@"' - "$pidfile" "$REPO/$script" "${ARGS[@]}" \
    < /dev/null > "$T/out.log" 2>&1 &
  local i=0
  while [ ! -s "$pidfile" ] && [ $i -lt 200 ]; do sleep 0.05; i=$((i + 1)); done
  [ -s "$pidfile" ] || { echo "the task did not start" >&2; return 1; }
  cat "$pidfile"
}

# stop_task PID - what the app's Cancel does: stop the task and everything it started.
stop_task() { kill -TERM -- "-$1" 2>/dev/null; }

# gone PID - true once it has exited (a zombie waiting for its parent counts as gone).
gone() {
  [ -d "/proc/$1" ] || return 0
  [ "$(awk '{print $3}' "/proc/$1/stat" 2>/dev/null)" = Z ]
}

# wait_gone PID [SECONDS]
wait_gone() {
  local pid=$1 limit=${2:-30} i=0
  while ! gone "$pid"; do
    [ $i -ge $((limit * 20)) ] && return 1
    sleep 0.05; i=$((i + 1))
  done
  return 0
}

# wait_file FILE [SECONDS]
wait_file() {
  local file=$1 limit=${2:-20} i=0
  while [ ! -e "$file" ]; do
    [ $i -ge $((limit * 20)) ] && return 1
    sleep 0.05; i=$((i + 1))
  done
  return 0
}

# wait_text FILE TEXT [SECONDS] - until TEXT is in FILE (tee writes the last lines as the task ends).
wait_text() {
  local file=$1 text=$2 limit=${3:-10} i=0
  while ! grep -qF -- "$text" "$file" 2>/dev/null; do
    [ $i -ge $((limit * 20)) ] && return 1
    sleep 0.05; i=$((i + 1))
  done
  return 0
}

# rerelease_files DIR - what a headless Play needs of a 2026 or GOG copy: ff7/workingdir with the
# English data, and the 1.02 executable beside it.
rerelease_files() {
  mkdir -p "$1/ff7/workingdir/data/field" "$1/ff7/resources/ff7_1.02"
  touch "$1/ff7/workingdir/data/field/flevel.lgp"
  printf 'stub' > "$1/ff7/resources/ff7_1.02/ff7_en"
  printf 'stub' > "$1/ff7/resources/ff7_1.02/ff7_ja"
}

heroic_game() {
  mkdir -p "$T/Games/Heroic/FINAL FANTASY VII" "$T/.config/heroic/gog_store"
  touch "$T/Games/Heroic/FINAL FANTASY VII/FFVII.exe"
  printf '{"installed":[{"appName":"1698970154","install_path":"%s"}]}' "$T/Games/Heroic/FINAL FANTASY VII" \
    > "$T/.config/heroic/gog_store/installed.json"
}

echo "Steam 2026 release in a second library"
fixture
mkdir -p "$T/sd"
printf '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' "$STEAM_ROOT" "$T/sd" > "$STEAM_ROOT/steamapps/libraryfolders.vdf"
steam_game "$T/sd" 3837340 "FINAL FANTASY VII" FFVII.exe
before=$(other_prefixes)
check "status says not installed yet" test "$(status | field installed)" = False
check "status succeeds without an install" test "$(status | field version)" = "$(cat "$REPO/VERSION")"
check "installer succeeds" installer
CD=$(own_prefix)
check "status says installed" test "$(status | field installed)" = True
check "status names the prefix" test "$(status | field compatdata)" = "$CD"
check "status names the game release" test "$(status | field ff7_version)" = SteamReRelease
check "status says it is not under Steam" test "$(status | field steam)" = False
check "status says when it is" test "$(SteamGameId=1 status | field steam)" = True
check "Steam's FF7 prefix untouched" test "$(other_prefixes)" = "$before"
check "7th Heaven's installer did not run" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
check "7th Heaven's settings written" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "controls presets copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "language files copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Languages/7H_GameDriver_UI.de.xml"
check "no Square Enix 1998 patch" test ! -e "$CD/pfx/drive_c/7thDroid/Resources/FF7_1.02_Eng_Patch"
check "nothing ran in another prefix" bash -c "! cut -f2 '$STUB_LOG' | grep -vqx '${CD##*/}'"
check "installers ran with full x87 precision" bash -c "! cut -f4 '$STUB_LOG' | grep -vqx 0"
# Pinned, or already DroidDeck's default (newer DroidDecks make it so); the Valve-default case tests the pin.
check "the prefix runs with DroidDeck-Proton" grep -q "Prefix ${CD##*/} runs with DroidDeck-Proton" "$T/.local/state/7thdroid/install.log"
check "no AppWrapper files" bash -c "ls '$CD/pfx/drive_c/7thDroid' | grep -qE 'App(Wrapper|Proxy|Loader)|nethost|SharpCompress' && exit 1 || exit 0"
check "no .NET runtime" test ! -e "$CD/pfx/drive_c/Program Files (x86)/dotnet"
check "no .NET runtime step" bash -c "! grep -q 'Runtime' '$T/.local/state/7thdroid/install.log'"
check "no Avalon.Graphics in user.reg" bash -c "! grep -q Avalon.Graphics '$CD/pfx/user.reg'"
check "dinput override in user.reg" grep -q '"dinput"="native,builtin"' "$CD/pfx/user.reg"
check "FF7Exe is the copy in the prefix" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$CD")
check "game copied into the prefix" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
check "the original game folder was not changed" test "$(ls -A "$T/sd/steamapps/common/FINAL FANTASY VII")" = FFVII.exe
check "version SteamReRelease" grep -q '<FF7InstalledVersion>SteamReRelease</FF7InstalledVersion>' <(settings "$CD")
check "timeout.exe" test -f "$CD/pfx/drive_c/windows/system32/timeout.exe"
APP=$T/.local/share/7thdroid/7thDroid.sh
check "no Start Menu shortcuts to 7th Heaven" test ! -e "$CD/pfx/drive_c/users/steamuser/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/7th Heaven"
check "7th Heaven's own programs are removed" test ! -e "$CD/pfx/drive_c/7thDroid/7th Heaven.exe" -a ! -e "$CD/pfx/drive_c/7thDroid/7th Heaven.dll" -a ! -e "$CD/pfx/drive_c/7thDroid/TurBoLog.exe" -a -d "$CD/pfx/drive_c/7thDroid/Resources"
check "no app tile or KDE entry" test ! -e "$T/opt/droiddeck-apps/7thheaven" -a ! -e "$T/.local/share/applications/7th-heaven.desktop"
check "Steam launcher written" test -x "$APP"
check "it opens the 7thDroid that installed it" test "$(cat "$T/.local/share/7thdroid/steam-target")" = "$REPO"
check "no copy of 7thDroid is made" test ! -e "$T/.local/share/7thdroid/7thdroid"
check "no 7th Heaven launchers" test ! -e "$T/.local/share/7thdroid/7th Heaven.sh" -a ! -e "$T/.local/share/7thdroid/7th Heaven.play.sh"
check "one Steam entry, for 7thDroid" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$APP")"
# a second run refreshes the bundled files without asking about 7th Heaven's installer
check "second run succeeds" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable >/dev/null 2>&1"
check "no 7th Heaven installer on the second run either" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
check "the controls presets are still there" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
cleanup

echo "A fresh install and a Play dry run need no .NET and no AppWrapper"
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "installer succeeds" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable > '$T/out.log' 2>&1"
CD=$(own_prefix)
check "status says installed" test "$(status | field installed)" = True
check "settings written" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "controls presets copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "language files copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Languages/7H_GameDriver_UI.de.xml"
check "no AppWrapper files" bash -c "ls '$CD/pfx/drive_c/7thDroid' | grep -qE 'App(Wrapper|Proxy|Loader)|nethost|SharpCompress' && exit 1 || exit 0"
check "no .NET runtime" test ! -e "$CD/pfx/drive_c/Program Files (x86)/dotnet"
check "no .NET runtime step" bash -c "! grep -q 'Runtime' '$T/out.log'"
check "the prefix was still made" test -f "$CD/pfx/user.reg"
check "dinput override in user.reg" grep -q '"dinput"="native,builtin"' "$CD/pfx/user.reg"
check "no .NET registry keys" bash -c "! grep -qi dotnet '$CD/pfx/system.reg'"
RE="$CD/pfx/drive_c/FINAL FANTASY VII/ff7"
mkdir -p "$RE/workingdir/data/field" "$RE/resources/ff7_1.02"
touch "$RE/workingdir/data/field/flevel.lgp"
printf 'stub' > "$RE/resources/ff7_1.02/ff7_en"
printf 'stub' > "$RE/resources/ff7_1.02/ff7_ja"
ffnx_bundles
check "play: the dry run sets the dinput override" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes > '$T/play.log' 2>&1 && grep -q 'WINEDLLOVERRIDES=dinput=n.,b' '$T/play.log'"
check "play: and no .NET location" bash -c "! grep -q DOTNET_ROOT '$T/play.log'"
cleanup

echo "An update removes the AppWrapper files an earlier 7thDroid installed and keeps .NET"
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME=$STEAM_ROOT/steamapps/common/FINAL\ FANTASY\ VII
for name in AppProxy.runtimeconfig.json AppProxy.dll SharpCompress.dll AppWrapper.dll AppLoader.dll nethost.dll System.Runtime.Serialization.Formatters.dll; do
  touch "$CD/pfx/drive_c/7thDroid/$name"
done
mkdir -p "$CD/pfx/drive_c/Program Files (x86)/dotnet/shared/Microsoft.NETCore.App/10.0.14"
touch "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/AppWrapper.dll" "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/dinput.dll" "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/.7thWrapperProfile"
COPY=$CD/pfx/drive_c/FINAL\ FANTASY\ VII
touch "$COPY/AppWrapper.dll" "$COPY/dinput.dll" "$COPY/.7thWrapperProfile"
check "the planted old install is there" test -f "$CD/pfx/drive_c/7thDroid/AppWrapper.dll" -a -d "$CD/pfx/drive_c/Program Files (x86)/dotnet/shared"
check "update" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable > '$T/out.log' 2>&1"
check "AppWrapper removed from the install folder" test ! -e "$CD/pfx/drive_c/7thDroid/AppWrapper.dll" -a ! -e "$CD/pfx/drive_c/7thDroid/AppLoader.dll" -a ! -e "$CD/pfx/drive_c/7thDroid/nethost.dll" -a ! -e "$CD/pfx/drive_c/7thDroid/AppProxy.dll"
check "and from 7thDroid's copy of the game" test ! -e "$COPY/AppWrapper.dll" -a ! -e "$COPY/dinput.dll" -a ! -e "$COPY/.7thWrapperProfile"
check "the original game folder is left alone" test -f "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/AppWrapper.dll" -a -f "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/dinput.dll" -a -f "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/.7thWrapperProfile"
check ".NET kept" test -d "$CD/pfx/drive_c/Program Files (x86)/dotnet/shared"
check "the output says what was removed" grep -q "Removed 7th Heaven's AppWrapper files" "$T/out.log"
check "and that .NET stays" grep -q "left in place" "$T/out.log"
check "controls kept" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "status still says installed" test "$(status | field installed)" = True
check "a second update says nothing about removing" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable > '$T/out2.log' 2>&1 && ! grep -q Removed '$T/out2.log'"
# An install from before the copy feature has settings pointing at Steam's folder. A cleanup must not
# follow them there.
python3 - "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml" "$GAME/ff7_en.exe" <<'PY'
import re, sys
path, exe = sys.argv[1:]
text = open(path, encoding="utf-8-sig").read()
win = "Z:" + exe.replace("/", "\\")
text = re.sub(r"<FF7Exe>.*?</FF7Exe>", lambda m: "<FF7Exe>%s</FF7Exe>" % win, text, count=1)
open(path, "w", encoding="utf-8").write(text)
PY
touch "$GAME/AppWrapper.dll" "$GAME/dinput.dll"
check "update with old settings" installer
check "Steam's folder is still left alone" test -f "$GAME/AppWrapper.dll" -a -f "$GAME/dinput.dll"
check "settings now point at the prefix copy" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
cleanup

echo "An install from before the folder rename is moved, and old backups still restore"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
OLDWS="$CD/pfx/drive_c/7th Heaven/7thWorkshop"
mv "$CD/pfx/drive_c/7thDroid" "$CD/pfx/drive_c/7th Heaven"
python3 - "$OLDWS/settings.xml" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8-sig").read().replace(
    r"C:\7thDroid\mods", r"C:\7th Heaven\mods")
open(path, "w", encoding="utf-8").write(text)
PY
mkdir -p "$CD/pfx/drive_c/7th Heaven/mods/Kept mod"
echo kept > "$CD/pfx/drive_c/7th Heaven/mods/Kept mod/mod.xml"
check "status still says installed" test "$(status | field installed)" = True
check "status knows the folder is the old one" test "$(status | field legacy)" = True
check "a backup moves the folder" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
check "and says so" grep -qF 'Moved the install folder from C:\7th Heaven to C:\7thDroid.' "$T/out.log"
check "the old folder is gone" test ! -e "$CD/pfx/drive_c/7th Heaven"
check "the workshop is in the new folder" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "the library path is new" grep -qF '<LibraryLocation>C:\7thDroid\mods</LibraryLocation>' "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "the mods came with it" test -f "$CD/pfx/drive_c/7thDroid/mods/Kept mod/mod.xml"
check "status names the new folder now" test "$(status | field legacy)" = False
check "a second backup does not move again" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out2.log' 2>&1 && ! grep -q 'Moved the install folder' '$T/out2.log'"
WS="$CD/pfx/drive_c/7thDroid/7thWorkshop"
# A backup as the previous version wrote it: its settings still name the old folder and its mods
# have no idea where they are restored to.
mkdir -p "$T/oldbackup/7thWorkshop" "$T/oldbackup/mods/Backup mod"
printf '<?xml version="1.0" encoding="utf-8"?>\n<Settings>\n  <AppLanguage>fr</AppLanguage>\n  <LibraryLocation>C:\\7th Heaven\\mods</LibraryLocation>\n  <FF7Exe>C:\\old\\ff7.exe</FF7Exe>\n</Settings>\n' > "$T/oldbackup/7thWorkshop/settings.xml"
printf '<?xml version="1.0" encoding="utf-8"?>\n<Library>old</Library>\n' > "$T/oldbackup/7thWorkshop/library.xml"
echo back > "$T/oldbackup/mods/Backup mod/mod.xml"
printf 'BACKUP_DATE=2026-11-01 10:00\nFF7_VERSION=Steam\nPARTS=workshop mods\nMODS_KB=1\n' > "$T/manifest"
python3 "$REPO/lib/backup.py" create "$T/backups/7thDroid-old-layout.tar" "$T/manifest" \
  "workshop=$T/oldbackup/7thWorkshop" "mods=$T/oldbackup/mods"
check "an old-layout backup restores" bash -c "bash '$REPO/7thdroid.sh' --restore '$T/backups/7thDroid-old-layout.tar' --yes > '$T/restore.log' 2>&1"
check "its settings came through" grep -q '<AppLanguage>fr</AppLanguage>' "$WS/settings.xml"
check "the library path stays current" grep -qF '<LibraryLocation>C:\7thDroid\mods</LibraryLocation>' "$WS/settings.xml"
check "FF7Exe still this install's" grep -qF '<FF7Exe>' "$WS/settings.xml"
check "its mods went to the new library" test -f "$CD/pfx/drive_c/7thDroid/mods/Backup mod/mod.xml"
check "no old folder is made again" test ! -e "$CD/pfx/drive_c/7th Heaven"
cleanup

echo "Steam 2013 release"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
before=$(other_prefixes)
check "installer succeeds" installer
CD=$(own_prefix)
check "Steam's FF7 prefix untouched" test "$(other_prefixes)" = "$before"
check "C: path to the copy of ff7_en.exe" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7_en.exe</FF7Exe>' <(settings "$CD")
check "version Steam" grep -q '<FF7InstalledVersion>Steam</FF7InstalledVersion>' <(settings "$CD")
ffnx_bundles
check "play dry run" play --dry-run
check "play reports app 39140" grep -qF 'SteamAppId=39140' "$T/play.log"
check "user slot" test -d "$CD/pfx/drive_c/users/steamuser/Documents/Square Enix/FINAL FANTASY VII Steam/user_12345678"
cleanup

echo "Steam 2013 release copied into the prefix"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
COPY="$CD/pfx/drive_c/FINAL FANTASY VII"
check "game copied into the prefix" test -f "$COPY/ff7_en.exe"
check "FF7Exe is the copy, on C:" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7_en.exe</FF7Exe>' <(settings "$CD")
check "still the Steam release" grep -q '<FF7InstalledVersion>Steam</FF7InstalledVersion>' <(settings "$CD")
ffnx_bundles
check "play still reports app 39140" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes 2>&1 | grep -qF 'SteamAppId=39140'"
check "the copy is in the saved state" grep -qx 'GAME_COPY=1' "$T/.local/share/7thdroid/install.env"
check "original game folder unchanged" test "$(ls -A "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII")" = ff7_en.exe
touch "$COPY/modded"
check "a re-run reuses the copy" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable >/dev/null 2>&1 && test -f '$COPY/modded' && grep -qF 'C:\\FINAL FANTASY VII' '$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml'"
cleanup

echo "GOG through Heroic (Flatpak)"
fixture
mkdir -p "$T/Games/Heroic/FINAL FANTASY VII" "$T/.var/app/com.heroicgameslauncher.hgl/config/heroic/gog_store"
touch "$T/Games/Heroic/FINAL FANTASY VII/FFVII.exe"
printf '{"installed":[{"appName":"1698970154","install_path":"%s","platform":"windows"}]}' "$T/Games/Heroic/FINAL FANTASY VII" \
  > "$T/.var/app/com.heroicgameslauncher.hgl/config/heroic/gog_store/installed.json"
rerelease_files "$T/Games/Heroic/FINAL FANTASY VII"
GOG_TREE=$(cd "$T/Games/Heroic/FINAL FANTASY VII" && find . -type f -exec md5sum {} + | sort | md5sum)
check "installer succeeds" installer
check "the original GOG folder is unchanged" test "$(cd "$T/Games/Heroic/FINAL FANTASY VII" && find . -type f -exec md5sum {} + | sort | md5sum)" = "$GOG_TREE"
check "detected as Heroic Flatpak" grep -q "GOG via Heroic (Flatpak)" "$T/out.log"
ID=$(python3 "$REPO/lib/steam_shortcut.py" appid "$T/.local/share/7thdroid/7th Heaven.sh" "7th Heaven")
check "dedicated prefix named after the shortcut id" test -f "$STEAM_ROOT/steamapps/compatdata/$ID/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "version GOG" grep -q '<FF7InstalledVersion>GOG</FF7InstalledVersion>' <(settings "$STEAM_ROOT/steamapps/compatdata/$ID")
ffnx_bundles
check "play dry run" play --dry-run
check "no Steam app id for GOG" bash -c "! grep -q SteamAppId '$T/play.log'"
check "drive label" test "$(cat "$STEAM_ROOT/steamapps/compatdata/$ID/pfx/drive_c/.windows-label")" = FF7DISC1
cleanup

echo "GOG through Lutris and through the DroidDeck app"
fixture
mkdir -p "$T/Games/final-fantasy-vii/drive_c/GOG Games/FF7" "$T/.local/share/lutris" "$T/Games/Stores/GOG/FINAL FANTASY VII"
touch "$T/Games/final-fantasy-vii/drive_c/GOG Games/FF7/FFVII.exe" "$T/Games/Stores/GOG/FINAL FANTASY VII/FFVII.exe"
python3 -c "
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute('CREATE TABLE games (id INTEGER, slug TEXT, directory TEXT, installed INTEGER, service TEXT, service_id TEXT)')
con.execute('INSERT INTO games VALUES (1, ?, ?, 1, ?, ?)', ('final-fantasy-vii', sys.argv[2], 'gog', '1698970154'))
con.commit()" "$T/.local/share/lutris/pga.db" "$T/Games/final-fantasy-vii"
printf '{"version":1,"store":"gog","id":"1698970154","title":"FINAL FANTASY VII","exe":"FFVII.exe"}' > "$T/Games/Stores/GOG/FINAL FANTASY VII/.droiddeck-store.json"
check "installer succeeds" installer
check "DroidDeck store found" grep -q "GOG via the DroidDeck app" "$T/out.log"
check "Lutris found, game folder inside its prefix" grep -qF "GOG via Lutris (native/AppImage) - $T/Games/final-fantasy-vii/drive_c/GOG Games/FF7" "$T/out.log"
cleanup

echo "GOG installer, run because innoextract is missing"
fixture
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "GOG installer ran with full x87 precision" grep -q $'\tsetup_final_fantasy_vii_2.0_(gog).exe\t0\t' "$STUB_LOG"
check "game installed where asked" test -f "$T/Games/FF7/FFVII.exe"
cleanup

echo "GOG installer unpacked with innoextract"
fixture
export DROIDDECK_INNOEXTRACT=$REPO/tests/stubs/innoextract
mkdir -p "$T/Download" "$T/Games/FF7"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
touch "$T/Games/FF7/webcache.zip"   # left by an earlier, failed unpack
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "the GOG installer was not run" bash -c "! grep -q setup_final_fantasy '$STUB_LOG'"
check "game at the top of the folder" test -f "$T/Games/FF7/FFVII.exe" -a -f "$T/Games/FF7/data/movies.lgp"
check "GOG support files merged in" test -f "$T/Games/FF7/goggame-1698970154.ico" -a -f "$T/Games/FF7/webcache.zip"
check "no app/ or tmp/ folder" test ! -e "$T/Games/FF7/app" -a ! -e "$T/Games/FF7/tmp"
check "no staging folder left" bash -c "! compgen -G '$T/Games/FF7.*'"
check "FF7Exe is the unpacked copy in the prefix" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$(own_prefix)")
cleanup

echo "GOG installer unpacked with the game under app/"
fixture
export DROIDDECK_INNOEXTRACT=$REPO/tests/stubs/innoextract STUB_INNO_LAYOUT=app
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "game moved out of app/" test -f "$T/Games/FF7/FFVII.exe" -a -f "$T/Games/FF7/goggame-1698970154.ico"
check "no tmp/ folder" test ! -e "$T/Games/FF7/tmp"
cleanup

echo "GOG installer whose unpacked files have no game"
fixture
export DROIDDECK_INNOEXTRACT=$REPO/tests/stubs/innoextract STUB_INNO_LAYOUT=empty
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "the GOG installer was run instead" grep -q $'\tsetup_final_fantasy_vii_2.0_(gog).exe\t0\t' "$STUB_LOG"
check "the unpacked files are listed in the log" grep -q "goggame-1698970154.ico" "$T/.local/state/7thdroid/install.log"
cleanup

echo "1998 CD-ROM from disc folders"
fixture
mkdir -p "$T/cd1/FF7" "$T/cd2/FF7"
echo stub > "$T/cd1/SETUP.EXE"
check "installer succeeds" installer --source "$T/cd1" --source "$T/cd2"
check "7th Heaven's installer did not run for the 1998 release" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
ID=$(python3 "$REPO/lib/steam_shortcut.py" appid "$T/.local/share/7thdroid/7th Heaven.sh" "7th Heaven")
PFX=$STEAM_ROOT/steamapps/compatdata/$ID/pfx
check "disc 2 mapped to e: through a link folder" test "$(readlink "$PFX/dosdevices/e:")" = "$T/.local/share/7thdroid/cd/drive2"
check "link folder reaches the disc" test "$(readlink "$T/.local/share/7thdroid/cd/drive2/FF7")" = "$T/cd2/FF7"
check "disc labels" test "$(cat "$T/.local/share/7thdroid/cd/drive2/.windows-label")" = FF7DISC2
check "the user's disc folders were not written to" test -z "$(find "$T/cd1" "$T/cd2" -name '.windows-*')"
check "CD drive type" grep -q '"e:"="cdrom"' "$PFX/system.reg"
check "version Original98" grep -q '<FF7InstalledVersion>Original98</FF7InstalledVersion>' <(settings "${PFX%/pfx}")
check "no Steam app id for the CD-ROM" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes > '$T/play.log' 2>&1; ! grep -q SteamAppId '$T/play.log'"
cleanup

# logged LOG COMMAND... - run a command with its output in LOG, without hiding the check's result.
logged() { local log=$1; shift; "$@" >"$log" 2>&1; }

# four_discs ROOT - a synthetic Install Disc and three play discs under ROOT/discs.
four_discs() {
  PYTHONPATH="$REPO/lib:$REPO/tests" python3 - "$1" <<'PY'
import os, sys
from test_game_install import install_folder, play_folder
root = os.path.join(sys.argv[1], "discs")
install = os.path.join(root, "install")
install_folder(install)
open(os.path.join(install, "SETUP.EXE"), "wb").close()
for number in (1, 2, 3):
    play_folder(os.path.join(root, "play%d" % number))
PY
}

# disc_images ROOT - the same four discs as ISO images under ROOT/images. Each play disc carries a
# different movie, so a test can tell that all three were read.
disc_images() {
  PYTHONPATH="$REPO/lib:$REPO/tests" python3 - "$1" <<'PY'
import os, sys
from test_game_install import install_folder
from test_disc import make_iso_tree
root = os.path.join(sys.argv[1], "images")
os.makedirs(root, exist_ok=True)
install = install_folder(os.path.join(sys.argv[1], "disc-data"))
open(os.path.join(install, "SETUP.EXE"), "wb").close()
files = {}
for folder, _dirs, names in os.walk(install):
    for name in names:
        path = os.path.join(folder, name)
        with open(path, "rb") as f:
            files[os.path.relpath(path, install).replace(os.sep, "/")] = f.read()
make_iso_tree(os.path.join(root, "FF7INSTALL.iso"), "FF7INSTALL", files)
movies = {1: ("bike.avi", b"disc 1"), 2: ("ending2.avi", b"disc 2"), 3: ("ending3.avi", b"disc 3")}
for number, (name, data) in movies.items():
    make_iso_tree(os.path.join(root, "FF7DISC%d.iso" % number), "FF7DISC%d" % number,
                  {"ff7/movies/" + name: data})
PY
}

echo "1998 CD-ROM assembled from the four discs"
fixture
four_discs "$T"
# A previous install's state must not redirect the patch away from --game-dir.
mkdir -p "$T/fakecompat" "$T/other"
# the 1.02 patch table is the test's own: the fixture's "stock exe" becomes "patched exe"
PYTHONPATH="$REPO/lib" python3 - "$T/patches" <<'PY'
import hashlib, json, os, sys
from manager import binpatch
root = sys.argv[1]
os.makedirs(root)
entries = []
for name, old, new in (("ff7.exe", b"stock exe", b"patched exe"),
                       ("FF7Config.exe", b"stock config", b"patched config")):
    with open(os.path.join(root, name + ".bd"), "wb") as f:
        f.write(binpatch.make(old, new))
    entries.append({"file": name, "from": hashlib.sha1(old).hexdigest(),
                    "to": hashlib.sha1(new).hexdigest(), "patch": name + ".bd", "note": "test"})
with open(os.path.join(root, "manifest.json"), "w") as f:
    json.dump({"patches": entries}, f)
PY
export SEVENTHDROID_PATCH_DIR=$T/patches
printf 'keep' > "$T/other/ff7.exe"
mkdir -p "$T/.local/share/7thdroid"
printf 'COMPATDATA=%s\nGAME_DIR=%s\n' "$T/fakecompat" "$T/other" > "$T/.local/share/7thdroid/install.env"
check "assemble succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --assemble-1998 --yes --source "$T/discs" --game-dir "$T/game"
check "game assembled" test -f "$T/game/ff7.exe" -a -f "$T/game/data/field/flevel.lgp"
check "movies copied" test -f "$T/game/data/movies/bike.avi"
check "patch went to the target" test "$(cat "$T/game/ff7.exe")" = "patched exe"
check "the config was patched too" test "$(cat "$T/game/FF7Config.exe")" = "patched config"
check "stock executables kept" test "$(cat "$T/game/"7H2.0-BACKUP/*/ff7.exe)" = "stock exe"
unset SEVENTHDROID_PATCH_DIR
check "the installed game was not patched" test "$(cat "$T/other/ff7.exe")" = keep
check "7th Heaven is not installed" test ! -e "$(own_prefix)"
cleanup

echo "1998 dry run leaves nothing behind"
fixture
four_discs "$T"
check "dry run succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --assemble-1998 --dry-run --yes --source "$T/discs" --game-dir "$T/game"
check "dry run wrote nothing" test ! -e "$T/game"
cleanup

echo "1998 CD-ROM images: one picked image finds the other discs"
fixture
disc_images "$T"
check "a dry run succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --install --dry-run --yes --version stable --source "$T/images/FF7DISC1.iso"
check "the dry run wrote nothing" test ! -e "$(own_prefix)"
ARGS=(--install --version stable --source "$T/images/FF7DISC1.iso")
# warning: Continue
check "install succeeds" windowed 7thdroid.sh yes
CD=$(own_prefix)
TARGET="$CD/pfx/drive_c/FINAL FANTASY VII"
check "the game is assembled in the prefix" test -f "$TARGET/ff7.exe"
check "all three play discs were read" test -f "$TARGET/data/movies/bike.avi" -a -f "$TARGET/data/movies/ending2.avi" -a -f "$TARGET/data/movies/ending3.avi"
check "nothing was assembled outside the prefix" test ! -e "$T/Games" -a ! -e "$T/Storage/Games"
check "no disc question was asked" bash -c "! grep -q '^paths' '$T/ui.log'"
check "settings point at the prefix copy" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7.exe</FF7Exe>' <(settings "$CD")
cleanup

echo "1998 CD-ROM images: only the missing disc is asked for"
fixture
disc_images "$T"
mkdir -p "$T/other"
mv "$T/images/FF7DISC2.iso" "$T/other/"
ARGS=(--install --version stable --source "$T/images/FF7DISC1.iso")
# warning: Continue; the missing Disc 2
check "install succeeds" windowed 7thdroid.sh yes "$T/other/FF7DISC2.iso"
CD=$(own_prefix)
TARGET="$CD/pfx/drive_c/FINAL FANTASY VII"
check "the game is assembled in the prefix" test -f "$TARGET/ff7.exe"
check "all three play discs were read" test -f "$TARGET/data/movies/ending2.avi" -a -f "$TARGET/data/movies/ending3.avi"
check "the question named only Disc 2" bash -c "grep '^paths' '$T/ui.log' | grep -qF 'Disc 2' && ! grep '^paths' '$T/ui.log' | grep -qF 'Disc 3'"
cleanup

echo "1998 CD-ROM images: a headless run names the missing discs"
fixture
disc_images "$T"
mkdir -p "$T/other"
mv "$T/images/FF7DISC2.iso" "$T/images/FF7DISC3.iso" "$T/other/"
check "stops" bash -c "! bash '$REPO/7thdroid.sh' --install --yes --version stable --source '$T/images/FF7DISC1.iso' > '$T/out.log' 2>&1"
check "names Disc 2 and Disc 3" grep -qF 'Disc 2, Disc 3' "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup

echo "1998 CD-ROM is assembled into the prefix and removed with it"
fixture
four_discs "$T"
check "installer succeeds" installer --source "$T/discs"
CD=$(own_prefix)
TARGET="$CD/pfx/drive_c/FINAL FANTASY VII"
check "the game is in the prefix" test -f "$TARGET/ff7.exe"
check "nothing was assembled outside it" test ! -e "$T/Games" -a ! -e "$T/Storage/Games"
check "FF7Exe is the prefix copy, on C:" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7.exe</FF7Exe>' <(settings "$CD")
check "the game is marked as the prefix copy" grep -qx 'GAME_COPY=1' "$T/.local/share/7thdroid/install.env"
check "a second install keeps the assembled game" installer --source "$T/discs"
check "and says so" grep -qF "already assembled in 7thDroid's prefix" "$T/out.log"
ARGS=(--uninstall)
# back up first: no; remove: yes
check "uninstall succeeds" windowed 7thdroid.sh cancel yes
check "the game folder went with the prefix" test ! -e "$TARGET"
check "reinstall succeeds" installer --source "$T/discs"
check "the game is assembled again" test -f "$TARGET/ff7.exe"
cleanup

echo "Cancel during the game copy rolls the new prefix back and a retry works"
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
mkdir -p "$T/shim"
cat > "$T/shim/cp" <<'EOF'
#!/bin/bash
if [ "${SLOW_COPY:-}" = 1 ] && [ "$1" = "-a" ]; then
  : > "$SLOW_COPY_STARTED"
  sleep 60
fi
exec /bin/cp "$@"
EOF
chmod +x "$T/shim/cp"
export SLOW_COPY=1 SLOW_COPY_STARTED=$T/copy-started
PATH=$T/shim:$PATH
ARGS=(--install --yes --version stable)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the copy starts" wait_file "$SLOW_COPY_STARTED" 20
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 30
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 10
check "the new prefix is gone" test ! -e "$(own_prefix)"
check "the Proton choice for it is gone" test -z "$(pinned_dir "$(basename "$(own_prefix)")" 2>/dev/null)"
check "no install state is left" test ! -e "$T/.local/share/7thdroid/install.env"
check "no partial game copy is left" test ! -e "$(own_prefix)/pfx/drive_c/FINAL FANTASY VII" -a ! -e "$(own_prefix)/pfx/drive_c/FINAL FANTASY VII.part"
PATH=${PATH#"$T/shim:"}
unset SLOW_COPY SLOW_COPY_STARTED
check "a retry succeeds" installer
CD=$(own_prefix)
check "the retry installed the game" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
cleanup

echo "Cancel during an update keeps the existing prefix and state"
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "the first install succeeds" installer
CD=$(own_prefix)
rm -rf "$CD/pfx/drive_c/FINAL FANTASY VII"
mkdir -p "$T/shim"
cat > "$T/shim/cp" <<'EOF'
#!/bin/bash
if [ "${SLOW_COPY:-}" = 1 ] && [ "$1" = "-a" ]; then
  : > "$SLOW_COPY_STARTED"
  sleep 60
fi
exec /bin/cp "$@"
EOF
chmod +x "$T/shim/cp"
export SLOW_COPY=1 SLOW_COPY_STARTED=$T/copy-started
PATH=$T/shim:$PATH
ARGS=(--install --yes --version stable)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the copy starts" wait_file "$SLOW_COPY_STARTED" 20
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 30
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 10
check "the prefix is kept" test -f "$CD/pfx/user.reg"
check "the install state is kept" test -f "$T/.local/share/7thdroid/install.env"
check "the partial game copy is gone" test ! -e "$CD/pfx/drive_c/FINAL FANTASY VII" -a ! -e "$CD/pfx/drive_c/FINAL FANTASY VII.part"
PATH=${PATH#"$T/shim:"}
unset SLOW_COPY SLOW_COPY_STARTED
check "a retry succeeds" installer
check "the game is back" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
cleanup

echo "Cancel during the FFNx update removes its temporary files and a retry finishes it"
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "the first install succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
old_ffnx "$GAME"
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<'EOF'
#!/bin/bash
case " $* " in
  *ffnx.py*install*)
    : > "$FFNX_PARTIAL"
    : > "$FFNX_STARTED"
    sleep 60
    ;;
esac
exec /usr/bin/python3 "$@"
EOF
chmod +x "$T/shim/python3"
export FFNX_STARTED=$T/ffnx-started FFNX_PARTIAL="$GAME/AF3DN.P.7thdroid"
PATH=$T/shim:$PATH
ARGS=(--install --yes --version stable --no-backup)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the FFNx step starts" wait_file "$FFNX_STARTED" 20
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 30
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 10
check "no FFNx temporary file is left" test ! -e "$GAME/AF3DN.P.7thdroid"
check "the existing install is kept" test -f "$CD/pfx/user.reg" -a -f "$T/.local/share/7thdroid/install.env"
check "the old FFNx is left as it was" test ! -e "$GAME/FFNx_steam_api.dll"
PATH=${PATH#"$T/shim:"}
unset FFNX_STARTED FFNX_PARTIAL
check "a retry succeeds" installer --no-backup
check "FFNx was updated" test -f "$GAME/FFNx_steam_api.dll"
cleanup

echo "Cancel during the 1998 assembly leaves no half game and a retry works"
fixture
four_discs "$T"
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<'EOF'
#!/bin/bash
case " $* " in
  *"game_install.py install "*)
    mkdir -p "$ASM_PARTIAL_DIR"
    printf 'partial' > "$ASM_PARTIAL_DIR/ff7.exe"
    : > "$ASM_STARTED"
    sleep 60
    ;;
esac
exec /usr/bin/python3 "$@"
EOF
chmod +x "$T/shim/python3"
export ASM_STARTED=$T/asm-started ASM_PARTIAL_DIR=$T/game.part
PATH=$T/shim:$PATH
ARGS=(--assemble-1998 --yes --source "$T/discs" --game-dir "$T/game")
TASK_PID=$(windowed_start 7thdroid.sh)
check "the assembly starts" wait_file "$ASM_STARTED" 20
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 30
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 10
check "no half assembly is left" test ! -e "$T/game" -a ! -e "$T/game.part"
PATH=${PATH#"$T/shim:"}
unset ASM_STARTED ASM_PARTIAL_DIR
check "a retry succeeds" logged "$T/out2.log" bash "$REPO/7thdroid.sh" --assemble-1998 --yes --source "$T/discs" --game-dir "$T/game"
check "the retry assembled the game" test -f "$T/game/ff7.exe" -a -f "$T/game/data/field/flevel.lgp"
cleanup

echo "French 1998 discs are converted to English"
fixture
PYTHONPATH="$REPO/lib:$REPO/tests" python3 - "$T" <<'PY'
import os, sys
from test_game_install import install_folder, play_folder
from test_game_convert import language_files
root = os.path.join(sys.argv[1], "discs")
install = os.path.join(root, "install")
install_folder(install)
open(os.path.join(install, "SETUP.EXE"), "wb").close()
language_files(install, "fr")
for number in (1, 2, 3):
    play_folder(os.path.join(root, "play%d" % number))
PY
check "converted assembly succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --assemble-1998 --yes --source "$T/discs" --game-dir "$T/game"
check "field data converted" test "$(cat "$T/game/data/field/flevel.lgp")" = field
check "disc archive converted" python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from manager import lgp; names={e.name for e in lgp.read(sys.argv[2])}; raise SystemExit(0 if {"disk1_a.tex", "e_over_a.tex"} <= names else 1)' "$REPO/lib" "$T/game/data/cd/disc_us.lgp"
check "condor models kept" python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from manager import lgp; names={e.name for e in lgp.read(sys.argv[2])}; raise SystemExit(0 if {"ehelp.tim", "fa.p"} <= names else 1)' "$REPO/lib" "$T/game/data/minigame/condor.lgp"
check "language files kept" test -f "$T/game/data/field/fflevel.lgp"
cleanup

echo "The Steam entry, and Play under Steam"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
APP=$T/.local/share/7thdroid/7thDroid.sh
python3 "$REPO/lib/steam_shortcut.py" add "$DD_BIN/droiddeck-steam-shortcuts" "$STEAM_ROOT" "7th Heaven" \
  "$T/.local/share/7thdroid/7th Heaven.play.sh" "$T" "$T/icon.png" >/dev/null
check "--steam-shortcut succeeds" bash -c "bash '$REPO/7thdroid.sh' --yes --steam-shortcut >'$T/out.log' 2>&1"
check "one entry again: the old ones are replaced" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$APP")"
check "the entry shows 7thDroid's icon" test "$(shortcut_icons)" = "$T/.local/share/7thdroid/7thdroid.png"
check "the icon file is the bundled one" cmp -s "$T/.local/share/7thdroid/7thdroid.png" "$REPO/assets/7thdroid.png"
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
touch "$GAME/AF3DN.P" "$GAME/FFNx_steam_api.dll"
# FFNx.toml is written from FFNx's own default file at each launch, never from the file already there:
# a value a mod or an interrupted launch left behind, and a leftover backup, must be gone afterwards.
printf 'renderer_backend = 0\nenable_steam_achievements = false\nshow_fps = false\nff7_fps_limiter = 1\n' > "$GAME/FFNx.toml.7thdroid-default"
printf 'renderer_backend = 0\nenable_steam_achievements = false\nshow_fps = false\nff7_fps_limiter = 3\n' > "$GAME/FFNx.toml"
printf 'ff7_fps_limiter = 1\n' > "$GAME/FFNx.toml.7thdroid-backup"
printf '{"show_fps": true, "renderer_backend": 3}' > "$T/.local/share/7thdroid/prefs.json"
: > "$STUB_LOG"
check "play under Steam" bash -c "SteamGameId=1 bash '$REPO/7thdroid.sh' --play --yes >'$T/play.log' 2>&1"
check "the game itself is started, in 7thDroid's prefix" grep -q $'^waitforexitandrun\t'"${CD##*/}"$'\tff7_en.exe' "$STUB_LOG"
check "7th Heaven is not started" bash -c "! grep -q '7th Heaven.exe' '$STUB_LOG'"
check "Steam Compatibility on under Steam" grep -qx 'enable_steam_achievements = true' "$GAME/FFNx.toml"
check "the app's settings are in FFNx.toml after the game" grep -qx 'show_fps = true' "$GAME/FFNx.toml"
check "the chosen Graphics API too" grep -qx 'renderer_backend = 3' "$GAME/FFNx.toml"
check "a stale value from the old file is gone" grep -qx 'ff7_fps_limiter = 1' "$GAME/FFNx.toml"
check "no FFNx.toml backup left" test ! -e "$GAME/FFNx.toml.7thdroid-backup"
# Settings > Debug > Detailed logs: the loader's log, FFNx's traces and the whole environment.
printf 'renderer_backend = 0\nenable_steam_achievements = false\nshow_fps = false\nff7_fps_limiter = 1\ntrace_all = false\ntrace_loaders = false\ntrace_renderer = false\nvertex_log = false\n' > "$GAME/FFNx.toml.7thdroid-default"
printf '{"ffnx_debug_logging": true}' > "$T/.local/share/7thdroid/prefs.json"
check "play with detailed logs" play
check "detailed logs ask for the loader's log" grep -q 'Loader debug log: ' "$T/play.log"
check "detailed logs say they are on" grep -q 'Detailed logs are on' "$T/play.log"
check "detailed logs show the game's command" grep -q 'Command: cd ' "$T/play.log"
check "detailed logs list the whole environment" grep -q 'Environment:.*every variable' "$T/.local/state/7thdroid/launch.log"
check "detailed logs switch the FFNx traces on" grep -qx 'trace_loaders = true' "$GAME/FFNx.toml"
check "detailed logs keep the flooding traces off" bash -c "grep -qx 'trace_all = false' '$GAME/FFNx.toml' && grep -qx 'trace_renderer = false' '$GAME/FFNx.toml' && grep -qx 'vertex_log = false' '$GAME/FFNx.toml'"
printf 'renderer_backend = 0\nenable_steam_achievements = false\nshow_fps = false\nff7_fps_limiter = 1\n' > "$GAME/FFNx.toml.7thdroid-default"
printf '{"show_fps": true, "renderer_backend": 3}' > "$T/.local/share/7thdroid/prefs.json"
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

echo "The Steam entry opens the 7thDroid tile opened last"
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

# An entry from an earlier version: its launcher, and the copy it runs.
old_entry() {
  rm -f "$DATA/steam-target"
  make_tree "$DATA/7thdroid" 0.1.0
  printf '#!/bin/bash\nexec bash %q "$@"\n' "$DATA/7thdroid/7thdroid.sh" > "$APP"
  cp "$APP" "$T/old-launcher"
}
old_entry
vdf_before=$(md5sum < "$VDF")
check "opening a tile with an old entry" open_tree "$CANARY"
check "replaces the launcher" bash -c "! cmp -s '$APP' '$T/old-launcher'"
check "which is executable" test -x "$APP"
check "records the tile it came from" test "$(target)" = "$CANARY"
check "deletes the copy" test ! -e "$DATA/7thdroid"
check "leaves shortcuts.vdf byte-identical" test "$(md5sum < "$VDF")" = "$vdf_before"
check "and the entry runs the tile" test "$(entry_runs)" = "canary|$SEVENTHDROID_TILES_DIR/7thdroid-canary/app|"
touch -d 2001-01-01 "$APP"
cp "$APP" "$T/new-launcher"
check "opening it again" open_tree "$CANARY"
check "changes nothing in the launcher" bash -c "cmp -s '$APP' '$T/new-launcher' && test \$(date -r '$APP' +%Y) = 2001"
check "leaves no temporary files" test -z "$(find "$DATA" -maxdepth 1 \( -name '7thDroid.sh.*' -o -name 'steam-target.*' \))"

old_entry
# shellcheck disable=SC2016 # $last and $@ are for the stub to expand
printf '#!/bin/sh\nfor last; do :; done\ncase $last in */7thDroid.sh) exit 1 ;; esac\nexec %q "$@"\n' "$(command -v mv)" > "$T/pyshim/mv"
chmod +x "$T/pyshim/mv"
check "the app still opens when the launcher can't be written" open_tree "$CANARY"
check "the old launcher is left in place" cmp -s "$APP" "$T/old-launcher"
check "and so is its copy" test -f "$DATA/7thdroid/7thdroid.sh"
check "no temporary launcher is left" test -z "$(find "$DATA" -maxdepth 1 -name '7thDroid.sh.*')"
rm -f "$T/pyshim/mv"

rm -f "$APP" "$DATA/steam-target"
check "opening a tile without a Steam launcher" open_tree "$CANARY"
check "creates no launcher" test ! -e "$APP"
check "and no target" test ! -e "$DATA/steam-target"
unset SEVENTHDROID_TILES_DIR
cleanup

echo "Steam running: the Steam entry waits, without a question"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
# DroidDeck only applies the prefix's Proton choice with Steam closed, so a first install comes before
check "first install succeeds" installer
rm -f "$STEAM_ROOT/userdata/12345/config/shortcuts.vdf"
# an earlier version's entry, with its script
OLD="$T/.local/share/7thdroid/7th Heaven.play.sh"
printf '#!/bin/bash\n' > "$OLD"
OLD_ICON="$T/.local/share/7thdroid/7th-heaven.png"
printf 'old icon' > "$OLD_ICON"
python3 "$REPO/lib/steam_shortcut.py" add "$DD_BIN/droiddeck-steam-shortcuts" "$STEAM_ROOT" "7th Heaven" "$OLD" "$T" "$OLD_ICON" >/dev/null
# a process named steam, as steam_running looks for
printf '#!/bin/bash\nwhile :; do sleep 1; done\n' > "$T/steam"
chmod +x "$T/steam"
"$T/steam" &
STEAM_PID=$!
check "update with Steam running succeeds" installer
kill "$STEAM_PID" 2>/dev/null; wait "$STEAM_PID" 2>/dev/null
check "says how to add it later" grep -qF 'Add it later with Manage > Add to Steam' "$T/out.log"
check "Steam's list is left alone" test "$(shortcuts)" = "$(printf '7th Heaven\t%s' "$OLD")"
check "the listed old script now opens 7thDroid" grep -qF "7thDroid.sh" "$OLD"
check "the listed old icon now shows 7thDroid's" cmp -s "$OLD_ICON" "$REPO/assets/7thdroid.png"
check "adding it later replaces the old entry" bash -c "bash '$REPO/7thdroid.sh' --yes --steam-shortcut >'$T/out.log' 2>&1"
check "one entry, for 7thDroid" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$T/.local/share/7thdroid/7thDroid.sh")"
check "and the old script is gone" test ! -e "$OLD"
check "and the old icon" test ! -e "$OLD_ICON"
check "the new entry names the new icon" test "$(shortcut_icons)" = "$T/.local/share/7thdroid/7thdroid.png"
cleanup

echo "Update removes what earlier versions added"
fixture
mkdir -p "$T/FF7"
touch "$T/FF7/FFVII.exe"
check "installer succeeds" installer --source "$T/FF7"
mkdir -p "$DROIDDECK_APPS_DIR/7thheaven" "$T/.local/share/applications"
ln -s "$T/.local/share/7thdroid" "$DROIDDECK_APPS_DIR/7thheaven/files"
echo "7th Heaven.sh" > "$DROIDDECK_APPS_DIR/7thheaven/entry"
printf '[Desktop Entry]\nExec=bash "%s"\n' "$T/.local/share/7thdroid/7th Heaven.sh" > "$T/.local/share/applications/7th-heaven.desktop"
mkdir -p "$DROIDDECK_APPS_DIR/someone-else"
echo x > "$DROIDDECK_APPS_DIR/someone-else/entry"
touch "$T/.local/share/7thdroid/7th Heaven.sh" "$T/.local/share/7thdroid/7th Heaven.play.sh"
check "update succeeds" installer --source "$T/FF7"
check "old launchers removed" test ! -e "$T/.local/share/7thdroid/7th Heaven.sh" -a ! -e "$T/.local/share/7thdroid/7th Heaven.play.sh"
check "old app tile removed" test ! -e "$DROIDDECK_APPS_DIR/7thheaven"
check "old KDE entry removed" test ! -e "$T/.local/share/applications/7th-heaven.desktop"
check "other apps' tiles kept" test -f "$DROIDDECK_APPS_DIR/someone-else/entry"
cleanup

echo "DroidDeck-Proton missing: installed when accepted"
fixture no-proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
check "DroidDeck-Proton installed and registered" test -f "$STEAM_ROOT/compatibilitytools.d/DroidDeck-Proton-11-11.9/droiddeck-proton-wrap"
check "7th Heaven's files installed" test -f "$(own_prefix)/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "DroidDeck made it the default, so no per-game pin" test ! -e "$T/.local/share/droiddeck-compat/games.json"
cleanup

echo "DroidDeck-Proton missing: install fails"
fixture no-proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
export STUB_PROTON_EXTRA_FAIL=1
check "stops" bash -c "! bash '$REPO/7thdroid.sh' --install --yes --version stable >'$T/out.log' 2>&1"
check "explains how to install it" grep -q 'droiddeck-proton-extra .* droiddeck' "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup

echo "Two DroidDeck-Proton builds of one version: the ARM64 one wins"
fixture
x86_64_proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
check "the newest build search skips x86-64" test "$(python3 "$REPO/lib/proton_tool.py" find "$DD_BIN" "$STEAM_ROOT" | cut -f2)" = "DroidDeck-Proton-11-11.9"
check "the prefix uses the ARM64 build" test "$(proton_for "${CD##*/}")" = "DroidDeck-Proton-11-11.9"
check "the log names the ARM64 build" grep -q "Using DroidDeck-Proton-11-11.9$" "$T/.local/state/7thdroid/install.log"
cleanup

echo "Only the x86-64 DroidDeck-Proton: the ARM64 one is installed"
fixture no-proton
x86_64_proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
check "says why the ARM64 build is needed" grep -q "Only the x86-64 DroidDeck-Proton is installed" "$T/out.log"
check "the ARM64 build was installed" test -d "$STEAM_ROOT/compatibilitytools.d/DroidDeck-Proton-11-11.9"
check "DroidDeck registered it" test -f "$STEAM_ROOT/compatibilitytools.d/DroidDeck-Proton-11-11.9/droiddeck-proton-wrap"
check "the prefix uses it" test "$(proton_for "${CD##*/}")" = "DroidDeck-Proton-11-11.9"
cleanup

echo "Play moves a prefix pinned to the x86-64 build to the ARM64 one"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix) ID=${CD##*/}
x86_64_proton
python3 "$REPO/lib/proton_tool.py" request "$DD_BIN" "$ID" "DroidDeck-Proton-11-11.9 x86-64" \
  && python3 "$DD_BIN/steam-compatibility" "$STEAM_ROOT" > /dev/null
check "the prefix starts on the x86-64 build" test "$(proton_for "$ID")" = "DroidDeck-Proton-11-11.9 x86-64"
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
touch "$GAME/AF3DN.P" "$GAME/FFNx_steam_api.dll"
printf 'renderer_backend = 0\nenable_steam_achievements = false\n' > "$GAME/FFNx.toml"
check "play succeeds" play
check "the log says it switched" grep -q "switching it to DroidDeck-Proton-11-11.9" "$T/.local/state/7thdroid/launch.log"
check "the prefix now uses the ARM64 build" test "$(proton_for "$ID")" = "DroidDeck-Proton-11-11.9"
check "the request names the ARM64 build" test "$(pinned_dir "$ID")" = "DroidDeck-Proton-11-11.9"
check "the game started" grep -q $'^waitforexitandrun\t'"$ID"$'\tff7_en.exe' "$STUB_LOG"
cleanup

echo "Valve Proton kept as the user's default: only 7thDroid's prefix is pinned"
fixture
python3 "$REPO/tests/stubs/fake_proton.py" prefer-valve "$T"
check "installer succeeds" installer --source "$REPO/tests/fixtures/game"
ID=$(basename "$(own_prefix)")
check "games.json asks for DroidDeck-Proton for the prefix" python3 -c '
import json, sys
games = json.load(open(sys.argv[1]))["games"]
assert games == {sys.argv[2]: {"valve": False, "dir": "DroidDeck-Proton-11-11.9"}}, games' \
  "$T/.local/share/droiddeck-compat/games.json" "$ID"
check "CompatToolMapping for the prefix" bash -c "grep -A2 '\"$ID\"' '$STEAM_ROOT/config/config.vdf' | grep -q DroidDeck-Proton-11-11.9"
check "user's default still Valve Proton" bash -c "grep -A2 '\"0\"' '$STEAM_ROOT/config/config.vdf' | grep -q droiddeck-proton-arm64"
cleanup

echo "Re-run after an older 7thDroid installed into Steam's FF7 prefix"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
mkdir -p "$T/.local/share/7thdroid"
printf 'COMPATDATA=%q\n' "$STEAM_ROOT/steamapps/compatdata/39140" > "$T/.local/share/7thdroid/install.env"
before=$(other_prefixes)
check "installer succeeds" installer
check "says the old prefix is left alone" grep -qF "older 7thDroid installed into $STEAM_ROOT/steamapps/compatdata/39140" "$T/out.log"
check "old prefix untouched" test "$(other_prefixes)" = "$before"
cleanup

echo "An install brings FFNx with it"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
ffnx_bundle_fixture FFNx-Steam
before=$(find "$STEAM_ROOT/steamapps" -type f -exec md5sum {} + | sort | md5sum)
check "a dry run succeeds" installer --dry-run
check "it says FFNx would be installed" grep -q 'Would install FFNx' "$T/out.log"
check "and does not warn about settings.xml" bash -c "! grep -q 'settings.xml is missing' '$T/out.log'"
check "and changes nothing" test "$(find "$STEAM_ROOT/steamapps" -type f -exec md5sum {} + | sort | md5sum)" = "$before"
check "a fresh install succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
check "FFNx is in the game folder" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "status calls it current" test "$(status | field ffnx_state)" = current
check "the original game folder has no FFNx" test "$(ls -A "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII")" = ff7_en.exe
cleanup

echo "An install without a bundled FFNx still succeeds"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "the install succeeds" installer
check "it says FFNx is left to do" grep -q 'FFNx could not be installed or updated now. Play tries again.' "$T/out.log"
check "status says installed" test "$(status | field installed)" = True
check "status says there is no FFNx yet" test "$(status | field ffnx_state)" = none
cleanup

echo "An FFNx too old for 7th Heaven 4.6 is updated"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
check "no FFNx yet: nothing to update" bash -c "! grep -q 'Updating FFNx' '$T/out.log'"
old_ffnx "$GAME"
check "Update or repair succeeds" installer
check "says why it updates FFNx" grep -q 'is too old (FFNx 1.25 or newer is needed)' "$T/out.log"
check "no download progress bar in the log" bash -c "! grep -qE '#=#|###' '$T/.local/state/7thdroid/install.log'"
check "FFNx_steam_api.dll installed" test -f "$GAME/FFNx_steam_api.dll"
check "the driver replaced" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "subfolders unpacked" test -f "$GAME/shaders/a.bin"
check "FFNx's own FFNx.toml installed" grep -q '^bundle_key = true' "$GAME/FFNx.toml"
check "nothing of the old FFNx.toml carried over" bash -c "! grep -q '^renderer_backend = 5' '$GAME/FFNx.toml'"
check "its copy kept as the template" cmp -s "$GAME/FFNx.toml" "$GAME/FFNx.toml.7thdroid-default"
check "no copy of the old FFNx.toml" test ! -e "$GAME/FFNx.toml.7thdroid-bak"
check "a current FFNx is left alone" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable > '$T/out.log' 2>&1 && ! grep -q 'Updating FFNx' '$T/out.log'"
old_ffnx "$GAME"
: > "$STUB_LOG"
check "play with an old FFNx" play
check "FFNx updated before the game" test -f "$GAME/FFNx_steam_api.dll"
check "then the game started" grep -q $'^waitforexitandrun\t.*\tff7_en.exe' "$STUB_LOG"
old_ffnx "$GAME"
rm -rf "$SEVENTHDROID_FFNX_DIR"
: > "$STUB_LOG"
ARGS=(--play)
windowed 7thdroid.sh
check "play stops when FFNx can't be updated and there is no bundle" test $? -ne 0
check "says why" grep -qF 'FFNx could not be installed or updated' "$T/ui.log"
check "the game is not started" bash -c "! grep -q $'^waitforexitandrun' '$STUB_LOG'"
cleanup

echo "FFNx installs from the bundled copy with the network off"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
ffnx_bundle_fixture FFNx-Steam
check "install-ffnx succeeds offline" bash -c "bash '$REPO/7thdroid.sh' --install-ffnx --yes > '$T/out.log' 2>&1"
check "says the bundled copy was used" grep -q 'Using the bundled FFNx 1.25.2' "$T/out.log"
check "the bundle's driver is installed" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "the bundle's API is installed" grep -qx 'bundled api' "$GAME/FFNx_steam_api.dll"
check "the bundle's subfolders are unpacked" test -f "$GAME/shaders/a.bin"
check "the bundle's PDB is skipped" test ! -e "$GAME/FFNx.pdb"
check "status reports the bundled tag and a current FFNx" bash -c "bash '$REPO/7thdroid.sh' --status | python3 -c 'import json, sys; d = json.load(sys.stdin); assert d[\"ffnx_bundle_tag\"] == \"1.25.2\", d; assert d[\"ffnx_state\"] == \"current\", d; assert d[\"ffnx_installed\"], d'"

echo "An FFNx that is not the bundled build is replaced"
other_ffnx() { printf 'upstream steam driver\n' > "$GAME/AF3DN.P"; }
other_ffnx
check "status calls it stale" bash -c "bash '$REPO/7thdroid.sh' --status | python3 -c 'import json, sys; d = json.load(sys.stdin); assert d[\"ffnx_state\"] == \"stale\", d'"
check "Update or repair replaces it" installer
check "says it is updating to the bundled version" grep -q 'Updating FFNx to the bundled version' "$T/out.log"
check "the bundled driver is back" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "the same build is left alone" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable > '$T/out.log' 2>&1 && ! grep -q 'Updating FFNx' '$T/out.log'"
other_ffnx
: > "$STUB_LOG"
check "play replaces it before the game" play
check "the bundled driver is back after play" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "then the game started" grep -q $'^waitforexitandrun\t.*\tff7_en.exe' "$STUB_LOG"
rm -rf "$SEVENTHDROID_FFNX_DIR"
other_ffnx
check "without a bundle an installed FFNx is never stale" bash -c "bash '$REPO/7thdroid.sh' --status | python3 -c 'import json, sys; d = json.load(sys.stdin); assert d[\"ffnx_state\"] == \"current\", d'"
cleanup

echo "Play repairs an old FFNx from the bundle with the network off"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
old_ffnx "$GAME"
ffnx_bundle_fixture FFNx-Steam
check "play with an old FFNx uses the bundle" play
check "the bundled driver replaced the old one" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "the bundle's FFNx.toml is what play generated from" grep -q '^bundle_key = true' "$GAME/FFNx.toml"
cleanup

echo "Cancel during install-ffnx removes its temporary files"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
ffnx_bundle_fixture FFNx-Steam
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<'EOF'
#!/bin/bash
case " $* " in
  *ffnx.py*install*)
    : > "$FFNX_PARTIAL"
    : > "$FFNX_STARTED"
    sleep 60
    ;;
esac
exec /usr/bin/python3 "$@"
EOF
chmod +x "$T/shim/python3"
export FFNX_STARTED=$T/ffnx-install-started FFNX_PARTIAL="$GAME/AF3DN.P.7thdroid"
PATH=$T/shim:$PATH
ARGS=(--install-ffnx --yes)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the FFNx install starts" wait_file "$FFNX_STARTED" 20
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 30
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 10
check "no FFNx temporary file is left" test ! -e "$FFNX_PARTIAL"
check "the driver is not half installed" test ! -e "$GAME/AF3DN.P"
PATH=${PATH#"$T/shim:"}
unset FFNX_STARTED FFNX_PARTIAL
check "a retry succeeds" bash -c "bash '$REPO/7thdroid.sh' --install-ffnx --yes > '$T/out.log' 2>&1"
check "the retry installed the bundle" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
cleanup

echo "Backup and restore: 2026 release copied into the prefix, with mods"
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
mkdir -p "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/ff7/workingdir"
check "installer succeeds" installer
CD=$(own_prefix)
WD="$CD/pfx/drive_c/FINAL FANTASY VII/ff7/workingdir"
WS="$CD/pfx/drive_c/7thDroid/7thWorkshop"
MODS="$CD/pfx/drive_c/7thDroid/mods"
mkdir -p "$WD/save" "$WS/profiles" "$MODS/Mod A" "$MODS/temp"
echo slot1 > "$WD/save/save00.ff7"
printf 'renderer_backend = 5\n' > "$WD/FFNx.toml"
echo '<Profile/>' > "$WS/profiles/Favourite.xml"
echo '<Library>A</Library>' > "$WS/library.xml"
echo mod > "$MODS/Mod A/mod.xml"
echo junk > "$MODS/temp/junk"
mkdir -p "$CD/pfx/drive_c/7thDroid/Resources/Controls"
echo bindings > "$CD/pfx/drive_c/7thDroid/Resources/Controls/Custom.cfg"
printf '{"show_fps": true}' > "$T/.local/share/7thdroid/prefs.json"
sed -i 's#<AppLanguage>en</AppLanguage>#<AppLanguage>de</AppLanguage>#' "$WS/settings.xml"
check "--backup with mods" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --mods > '$T/out.log' 2>&1"
B=$(backups | tail -n1)
check "one backup in the backup folder" test "$(backups | wc -l)" -eq 1
NAMES=$(tar_names "$B")
check "the backup has saves, settings, profiles and mods" has_entries manifest.env workshop/settings.xml workshop/library.xml \
  workshop/profiles/Favourite.xml saves/save00.ff7 "mods/Mod A/mod.xml"
check "FFNx.toml is not in it: it is written again at each launch" lacks_prefix "game/FFNx.toml" "$NAMES"
check "and 7thDroid's settings and controls presets" has_entries prefs.json controls/Custom.cfg
check "7th Heaven's temp folder left out" lacks_prefix "mods/temp" "$NAMES"
check "the manifest names the release" bash -c "python3 '$REPO/lib/backup.py' manifest '$B' | grep -qx 'FF7_VERSION=SteamReRelease'"
ARGS=(--uninstall)
# back up first: yes; include the mods: yes; remove: yes
check "uninstall, backing up first" windowed 7thdroid.sh yes yes yes
check "the backup and mods questions come first" bash -c "grep '^question' '$T/ui.log' | head -n 2 | tail -n 1 | grep -q 'Include.*your.*mods'"
check "the backup step says what it does" grep -q '^progress-line Collecting the files |' "$T/ui.log"
check "the backup step is not the page heading" bash -c "! grep -q '^progress-line Backing up |' '$T/ui.log'"
check "the uninstall step says what it does" grep -q '^progress-line Preparing to uninstall |' "$T/ui.log"
check "the uninstall step is not the page heading" bash -c "! grep -q '^progress-line Uninstalling |' '$T/ui.log'"
check "a second backup" test "$(backups | wc -l)" -eq 2
check "the done text names it" grep -q "Your.*backup.*is.*$T/backups/7thDroid-" "$T/ui.log"
check "prefix removed" test ! -e "$CD"
check "backups kept" test -f "$B"
ARGS=(--install --version stable)
# warning: Continue; the Steam copy; restore: the older backup (the list is newest first after "Don't restore")
check "reinstall with a restore" windowed 7thdroid.sh yes 0 2
check "the restore was offered" grep -qF "Don't restore" "$T/ui.log"
check "the restore step says what it does" grep -q '^progress-line Unpacking the backup |' "$T/ui.log"
check "the restore step is not the page heading" bash -c "! grep -q '^progress-line Restoring a backup |' '$T/ui.log'"
check "the done window names the release as people do" grep -q 'set.*up.*for.*FINAL.*FANTASY.*VII.*Steam.*2026.*release' "$T/ui.log"
check "and never by 7th Heaven's internal name" bash -c "! grep -q SteamReRelease '$T/ui.log'"
check "saves restored into workingdir" grep -qx slot1 "$WD/save/save00.ff7"
check "profiles restored" test -f "$WS/profiles/Favourite.xml"
check "7th Heaven settings restored" grep -q '<AppLanguage>de</AppLanguage>' "$WS/settings.xml"
check "FF7Exe still this install's" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' "$WS/settings.xml"
check "mods restored" grep -qx mod "$MODS/Mod A/mod.xml"
check "7thDroid's settings restored" grep -qF '"show_fps": true' "$T/.local/share/7thdroid/prefs.json"
check "controls presets restored" grep -qx bindings "$CD/pfx/drive_c/7thDroid/Resources/Controls/Custom.cfg"
check "the mod list restored" grep -qF '<Library>A</Library>' "$WS/library.xml"
check "FFNx.toml does not come back with a restore" test ! -e "$WD/FFNx.toml" -a ! -e "$WD/FFNx.toml.7thdroid-restore"
printf 'renderer_backend = 0\nshow_fps = false\nnew_key = 1\n' > "$WD/FFNx.toml.7thdroid-default"
touch "$WD/AF3DN.P" "$WD/FFNx_steam_api.dll"
printf 'stub' > "$WD/ff7_en.exe"
printf 'stub' > "$WD/ff7_ja.exe"
mkdir -p "$WD/data/field"
touch "$WD/data/field/flevel.lgp"
check "play" play
check "FFNx.toml written from the default and the restored settings" grep -qx 'renderer_backend = 5' "$WD/FFNx.toml"
check "the restored 7thDroid settings in it" grep -qx 'show_fps = true' "$WD/FFNx.toml"
check "FFNx's own options kept" grep -qx 'new_key = 1' "$WD/FFNx.toml"
: > "$STUB_LOG"
ARGS=(--install)
# warning: Continue; the Steam copy; back up first: yes; include the mods: no
check "update or repair" windowed 7thdroid.sh yes 0 yes cancel
check "it doesn't ask again whether to update" bash -c "! grep -q 'Run.*its.*installer.*again' '$T/ui.log'"
check "the bundled files were refreshed" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "7th Heaven's installer did not run" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
cleanup

echo "Backup and restore: Steam 2013 release, without mods"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
SAVE="$CD/pfx/drive_c/users/steamuser/Documents/Square Enix/FINAL FANTASY VII Steam/user_12345678"
WS="$CD/pfx/drive_c/7thDroid/7thWorkshop"
MODS="$CD/pfx/drive_c/7thDroid/mods"
echo slot1 > "$SAVE/save00.ff7"
mkdir -p "$MODS/Mine"
echo '<Library>mine</Library>' > "$WS/library.xml"
check "Update or repair with --yes backs up first" installer
check "the backup is made before anything else" bash -c "a=\$(grep -n 'Backed up to' '$T/out.log' | cut -d: -f1); b=\$(grep -n 'Choosing the Proton prefix' '$T/out.log' | cut -d: -f1); [ -n \"\$a\" ] && [ \"\$a\" -lt \"\$b\" ]"
check "--no-backup skips it" bash -c "n=\$(find '$T/backups' -name '*.tar' | wc -l); bash '$REPO/7thdroid.sh' --install --yes --version stable --no-backup >/dev/null 2>&1 && [ \$(find '$T/backups' -name '*.tar' | wc -l) -eq \$n ]"
rm -f "$T/backups"/*.tar
check "--backup --no-mods" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
B=$(backups | tail -n1)
NAMES=$(tar_names "$B")
check "the saves come from the prefix's Documents" has_entries saves/user_12345678/save00.ff7
check "no mods in it" lacks_prefix "mods" "$NAMES"
rm -f "$SAVE/save00.ff7"
echo new > "$MODS/Mine/new"
echo '<Library>current</Library>' > "$WS/library.xml"
check "--restore FILE" bash -c "bash '$REPO/7thdroid.sh' --restore '$B' --yes > '$T/out.log' 2>&1"
check "the save is back" grep -qx slot1 "$SAVE/save00.ff7"
check "a backup without mods keeps the current mods" test -f "$MODS/Mine/new"
check "and the current mod list" grep -qF '<Library>current</Library>' "$WS/library.xml"
# a backup from another FF7 release: its saves are left out unless asked for
printf 'BACKUP_DATE=2026-11-01 10:00\nFF7_VERSION=SteamReRelease\nPARTS=workshop saves game\nMODS_KB=\n' > "$T/manifest"
mkdir -p "$T/other/save"
echo other > "$T/other/save/save00.ff7"
python3 "$REPO/lib/backup.py" create "$T/backups/7thDroid-2026-11-01_100000.tar" "$T/manifest" "workshop/settings.xml=$WS/settings.xml" "saves=$T/other/save"
check "restore from another release" bash -c "bash '$REPO/7thdroid.sh' --restore '$T/backups/7thDroid-2026-11-01_100000.tar' --yes > '$T/out.log' 2>&1"
check "its saves were left out" grep -qx slot1 "$SAVE/save00.ff7"
check "says why" grep -qF "saves are from FF7's Steam (2026 release); this install uses Steam (2013 release)" "$T/out.log"
rm -f "$SAVE/save00.ff7"
ARGS=(--restore)
# the newest backup (the Steam 2013 one); restore: yes
check "restore from a list" windowed 7thdroid.sh 0 yes
check "the backups listed newest first" bash -c "grep -m1 '^choose' '$T/ui.log' | grep -q 'option: [^|]*without[^|]*mods[^|]* | option: 2026-11-01'"
check "the save is back from the list" grep -qx slot1 "$SAVE/save00.ff7"
head -c "$(( $(stat -c %s "$B") / 2 ))" "$B" > "$T/backups/7thDroid-2026-11-09_235959.tar"
echo changed > "$SAVE/save00.ff7"
before=$(md5sum "$WS/settings.xml" "$SAVE/save00.ff7")
check "a damaged backup is refused" bash -c "! bash '$REPO/7thdroid.sh' --restore '$T/backups/7thDroid-2026-11-09_235959.tar' --yes > '$T/out.log' 2>&1"
check "says nothing was restored" grep -q 'damaged or incomplete, so nothing was restored' "$T/out.log"
check "and nothing was" test "$(md5sum "$WS/settings.xml" "$SAVE/save00.ff7")" = "$before"
cleanup

echo "Uninstall stops when the backup fails"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
touch "$T/not-a-folder"
export SEVENTHDROID_BACKUP_DIR=$T/not-a-folder/backups
ARGS=(--uninstall)
windowed 7thdroid.sh yes yes
check "uninstall stops" test $? -ne 0
check "says so" grep -q 'The backup failed, so nothing was removed' "$T/out.log"
check "a die that names the log still points to Save logs" bash -c "grep '^error' '$T/ui.log' | grep -q 'Save.*logs.*collects.*every.*log'"
check "and does not name the path twice" test "$(grep '^error' "$T/ui.log" | sed 's/ | log: [^|]*//' | grep -o 'install\.log' | wc -l)" -eq 1
check "nothing removed" test -f "$(own_prefix)/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
cleanup

echo "A backup that doesn't read back is removed"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
# python3 that cuts every backup it writes in half, as a full card would
REAL_PYTHON=$(command -v python3)
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<EOF
#!/bin/bash
"$REAL_PYTHON" "\$@"; rc=\$?
prev=''
for a in "\$@"; do
  if [ "\$prev" = create ]; then head -c 3000 "\$a" > "\$a.cut" && mv -f "\$a.cut" "\$a"; fi
  prev=\$a
done
exit \$rc
EOF
chmod +x "$T/shim/python3"
check "--backup fails" bash -c "! PATH='$T/shim':\$PATH bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
check "says why" grep -q 'could not be checked after saving' "$T/out.log"
check "the bad backup is removed" test "$(backups | wc -l)" -eq 0
ARGS=(--uninstall)
# back up first: yes; remove: yes
(PATH=$T/shim:$PATH windowed 7thdroid.sh yes yes)
check "an uninstall that asked for a backup stops" test $? -ne 0
check "says so" grep -q 'The backup failed, so nothing was removed' "$T/out.log"
check "nothing removed" test -f "$(own_prefix)/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
cleanup

echo "Save logs: every log, redacted"
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
ARGS=(--save-logs)
check "save logs before installing" windowed 7thdroid.sh
check "the save logs step says what it does" grep -q '^progress-line Collecting the logs |' "$T/ui.log"
check "the save logs step is not the page heading" bash -c "! grep -q '^progress-line Saving logs |' '$T/ui.log'"
check "a bundle without an install" bash -c "python3 -c 'import sys, zipfile; print(zipfile.ZipFile(sys.argv[1]).read(\"info.txt\").decode())' \"\$(find '$T/logs' -name '*.zip' | head -n1)\" | grep -q '7thDroid is not set up'"
rm -f "$T/logs"/*.zip
check "installer succeeds" installer
check "the install log starts with the task details" grep -q 'Task details (' "$T/.local/state/7thdroid/install.log"
check "the header names the task" grep -q 'Task: *Install or update' "$T/.local/state/7thdroid/install.log"
check "the header has the versions and the session" bash -c "grep -q '7thDroid: ' '$T/.local/state/7thdroid/install.log' && grep -q 'DroidDeck: ' '$T/.local/state/7thdroid/install.log'"
check "the header names the prefix's Proton" grep -q 'Proton for the prefix: ' "$T/.local/state/7thdroid/install.log"
check "a second run keeps the first run's log" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable --no-backup >/dev/null 2>&1 && test -f '$T/.local/state/7thdroid/install.log.1'"
check "a third keeps two" bash -c "bash '$REPO/7thdroid.sh' --install --yes --version stable --no-backup >/dev/null 2>&1 && test -f '$T/.local/state/7thdroid/install.log.2' -a ! -e '$T/.local/state/7thdroid/install.log.3'"
check "a backup keeps a log of its own" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --dry-run >/dev/null 2>&1; grep -q 'Task: *Backup' '$T/.local/state/7thdroid/backup.log' && ! grep -q 'Task: *Backup' '$T/.local/state/7thdroid/install.log'"
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
mkdir -p "$T/ddlogs/2026-11-09-01-desktop" "$T/ddlogs/2026-11-09-02-steam/steam" "$T/ddlogs/tools" "$T/ddlogs/not-a-session" \
  "$T/root/.local/share/Steam/config"
echo "start access_token=abcdef123456 for maskedplayer" > "$T/ddlogs/2026-11-09-01-desktop/session.log"
printf '\177ELF\0\0\0' > "$T/ddlogs/2026-11-09-01-desktop/core"
echo "SteamUI: OnLoginStateChange someone 2 1 0 0" > "$T/ddlogs/2026-11-09-02-steam/steam/connection_log.txt"
echo "Flushed store 'userlocal' to '/root/.local/share/Steam/userdata/39734273/config/localconfig.vdf'"   > "$T/ddlogs/2026-11-09-02-steam/steam/configstore_log.txt"
echo "tool ran" > "$T/ddlogs/tools/droiddeck-epic.log"
for s in 2026-11-09-03-7thdroid-canary 2026-11-08-04-steam 2026-11-08-03-desktop 2026-11-07-12-desktop; do
  mkdir -p "$T/ddlogs/$s" && echo "$s" > "$T/ddlogs/$s/session.log"
done
echo "not a session" > "$T/ddlogs/not-a-session/x.log"
printf '"users" { "76561198000000001" { "AccountName" "maskedplayer" } }' > "$T/root/.local/share/Steam/config/loginusers.vdf"
echo "7th Heaven started, password=hunter2hunter2" > "$CD/pfx/drive_c/7thDroid/7thWorkshop/applog.txt"
printf '[00000000] INFO: FFNx driver version 1.25.2.0\n[00000001] TRACE: user 76561198012341234\n' > "$GAME/FFNx.log"
: > "$STUB_LOG"
touch "$GAME/AF3DN.P" "$GAME/FFNx_steam_api.dll"
check "play" play
check "play again" play
check "the launch log, with the previous one kept" test -f "$T/.local/state/7thdroid/launch.log" -a -f "$T/.local/state/7thdroid/launch.log.1"
check "save logs" windowed 7thdroid.sh
L=$(log_bundles | tail -n1)
check "one bundle in Documents' 7thDroid Logs" test "$(log_bundles | wc -l)" -eq 1
NAMES=$(zip_names "$L")
check "it has 7thDroid's, 7th Heaven's, FFNx's and DroidDeck's logs" has_entries info.txt index.txt 7thdroid/install.log \
  7thdroid/install.log.1 7thdroid/launch.log 7thdroid/launch.log.1 7thdroid/install.env 7th-heaven/applog.txt \
  7th-heaven/settings.xml game/FFNx.log droiddeck/2026-11-09-01-desktop/session.log \
  droiddeck/2026-11-09-02-steam/steam/connection_log.txt droiddeck/tools/droiddeck-epic.log
check "only DroidDeck's session folders" bash -c "! grep -q not-a-session <<< '$NAMES'"
check "the newest three sessions" has_entries droiddeck/2026-11-09-03-7thdroid-canary/session.log
check "and no older ones" bash -c "! grep -qE '2026-11-0[78]-' <<< '$NAMES'"
TEXT=$(zip_text "$L")
check "binaries left out, and listed" grep -q $'droiddeck/2026-11-09-01-desktop/core\t7\tleft out: binary' <<< "$TEXT"
check "no token, password, account name, Steam ID or account ID left" bash -c "! grep -qE 'abcdef123456|hunter2|maskedplayer|someone 2|76561198012341234|39734273' <<< \"\$1\"" _ "$TEXT"
check "the account ID masked in Steam's userdata paths" grep -q 'userdata/\*\*\*\*4273/config' <<< "$TEXT"
check "redacted, not dropped" grep -q 'access_token=<redacted:token> for <redacted:account>' <<< "$TEXT"
check "info.txt describes the install" grep -q '^7th Heaven: 4.6.1 (stable)' <<< "$TEXT"
check "info.txt names the release" grep -q '^FF7: Steam (2013 release) \[Steam\] (steam, app 39140)' <<< "$TEXT"
check "info.txt gives FFNx's version, not its log line" grep -q '^FFNx: 1.25.2.0 (' <<< "$TEXT"
check "save logs keeps its own log" test -f "$T/.local/state/7thdroid/save-logs.log"
cleanup

echo "The retired canary build"
fixture
check "is refused" bash -c "! bash '$REPO/7thdroid.sh' --install --yes --version canary --source '$REPO/tests/fixtures/game' > '$T/out.log' 2>&1"
check "says only stable is available" grep -q "only stable is available" "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup

echo "The retired pinned build"
fixture
check "is refused" bash -c "! bash '$REPO/7thdroid.sh' --install --yes --version pinned --source '$REPO/tests/fixtures/game' > '$T/out.log' 2>&1"
check "names the builds offered" grep -q "only stable is available" "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup

echo "Install and play as the app runs them, with its window"
fixture
heroic_game
GAME_SRC="$T/Games/Heroic/FINAL FANTASY VII"
mkdir -p "$GAME_SRC/ff7/workingdir/data/field" "$GAME_SRC/ff7/workingdir/data/lang-ja/kernel" \
  "$GAME_SRC/ff7/resources/ff7_1.02"
touch "$GAME_SRC/ff7/workingdir/data/field/flevel.lgp"
printf 'stub' > "$GAME_SRC/ff7/resources/ff7_1.02/ff7_en"
printf 'stub' > "$GAME_SRC/ff7/resources/ff7_1.02/ff7_ja"
ARGS=(--install --version stable)
# warning: Continue; the Heroic copy
check "installer succeeds" windowed 7thdroid.sh yes 0
CD=$(own_prefix)
check "the warning comes first" bash -c "grep -m1 '^question' '$T/ui.log' | grep -F 'THIS SOFTWARE IS EXPERIMENTAL' | grep -qF 'ok: Continue'"
check "copies offered in a list" grep -q '^choose ' "$T/ui.log"
check "progress window shows the steps" grep -q "^progress-line Installing 7thDroid's files |" "$T/ui.log"
check "a step is not repeated in its own detail" bash -c "! grep -qE '^progress-line ([^|]+) \| \\1' '$T/ui.log'"
check "backslashes reach the window as they are" grep -qF 'to C:\7thDroid.' "$T/ui.log"
check "no 'close it to continue' note" bash -c "! grep -q 'close it to continue' '$T/ui.log'"
check "game copied into the prefix" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
ffnx_bundles
check "play: dry run builds the vanilla launch" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes > '$T/play.log' 2>&1"
check "play: no active mods means no mods loaded" grep -q 'No mods are enabled in the selected profile' "$T/play.log"
check "play: names the game folder once" test "$(grep -c 'Game folder:.*FINAL FANTASY VII' "$T/play.log")" -eq 1
check "play: would start FF7 in its prefix" grep -q 'droiddeck-proton-run.*--prefix' "$T/play.log"
check "play: dry run starts nothing" grep -q 'Dry run: FINAL FANTASY VII was not started' "$T/play.log"
check "every question before any work" bash -c "awk '/^progress-line Preparing the prefix/ { work = 1 } work && /^(question|choose|entry|paths) / { bad = 1 } /^done / { exit } END { exit bad || !work }' '$T/ui.log'"
check "FF7Exe is the copy, on C:" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$CD")
check "no shortcuts asked or added" test ! -e "$T/opt/droiddeck-apps/7thheaven" -a ! -e "$T/.local/share/applications/7th-heaven.desktop"
check "no Steam entry for a GOG copy" test ! -e "$STEAM_ROOT/userdata/12345/config/shortcuts.vdf"
check "says it is done" grep -qF 'done | text: 7thDroid is set up for FINAL FANTASY VII, GOG' "$T/ui.log"
WD="$CD/pfx/drive_c/FINAL FANTASY VII/ff7/workingdir"
ffnx_bundle_fixture FFNx-Steam
: > "$STUB_LOG"
check "play installs FFNx and starts the game" play
check "the launch is named as a launch" grep -q 'Launching the game' "$T/play.log"
check "the exit status is shown" grep -q 'The game has exited (status 0). Cleaning up…' "$T/play.log"
check "the end says finished" bash -c "tail -n 1 '$T/play.log' | grep -qx '    Finished\.'"
check "FFNx installed" test -f "$WD/FFNx_steam_api.dll"
check "the game started" grep -q $'^waitforexitandrun\t'"${CD##*/}"$'\tff7_en.exe' "$STUB_LOG"
check "Vulkan in place of Auto" grep -q '^renderer_backend = 5' "$WD/FFNx.toml"
check "the game starts message is not doubled" bash -c "! grep -q 'Starting FINAL FANTASY VII' '$T/play.log'"
# an active mod: Play with mods loads the loader, Play without mods does not
mkdir -p "$T/mod/direct" "$CD/pfx/drive_c/7thDroid/Resources"
echo x > "$T/mod/direct/a.tex"
printf '<ModInfo><ID>00000000-0000-0000-0000-000000000001</ID><Name>Test mod</Name><Version>1</Version></ModInfo>' > "$T/mod/mod.xml"
check "a mod is added" env PYTHONPATH="$REPO/lib" python3 -c '
import sys
from manager import install, workshop
install.Installer(workshop.Workshop(sys.argv[1]).load()).import_local(sys.argv[2])' "$CD" "$T/mod"
check "play with mods" play --dry-run
check "loads the mod" grep -q '1 mod(s) from the selected profile' "$T/play.log"
check "play without mods" play --vanilla --dry-run
check "starts without them" grep -q 'Starting without mods' "$T/play.log"
check "and loads no mod" bash -c "! grep -q 'mod(s) from the selected profile' '$T/play.log'"
ARGS=(--uninstall)
windowed 7thdroid.sh cancel cancel
check "declining keeps everything" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "the uninstall warning" grep -qF "WARNING: THIS WILL PERMANENTLY DELETE ANY FF7 SAVES IN 7THDROID'S PREFIX." "$T/ui.log"
before=$(other_prefixes)
check "uninstall, backing up first" windowed 7thdroid.sh yes yes yes
check "prefix removed" test ! -e "$CD"
check "launcher and state removed" test ! -e "$T/.local/share/7thdroid"
check "status says not installed after uninstall" test "$(status | field installed)" = False
check "downloads removed" test ! -e "$T/.cache/7thdroid"
check "game files kept" test -f "$T/Games/Heroic/FINAL FANTASY VII/FFVII.exe"
check "other prefixes untouched" test "$(other_prefixes)" = "$before"
check "DroidDeck's Proton choice for the prefix removed" bash -c "! grep -qs '${CD##*/}' '$T/.local/share/droiddeck-compat/games.json'"
cleanup

echo "Windows: picking a GOG installer"
fixture
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
ARGS=(--install --version stable)
check "installer succeeds" windowed 7thdroid.sh yes 1 "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" "$T/Games/FF7"
check "file picker filtered to installers" grep -q '^paths .*filter: GOG installer' "$T/ui.log"
check "game installed where chosen" test -f "$T/Games/FF7/FFVII.exe"
check "and copied into the prefix" test -f "$(own_prefix)/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
cleanup

echo "Windows: Quit at the warning"
fixture
heroic_game
ARGS=(--install --version stable)
windowed 7thdroid.sh cancel
check "Quit stops the installer" test $? -eq 130
check "no prefix made" test ! -e "$(own_prefix)"
cleanup

echo "A folder given on the command line"
fixture
mkdir -p "$T/My FF7"
touch "$T/My FF7/FFVII.exe" "$T/My FF7/goggame-1698970154.info"
check "installer succeeds" installer --source "$T/My FF7"
check "uses the folder" grep -qF "Game: $T/My FF7/FFVII.exe" "$T/out.log"
cleanup

echo "No window"
fixture
heroic_game
check "refuses instead of taking defaults" bash -c "! bash '$REPO/7thdroid.sh' --version stable < /dev/null > '$T/out.log' 2>&1"
check "says why" grep -q "needs a display and GTK 3" "$T/out.log"
check "a task that needs an answer stops" bash -c "! bash '$REPO/7thdroid.sh' --install --version stable < /dev/null > '$T/out.log' 2>&1"
check "and says why" grep -q "no window to ask in" "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup

echo "DroidDeck older than 0.6.9: asks for an update"
fixture
mkdir -p "$T/ddbin"
cp "$DD_BIN"/* "$T/ddbin/" 2>/dev/null
sed -i 's/^def build_key(/def _old_build_key(/' "$T/ddbin/steam-compatibility"
export DROIDDECK_BIN=$T/ddbin DROIDDECK_PROTON_EXTRA=$T/must-not-run
check "stops" bash -c "! bash '$REPO/7thdroid.sh' --install --yes --version stable >'$T/out.log' 2>&1"
check "asks for DroidDeck 0.6.9 or newer" grep -q "needs DroidDeck 0.6.9 or newer" "$T/out.log"
check "the missing piece is in the log" grep -q "steam-compatibility: build_key" "$T/.local/state/7thdroid/install.log"
check "nothing downloaded or made" test ! -e "$(own_prefix)"
cleanup

echo "Sizes in sensible units"
check "KB, MB and GB" bash -c "source '$REPO/lib/common.sh' && [ \"\$(human_size 207)\" = '207 KB' ] && [ \"\$(human_size 4608)\" = '4.5 MB' ] && [ \"\$(human_size 122880)\" = '120 MB' ] && [ \"\$(human_size 3774874)\" = '3.6 GB' ]"

echo "Error windows name the log once"
fixture
export DROIDDECK_PROTON_RUN=$T/none
ARGS=(--install)
windowed 7thdroid.sh yes
check "installer stops" test $? -ne 0
check "the log is named once in the text" test "$(grep '^error' "$T/ui.log" | sed 's/ | log: [^|]*//' | grep -o 'install\.log' | wc -l)" -eq 1
check "the error page receives the log" grep -q '^error | log: .*/install\.log' "$T/ui.log"
check "the error window points to Save logs" bash -c "grep '^error' '$T/ui.log' | grep -q 'Save.*logs.*collects.*every.*log'"
cleanup

echo "Missing DroidDeck"
fixture
export DROIDDECK_PROTON_RUN=$T/none
check "names what is missing" bash -c "! bash '$REPO/7thdroid.sh' --install --yes >'$T/out.log' 2>&1 && grep -q 'droiddeck-proton-run' '$T/out.log'"
cleanup

printf '\n%d passed, %d failed\n' "$PASSED" "$FAILED"
[ "$FAILED" -eq 0 ]
