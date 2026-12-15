# shellcheck shell=bash
# FFNx, the game driver in the FF7 folder. 7thDroid installs its own bundled build (upstream's FFNx with
# 7thDroid's patches; nothing is downloaded) when FFNx is missing, older than 1.25 (no FFNx_steam_api.dll,
# which the mod runtime cannot work with), or not the bundled build: an upstream FFNx has the same version
# string, so the driver file's content decides.

ffnx_settings_xml() { printf '%s\n' "$(seventh_dir "$1")/7thWorkshop/settings.xml"; }

# ffnx_state COMPATDATA -> none, old, stale or current (nothing when 7th Heaven has no settings yet)
ffnx_state() {
  local settings
  settings=$(ffnx_settings_xml "$1")
  [ -f "$settings" ] || return 0
  python "$LIB_DIR/ffnx.py" driver "$settings" "$1/pfx/drive_c" 2>/dev/null | cut -f2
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

# install_ffnx COMPATDATA - installs the bundled FFNx when FFNx is missing, too old or not the bundled
# build. Returns non-zero when FFNx still is not current.
install_ffnx() {
  local compatdata=$1 settings line folder state prefix source tag label
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || { warn "settings.xml is missing from the install."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  [ "$state" = current ] && return 0

  case $state in
    none)
      step "Installing FFNx"
      info "FFNx is not installed in $folder yet." ;;
    old)
      step "Updating FFNx"
      info "FFNx in $folder is too old (FFNx 1.25 or newer is needed)." ;;
    *)
      step "Updating FFNx to the bundled version"
      info "The FFNx in $folder is not the build $APP_NAME bundles." ;;
  esac
  source=$(ffnx_bundle "$prefix") || { warn "$APP_NAME's bundled FFNx is missing, so FFNx cannot be installed."; return 1; }
  tag=$(ffnx_bundle_tag)
  label=${tag:+FFNx $tag}
  label=${label:-the bundled FFNx}
  info "Using the bundled FFNx ${tag:-copy}."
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

# update_old_ffnx COMPATDATA - brings an FFNx that is older than 1.25 or not the bundled build up to
# the bundled one. Returns non-zero only when that could not be done; a missing FFNx is left for the
# setup or the first Play.
update_old_ffnx() {
  local compatdata=$1 settings line folder state prefix
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || return 0
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 0
  IFS=$'\t' read -r folder state prefix <<< "$line"
  [ "$state" = old ] || [ "$state" = stale ] || return 0
  install_ffnx "$compatdata"
}

# ensure_ffnx COMPATDATA - FFNx must be present before a launch. Installs it when it is missing and
# replaces one that is too old or not the bundled build; a current one is left alone. A failed
# install is fatal.
ensure_ffnx() {
  local compatdata=$1 settings line folder state prefix
  settings=$(ffnx_settings_xml "$compatdata")
  [ -f "$settings" ] || { warn "settings.xml is missing from the install."; return 1; }
  line=$(python "$LIB_DIR/ffnx.py" driver "$settings" "$compatdata/pfx/drive_c") || return 1
  IFS=$'\t' read -r folder state prefix <<< "$line"
  [ "$state" = current ] && return 0
  install_ffnx "$compatdata"
}
