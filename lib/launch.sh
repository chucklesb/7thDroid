# shellcheck shell=bash
# Starting FINAL FANTASY VII: prepare the game folder and the mod loader, apply 7thDroid's settings and
# run the game's executable directly.

installed() {
  load_state 2>/dev/null || return 1
  [ -f "$(seventh_installed_marker "$COMPATDATA")" ]
}

# Steam sets these for everything it starts, non-Steam games included. Achievements and the overlay
# only work then, so Play turns FFNx's Steam Compatibility on when 7thDroid itself runs under Steam.
under_steam() { [ -n "${SteamGameId:-}${SteamOverlayGameId:-}" ]; }

# start_focus_watcher GAME_APP - in a Steam session, keeps FF7's window in front of 7thDroid's.
# The game runs as GAME_APP (for the Steam API and FFNx), but Steam only shows the app it started: the
# 7thDroid entry, whose id is this script's own SteamAppId. lib/steam_focus.py tags the game's window
# with that id. It ends when stop_focus_watcher kills it, or when this script is gone.
FOCUS_WATCHER_PID=
start_focus_watcher() {
  local game_app=$1 focus_app=${SteamAppId:-} display=${STEAM_GAME_DISPLAY_0:-${DISPLAY:-}}
  case $focus_app$game_app in *[!0-9]*) return 0 ;; esac
  [ -n "$focus_app" ] && [ -n "$game_app" ] && [ -n "$display" ] && [ "$focus_app" != "$game_app" ] || return 0
  # python3 itself, not the python() wrapper: in the background that runs in a subshell, and the pid
  # kept here must be the watcher's for stop_focus_watcher to reach it.
  python3 -I "$LIB_DIR/steam_focus.py" watch --display "$display" --game-app "$game_app" \
    --focus-app "$focus_app" --parent $$ >>"$LOG_FILE" 2>&1 &
  FOCUS_WATCHER_PID=$!
}

stop_focus_watcher() {
  [ -n "$FOCUS_WATCHER_PID" ] || return 0
  kill "$FOCUS_WATCHER_PID" 2>/dev/null
  wait "$FOCUS_WATCHER_PID" 2>/dev/null || true
  FOCUS_WATCHER_PID=
}

# log_screen - writes the window size and the size of the screen the game gets to the launch log, so a
# report shows what the game was given. lib/ffnx.py generate sizes the window from the same size.
log_screen() {
  local line
  if [ "$DRY_RUN" = 1 ]; then
    info "Would read the screen size and size the window."
    return 0
  fi
  while IFS= read -r line; do
    info "$line"
  done < <(python "$LIB_DIR/screen.py" describe 2>/dev/null || echo 'Screen: not detected')
}

# log_launch_details STEAM VANILLA [DETAILED] - the launch snapshot (lib/launch_info.py): versions, how 7thDroid was
# started, the DroidDeck session, mods, settings and the FFNx settings the game gets, in the launch log
# and in launch-info.json. It runs after FFNx.toml is written, so it shows what the game is given.
log_launch_details() {
  local steam=$1 vanilla=$2 detailed=${3:-0} line args=()
  [ "$detailed" = 1 ] && args+=(--detailed)
  [ "$steam" = 1 ] && args+=(--steam)
  [ "$vanilla" = 1 ] && args+=(--vanilla)
  [ "$DRY_RUN" = 1 ] && args+=(--dry-run)
  while IFS= read -r line; do
    info "$line"
  done < <(python "$LIB_DIR/launch_info.py" snapshot "$COMPATDATA" "$STATE_DIR" \
             --proton "$(chosen_proton "$PREFIX_ID" 2>/dev/null || echo unknown)" \
             --ffnx-state "$(ffnx_state "$COMPATDATA" 2>/dev/null || echo unknown)" "${args[@]}" 2>&1 \
           || echo 'Launch details could not be collected.')
}

