# shellcheck shell=bash
# Bringing along an install made by 7thDroid 0.2.0, which installed and ran 7th Heaven itself.

# convert_old_install - moves the mods, profiles and settings to 7thDroid's folder and replaces the
# "7th Heaven" Steam entry. Runs when the app opens and before a task, and does nothing for any other
# install. Never stops either: what could not be done is tried again the next time.
convert_old_install() {
  local compatdata line
  [ "$DRY_RUN" != 1 ] || return 0
  # shellcheck disable=SC2153 # load_state sets COMPATDATA
  compatdata=$(COMPATDATA=''; load_state 2>/dev/null; printf '%s' "$COMPATDATA")
  [ -n "$compatdata" ] || return 0
  [ -f "$compatdata/pfx/drive_c/7th Heaven/7thWorkshop/settings.xml" ] || [ -f "$LAUNCHER" ] || return 0
  # Older versions could use a Steam game's own prefix, which is not 7thDroid's to change.
  [ "$compatdata" = "$(compatdata_for "$(dedicated_prefix_id)")" ] || return 0
  if ! line=$(python "$LIB_DIR/old_install.py" "$compatdata"); then
    warn "The mods and settings of the earlier $APP_NAME could not be moved."
    return 0
  fi
  [ -z "$line" ] || info "$line"
  [ ! -f "$LAUNCHER" ] || (replace_old_launcher) || warn "The earlier \"$LAUNCHER_NAME\" Steam entry could not be replaced."
  return 0
}

# replace_old_launcher - the script 0.2.0 started 7th Heaven with, and its Steam entry. Steam rewrites its
# shortcuts when it exits, so while it runs the script opens 7thDroid instead, until a later start can
# replace the entry.
replace_old_launcher() {
  local -a roots
  mapfile -t roots < <(steam_roots)
  if [ -f "$SHORTCUTS_TOOL" ] \
     && python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$LAUNCHER" "${roots[@]}" 2>/dev/null; then
    write_app_launcher
    if steam_running; then
      printf '#!/bin/bash\nexec bash %q "$@"\n' "$APP_LAUNCHER" > "$LAUNCHER"
      return 0
    fi
    HAVE_SHORTCUTS_TOOL=1
    add_steam_shortcut || return 1
  fi
  rm -f -- "$LAUNCHER" "$DATA_DIR/7th-heaven.png"
}
