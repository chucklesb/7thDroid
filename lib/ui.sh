# shellcheck shell=bash
# The installer's questions in 7thDroid's window, for when it runs without a terminal: from the
# AppImage, a tile on DroidDeck's Desktop page runs full screen under gamescope with nothing to type
# into. The window is lib/ui_gtk.py on DroidDeck's own python3 and GTK 3; this file talks to it.
#
# UI_MODE is tty (typed answers, the default in a terminal), gui (the window), or none (no way to
# ask; only --yes runs work).
#
# One window serves a whole run: the first 7thdroid.sh opens it and exports SEVENTHDROID_UI, and the
# tasks the menu starts (run_task) use the same window. Requests go one at a time over a FIFO, and
# each gets one reply line: ok, ok <base64 value>, cancel, or error <message>.

UI_STEP=''
DOWNLOADS_DIR=${DOWNLOADS_DIR:-/root/Storage/Download}
UI_PID='' UI_REQ_FD='' UI_RESP_FD='' UI_OWNER=0 UI_PROGRESS=0 UI_LINE='' UI_REPLY='' UI_VALUE=''
UI_LOG=$STATE_DIR/ui.log

# Decided before start_log, which turns stdout into a pipe.
ui_init() {
  if [ -n "${UI_MODE:-}" ]; then
    if [ "$UI_MODE" = gui ] && ! { ui_attach || ui_start; }; then
      UI_MODE=none
    fi
  elif [ -t 0 ] && [ -t 1 ]; then
    UI_MODE=tty
  elif ui_attach || ui_start; then
    UI_MODE=gui
  else
    UI_MODE=none
  fi
}

# The window a parent 7thdroid.sh opened: SEVENTHDROID_UI is "pid request-fd reply-fd".
ui_attach() {
  local pid req resp
  read -r pid req resp <<< "${SEVENTHDROID_UI:-}"
  [ -n "$resp" ] && kill -0 "$pid" 2>/dev/null && [ -e "/dev/fd/$req" ] && [ -e "/dev/fd/$resp" ] || return 1
  UI_PID=$pid UI_REQ_FD=$req UI_RESP_FD=$resp UI_OWNER=0
}

