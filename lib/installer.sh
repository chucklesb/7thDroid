# shellcheck shell=bash
# The install task: finding FF7, preparing 7thDroid's prefix, installing and configuring 7th Heaven's files,
# its launcher and its Steam entry. Running it again updates or repairs the install.

# What a cancelled run may have started. The steps fill these in as they go, so the rollback in
# cancel_cleanup knows what this run made and what was already there.
ASSEMBLY_TARGET='' ASSEMBLY_PART='' ASSEMBLY_TARGET_EXISTED=''
COPY_DEST='' COPY_PART='' COPY_DEST_EXISTED=''
DISC_UNPACK='' GOG_STAGING='' WINE_STARTED=0
# 1 means "was already here": until a step says otherwise, the rollback must not remove a prefix.
START_PREFIX_EXISTED=1 START_STATE_EXISTED=1

# remove_path PATH - a path the cancel rollback owns; empty and missing paths are fine.
remove_path() {
  [ -n "${1:-}" ] || return 0
  [ -e "$1" ] || [ -L "$1" ] || return 0
  debug "Cancelling: removing $1"
  rm -rf -- "$1" 2>/dev/null || warn "Could not remove $1."
}

# stop_prefix_programs COMPATDATA - end programs a cancelled step started in the prefix. They can
# outlive the task's process group (wineserver daemonizes), so ask Wine to stop them.
stop_prefix_programs() {
  local compatdata=${1:-} tool wineserver
  [ -n "$compatdata" ] && [ -d "$compatdata/pfx" ] || return 0
  tool=$STEAM_ROOT/compatibilitytools.d/${PROTON_DIR:-}
  [ -n "${PROTON_DIR:-}" ] || return 0
  for wineserver in "$tool/files/bin/wineserver" "$tool/files/bin-arm64/wineserver"; do
    [ -x "$wineserver" ] || continue
    WINEPREFIX=$compatdata/pfx "$wineserver" -k >/dev/null 2>&1 || true
    return 0
  done
  [ -x "$tool/proton" ] || return 0
  env STEAM_COMPAT_DATA_PATH="$compatdata" STEAM_COMPAT_CLIENT_INSTALL_PATH="$STEAM_ROOT" \
    "$tool/proton" runinprefix wineserver -k >/dev/null 2>&1 || true
}