# write_ffnx_toml STEAM GAME_FOLDER VANILLA - FFNx.toml for this launch (lib/ffnx.py generate): FFNx's
# default file plus 7thDroid's settings plus the active mods' FFNx keys, written from scratch each time.
# Nothing is saved or restored around the game, so nothing a launch changes outlives it.
write_ffnx_toml() {
  local steam=$1 folder=$2 vanilla=$3 flags=$STATE_DIR/ffnx-flags.json status=0 args=()
  if [ "$DRY_RUN" = 1 ]; then
    info "Would write FFNx.toml (Steam Compatibility $([ "$steam" = 1 ] && echo on || echo off))."
    return 0
  fi
  if [ "$vanilla" != 1 ]; then
    if python "$LIB_DIR/launch.py" flags "$COMPATDATA" > "$flags" 2>/dev/null; then
      args=("$flags")
    else
      warn "Could not read the mods' FFNx settings."
    fi
  fi
  python "$LIB_DIR/ffnx.py" generate "$folder" "$steam" "${FF7_VERSION:-}" "${args[@]}" || status=$?
  [ "$status" = 0 ] || warn "Could not write FFNx.toml; the game starts with the FFNx settings it has."
  return 0
}

# keep_game_logs GAME_FOLDER - copies the game's and DroidDeck's logs of the last launch (the next game start
# overwrites the game's) into the state folder, three launches' worth (lib/log_archive.py). Safe to repeat.
keep_game_logs() {
  [ "$DRY_RUN" = 1 ] && return 0
  python "$LIB_DIR/log_archive.py" run "$STATE_DIR" "$1" 2>&1 | while IFS= read -r line; do info "$line"; done
  return 0
}

ffnx_installed() {
  python "$LIB_DIR/ffnx.py" exists "$(ffnx_settings_xml "$COMPATDATA")" "$COMPATDATA/pfx/drive_c" 2>/dev/null
}

