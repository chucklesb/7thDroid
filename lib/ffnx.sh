# shellcheck shell=bash
# FFNx, the game driver in the FF7 folder. 7thDroid installs it when it is missing and updates one older
# than 1.25 (without FFNx_steam_api.dll), which the mod runtime cannot work with.

FFNX_API=${FFNX_API:-https://api.github.com/repos/julianxhokaxhiu/FFNx}

ffnx_settings_xml() { printf '%s\n' "$(seventh_dir "$1")/7thWorkshop/settings.xml"; }

# ffnx_state COMPATDATA -> none, old or current (nothing when 7th Heaven has no settings yet)
ffnx_state() {
  local settings
  settings=$(ffnx_settings_xml "$1")
  [ -f "$settings" ] || return 0
  python "$LIB_DIR/ffnx.py" driver "$settings" "$1/pfx/drive_c" 2>/dev/null | cut -f2
}

# ffnx_release PREFIX - the newest stable FFNx release asset, tab-separated:
# TAG, ASSET NAME, URL. Empty when the lookup fails.
ffnx_release() {
  curl -fsSL --retry 3 -H 'Accept: application/vnd.github+json' "$FFNX_API/releases/latest" | python -c '
import json, sys
release = json.load(sys.stdin)
zips = [a for a in release.get("assets", []) if a["name"].startswith(sys.argv[1] + "-") and a["name"].lower().endswith(".zip")]
if zips:
    a = zips[0]
    print("\t".join((release.get("tag_name", ""), a["name"], a["browser_download_url"])))
' "$1"
}

# ffnx_bundle PREFIX -> the bundled copy's folder for ASSET_PREFIX, or non-zero.
# SEVENTHDROID_FFNX_DIR is the tests' and an offline build's override.
ffnx_bundle() {
  local prefix=$1 dir driver
  dir=${SEVENTHDROID_FFNX_DIR:-$ASSETS_DIR/ffnx}/$prefix
  case $prefix in
    FFNx-FF7_1998) driver=FFNx.dll ;;
    FFNx-Steam) driver=AF3DN.P ;;
    *) return 1 ;;
  esac
  [ -d "$dir" ] && [ -f "$dir/$driver" ] && [ -f "$dir/FFNx_steam_api.dll" ] \
    && [ -f "$dir/FFNx.toml" ] || return 1
  printf '%s\n' "$dir"
}

# ffnx_bundle_tag -> the bundled release's tag, or nothing.
ffnx_bundle_tag() {
  local dir=${SEVENTHDROID_FFNX_DIR:-$ASSETS_DIR/ffnx}
  python -c 'import json, sys; print(json.load(open(sys.argv[1]))["tag"])' \
    "$dir/version.json" 2>/dev/null || true
}

# install_ffnx COMPATDATA - installs FFNx when missing or too old, from the bundled copy first and
# the newest stable release when the copy is absent. Returns non-zero when FFNx still is not current.
install_ffnx() {
  local compatdata=$1 settings line folder state prefix source tag label name url archive
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || { warn "settings.xml is missing from the install."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  [ "$state" = current ] && return 0

  if [ "$state" = none ]; then
    step "Installing FFNx"
    info "FFNx is not installed in $folder yet."
  else
    step "Updating FFNx"
    info "FFNx in $folder is too old (FFNx 1.25 or newer is needed)."
  fi
  if source=$(ffnx_bundle "$prefix"); then
    tag=$(ffnx_bundle_tag)
    label=${tag:+FFNx $tag}
    label=${label:-the bundled FFNx}
    info "Using the bundled FFNx ${tag:-copy}."
  else
    label='the newest stable release'
    info "The bundled FFNx is not available; downloading the newest stable release."
    line=$(ffnx_release "$prefix") || true
    if [ -z "$line" ]; then
      warn "Could not look up the newest FFNx on GitHub."
      return 1
    fi
    IFS=$'\t' read -r tag name url <<< "$line"
    label="FFNx $tag"
    archive=$(download "$url" "$name") || { warn "Could not download FFNx $tag."; return 1; }
    source=$archive
  fi
  if [ "$DRY_RUN" = 1 ]; then
    info "Would install $label into $folder."
    return 0
  fi
  wait_prefix_idle "$compatdata" 60 || { warn "Something is still running in the prefix. Close FF7 first."; return 1; }
  run python "$LIB_DIR/ffnx.py" install "$source" "$folder" \
    || { warn "Could not install $label into $folder."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  if [ "$state" != current ]; then
    warn "$label was installed, but FFNx still looks missing or old in $folder."
    return 1
  fi
  ok "Installed $label in $folder."
}

# update_old_ffnx COMPATDATA - repairs an FFNx older than 1.25. Returns non-zero only when an old
# FFNx could not be updated; a missing FFNx is left for the setup or the first Play.
update_old_ffnx() {
  local compatdata=$1 settings line folder state prefix
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || return 0
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 0
  IFS=$'\t' read -r folder state prefix <<< "$line"
  [ "$state" = old ] || return 0
  install_ffnx "$compatdata"
}

# ensure_ffnx COMPATDATA - FFNx must be present before a launch. Installs it when it is missing,
# updates one that is too old, and leaves a current one alone. A failed install is fatal.
ensure_ffnx() {
  local compatdata=$1 settings line folder state prefix
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || { warn "settings.xml is missing from the install."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  [ "$state" = current ] && return 0
  install_ffnx "$compatdata"
}

# update_ffnx COMPATDATA - installs the newest stable release even over a current FFNx. This is
# the only FFNx path that always uses the network; the bundled copy handles setup and repairs.
update_ffnx() {
  local compatdata=$1 settings line folder state prefix tag name url archive
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || { warn "settings.xml is missing from the install."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  step "Updating FFNx"
  info "Looking up the newest stable FFNx release."
  line=$(ffnx_release "$prefix") || true
  if [ -z "$line" ]; then
    warn "Could not look up the newest FFNx on GitHub."
    return 1
  fi
  IFS=$'\t' read -r tag name url <<< "$line"
  archive=$(download "$url" "$name") || { warn "Could not download FFNx $tag."; return 1; }
  if [ "$DRY_RUN" = 1 ]; then
    info "Would install FFNx $tag into $folder."
    return 0
  fi
  wait_prefix_idle "$compatdata" 60 || { warn "Something is still running in the prefix. Close FF7 first."; return 1; }
  run python "$LIB_DIR/ffnx.py" install "$archive" "$folder" \
    || { warn "Could not install FFNx $tag into $folder."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  if [ "$state" != current ]; then
    warn "FFNx $tag was installed, but it still looks missing or old in $folder."
    return 1
  fi
  ok "Updated FFNx in $folder to $tag."
}
