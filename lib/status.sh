# shellcheck shell=bash
# The install state as one JSON line, for the app (lib/app.py) and scripts.
# It never opens a window and never changes anything.

status_json() {
  local installed=false ffnx=false state='' steam=0 legacy=0
  local ffnx_dir=${SEVENTHDROID_FFNX_DIR:-$ASSETS_DIR/ffnx}
  local ffnx_bundle_tag='' ffnx_bundle=false
  local catalog_sources=0 catalog_cached=false catalog_index
  local steam_shortcut=false shortcuts_tool=false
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
  if [ -f "$ffnx_dir/version.json" ]; then
    ffnx_bundle_tag=$(python -c 'import json, sys; print(json.load(open(sys.argv[1]))["tag"])' \
      "$ffnx_dir/version.json" 2>/dev/null || true)
  fi
  if [ -f "$ffnx_dir/FFNx-FF7_1998/FFNx.dll" ] && [ -f "$ffnx_dir/FFNx-Steam/AF3DN.P" ]; then
    ffnx_bundle=true
  fi
  catalog_index=${XDG_CACHE_HOME:-$HOME/.cache}/7thdroid/catalogs/index.json
  if [ -f "$catalog_index" ]; then
    read -r catalog_sources catalog_cached < <(python - "$catalog_index" <<'PY'
import json, os, sys

def usable(folder, entry):
    name = entry.get("file") if isinstance(entry, dict) else ""
    if not name:
        return False
    try:
        return os.path.getsize(os.path.join(folder, name)) > 0
    except OSError:
        return False

try:
    with open(sys.argv[1], encoding="utf-8") as f:
        index = json.load(f)
except (OSError, ValueError):
    index = {}
sources = index.get("sources", []) if isinstance(index, dict) else []
cached = any(usable(os.path.dirname(sys.argv[1]), entry) for entry in sources)
print(len(sources), "true" if cached else "false")
PY
)
  fi
  [ -f "$SHORTCUTS_TOOL" ] && shortcuts_tool=true
  if [ "$shortcuts_tool" = true ]; then
    python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$STEAM_ROOT" "$APP_LAUNCHER" \
      >/dev/null 2>&1 && steam_shortcut=true
  fi
  under_steam && steam=1
  python3 -I - "$installed" "${COMPATDATA:-}" "$steam" "${SEVENTH_TAG:-}" \
    "${SEVENTH_CHANNEL:-}" "${FF7_VERSION:-}" "${SOURCE_KIND:-}" "${APPID:-}" \
    "${GAME_EXE:-}" "${GAME_DIR:-}" "${GAME_COPY:-}" "$ffnx" "$state" \
    "$(ff7_release_label "${FF7_VERSION:-}")" "$LOG_FILE" "$STATE_DIR" "$DATA_DIR" \
    "$STATE_FILE" "$STATE_DIR/ui.log" "$STATE_DIR/app.log" "$(cat "$ROOT_DIR/VERSION" 2>/dev/null)" \
    "$legacy" "$ffnx_bundle_tag" "$ffnx_bundle" "$catalog_sources" "$catalog_cached" \
    "$steam_shortcut" "$shortcuts_tool" <<'PY'
import json, sys

keys = (
    "installed", "compatdata", "steam", "seventh_tag", "seventh_channel",
    "ff7_version", "source_kind", "appid", "game_exe", "game_dir", "game_copy",
    "ffnx_installed", "ffnx_state", "ff7_release", "log_file", "state_dir",
    "data_dir", "state_file", "ui_log", "app_log", "version", "legacy",
    "ffnx_bundle_tag", "ffnx_bundle", "catalog_sources", "catalog_cached",
    "steam_shortcut", "shortcuts_tool",
)
doc = dict(zip(keys, sys.argv[1:]))
for key in ("installed", "ffnx_installed", "ffnx_bundle", "catalog_cached",
            "steam_shortcut", "shortcuts_tool"):
    doc[key] = doc[key] == "true"
doc["game_copy"] = doc["game_copy"] == "1"
doc["steam"] = doc["steam"] == "1"
doc["legacy"] = doc["legacy"] == "1"
doc["catalog_sources"] = int(doc["catalog_sources"] or 0)
print(json.dumps(doc, sort_keys=True))
PY
}