# play_game [VANILLA] - VANILLA=1 starts the game without any mods, whatever the profile says.
play_game() {
  local vanilla=${1:-0} steam=0 game_exe game_folder toml backup flags result mods appid status
  local options=() mode_args=() prepare_args=() debug_args=() game_env=()

  appid=$(ff7_steam_appid)
  [ -n "$appid" ] && under_steam && steam=1
  ensure_play_proton "$PREFIX_ID"
  [ "$vanilla" = 1 ] && mode_args+=(--vanilla)
  [ "$DRY_RUN" = 1 ] && mode_args+=(--dry-run)

  step "Preparing the game files"
  ensure_ffnx "$COMPATDATA" || die "FFNx could not be installed or updated, so FINAL FANTASY VII cannot start. See the log."
  result=$(python "$LIB_DIR/launch.py" game-prepare "$COMPATDATA" "${mode_args[@]}") \
    || die "Could not prepare FINAL FANTASY VII's game folder. See the log."
  while IFS= read -r line; do
    [ -n "$line" ] && info "$line"
  done <<< "$result"
  if python "$LIB_DIR/game_registry.py" check "$COMPATDATA" 2>/dev/null; then
    if [ "$DRY_RUN" = 1 ]; then
      info "Would expose a labelled FF7DISC1 CD drive."
      info "Would write FINAL FANTASY VII's 1998 registry values."
    else
      disc_letter=$(python "$LIB_DIR/launch.py" map-disc "$COMPATDATA") \
        || die "Could not prepare FF7's game disc drive."
      [ -n "$disc_letter" ] && info "Game disc: $disc_letter (FF7DISC1)"
      wait_prefix_idle "$COMPATDATA" 120 \
        || die "The prefix is still in use, so its registry cannot be updated. Close FF7 and try again."
      result=$(python "$LIB_DIR/game_registry.py" apply "$COMPATDATA") \
        || warn "Could not write FINAL FANTASY VII's 1998 registry values."
      [ -n "$result" ] && info "Registry: $result"
    fi
  fi
  game_exe=$(python "$LIB_DIR/launch.py" exe "$COMPATDATA") \
    || die "Could not find FINAL FANTASY VII's executable."
  game_folder=$(python "$LIB_DIR/launch.py" folder "$COMPATDATA") \
    || die "Could not find FINAL FANTASY VII's game folder."

  # The last launch's logs are still here; the game overwrites them when it starts.
  keep_game_logs "$game_folder"

  # Before the mods: their conditions can ask for FFNx's settings (Enhanced Stock UI picks its battle
  # layout by the aspect ratio).
  log_screen
  write_ffnx_toml "$steam" "$game_folder" "$vanilla"

  prepare_args=("${mode_args[@]}")
  # Settings > Debug > Detailed logs (or --runtime-debug) adds the loader's log and FFNx's traces; the
  # traces are switched on in FFNx.toml (lib/manager/prefs.py), the rest here and in the launch details.
  detailed=$(python "$LIB_DIR/launch.py" detailed-logs 2>/dev/null || echo 0)
  if [ "$detailed" = 1 ] || [ "${SEVENTHDROID_RUNTIME_DEBUG:-0}" = 1 ]; then
    debug_args=(--log "$game_folder/log.txt")
    info "Loader debug log: $game_folder/log.txt"
  fi
  [ "$detailed" = 1 ] && info "Detailed logs are on: FFNx traces, the loader's log, the whole environment and the full commands."
  # The reason a launch is refused (for example a mod that needs .NET) is on stderr; show it.
  result=$(python "$LIB_DIR/launch.py" prepare "$COMPATDATA" "${prepare_args[@]}" "${debug_args[@]}" \
    2>"$STATE_DIR/prepare.err") \
    || die "Could not prepare the mod loader: $(cat "$STATE_DIR/prepare.err" 2>/dev/null)"
  case $result in
    "mods "*)
      mods=${result#mods }
      step "Loading mods"
      info "$mods mod(s) from the selected profile."
      while IFS= read -r line; do
        [ -n "$line" ] && warn "$line"
      done < <(python "$LIB_DIR/launch.py" warnings "$COMPATDATA" 2>/dev/null) ;;
    vanilla)
      mods=0
      step "Starting without mods"
      [ "$vanilla" = 1 ] || info "No mods are enabled in the selected profile." ;;
    *)
      die "Unexpected launch preparation result: $result" ;;
  esac

  log_launch_details "$steam" "$vanilla" "$detailed"

  # The Steam API app id is what tells FFNx it is running FF7.
  if [ -n "$appid" ]; then
    options=(--options "SteamAppId=$appid %command%")
  fi
  check_compatdata "$COMPATDATA"
  # Wine loads the loader's dinput.dll from the game folder before its own.
  game_env=("WINEDLLOVERRIDES=dinput=n,b${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}")
  # FFNx runs without vsync (lib/manager/prefs.py) and then only takes Vulkan's immediate mode, which
  # gamescope's layer does not offer; it falls back to vsync, and the speed hack stays at 1x. X11 does offer
  # it. gamescope turns the driver's wait for finished frames off for its layer; without the layer it is
  # needed, or the picture flashes black.
  game_env+=(DISABLE_GAMESCOPE_WSI=1 vk_xwayland_wait_ready=true)
  # The app keeps Steam's overlay out of this script (lib/ui_model.py task_env); the game gets it back.
  [ -z "${SEVENTHDROID_GAME_PRELOAD:-}" ] || game_env+=("LD_PRELOAD=$SEVENTHDROID_GAME_PRELOAD")
  if [ "$DRY_RUN" = 1 ]; then
    (
      cd "$game_folder" || exit 1
      run env "${game_env[@]}" "$PROTON_RUN" --prefix "$PREFIX_ID" "${options[@]}" "$game_exe"
    )
    ok "Dry run: FINAL FANTASY VII was not started."
    return 0
  fi
  step "Starting the game"
  if [ "$detailed" = 1 ]; then
    info "Command: cd $(printf '%q' "$game_folder") && env $(printf '%q ' "${game_env[@]}") $(printf '%q ' "$PROTON_RUN" --prefix "$PREFIX_ID" "${options[@]}" "$game_exe")"
  fi
  [ "$steam" = 1 ] && start_focus_watcher "$appid"
  ui_game started
  # The game and its Wine processes can outlive the game itself. Give them the log file rather than
  # the task's stdout pipe, or tee never sees EOF and the app's task never finishes.
  (
    cd "$game_folder" || exit 1
    run env "${game_env[@]}" "$PROTON_RUN" --prefix "$PREFIX_ID" "${options[@]}" "$game_exe" >>"$LOG_FILE" 2>&1
  )
  status=$?
  ui_game exited
  stop_focus_watcher
  step "The game has exited (status $status). Cleaning up…"
  keep_game_logs "$game_folder"

  # The loader writes startup complete to AppLoader.log once its hooks are in. Without the line
  # the game ran, but the mods may not have been loaded; the log says why.
  if [ "$mods" != 0 ] \
     && ! python "$LIB_DIR/launch.py" check-log "$game_folder" 2>"$STATE_DIR/check-log.err"; then
    warn "$(cat "$STATE_DIR/check-log.err" 2>/dev/null)"
  fi
  python "$LIB_DIR/launch.py" cleanup "$game_folder" \
    || warn "Could not remove the mod loader's files from the game folder."
  ok "Finished."
}
