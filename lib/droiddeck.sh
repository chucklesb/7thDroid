# shellcheck shell=bash
# Everything that talks to DroidDeck's own helpers. Each path can be overridden from the environment,
# so a renamed or moved helper in a future DroidDeck build is a one-variable fix.

STEAM_ROOT=${STEAM_ROOT:-$HOME/.local/share/Steam}
PROTON_RUN=${DROIDDECK_PROTON_RUN:-$(command -v droiddeck-proton-run 2>/dev/null || echo /usr/local/bin/droiddeck-proton-run)}
INNOEXTRACT=${DROIDDECK_INNOEXTRACT:-$(command -v droiddeck-innoextract 2>/dev/null || command -v innoextract 2>/dev/null || echo /usr/local/bin/droiddeck-innoextract)}
MSITOOLS_DIR=${DROIDDECK_MSITOOLS:-/usr/local/lib/droiddeck-msitools}
# DroidDeck's Python helpers, which 7thDroid loads to ask DroidDeck's own code rather than copy it.
DROIDDECK_BIN=${DROIDDECK_BIN:-/usr/local/bin}
SHORTCUTS_TOOL=${DROIDDECK_STEAM_SHORTCUTS:-$DROIDDECK_BIN/droiddeck-steam-shortcuts}
PROTON_EXTRA=${DROIDDECK_PROTON_EXTRA:-$DROIDDECK_BIN/droiddeck-proton-extra}
EXTRA_LIBRARIES=(/mnt/droiddeck-sd /mnt/droiddeck)

# The FEX settings DroidDeck's droiddeck-game-env gives .NET programs, which 7thDroid also uses for
# installers: x87 full precision keeps InnoSetup installers from aborting with "File not fpund".
INSTALLER_FEX=(
  FEX_TSOENABLED=1
  FEX_VECTORTSOENABLED=1
  FEX_MEMCPYSETTSOENABLED=1
  FEX_HALFBARRIERTSOENABLED=1
  FEX_X87REDUCEDPRECISION=0
  FEX_MULTIBLOCK=0
)

HAVE_INNOEXTRACT=0
HAVE_7Z=0
HAVE_SHORTCUTS_TOOL=0

