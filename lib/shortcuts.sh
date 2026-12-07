# shellcheck shell=bash
# Starting 7th Heaven and FINAL FANTASY VII: the manager launcher script, the headless play launcher,
# and the Steam library entries behind "Open 7th Heaven with Steam" and "Play ... with Steam".

LAUNCHER_NAME="7th Heaven"
LAUNCHER=$DATA_DIR/$LAUNCHER_NAME.sh
# The headless play launcher is a second script, so the manager stays reachable ("7th Heaven
# (Mod Manager)") while the "7th Heaven" Steam entry plays the game. It runs a copy of 7thDroid in
# $DATA_DIR: the AppImage's own tree is a temporary mount.
PLAY_LAUNCHER=$DATA_DIR/$LAUNCHER_NAME.play.sh
PLAY_SHORTCUT_NAME="7th Heaven"
MANAGER_SHORTCUT_NAME="7th Heaven (Mod Manager)"
LAUNCHER_TREE=$DATA_DIR/7thdroid
ICON=$DATA_DIR/7th-heaven.png
APP_ENTRY_ID=7thheaven

# The id of the prefix for a game that is not from Steam: the id Steam gives a shortcut to the launcher,
# so the prefix and the shortcut share compatdata/<id> as they would for any non-Steam game.
dedicated_prefix_id() {
  python "$LIB_DIR/steam_shortcut.py" appid "$LAUNCHER" "$LAUNCHER_NAME"
}

# The Steam app id of the FF7 copy 7th Heaven uses, when it is one from Steam; nothing otherwise.
ff7_steam_appid() {
  [ "${SOURCE_KIND:-}" = steam ] && [ -n "${APPID:-}" ] && printf '%s\n' "$APPID"
  return 0
}

# write_launcher EXE [STEAM_APPID]
write_launcher() {
  local exe=$1 steam_appid=${2:-} options='' why=''
  info "Launcher: $LAUNCHER"
  if [ -n "$steam_appid" ]; then
    [[ $steam_appid =~ ^[1-9][0-9]*$ ]] || die "Internal error: '$steam_appid' is not a Steam app id"
    # droiddeck-proton-run tells Steam a non-Steam prefix's programs are app 0; FFNx's Steam
    # Compatibility setting needs FF7's own id, and ff7.exe inherits it from 7th Heaven.
    options="--options 'SteamAppId=$steam_appid %command%' "
    why="
# FF7 is the Steam copy (app $steam_appid): the Steam API is told so, for achievements."
    info "FF7 is a Steam copy: 7th Heaven starts as Steam app $steam_appid."
  fi
  [ "$DRY_RUN" = 1 ] && return 0
  mkdir -p "$DATA_DIR"
  cp -f "$ASSETS_DIR/7th-heaven.png" "$ICON"
  cat > "$LAUNCHER" <<EOF
#!/bin/bash
# Starts 7th Heaven in its Proton prefix. Written by $APP_NAME; re-running the installer replaces it.
# 7th Heaven loads mods through a dinput.dll beside the game, which Wine must prefer to its own.$why
export WINEDLLOVERRIDES="dinput=n,b\${WINEDLLOVERRIDES:+;\$WINEDLLOVERRIDES}"
proton_run=\$(command -v droiddeck-proton-run || echo $(printf '%q' "$PROTON_RUN"))
# What 7th Heaven and Proton print goes to the launch log; the previous launch's is kept beside it.
log=$(printf '%q' "$STATE_DIR/launch.log")
mkdir -p "\${log%/*}"
[ -f "\$log" ] && mv -f -- "\$log" "\$log.1"
exec >>"\$log" 2>&1
how="from $APP_NAME or a shell"
[ -n "\${SteamGameId:-}" ] && how="by Steam (game \$SteamGameId)"
echo "== \$(date '+%Y-%m-%d %H:%M:%S') 7th Heaven started \$how"
exec "\$proton_run" $options$(printf '%q' "$exe") "\$@"
EOF
  chmod +x "$LAUNCHER"
}

# copy_launcher_tree - the small tree the Steam play entry runs. Steam starts a script in $DATA_DIR,
# which outlives the AppImage: the AppImage's own tree is a temporary mount, so 7thDroid copies the
# launcher here at install time.
copy_launcher_tree() {
  local dest=$LAUNCHER_TREE
  if [ "$DRY_RUN" = 1 ]; then
    info "Would install $APP_NAME's launcher into $dest."
    return 0
  fi
  run mkdir -p "$dest"
  run rm -rf -- "$dest/lib" "$dest/assets"
  run cp -a -- "$LIB_DIR" "$dest/lib"
  run cp -a -- "$ASSETS_DIR" "$dest/assets"
  run cp -f -- "$SELF" "$dest/7thdroid.sh"
  run cp -f -- "$ROOT_DIR/VERSION" "$dest/VERSION"
  run find "$dest" -type d -name __pycache__ -prune -exec rm -rf -- {} +
  [ "$DRY_RUN" = 1 ] || chmod +x "$dest/7thdroid.sh"
}

