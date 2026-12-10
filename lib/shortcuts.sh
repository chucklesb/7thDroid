# shellcheck shell=bash
# 7thDroid's entry in Steam's library. Steam starts a script in $DATA_DIR that opens 7thDroid from a
# copy of itself there (the AppImage's own tree is a temporary mount), so a game played from it runs
# under Steam, with the overlay and achievements.

# These two name 7thDroid's Proton prefix (dedicated_prefix_id), so they must never change. Earlier
# versions also wrote a script at this path, and one beside it, both listed in Steam.
LAUNCHER_NAME="7th Heaven"
LAUNCHER=$DATA_DIR/$LAUNCHER_NAME.sh
OLD_PLAY_LAUNCHER=$DATA_DIR/$LAUNCHER_NAME.play.sh

APP_LAUNCHER=$DATA_DIR/$APP_NAME.sh
LAUNCHER_TREE=$DATA_DIR/7thdroid
ICON=$DATA_DIR/7thdroid.png
# Earlier versions' icon. A Steam entry they wrote still names it until the entry is written again.
OLD_ICON=$DATA_DIR/7th-heaven.png
APP_ENTRY_ID=7thheaven

# The id of the prefix for a game that is not from Steam: the id Steam gives a shortcut to the launcher,
# so the prefix and the shortcut share compatdata/<id> as they would for any non-Steam game.
dedicated_prefix_id() {
  python "$LIB_DIR/steam_shortcut.py" appid "$LAUNCHER" "$LAUNCHER_NAME"
}

# The Steam app id of the FF7 copy in use, when it is one from Steam; nothing otherwise.
ff7_steam_appid() {
  [ "${SOURCE_KIND:-}" = steam ] && [ -n "${APPID:-}" ] && printf '%s\n' "$APPID"
  return 0
}

