# shellcheck shell=bash
# Helpers for the end-to-end sections of tests/install/*.sh, sourced by tests/test_install.sh. DroidDeck's
# own Python helpers come from a DroidDeck checkout (DROIDDECK_SRC); tests/stubs/droiddeck-proton-run
# stands in for running Wine.
#
# A section is a function that makes its own fixture home (`fixture`), checks, and `cleanup`s. Sections
# never depend on each other: the runner starts each in a process of its own, several at a time.
# Their bodies are not indented, so that heredocs and multi-line strings stay as written.
set -u
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
DROIDDECK_SRC=${DROIDDECK_SRC:-}
DD_BIN=$DROIDDECK_SRC/tools/linuxfs/overlay/usr/local/bin
[ -n "$DROIDDECK_SRC" ] && [ -f "$DD_BIN/steam-compatibility" ] \
  || { echo "Set DROIDDECK_SRC to a DroidDeck checkout (https://github.com/Droid-Deck/DroidDeck)." >&2; exit 2; }
FAILED=0 PASSED=0
# section [-x] TITLE FUNCTION - registers a section. -x means it needs the machine to itself: it looks at
# every process (a fake `steam` that steam_running finds), so no other section may run beside it.
SECTION_TITLES=() SECTION_FUNCS=() SECTION_EXCLUSIVE=()
section() {
  local exclusive=0
  [ "$1" = -x ] && { exclusive=1; shift; }
  SECTION_TITLES+=("$1") SECTION_FUNCS+=("$2") SECTION_EXCLUSIVE+=("$exclusive")
}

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
  export DROIDDECK_BIN=$DD_BIN DROIDDECK_PROTON_EXTRA=$REPO/tests/stubs/droiddeck-proton-extra
  # A developer's local assets/ffnx must not change what these tests exercise.
  export SEVENTHDROID_FFNX_DIR=$T/ffnx-bundle
  export SEVENTHDROID_BACKUP_DIR=$T/backups SEVENTHDROID_LOGS_DIR=$T/logs DROIDDECK_LOG_DIR=$T/ddlogs REDACT_ROOT=$T
  unset STUB_PROTON_EXTRA_FAIL DROIDDECK_STEAM_SHORTCUTS STUB_INNO_LAYOUT
  mkdir -p "$STEAM_ROOT/steamapps" "$STEAM_ROOT/config" "$STEAM_ROOT/userdata/12345/config"
  cp "$REPO/tests/fixtures/config.vdf" "$STEAM_ROOT/config/config.vdf"
  printf '"users"\n{\n\t"76561197960278073"\n\t{\n\t\t"MostRecent"\t"1"\n\t}\n}\n' > "$STEAM_ROOT/config/loginusers.vdf"
  # DroidDeck's x86_64 Steam client keeps its own home, and has been signed in too
  X64_ROOT=$T/.droiddeck-x64/.local/share/Steam
  mkdir -p "$X64_ROOT/config" "$X64_ROOT/userdata/12345/config"
  cp "$STEAM_ROOT/config/loginusers.vdf" "$X64_ROOT/config/loginusers.vdf"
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

installer() { bash "$REPO/7thdroid.sh" --install --yes "$@" > "$T/out.log" 2>&1; }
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
  local root=${1:-$STEAM_ROOT}
  python3 -c '
import runpy, sys
tool = runpy.run_path(sys.argv[1])
for item in tool["parse"](open(sys.argv[2], "rb").read())["shortcuts"].values():
    assert item["tags"] == {}, item
    print(item["AppName"] + "\t" + item["Exe"].strip(chr(34)))
' "$DD_BIN/droiddeck-steam-shortcuts" "$root/userdata/12345/config/shortcuts.vdf"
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
  local pid=$1 limit=${2:-60} i=0
  while ! gone "$pid"; do
    [ $i -ge $((limit * 20)) ] && return 1
    sleep 0.05; i=$((i + 1))
  done
  return 0
}

# wait_file FILE [SECONDS]
wait_file() {
  local file=$1 limit=${2:-60} i=0
  while [ ! -e "$file" ]; do
    [ $i -ge $((limit * 20)) ] && return 1
    sleep 0.05; i=$((i + 1))
  done
  return 0
}

# wait_text FILE TEXT [SECONDS] - until TEXT is in FILE (tee writes the last lines as the task ends).
wait_text() {
  local file=$1 text=$2 limit=${3:-30} i=0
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
