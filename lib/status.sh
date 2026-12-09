# shellcheck shell=bash
# The install state as one JSON line, for the app (lib/app.py) and scripts.
# It never opens a window and never changes anything.

status_json() {
  local installed=false ffnx=false state='' steam=0 legacy=0
  if load_state 2>/dev/null && installed 2>/dev/null; then
    installed=true
    if [ ! -f "$(seventh_installed_marker "$COMPATDATA")" ] \
       && [ -f "$(seventh_legacy_marker "$COMPATDATA")" ]; then
      legacy=1
    fi
    if ffnx_installed 2>/dev/null; then
      ffnx=true
    fi
    state=$(ffnx_state "$COMPATDATA" 2>/dev/null || true)
  fi
  under_steam && steam=1
  python3 -I - "$installed" "${COMPATDATA:-}" "$steam" "${SEVENTH_TAG:-}" \
    "${SEVENTH_CHANNEL:-}" "${FF7_VERSION:-}" "${SOURCE_KIND:-}" "${APPID:-}" \
    "${GAME_EXE:-}" "${GAME_DIR:-}" "${GAME_COPY:-}" "$ffnx" "$state" \
    "$(ff7_release_label "${FF7_VERSION:-}")" "$LOG_FILE" "$STATE_DIR" "$DATA_DIR" \
    "$STATE_FILE" "$STATE_DIR/ui.log" "$STATE_DIR/app.log" "$(cat "$ROOT_DIR/VERSION" 2>/dev/null)" \
    "$legacy" <<'PY'
import json, sys

keys = (
    "installed", "compatdata", "steam", "seventh_tag", "seventh_channel",
    "ff7_version", "source_kind", "appid", "game_exe", "game_dir", "game_copy",
    "ffnx_installed", "ffnx_state", "ff7_release", "log_file", "state_dir",
    "data_dir", "state_file", "ui_log", "app_log", "version", "legacy",
)
doc = dict(zip(keys, sys.argv[1:]))
doc["installed"] = doc["installed"] == "true"
doc["ffnx_installed"] = doc["ffnx_installed"] == "true"
doc["game_copy"] = doc["game_copy"] == "1"
doc["steam"] = doc["steam"] == "1"
doc["legacy"] = doc["legacy"] == "1"
print(json.dumps(doc, sort_keys=True))
PY
}