preflight() {
  local missing=() line
  [ -x "$PROTON_RUN" ] || missing+=("droiddeck-proton-run (looked for $PROTON_RUN; set DROIDDECK_PROTON_RUN to override)")
  [ -d "$STEAM_ROOT" ] || missing+=("a Steam installation at $STEAM_ROOT (set STEAM_ROOT to override, or open Steam in DroidDeck once)")
  have curl || missing+=("curl")
  have python3 || missing+=("python3")
  local module
  for module in steam-compatibility droiddeck-proton-run; do
    [ -f "$DROIDDECK_BIN/$module" ] || missing+=("$DROIDDECK_BIN/$module (set DROIDDECK_BIN to the folder that has it)")
  done
  if [ ${#missing[@]} -gt 0 ]; then
    # in the message itself: the error page shows only that
    die "$APP_NAME runs inside DroidDeck's Linux environment, and can't find:
$(printf -- '- %s\n' "${missing[@]}")"
  fi
  local outdated
  if ! outdated=$(python "$LIB_DIR/proton_tool.py" check "$DROIDDECK_BIN" 2>&1); then
    debug "DroidDeck's helpers lack what $APP_NAME uses:"
    while IFS= read -r line; do debug "  $line"; done <<< "$outdated"
    die "This DroidDeck is too old for $APP_NAME, which needs DroidDeck 0.6.9 or newer (its DroidDeck-Proton support, and GTK 3 for $APP_NAME's window).
Update the DroidDeck app, then open $APP_NAME again."
  fi
  debug "droiddeck-proton-run: $PROTON_RUN"
  debug "Steam root: $STEAM_ROOT"

  [ -x "$INNOEXTRACT" ] && HAVE_INNOEXTRACT=1
  [ -x "$MSITOOLS_DIR/7z" ] && HAVE_7Z=1
  [ -f "$SHORTCUTS_TOOL" ] && HAVE_SHORTCUTS_TOOL=1
  if [ "$HAVE_INNOEXTRACT" = 1 ]; then debug "innoextract: $INNOEXTRACT"; else info "innoextract not found: installers will be run instead of unpacked."; fi
  if [ "$HAVE_7Z" = 1 ]; then debug "7z: $MSITOOLS_DIR/7z"; else info "7z not found: CD images (.iso) cannot be unpacked; extracted disc folders still work."; fi
  if [ "$HAVE_SHORTCUTS_TOOL" = 1 ]; then debug "steam shortcuts tool: $SHORTCUTS_TOOL"; else info "droiddeck-steam-shortcuts not found: adding to Steam is unavailable."; fi
  ok "DroidDeck helpers found."
}

sevenzip() {
  LD_LIBRARY_PATH=$MSITOOLS_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH} "$MSITOOLS_DIR/7z" "$@"
}

# Steam library roots (folders that hold steamapps/), each once.
steam_libraries() {
  python - "$STEAM_ROOT" "${EXTRA_LIBRARIES[@]}" <<'EOF'
import os, re, sys
root, extra = sys.argv[1], sys.argv[2:]
candidates = [root]
for vdf in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
    try:
        with open(os.path.join(root, vdf), encoding="utf-8", errors="replace") as f:
            candidates += [m.replace("\\\\", "\\") for m in re.findall(r'"path"\s+"([^"]+)"', f.read())]
    except OSError:
        pass
seen = set()
for lib in candidates + extra:
    try:
        st = os.stat(os.path.join(lib, "steamapps"))
    except OSError:
        continue
    if (st.st_dev, st.st_ino) not in seen:
        seen.add((st.st_dev, st.st_ino))
        print(lib)
EOF
}

# acf_value FILE KEY
acf_value() {
  sed -n 's/^[[:space:]]*"'"$2"'"[[:space:]]*"\(.*\)"[[:space:]]*$/\1/Ip' "$1" 2>/dev/null | head -n1
}

# steam_app_installed APPID -> prints "library<TAB>install dir" when fully installed
steam_app_installed() {
  local appid=$1 lib manifest dir flags
  while IFS= read -r lib; do
    manifest=$lib/steamapps/appmanifest_$appid.acf
    [ -f "$manifest" ] || continue
    flags=$(acf_value "$manifest" StateFlags)
    dir=$(acf_value "$manifest" installdir)
    [[ $flags =~ ^[0-9]+$ ]] && [ $((flags & 4)) -ne 0 ] || continue
    [ -n "$dir" ] && [ -d "$lib/steamapps/common/$dir" ] || continue
    printf '%s\t%s\n' "$lib" "$lib/steamapps/common/$dir"
    return 0
  done < <(steam_libraries)
  return 1
}

# The newest DroidDeck-Proton build DroidDeck has adopted -> "name<TAB>dir"
droiddeck_proton() {
  proton_tool find "$DROIDDECK_BIN" "$STEAM_ROOT"
}

# The tool droiddeck-proton-run will start PREFIX_ID's programs with.
chosen_proton() {
  proton_tool chosen "$DROIDDECK_BIN" "$STEAM_ROOT" "$1"
}

# proton_tool ARGS... - lib/proton_tool.py, with anything it reports (such as a DroidDeck helper that
# differs from the one 7thDroid was written against) kept in the log.
proton_tool() {
  local err rc line
  err=$(mktemp)
  python "$LIB_DIR/proton_tool.py" "$@" 2>"$err"
  rc=$?
  if [ -s "$err" ]; then
    debug "proton_tool.py $1 said:"
    while IFS= read -r line; do debug "  $line"; done < "$err"
  fi
  rm -f "$err"
  return $rc
}

# The DroidDeck-Proton folders in compatibilitytools.d, whatever DroidDeck made of them.
droiddeck_proton_folders() {
  local folder
  for folder in "$STEAM_ROOT"/compatibilitytools.d/DroidDeck-Proton*/; do
    [ -f "$folder/toolmanifest.vdf" ] && printf '%s\n' "$(basename "$folder")"
  done
}

# The x86-64 DroidDeck-Proton builds, which 7thDroid does not run.
droiddeck_proton_x86_64() {
  proton_tool x86-64 "$DROIDDECK_BIN" "$STEAM_ROOT"
}

# DroidDeck registers (adopts) the tools in compatibilitytools.d and applies per-game choices to
# Steam's CompatToolMapping. droiddeck-proton-extra runs this itself after an install.
steam_compatibility() {
  run python "$DROIDDECK_BIN/steam-compatibility" "$STEAM_ROOT" >> "$LOG_FILE" 2>&1
}

# ensure_droiddeck_proton -> PROTON_NAME, PROTON_DIR. 7thDroid only runs with the ARM64 build: the
# x86-64 one has no 32-bit Vulkan guest thunk in FEX, so 32-bit FF7 exits in bgfx::Dxgi::init.
ensure_droiddeck_proton() {
  step "Checking for DroidDeck-Proton"
  local found free x86=''
  found=$(droiddeck_proton)
  if [ -z "$found" ] && [ -n "$(droiddeck_proton_folders)" ]; then
    info "DroidDeck-Proton is installed but not registered yet; registering it."
    steam_compatibility
    found=$(droiddeck_proton)
  fi
  if [ -z "$found" ]; then
    x86=$(droiddeck_proton_x86_64)
    if [ -n "$x86" ]; then
      warn "Only the x86-64 DroidDeck-Proton is installed ($(paste -sd, - <<< "$x86")). 32-bit FINAL FANTASY VII cannot start under it: FEX has no 32-bit Vulkan thunk there."
    elif [ -n "$(droiddeck_proton_folders)" ]; then
      # It is on disk: downloading it again would not help, so say what was found instead.
      die "DroidDeck-Proton is installed ($(droiddeck_proton_folders | paste -sd, -)), but 7thDroid could not use it.
Please report this with the log: $LOG_FILE"
    fi
    [ "$DRY_RUN" = 1 ] && { warn "The ARM64 DroidDeck-Proton is not installed (continuing because of --dry-run)."; PROTON_NAME=DroidDeck-Proton PROTON_DIR=DroidDeck-Proton; return; }
    [ -n "$x86" ] || warn "The ARM64 DroidDeck-Proton is not installed. 7thDroid needs it."
    free=$(df -Pk "$STEAM_ROOT" 2>/dev/null | awk 'NR == 2 { print $4 * 1024 }')
    info "It is downloaded from github.com/Droid-Deck/DroidDeck-Proton (several hundred MB) and needs about 4 GB free${free:+; $((free / 1073741824)) GB is free}."
    if [ ! -f "$PROTON_EXTRA" ] || ! ask_yn "Install the newest DroidDeck-Proton now?" y \
       || ! run python "$PROTON_EXTRA" "$STEAM_ROOT" droiddeck; then
      die "DroidDeck-Proton is required. Install it from the DroidDeck app's Proton settings, or run:
    droiddeck-proton-extra $STEAM_ROOT droiddeck
and then run this installer again."
    fi
    found=$(droiddeck_proton)
    [ -n "$found" ] || die "DroidDeck-Proton was downloaded but DroidDeck did not register it. See $LOG_FILE."
  fi
  IFS=$'\t' read -r PROTON_NAME PROTON_DIR <<< "$found"
  ok "Using $PROTON_DIR"
}

# pin_proton PREFIX_ID - make droiddeck-proton-run start this prefix's programs with DroidDeck-Proton,
# through the same per-game choice the DroidDeck app writes. Nothing else's choice is changed.
pin_proton() {
  local id=$1 chosen
  [ "$DRY_RUN" = 1 ] && { info "Would make sure prefix $id runs with $PROTON_DIR."; return 0; }
  chosen=$(chosen_proton "$id")
  if [ "$chosen" = "$PROTON_NAME" ]; then
    ok "Prefix $id runs with $PROTON_DIR."
    return 0
  fi
  info "Prefix $id would run with ${chosen:-nothing}; asking DroidDeck to use $PROTON_DIR for it."
  python "$LIB_DIR/proton_tool.py" request "$DROIDDECK_BIN" "$id" "$PROTON_DIR" \
    || die "Could not write DroidDeck's per-game Proton choice (~/.local/share/droiddeck-compat/games.json)."
  while true; do
    if ! steam_running; then
      steam_compatibility
    fi
    chosen=$(chosen_proton "$id")
    [ "$chosen" = "$PROTON_NAME" ] && { ok "Prefix $id runs with $PROTON_DIR."; return 0; }
    if steam_running && [ "$ASSUME_YES" != 1 ] \
       && ask_yn "Steam keeps its Proton choices while it runs. Close Steam, then answer yes to retry" y; then
      continue
    fi
    die "droiddeck-proton-run would still use ${chosen:-no Proton} for prefix $id, not $PROTON_DIR.
DroidDeck applies the choice when Steam is closed: close Steam (or restart the DroidDeck session) and run this installer again."
  done
}

# ensure_play_proton PREFIX_ID - moves an install made with the x86-64 build over to the ARM64 one, on
# every Play so Update or repair isn't needed. It never asks and never stops the launch: a launch from
# Steam's 7thDroid entry happens while Steam runs, and Steam applies the request itself.
ensure_play_proton() {
  local id=$1 found chosen waited=0
  found=$(droiddeck_proton)
  if [ -z "$found" ]; then
    if [ -n "$(droiddeck_proton_x86_64)" ]; then
      warn "Only the x86-64 DroidDeck-Proton is installed, and 32-bit FINAL FANTASY VII cannot start under it here. Run Update or repair to install the ARM64 build."
    elif [ -n "$(droiddeck_proton_folders)" ]; then
      warn "DroidDeck has not registered its DroidDeck-Proton builds; run Update or repair before playing."
    else
      warn "DroidDeck-Proton is not installed, so FINAL FANTASY VII may not start. Run Update or repair."
    fi
    return 0
  fi
  IFS=$'\t' read -r PROTON_NAME PROTON_DIR <<< "$found"
  chosen=$(chosen_proton "$id")
  [ "$chosen" = "$PROTON_NAME" ] && return 0
  if [ "$DRY_RUN" = 1 ]; then
    info "Would switch prefix $id from ${chosen:-no Proton} to $PROTON_DIR."
    return 0
  fi
  info "Prefix $id runs with ${chosen:-no Proton}; switching it to $PROTON_DIR."
  if ! python "$LIB_DIR/proton_tool.py" request "$DROIDDECK_BIN" "$id" "$PROTON_DIR"; then
    warn "Could not ask DroidDeck to use $PROTON_DIR for prefix $id. See $LOG_FILE."
    return 0
  fi
  steam_compatibility
  while [ $waited -lt 6 ]; do
    chosen=$(chosen_proton "$id")
    [ "$chosen" = "$PROTON_NAME" ] && { ok "Prefix $id runs with $PROTON_DIR."; return 0; }
    sleep 1
    waited=$((waited + 1))
  done
  if steam_running; then
    warn "Steam has not switched to $PROTON_DIR yet (it keeps its Proton choices while it runs), so this launch may still use ${chosen:-no Proton}; $PROTON_DIR is used from the next one."
  else
    warn "DroidDeck has not switched to $PROTON_DIR yet, so this launch may still use ${chosen:-no Proton}; $PROTON_DIR is used from the next one. See $LOG_FILE."
  fi
  return 0
}

# Is a wineserver running for this compatdata's prefix?
prefix_busy() {
  local pfx=${1%/}/pfx p comm
  for p in /proc/[0-9]*; do
    comm=$(cat "$p/comm" 2>/dev/null) || continue
    [[ $comm == wineserver* ]] || continue
    tr '\0' '\n' < "$p/environ" 2>/dev/null | grep -Fxq -e "WINEPREFIX=$pfx" -e "WINEPREFIX=$pfx/" && return 0
  done
  return 1
}

# wait_prefix_idle COMPATDATA [timeout seconds]
wait_prefix_idle() {
  local compatdata=$1 limit=${2:-3600} waited=0
  [ "$DRY_RUN" = 1 ] && return 0
  # A Wine program this run started may not have a wineserver yet. Without one, a wineserver that
  # matters is already running.
  [ "${WINE_STARTED:-0}" = 1 ] && sleep 2
  while prefix_busy "$compatdata"; do
    if [ $waited -eq 0 ]; then info "Waiting for Windows programs in the prefix to finish..."; fi
    sleep 3
    waited=$((waited + 3))
    [ $waited -ge "$limit" ] && { warn "Still busy after ${limit}s; continuing."; return 1; }
  done
  return 0
}

# proton_run COMPATDATA PROGRAM [ARGS...] - a normal launch: the user's game environment applies.
proton_run() {
  local compatdata=$1 program=$2
  shift 2
  check_compatdata "$compatdata"
  run "$PROTON_RUN" --prefix "${compatdata##*/}" "$program" "$@"
}

# fex_run COMPATDATA PROGRAM [ARGS...] - for installers. The run verb keeps droiddeck-game-env from
# applying the user's FEX preset, so the INSTALLER_FEX values set here are the ones FEX sees.
fex_run() {
  local compatdata=$1 program=$2 rc
  shift 2
  check_compatdata "$compatdata"
  WINE_STARTED=1
  run env "${INSTALLER_FEX[@]}" "$PROTON_RUN" --verb run --prefix "${compatdata##*/}" "$program" "$@"
  rc=$?
  wait_prefix_idle "$compatdata"
  return $rc
}

# droiddeck-proton-run --prefix ID always uses the client's own steamapps/compatdata/ID.
compatdata_for() {
  [[ $1 =~ ^[1-9][0-9]*$ ]] || die "Not a prefix id: '$1'"
  printf '%s\n' "$STEAM_ROOT/steamapps/compatdata/$1"
}

# 7thDroid only ever runs programs in, or writes to, its own prefix: one under the client's own
# steamapps/compatdata. Anything else is a bug, and must never reach another game's prefix.
check_compatdata() {
  local id=${1##*/}
  [[ $id =~ ^[1-9][0-9]*$ ]] && [ "$1" = "$STEAM_ROOT/steamapps/compatdata/$id" ] \
    || die "Internal error: refusing to use prefix '$1'"
  [ "$id" = "${PREFIX_ID:-$id}" ] || die "Internal error: '$1' is not 7thDroid's prefix"
}

# The Steam folder of DroidDeck's x86_64 client, which keeps its own home.
steam_x64_root() {
  printf '%s\n' "${DD_X64_HOME:-$HOME/.droiddeck-x64}/.local/share/Steam"
}

# steam_roots - the folders of the Steam clients that could hold a shortcut, one per line: the arm64
# client ($STEAM_ROOT) and the x86_64 one. Whether either has been signed in is for steam_shortcut.py.
steam_roots() {
  printf '%s\n' "$STEAM_ROOT"
  [ "$(steam_x64_root)" = "$STEAM_ROOT" ] || steam_x64_root
}

# The x86_64 client runs under an emulator, so its process may not be named steam: a process whose
# command line starts steam or steamwebhelper from either Steam folder counts too.
steam_running() {
  local p comm arg0 arg1
  for p in /proc/[0-9]*; do
    comm=$(cat "$p/comm" 2>/dev/null) || continue
    case $comm in steam|steamwebhelper) return 0 ;; esac
    arg0='' arg1=''
    { IFS= read -r -d '' arg0; IFS= read -r -d '' arg1; } < "$p/cmdline" 2>/dev/null || true
    case ${arg0##*/} in steam|steamwebhelper) return 0 ;; esac
    case $arg1 in
      "$STEAM_ROOT"/*/steam|"$STEAM_ROOT"/*/steamwebhelper|"$(steam_x64_root)"/*/steam|"$(steam_x64_root)"/*/steamwebhelper) return 0 ;;
    esac
  done
  return 1
}
