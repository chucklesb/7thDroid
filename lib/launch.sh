# shellcheck shell=bash
# 7thDroid's headless launch: prepare AppWrapper and start FINAL FANTASY VII directly, without
# 7th Heaven's manager. The app's Play and (later) the Steam shortcut use this.

# play_game [STEAM] - STEAM=1 turns FFNx's Steam Compatibility on for a Steam launch.
play_game() {
  local steam=${1:-0} game_exe game_folder toml backup flags result mods appid status
  local options=()

  step "Preparing FINAL FANTASY VII"
  ensure_ffnx "$COMPATDATA" || die "FFNx could not be installed or updated, so FINAL FANTASY VII cannot start. See the log."
  local prepare_args=()
  [ "$DRY_RUN" = 1 ] && prepare_args=(--dry-run)
  result=$(python "$LIB_DIR/launch.py" game-prepare "$COMPATDATA" "${prepare_args[@]}") \
    || die "Could not prepare FINAL FANTASY VII's game folder. See the log."
  while IFS= read -r line; do
    [ -n "$line" ] && info "$line"
  done <<< "$result"
  if python "$LIB_DIR/game_registry.py" check "$COMPATDATA" 2>/dev/null; then
    if [ "$DRY_RUN" = 1 ]; then
      info "Would expose a labelled FF7DISC1 CD drive."
    else
      disc_letter=$(python "$LIB_DIR/launch.py" map-disc "$COMPATDATA") \
        || die "Could not prepare FF7's game disc drive."
      [ -n "$disc_letter" ] && info "Game disc: $disc_letter (FF7DISC1)"
    fi
    if [ "$DRY_RUN" = 1 ]; then
      info "Would write FINAL FANTASY VII's 1998 registry values."
    else
      wait_prefix_idle "$COMPATDATA" 120 \
        || die "The prefix is still in use, so its registry cannot be updated. Close FF7 and try again."
      result=$(python "$LIB_DIR/game_registry.py" apply "$COMPATDATA") \
        || warn "Could not write FINAL FANTASY VII's 1998 registry values."
      [ -n "$result" ] && info "Registry: $result"
    fi
  fi
  game_exe=$(python "$LIB_DIR/launch.py" exe "$COMPATDATA") \
    || die "Could not find FINAL FANTASY VII's executable. Check FF7Exe in 7th Heaven's settings."
  game_folder=$(python "$LIB_DIR/launch.py" folder "$COMPATDATA") \
    || die "Could not find FINAL FANTASY VII's game folder."
  info "Game folder: $game_folder"
  toml=$game_folder/FFNx.toml
  backup=$toml.7thdroid-backup

  local debug_args=()
  if [ "${SEVENTHDROID_RUNTIME_DEBUG:-0}" = 1 ]; then
    debug_args=(--log "$game_folder/log.txt")
    info "AppWrapper debug log: $game_folder/log.txt"
  fi

  if [ "$DRY_RUN" = 1 ]; then
    result=$(python "$LIB_DIR/launch.py" prepare "$COMPATDATA" --dry-run "${debug_args[@]}") \
      || die "Could not build AppWrapper's runtime profile."
  else
    result=$(python "$LIB_DIR/launch.py" prepare "$COMPATDATA" "${debug_args[@]}") \
      || die "Could not build AppWrapper's runtime profile."
  fi
  case $result in
    "mods "*)
      mods=${result#mods }
      info "AppWrapper will load $mods mod(s) from the selected profile." ;;
    vanilla)
      mods=0
      info "No mods are active in this profile; starting the game without AppWrapper." ;;
    *)
      die "Unexpected launch preparation result: $result" ;;
  esac

  # 7th Heaven backs FFNx.toml up before the launch and restores it when the game exits: FFNx and
  # the game may rewrite keys, and the next launch starts from the same file again.
  [ -f "$toml" ] && run cp -f -- "$toml" "$backup"
  apply_ffnx_settings "$steam"
  if [ "$DRY_RUN" != 1 ] && [ "$mods" != 0 ] && [ -f "$toml" ]; then
    flags=$STATE_DIR/ffnx-flags.json
    if python "$LIB_DIR/launch.py" flags "$COMPATDATA" > "$flags" 2>/dev/null; then
      python "$LIB_DIR/ffnx.py" set "$toml" "$flags" >/dev/null \
        || warn "Could not apply the mods' FFNx settings to FFNx.toml."
    else
      warn "Could not read the mods' FFNx settings."
    fi
  fi

  # FFNx's Steam Compatibility and the Steam API app id only make sense for a Steam copy, and the
  # app id is what tells FFNx it is running FF7 rather than 7th Heaven.
  appid=$(ff7_steam_appid)
  if [ -n "$appid" ]; then
    options=(--options "SteamAppId=$appid %command%")
  fi
  check_compatdata "$COMPATDATA"
  info "Starting FINAL FANTASY VII."
  if [ "$DRY_RUN" = 1 ]; then
    (
      cd "$game_folder" || exit 1
      run env "WINEDLLOVERRIDES=dinput=n,b${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}" \
        "$PROTON_RUN" --prefix "$PREFIX_ID" "${options[@]}" "$game_exe"
    )
  else
    # The game and its Wine processes can outlive the game itself. Give them the log file rather
    # than the task's stdout pipe, or tee never sees EOF and the app's task never finishes.
    (
      cd "$game_folder" || exit 1
      run env "WINEDLLOVERRIDES=dinput=n,b${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}" \
        "$PROTON_RUN" --prefix "$PREFIX_ID" "${options[@]}" "$game_exe" >>"$LOG_FILE" 2>&1
    )
  fi
  status=$?
  if [ "$DRY_RUN" = 1 ]; then
    ok "Dry run: FINAL FANTASY VII was not started."
    return 0
  fi
  [ "$status" -eq 0 ] || warn "FINAL FANTASY VII exited with status $status."

  [ -f "$backup" ] && run mv -f -- "$backup" "$toml"
  python "$LIB_DIR/launch.py" cleanup "$game_folder" \
    || warn "Could not remove AppWrapper's files from the game folder."
  ok "FINAL FANTASY VII has exited."
}

# play_with_steam - start the headless play entry through Steam, for the overlay and achievements.
# The request returns as soon as Steam accepts it; Steam owns the game process, so the app stays open.
play_with_steam() {
  [ -n "$(ff7_steam_appid)" ] || die "Only the Steam copy of FINAL FANTASY VII can be started with Steam."
  [ -x "$STEAM_LAUNCH" ] || die "This DroidDeck has no droiddeck-steam-launch ($STEAM_LAUNCH). Start \"$PLAY_SHORTCUT_NAME\" from Steam's library instead."
  if ! has_play_shortcut; then
    add_steam_shortcut ask || die "The Steam play entry could not be added. Run Update or repair with Steam closed, then try again."
  fi
  ready_to_launch || exit 1
  apply_ffnx_settings 1
  info "Starting FINAL FANTASY VII with Steam."
  steam_launch_play_shortcut \
    || die "Steam could not be asked to start FINAL FANTASY VII. Start \"$PLAY_SHORTCUT_NAME\" from Steam's library instead."
  ok "FINAL FANTASY VII is starting with Steam. Steam owns the overlay and achievements; $APP_NAME stays here."
}