# write_play_launcher [STEAM_APPID] - the script Steam's "7th Heaven" entry runs. It starts FF7
# headlessly; --play-steam turns FFNx's Steam Compatibility on, and play_game passes the app id.
write_play_launcher() {
  local steam_appid=${1:-} why=''
  info "Steam play launcher: $PLAY_LAUNCHER"
  if [ -n "$steam_appid" ]; then
    [[ $steam_appid =~ ^[1-9][0-9]*$ ]] || die "Internal error: '$steam_appid' is not a Steam app id"
    why="
# FF7 is the Steam copy (app $steam_appid): --play-steam tells the Steam API so, for achievements."
  fi
  copy_launcher_tree
  [ "$DRY_RUN" = 1 ] && return 0
  mkdir -p "$DATA_DIR"
  cp -f "$ASSETS_DIR/7th-heaven.png" "$ICON"
  cat > "$PLAY_LAUNCHER" <<EOF
#!/bin/bash
# Starts FINAL FANTASY VII through AppWrapper, without 7th Heaven's manager. Steam runs this entry,
# so FFNx's Steam API sees the game and the overlay and achievements work. Written by $APP_NAME;
# re-running the installer replaces it.$why
export UI_MODE=none
tree=$(printf '%q' "$LAUNCHER_TREE")
if [ ! -f "\$tree/7thdroid.sh" ]; then
  echo "$APP_NAME's launcher is missing from \$tree. Run $APP_NAME's installer again." >&2
  exit 1
fi
exec bash "\$tree/7thdroid.sh" --play-steam "\$@"
EOF
  chmod +x "$PLAY_LAUNCHER"
}

# Is 7th Heaven (the manager) in Steam as a non-Steam game?
has_steam_shortcut() {
  [ -f "$SHORTCUTS_TOOL" ] && python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$LAUNCHER" 2>/dev/null
}

# Is the headless play entry in Steam?
has_play_shortcut() {
  [ -f "$SHORTCUTS_TOOL" ] && python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$PLAY_LAUNCHER" 2>/dev/null
}

# Starts an entry through Steam, as DroidDeck's own desktop entries start games: the desktop's Steam
# client on the KDE desktop, Steam's Big Picture otherwise.
steam_launch() {
  local exe=$1 name=$2 ui=bigpicture id
  [ "${BL_DESKTOP:-}" = 1 ] && ui=desktop
  id=$(python "$LIB_DIR/steam_shortcut.py" gameid "$exe" "$name") || return 1
  "$STEAM_LAUNCH" "$ui" "steam://rungameid/$id"
}

# Starts 7th Heaven's manager through Steam (mod management; Steam Input and the overlay apply).
steam_launch_shortcut() {
  steam_launch "$LAUNCHER" "$MANAGER_SHORTCUT_NAME"
}

# Starts the headless play entry through Steam, for the overlay and achievements.
steam_launch_play_shortcut() {
  steam_launch "$PLAY_LAUNCHER" "$PLAY_SHORTCUT_NAME"
}

# add_steam_shortcut [ask] - Steam rewrites its shortcuts when it exits, so it has to be closed. With
# "ask", a running Steam is a question to close it and retry; without, the entries are left for later.
# The play entry takes the old "7th Heaven" name; the manager gets its own "7th Heaven (Mod Manager)".
add_steam_shortcut() {
  [ "$HAVE_SHORTCUTS_TOOL" = 1 ] || { warn "droiddeck-steam-shortcuts is missing; skipping the Steam shortcut."; return 1; }
  while steam_running; do
    if [ "${1:-}" != ask ]; then
      info "Steam is running, so 7th Heaven's Steam entries are added the first time you choose \"Launch 7th Heaven with Steam\" in $APP_NAME."
      return 1
    fi
    warn "Steam is running. It rewrites its shortcuts when it exits, so it has to be closed first."
    if [ "$ASSUME_YES" = 1 ] || ! ask_yn "Close Steam now, then answer yes to retry (no skips this step)" y; then
      info "Skipped."
      return 1
    fi
  done
  info "Steam: non-Steam games \"$PLAY_SHORTCUT_NAME\" (plays FF7) and \"$MANAGER_SHORTCUT_NAME\""
  [ "$DRY_RUN" = 1 ] && return 0
  local id
  python "$LIB_DIR/steam_shortcut.py" remove "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$LAUNCHER" >/dev/null 2>&1 || true
  python "$LIB_DIR/steam_shortcut.py" remove "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$PLAY_LAUNCHER" >/dev/null 2>&1 || true
  id=$(python "$LIB_DIR/steam_shortcut.py" add "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$PLAY_SHORTCUT_NAME" "$PLAY_LAUNCHER" "$DATA_DIR" "$ICON") \
    || { warn "Could not add the Steam play shortcut."; return 1; }
  debug "Steam play shortcut id $id"
  id=$(python "$LIB_DIR/steam_shortcut.py" add "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$MANAGER_SHORTCUT_NAME" "$LAUNCHER" "$DATA_DIR" "$ICON") \
    || { warn "Could not add the Steam manager shortcut."; return 1; }
  debug "Steam manager shortcut id $id"
  info "If Steam starts either with Proton, turn off Properties > Compatibility for it: both are Linux scripts."
}

# The DroidDeck app tile and KDE menu entry earlier versions added; launching is from the menu now.
remove_old_entries() {
  local desktop=${XDG_DATA_HOME:-$HOME/.local/share}/applications/7th-heaven.desktop
  if [ -f "$APPS_DIR/$APP_ENTRY_ID/entry" ] && [ "$(readlink "$APPS_DIR/$APP_ENTRY_ID/files")" = "$DATA_DIR" ]; then
    remove_tree "$APPS_DIR/$APP_ENTRY_ID"
  fi
  if grep -qsF "$LAUNCHER" "$desktop"; then
    info "Removing $desktop"
    run rm -f -- "$desktop"
  fi
  return 0
}

want_entry() {
  case ${!1} in
    1) return 0 ;;
    0) return 1 ;;
  esac
  ask_yn "$2" "${3:-y}"
}