# Opens the window; fails (leaving no trace but ui.log) when there is no display or it can't start.
ui_start() {
  local dir
  [ -n "${SEVENTHDROID_UI_HELPER:-}" ] || [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || return 1
  mkdir -p "$STATE_DIR" || return 1
  dir=$(mktemp -d "${TMPDIR:-/tmp}/$APP_ID-ui.XXXXXX") || return 1
  if ! mkfifo -m 600 "$dir/req" "$dir/resp"; then
    rm -rf "$dir"
    return 1
  fi
  # Read-write opens never block, and keep the FIFOs open whatever the window does.
  exec {UI_REQ_FD}<>"$dir/req" {UI_RESP_FD}<>"$dir/resp"
  # ui.log keeps the window's recent runs only.
  if [ "$(wc -c < "$UI_LOG" 2>/dev/null || echo 0)" -gt 262144 ]; then
    tail -c 65536 "$UI_LOG" > "$UI_LOG.tmp" && mv -f "$UI_LOG.tmp" "$UI_LOG"
  fi
  printf '%s window for pid %s\n' "$(date '+%F %T')" "$$" >> "$UI_LOG"
  if [ -n "${SEVENTHDROID_UI_HELPER:-}" ]; then
    "$SEVENTHDROID_UI_HELPER" --req "$dir/req" --resp "$dir/resp" --owner "$$" 2>> "$UI_LOG" &
  else
    python3 -I "$LIB_DIR/ui_gtk.py" --req "$dir/req" --resp "$dir/resp" --owner "$$" 2>> "$UI_LOG" &
  fi
  UI_PID=$!
  if ui_read_line 30 && [ "$UI_LINE" = ready ]; then
    rm -rf "$dir"
    UI_OWNER=1
    export SEVENTHDROID_UI="$UI_PID $UI_REQ_FD $UI_RESP_FD"
    return 0
  fi
  printf '%s the window did not open\n' "$(date '+%F %T')" >> "$UI_LOG"
  if [ -z "${SEVENTHDROID_UI_HELPER:-}" ] && ! python3 -I -c 'import gi; gi.require_version("Gtk", "3.0")' 2>/dev/null; then
    printf '%s needs GTK 3 for Python for its window (python3-gi, gir1.2-gtk-3.0), part of DroidDeck 0.6.9 and newer. Update the DroidDeck app.\n' "$APP_NAME" \
      | tee -a "$UI_LOG" >&2
  fi
  kill "$UI_PID" 2>/dev/null
  exec {UI_REQ_FD}>&- {UI_RESP_FD}>&-
  rm -rf "$dir"
  UI_PID='' UI_REQ_FD='' UI_RESP_FD=''
  return 1
}

# ui_read_line SECONDS -> UI_LINE: the window's next line. 0 waits as long as the window lives.
ui_read_line() {
  local limit=$1 waited=0 part status
  UI_LINE=''
  while true; do
    part=''
    IFS= read -r -t 1 part <&"$UI_RESP_FD"
    status=$?
    UI_LINE+=$part
    [ "$status" -eq 0 ] && return 0
    [ "$status" -gt 128 ] || return 1
    kill -0 "$UI_PID" 2>/dev/null || return 1
    waited=$((waited + 1))
    [ "$limit" -gt 0 ] && [ "$waited" -ge "$limit" ] && return 1
  done
}

# The window went away mid-run: say so (in the terminal and logs) instead of quietly cancelling.
ui_lost() {
  UI_MODE=none UI_PROGRESS=0
  printf '\nThe %s window closed unexpectedly. Its log is %s:\n' "$APP_NAME" "$UI_LOG" >&2
  tail -n 20 "$UI_LOG" >&2 2>/dev/null
  exit 1
}

# ui_request JSON -> UI_REPLY (ok, cancel or error) and UI_VALUE
ui_request() {
  kill -0 "$UI_PID" 2>/dev/null || ui_lost
  printf '%s\n' "$1" >&"$UI_REQ_FD" || ui_lost
  ui_read_line 0 || ui_lost
  UI_VALUE=''
  case $UI_LINE in
    ok) UI_REPLY=ok ;;
    'ok '*) UI_REPLY=ok UI_VALUE=$(printf '%s' "${UI_LINE#ok }" | base64 -d) ;;
    cancel) UI_REPLY=cancel ;;
    save-logs) UI_REPLY=save-logs ;;
    *) UI_REPLY=error UI_VALUE=${UI_LINE#error }
       printf '%s window error: %s\n' "$(date '+%F %T')" "$UI_VALUE" >> "$UI_LOG" ;;
  esac
}