# cancel_cleanup - the signal trap's work: stop what this run started and undo what it made, while
# leaving an earlier install exactly as it was. The app has already stopped the task's processes.
cancel_cleanup() {
  case ${TASK:-} in install|install-ffnx|assemble-1998) ;; *) return 0 ;; esac
  [ "$WINE_STARTED" = 1 ] && stop_prefix_programs "${COMPATDATA:-$DEDICATED}"
  remove_path "$DISC_UNPACK"
  remove_path "$GOG_STAGING"
  remove_path "$COPY_PART"
  remove_path "$ASSEMBLY_PART"
  # A step that finished is part of this run too, but a path that was here before is not.
  [ "$COPY_DEST_EXISTED" = 1 ] || remove_path "$COPY_DEST"
  [ "$ASSEMBLY_TARGET_EXISTED" = 1 ] || remove_path "$ASSEMBLY_TARGET"
  # Temporary files from atomic writes: FFNx's in the game folder, settings.xml's in the workshop.
  # Only inside 7thDroid's prefix; a game folder outside it belongs to the user or their launcher.
  local drive=${COMPATDATA:-$DEDICATED}/pfx/drive_c dir
  case ${GAME_DIR:-} in
    "$drive"/*) find "$GAME_DIR" -name '*.7thdroid' -delete 2>/dev/null || true ;;
  esac
  dir=$drive/$WORKSHOP_FOLDER/7thWorkshop
  [ -d "$dir" ] && find "$dir" -name '*.7thdroid' -delete 2>/dev/null || true
  rm -f -- "$CACHE_DIR"/*.part 2>/dev/null
  rm -f -- "$STATE_FILE.7thdroid" 2>/dev/null
  # State this run wrote is part of the rollback when there was none before.
  [ "$START_STATE_EXISTED" = 1 ] || rm -f -- "$STATE_FILE"
  # A first install leaves no prefix or Proton choice behind; a later one keeps its own.
  if [ "${TASK:-}" = install ] && [ "$START_PREFIX_EXISTED" != 1 ] && [ -n "${DEDICATED:-}" ] \
     && [ "$DEDICATED" = "$STEAM_ROOT/steamapps/compatdata/$PREFIX_ID" ]; then
    stop_prefix_programs "$DEDICATED"
    info "Removing the prefix this run made: $DEDICATED"
    rm -rf -- "$DEDICATED" 2>/dev/null || warn "Could not remove $DEDICATED."
    python "$LIB_DIR/proton_tool.py" forget "$DROIDDECK_BIN" "$PREFIX_ID" >/dev/null 2>&1 || true
  fi
}

# The README's warning, before anything is done: a window to confirm, or only text with --yes.
show_warning() {
  local text
  text=$(cat "$ASSETS_DIR/WARNING.txt")
  if [ "$UI_MODE" = gui ] && [ "$ASSUME_YES" != 1 ]; then
    ui_warning "$text"
  else
    printf '\n%s%s%s\n' "$C_BOLD" "$(fold -s -w 100 <<< "$text")" "$C_RESET"
  fi
}

# Every question comes first; once the work starts, only the GOG or CD installer's own windows remain.
run_install() {
  local labels line pick previous steam_note restore_file status installed_for
  ensure_droiddeck_proton

  # What the rollback treats as this run's work: a cancel must not remove an earlier install.
  START_STATE_EXISTED=0 START_PREFIX_EXISTED=0
  [ -f "$STATE_FILE" ] && START_STATE_EXISTED=1
  [ -d "$DEDICATED" ] && START_PREFIX_EXISTED=1

  step "Finding FINAL FANTASY VII"
  APPID='' GAME_COPY=0 FF7_VERSION=''
  if [ ${#SOURCES[@]} -gt 0 ]; then
    manual_source "${SOURCES[@]}"
  else
    mapfile -t FOUND < <(detect_all)
    if [ ${#FOUND[@]} -eq 0 ]; then
      manual_source
    else
      labels=()
      for line in "${FOUND[@]}"; do labels+=("$(cut -f5 <<< "$line")"); done
      labels+=("Somewhere else (enter a path)")
      choose pick "Which copy of FINAL FANTASY VII should $APP_NAME use?" "${labels[@]}"
      if [ "$pick" -eq ${#FOUND[@]} ]; then
        manual_source
      else
        IFS=$'\t' read -r SOURCE_KIND APPID GAME_DIR _ _ <<< "${FOUND[$pick]}"
        GAME_EXE=$(find_game_exe "$GAME_DIR")
        [ -n "$GAME_EXE" ] || die "No FF7 executable found in $GAME_DIR. Is the game fully installed?"
      fi
    fi
  fi
  if [ "$SOURCE_KIND" = gog-setup ]; then
    APPID=$FF7_GOG
    unpack_gog_setup || true
  fi
  if [ "$SOURCE_KIND" = cd-assemble ]; then
    GAME_DIR=$(default_1998_dir)
    if game_install_complete "$GAME_DIR"; then
      info "The 1998 game is already assembled in 7thDroid's prefix; using it as it is."
      GAME_EXE=$GAME_DIR/ff7.exe
      SOURCE_KIND=folder
      FF7_VERSION=Original98
    else
      assemble_1998 "$GAME_DIR"
    fi
  fi
  case $SOURCE_KIND in
    steam|folder|gog) ok "Game: $GAME_EXE" ;;
    gog-setup) ok "Game: GOG installer ${GOG_SETUP##*/}, installing to $GAME_DIR" ;;
    cd) ok "Game: 1998 CD-ROM release, ${#CD_DISCS[@]} disc(s)" ;;
  esac

  # 7thDroid always gets a prefix of its own, made by DroidDeck-Proton. The game is reached through
  # Z: (Proton maps it to /), or C: when copied in, so no other prefix - Steam's FF7 prefix included -
  # is ever touched.
  COMPATDATA=$DEDICATED
  select_seventh_heaven
  case $SOURCE_KIND in
    steam|gog|folder) ask_ff7_version ;;
  esac
  # An install that is about to change can be backed up first; a fresh one can get a backup restored.
  BACKUP_WANT=0 restore_file=''
  if [ -f "$STATE_FILE" ] && [ -f "$(seventh_installed_marker "$COMPATDATA")" ]; then
    ask_backup
  elif [ "$NO_BACKUP" != 1 ] && [ "$ASSUME_YES" != 1 ]; then
    # checked now, so a damaged backup is found before the install rather than after it
    while choose_backup restore_file "Restore a backup when the install is done?" "Don't restore" \
          && [ -n "$restore_file" ] && ! backup_ok "$restore_file"; do
      pause "That backup is damaged or incomplete, so it can't be restored. Choose another one."
      restore_file=''
    done
  fi

  if [ "$BACKUP_WANT" = 1 ]; then
    make_backup || die "The backup failed, so nothing was changed. See $LOG_FILE, or run again with --no-backup."
  fi

  step "Choosing the Proton prefix"
  info "7thDroid's own prefix: $COMPATDATA"
  previous=$(load_state 2>/dev/null && printf '%s' "$COMPATDATA")
  if [ -n "$previous" ] && [ "$previous" != "$COMPATDATA" ]; then
    info "An older $APP_NAME installed into $previous. That prefix is left as it is."
    info "If it is a Steam game's prefix and the game misbehaves, delete that folder and Steam recreates it."
  fi
  pin_proton "$PREFIX_ID"
  check_compatdata "$COMPATDATA"

  step "Preparing the prefix"
  ensure_prefix "$COMPATDATA"
  [ "$DRY_RUN" = 1 ] || [ -f "$COMPATDATA/pfx/user.reg" ] || die "The prefix was not created. See $LOG_FILE."
  [ "$SOURCE_KIND" = cd ] && map_cd_drives "$COMPATDATA"
  apply_registry "$COMPATDATA"

  case $SOURCE_KIND in
    gog-setup|cd)
      step "Installing FINAL FANTASY VII"
      install_pending_game "$COMPATDATA"
      ask_ff7_version ;;
  esac
  copy_game "$COMPATDATA"
  prefix_extras "$COMPATDATA" "$APPID"

  step "Installing 7thDroid's files"
  install_seventh_heaven "$COMPATDATA" "$GAME_DIR"
  if [ "$FF7_VERSION" = Original98 ]; then
    apply_1998_patch "$GAME_DIR" "$COMPATDATA"
  fi
  configure_seventh_heaven "$COMPATDATA" "$GAME_EXE" "$FF7_VERSION"
  # FFNx is part of the install. A failure doesn't fail it: the setup page and Play both try again.
  if [ "$DRY_RUN" = 1 ] && [ ! -f "$(ffnx_settings_xml "$COMPATDATA")" ]; then
    info "Would install FFNx."
  else
    ensure_ffnx "$COMPATDATA" || warn "FFNx could not be installed or updated now. Play tries again."
  fi

  write_app_launcher
  [ "$DRY_RUN" = 1 ] || save_state SOURCE_KIND APPID GAME_DIR GAME_EXE GAME_COPY COMPATDATA FF7_VERSION SEVENTH_CHANNEL SEVENTH_TAG
  remove_old_entries
  if [ -n "$restore_file" ]; then
    status=0
    restore_backup "$restore_file" || status=$?
    case $status in
      0) ;;
      2) warn "Nothing was restored: the backup is damaged or incomplete. Manage > Restore a backup can restore another one." ;;
      *) warn "The backup could not be fully restored; see the log. Manage > Restore a backup tries again." ;;
    esac
  fi
  if [ -n "$(ff7_steam_appid)" ]; then
    step "Adding $APP_NAME to Steam"
    add_steam_shortcut || true
  fi

  step "Done"
  installed_for="$APP_NAME is set up for FINAL FANTASY VII, $(ff7_release_label "$FF7_VERSION")."
  ok "$installed_for"
  steam_note=''
  if [ -n "$(ff7_steam_appid)" ]; then
    steam_note="

For Steam achievements, start $APP_NAME from Steam's library and play from there."
    info "${steam_note#$'\n\n'}"
  fi
  info "Prefix: $COMPATDATA"
  info "Log: $LOG_FILE"
  ui_done "$installed_for$steam_note"
}

# Which FF7 release GAME_EXE is, asked only when nothing about the game tells.
ask_ff7_version() {
  local pick
  [ -n "$FF7_VERSION" ] && return 0
  FF7_VERSION=$(ff7_version_for "$APPID" "$GAME_EXE")
  [ -n "$FF7_VERSION" ] && return 0
  choose pick "Which release of FF7 is in $GAME_DIR?" "GOG" "Steam (2026 release)"
  [ "$pick" = 0 ] && FF7_VERSION=GOG || FF7_VERSION=SteamReRelease
}