# copy_launcher_tree - the copy of 7thDroid the Steam entry runs.
copy_launcher_tree() {
  local dest=$LAUNCHER_TREE
  if [ "$DRY_RUN" = 1 ]; then
    info "Would install $APP_NAME's launcher into $dest."
    return 0
  fi
  local entry
  run mkdir -p "$dest"
  run rm -rf -- "$dest/lib" "$dest/assets"
  run cp -a -- "$LIB_DIR" "$dest/lib"
  # The Steam entry only runs the app; Play uses the FFNx already in the game folder. Copying the
  # bundled driver here would duplicate ~88 MB on the device for no benefit, so skip it.
  run mkdir -p "$dest/assets"
  for entry in "$ASSETS_DIR"/*; do
    [ "$(basename "$entry")" = ffnx ] && continue
    run cp -a -- "$entry" "$dest/assets/"
  done
  run cp -f -- "$SELF" "$dest/7thdroid.sh"
  run cp -f -- "$ROOT_DIR/VERSION" "$dest/VERSION"
  run find "$dest" -type d -name __pycache__ -prune -exec rm -rf -- {} +
  [ "$DRY_RUN" = 1 ] || chmod +x "$dest/7thdroid.sh"
}

# write_app_launcher - the script Steam's "7thDroid" entry runs.
write_app_launcher() {
  info "Steam launcher: $APP_LAUNCHER"
  copy_launcher_tree
  [ "$DRY_RUN" = 1 ] && return 0
  mkdir -p "$DATA_DIR"
  cp -f "$ASSETS_DIR/7thdroid.png" "$ICON"
  [ -f "$OLD_ICON" ] && cp -f "$ICON" "$OLD_ICON"
  cat > "$APP_LAUNCHER" <<EOF
#!/bin/bash
# Opens $APP_NAME under Steam. Written by $APP_NAME; Update or repair replaces it.
tree=$(printf '%q' "$LAUNCHER_TREE")
if [ ! -f "\$tree/7thdroid.sh" ]; then
  echo "$APP_NAME is missing from \$tree. Open $APP_NAME and run Update or repair." >&2
  exit 1
fi
exec bash "\$tree/7thdroid.sh" "\$@"
EOF
  chmod +x "$APP_LAUNCHER"
}

# Is 7thDroid in Steam's library?
has_steam_shortcut() {
  [ -f "$SHORTCUTS_TOOL" ] && python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$APP_LAUNCHER" 2>/dev/null
}

# remove_steam_shortcuts - 7thDroid's entry and the ones earlier versions added.
remove_steam_shortcuts() {
  local exe status=0
  for exe in "$APP_LAUNCHER" "$LAUNCHER" "$OLD_PLAY_LAUNCHER"; do
    run python "$LIB_DIR/steam_shortcut.py" remove "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$exe" >/dev/null || status=1
  done
  [ "$status" = 0 ] && run rm -f -- "$OLD_ICON"
  return "$status"
}

# add_steam_shortcut [ask] - Steam rewrites its shortcuts when it exits, so it has to be closed. With
# "ask", a running Steam is a question to close it and retry; without, the entry is left for later.
add_steam_shortcut() {
  [ "$HAVE_SHORTCUTS_TOOL" = 1 ] || { warn "droiddeck-steam-shortcuts is missing; skipping the Steam shortcut."; return 1; }
  while steam_running; do
    if [ "${1:-}" != ask ]; then
      info "Steam is running, so $APP_NAME was not added to Steam. Add it later with Manage > Add to Steam."
      return 1
    fi
    warn "Steam is running. It rewrites its shortcuts when it exits, so it has to be closed first."
    if [ "$ASSUME_YES" = 1 ] || ! ask_yn "Close Steam now, then answer yes to retry (no skips this step)" y; then
      info "Skipped."
      return 1
    fi
  done
  info "Steam: non-Steam game \"$APP_NAME\""
  [ "$DRY_RUN" = 1 ] && return 0
  local id
  remove_steam_shortcuts 2>/dev/null || true
  id=$(python "$LIB_DIR/steam_shortcut.py" add "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$APP_NAME" "$APP_LAUNCHER" "$DATA_DIR" "$ICON") \
    || { warn "Could not add the Steam shortcut."; return 1; }
  debug "Steam shortcut id $id"
  info "If Steam starts it with Proton, turn off Properties > Compatibility for it: it is a Linux script."
}

# retire_launcher SCRIPT - the script behind an earlier "7th Heaven" Steam entry. While Steam still
# lists it (it was running, so the entry could not be replaced), it opens 7thDroid instead.
retire_launcher() {
  [ -f "$1" ] || return 0
  if [ "$HAVE_SHORTCUTS_TOOL" = 1 ] \
      && python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$1" 2>/dev/null; then
    [ "$DRY_RUN" = 1 ] && return 0
    printf '#!/bin/bash\nexec bash %q\n' "$APP_LAUNCHER" > "$1"
    chmod +x "$1"
  else
    run rm -f -- "$1"
  fi
}

# What earlier versions added: a DroidDeck app tile, a KDE menu entry, and the scripts behind the two
# "7th Heaven" Steam entries.
remove_old_entries() {
  local desktop=${XDG_DATA_HOME:-$HOME/.local/share}/applications/7th-heaven.desktop
  if [ -f "$APPS_DIR/$APP_ENTRY_ID/entry" ] && [ "$(readlink "$APPS_DIR/$APP_ENTRY_ID/files")" = "$DATA_DIR" ]; then
    remove_tree "$APPS_DIR/$APP_ENTRY_ID"
  fi
  if grep -qsF "$LAUNCHER" "$desktop"; then
    info "Removing $desktop"
    run rm -f -- "$desktop"
  fi
  retire_launcher "$LAUNCHER"
  retire_launcher "$OLD_PLAY_LAUNCHER"
  return 0
}

want_entry() {
  case ${!1} in
    1) return 0 ;;
    0) return 1 ;;
  esac
  ask_yn "$2" "${3:-y}"
}