# ui_str TEXT -> TEXT as a JSON string. Other control characters are allowed by the window's reader.
ui_str() {
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//$'\n'/\\n}
  s=${s//$'\r'/\\r}
  s=${s//$'\t'/\\t}
  printf '"%s"' "$s"
}

# ui_strs TEXT... -> a JSON array of strings
ui_strs() {
  local item sep=''
  printf '['
  for item in "$@"; do
    printf '%s' "$sep"
    ui_str "$item"
    sep=,
  done
  printf ']'
}

# A cancelled window ends the run; nothing is half-asked. Closing the menu is not an error.
UI_CANCEL_STATUS=130
ui_cancelled() {
  ui_progress_stop
  printf '\n%s\n' "Cancelled." >&2
  exit "$UI_CANCEL_STATUS"
}

ui_warning() {
  ui_request "{\"op\":\"question\",\"text\":$(ui_str "$1"),\"ok\":\"Continue\",\"cancel\":\"Quit\"}"
  [ "$UI_REPLY" = ok ] || ui_cancelled
}

ui_ask() {
  local __var=$1
  ui_request "{\"op\":\"entry\",\"text\":$(ui_str "$2"),\"default\":$(ui_str "${3:-}")}"
  [ "$UI_REPLY" = ok ] || ui_cancelled
  printf -v "$__var" '%s' "${UI_VALUE:-${3:-}}"
}

# ui_ask_yn "Question" y|n -> status 0 for Yes; closing the window counts as No
ui_ask_yn() {
  ui_request "{\"op\":\"question\",\"text\":$(ui_str "$1"),\"ok\":\"Yes\",\"cancel\":\"No\",\"default\":$(ui_str "${2:-y}")}"
  [ "$UI_REPLY" = ok ]
}

ui_choose() {
  local __var=$1 question=$2
  shift 2
  ui_request "{\"op\":\"choose\",\"text\":$(ui_str "$question"),\"options\":$(ui_strs "$@")}"
  [ "$UI_REPLY" = ok ] || ui_cancelled
  printf -v "$__var" '%s' "${UI_VALUE:-0}"
}

# ui_menu VAR "Status" "Note" LABEL TAB LABEL TAB... -> VAR gets the chosen item's index; the window
# groups the items under their tabs. A close or B is a cancel reply; the menu asks before exiting.
ui_menu() {
  local __var=$1 title=$2 note=$3 items='' sep=''
  shift 3
  while [ $# -ge 2 ]; do
    items+="$sep{\"label\":$(ui_str "$1"),\"tab\":$(ui_str "$2")}"
    sep=,
    shift 2
  done
  ui_request "{\"op\":\"menu\",\"title\":$(ui_str "$title"),\"note\":$(ui_str "$note"),\"items\":[$items]}"
  [ "$UI_REPLY" = error ] && ui_cancelled
  [ "$UI_REPLY" = ok ] && printf -v "$__var" '%s' "${UI_VALUE:-0}"
  return 0
}

ui_pause() {
  ui_request "{\"op\":\"info\",\"text\":$(ui_str "$*")}"
}

# ui_paths VAR "Title" file|files|folder|folders ["Name | pattern pattern"] -> VAR gets the chosen
# paths, one per line. The browser starts in Android's Downloads folder.
ui_paths() {
  local __var=$1 title=$2 kind=$3 filter=${4:-} name='' patterns=() start
  if [ -n "$filter" ]; then
    name=${filter%%|*}
    name=${name% }
    read -r -a patterns <<< "${filter#*|}"
  fi
  start=$DOWNLOADS_DIR
  [ -d "$start" ] || start=$HOME
  ui_request "{\"op\":\"paths\",\"title\":$(ui_str "$title"),\"kind\":$(ui_str "$kind"),\"filter\":$(ui_str "$name"),\"patterns\":$(ui_strs "${patterns[@]}"),\"start\":$(ui_str "$start")}"
  [ "$UI_REPLY" = ok ] || ui_cancelled
  printf -v "$__var" '%s' "$UI_VALUE"
}

# ui_text "Title" FILE - a read-only viewer
ui_text() {
  ui_request "{\"op\":\"text\",\"title\":$(ui_str "$1"),\"file\":$(ui_str "$2")}"
}

# ui_progress_start "Title" - the task's progress page, with its log (LOG_FILE) live on a second tab
ui_progress_start() {
  [ "$UI_MODE" = gui ] || return 0
  ui_request "{\"op\":\"progress_begin\",\"title\":$(ui_str "${1:-$APP_NAME}"),\"log\":$(ui_str "$LOG_FILE")}"
  UI_PROGRESS=1
}

ui_progress() {
  [ "$UI_PROGRESS" = 1 ] || return 0
  ui_request "{\"op\":\"progress\",\"text\":$(ui_str "${*//$'\n'/ }")}"
}

ui_progress_stop() {
  [ "$UI_PROGRESS" = 1 ] || return 0
  UI_PROGRESS=0
  ui_request '{"op":"progress_end"}'
}

ui_error() {
  ui_progress_stop
  [ "$UI_MODE" = gui ] || return 0
  local text=$1
  [[ $text == *"$LOG_FILE"* ]] || text="$text

The log is $LOG_FILE
Use Save logs on this page; it collects every log, redacted."
  ui_request "{\"op\":\"error\",\"text\":$(ui_str "$text")}"
  if [ "$UI_REPLY" = save-logs ]; then
    if save_logs; then
      ui_request "{\"op\":\"info\",\"title\":\"Logs saved\",\"text\":$(ui_str "The redacted bundle is in $LOGS_FILE")}"
    else
      ui_request "{\"op\":\"error\",\"text\":$(ui_str "The logs could not be saved. $text")}"
    fi
  fi
}

ui_done() {
  ui_progress_stop
  [ "$UI_MODE" = gui ] || return 0
  ui_request "{\"op\":\"done\",\"text\":$(ui_str "$*")}"
}

# Closes the window, if this process opened it (the tasks it starts leave it open).
ui_close() {
  [ "$UI_MODE" = gui ] && [ "$UI_OWNER" = 1 ] || return 0
  UI_OWNER=0
  if kill -0 "$UI_PID" 2>/dev/null; then
    printf '%s\n' '{"op":"close"}' >&"$UI_REQ_FD" 2>/dev/null && ui_read_line 5
    kill "$UI_PID" 2>/dev/null
  fi
  exec {UI_REQ_FD}>&- {UI_RESP_FD}>&-
  UI_MODE=none
  unset SEVENTHDROID_UI
}
