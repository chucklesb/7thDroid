# shellcheck shell=bash
# Save logs: DroidDeck's, 7thDroid's and FFNx's logs in one zip in Android's Documents
# folder, each file redacted by lib/redact.py (a port of DroidDeck's own log redactor) on the way in.

logs_dir() { printf '%s\n' "${SEVENTHDROID_LOGS_DIR:-$(android_documents)/$APP_NAME Logs}"; }

# DroidDeck's session logs: the running package's files/logs folder, which the Linux side sees at the same path.
droiddeck_log_dir() {
  if [ -n "${DROIDDECK_LOG_DIR:-}" ]; then
    printf '%s\n' "$DROIDDECK_LOG_DIR"
  elif [ -n "${BL_DEBUG_DIR:-}" ] && [ -d "${BL_DEBUG_DIR%/*}" ]; then
    printf '%s\n' "${BL_DEBUG_DIR%/*}"
  elif [ -n "${BL_LAUNCH_DIR:-}" ] && [ -d "$(dirname -- "${BL_LAUNCH_DIR%/}")/logs" ]; then
    # a package that sets no BL_DEBUG_DIR (the XR Dev one): its logs sit beside its files/session
    printf '%s\n' "$(dirname -- "${BL_LAUNCH_DIR%/}")/logs"
  else
    printf '%s\n' /data/user/0/com.droiddeck.launcher/files/logs
  fi
}

# Save logs keeps this many of DroidDeck's sessions, the newest, as 7thDroid keeps three install logs.
DROIDDECK_SESSIONS=3

# ffnx_summary -> e.g. "1.25.2.0 (up to date; version from FFNx.log, so as of the last game start)"
ffnx_summary() {
  local state version log
  case $(ffnx_state "$COMPATDATA") in
    none) state="not installed yet" ;;
    old) state="too old for 7th Heaven 4.6" ;;
    stale) state="not the bundled build" ;;
    current) state="up to date" ;;
    *) state="unknown" ;;
  esac
  log="$(ff7_game_dir)/FFNx.log"
  version=$(sed -n 's/.*FFNx driver version \([0-9][0-9.]*\).*/\1/p' "$log" 2>/dev/null | head -n1)
  if [ -n "$version" ]; then
    printf '%s (%s; version from FFNx.log, so as of the last game start)\n' "$version" "$state"
  elif [ -f "$log" ]; then
    printf '%s (FFNx.log names no version)\n' "$state"
  else
    printf '%s (no FFNx.log yet)\n' "$state"
  fi
}

# log_task_header TASK - the common start of a task's log (lib/task_header.py): the task, the versions,
# how 7thDroid was started and the DroidDeck session it runs in.
log_task_header() {
  local line args=()
  [ "$DRY_RUN" = 1 ] && args+=(--dry-run)
  while IFS= read -r line; do
    info "$line"
  done < <(python "$LIB_DIR/task_header.py" header "$1" "${args[@]}" 2>&1 \
           || echo 'Task details could not be collected.')
}

# write_log_info FILE - what the logs are about: versions, the install, the environment
write_log_info() {
  {
    printf '%s logs, %s\n\n' "$APP_NAME" "$(date '+%Y-%m-%d %H:%M %Z')"
    # the versions, system and DroidDeck session: the same lines a task log starts with
    python "$LIB_DIR/task_header.py" facts 2>/dev/null || printf '7thDroid: %s\n' "$(cat "$ROOT_DIR/VERSION" 2>/dev/null || echo '?')"
    if [ -n "${COMPATDATA:-}" ]; then
      printf '\nFF7: %s [%s] (%s%s)\n' "$(ff7_release_label "${FF7_VERSION:-?}")" "${FF7_VERSION:-?}" "${SOURCE_KIND:-?}" "${APPID:+, app $APPID}"
      printf 'Game copy in the prefix: %s\n' "$([ "${GAME_COPY:-0}" = 1 ] && echo yes || echo no)"
      printf '7th Heaven: %s\n' "${SEVENTH_TAG:-?}"
      printf 'Proton for the prefix: %s\n' "$(chosen_proton "${COMPATDATA##*/}" 2>/dev/null || echo '?')"
      printf 'FFNx: %s\n' "$(ffnx_summary)"
      printf 'Free space by the prefix: %s\n' "$(df -Ph "$COMPATDATA" 2>/dev/null | awk 'NR == 2 { print $4 }')"
    else
      printf '\n%s is not set up.\n' "$APP_NAME"
    fi
    printf 'Steam running: %s\n' "$(steam_running && echo yes || echo no)"
  } > "$1"
}

# save_logs -> LOGS_FILE. Works without an install: then it saves what there is.
save_logs() {
  local dir stamp out info items=() f s d name game_dir
  LOGS_FILE=''
  step "Collecting the logs"
  add() { [ -e "$2" ] && items+=("$1=$2"); return 0; }
  info=$(mktemp) || return 1
  write_log_info "$info"
  items+=("info.txt=$info")
  # The task logs, the window's log and the game's own logs come from the same index the app's
  # View logs page uses (lib/log_index.py), so the two cannot disagree about what a log is.
  game_dir=
  [ -n "${COMPATDATA:-}" ] && game_dir=$(ff7_game_dir)
  while IFS= read -r f; do
    add "${f%%=*}" "${f#*=}"
  done < <(python "$LIB_DIR/log_index.py" items "$STATE_DIR" ${game_dir:+"$game_dir"} 2>/dev/null)
  add 7thdroid/install.env "$STATE_FILE"
  if [ -n "${COMPATDATA:-}" ]; then
    d=$(seventh_workshop)
    add 7thdroid/settings.xml "$d/settings.xml"
    add game/FFNx.toml "$game_dir/FFNx.toml"
  fi
  # DroidDeck's newest session folders (it keeps many more; their names sort in the order they ran), and
  # recent tool and store logs, as DroidDeck's own Share logs takes them.
  d=$(droiddeck_log_dir)
  while IFS= read -r name; do
    add "droiddeck/$name" "$d/$name"
  done < <(for s in "$d"/*/; do
             name=${s%/}
             name=${name##*/}
             [[ $name =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{2,}-. || $name =~ ^session-[0-9]{8}-[0-9]{6} ]] && printf '%s\n' "$name"
           done | sort -V | tail -n "$DROIDDECK_SESSIONS")
  for s in tools stores; do
    [ -d "$d/$s" ] || continue
    while IFS= read -r f; do add "droiddeck/$s/${f##*/}" "$f"; done \
      < <(find "$d/$s" -maxdepth 1 -type f -mtime -7 | sort)
  done

  dir=$(logs_dir)
  stamp=$(date +%Y-%m-%d_%H%M%S)
  out="$dir/$APP_NAME-logs-$stamp.zip"
  if [ "$DRY_RUN" = 1 ]; then
    info "Would save ${#items[@]} logs to $out"
    rm -f -- "$info"
    return 0
  fi
  mkdir -p "$dir" 2>/dev/null && [ -w "$dir" ] || { rm -f -- "$info"; warn "Can't write logs to $dir."; return 1; }
  info "Redacting and saving $((${#items[@]} - 1)) logs and log folders to $out"
  if ! run python "$LIB_DIR/logs.py" bundle "$out" "${items[@]}"; then
    rm -f -- "$info" "$out.part"
    warn "The logs could not be saved to $out."
    return 1
  fi
  rm -f -- "$info"
  LOGS_FILE=$out
  ok "Logs saved to $out"
}
