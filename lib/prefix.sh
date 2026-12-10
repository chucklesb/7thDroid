# shellcheck shell=bash
# Preparing the Proton prefix: creating it, registry fixes and the small files FF7 expects.

LIB_DIR=${LIB_DIR:-$(dirname "${BASH_SOURCE[0]}")}

# init_prefix COMPATDATA - Wine's own wineboot creates the prefix, without an installer.
# droiddeck-proton-run's game environment waits for a desktop program to end, so call Proton's
# runinprefix directly.
init_prefix() {
  local compatdata=$1 tool=$STEAM_ROOT/compatibilitytools.d/$PROTON_DIR waited=0
  [ -x "$tool/proton" ] || die "DroidDeck-Proton has no proton script in $tool."
  run mkdir -p "$compatdata"
  WINE_STARTED=1
  run env STEAM_COMPAT_DATA_PATH="$compatdata" STEAM_COMPAT_CLIENT_INSTALL_PATH="$STEAM_ROOT" \
    "$tool/proton" runinprefix wineboot -u || die "Could not create the prefix. See $LOG_FILE."
  # wineboot writes the registry files just after it returns.
  while [ ! -f "$compatdata/pfx/user.reg" ] && [ "$waited" -lt 60 ]; do
    sleep 1
    waited=$((waited + 1))
  done
}

# ensure_prefix COMPATDATA - make sure the prefix exists.
ensure_prefix() {
  [ "$DRY_RUN" = 1 ] && return 0
  [ -f "$1/pfx/user.reg" ] || init_prefix "$1"
  [ -f "$1/pfx/user.reg" ] || die "The prefix was not created. See $LOG_FILE."
}

# apply_registry COMPATDATA - with the prefix idle, edit user.reg and system.reg directly.
apply_registry() {
  local compatdata=$1 pfx=$1/pfx user_ops system_ops drive
  user_ops=(
    'Software\Wine\DllOverrides' dinput 'str:native,builtin'
  )
  system_ops=()
  for drive in "${CD_DRIVES[@]}"; do
    system_ops+=('Software\Wine\Drives' "$drive" str:cdrom)
  done
  info "Registry: dinput native first${CD_DRIVES:+, CD drives ${CD_DRIVES[*]}}"
  [ "$DRY_RUN" = 1 ] && return 0
  wait_prefix_idle "$compatdata" 120 || die "The prefix is still in use. Close any game or program running in it and try again."
  if [ -f "$pfx/user.reg" ] && python "$LIB_DIR/regedit.py" "$pfx/user.reg" "${user_ops[@]}" \
     && { [ ${#system_ops[@]} -eq 0 ] || python "$LIB_DIR/regedit.py" "$pfx/system.reg" "${system_ops[@]}"; }; then
    return 0
  fi
  warn "Editing the registry files failed; using reg.exe instead."
  registry_with_reg_exe "$compatdata"
}

registry_with_reg_exe() {
  local compatdata=$1 regfile drive
  regfile=$compatdata/pfx/drive_c/$APP_ID-setup/fixes.reg
  mkdir -p "${regfile%/*}"
  {
    printf 'Windows Registry Editor Version 5.00\r\n\r\n'
    printf '[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]\r\n"dinput"="native,builtin"\r\n\r\n'
    if [ ${#CD_DRIVES[@]} -gt 0 ]; then
      printf '[HKEY_LOCAL_MACHINE\\Software\\Wine\\Drives]\r\n'
      for drive in "${CD_DRIVES[@]}"; do printf '"%s"="cdrom"\r\n' "$drive"; done
    fi
  } > "$regfile"
  fex_run "$compatdata" "$compatdata/pfx/drive_c/windows/system32/reg.exe" import "C:\\$APP_ID-setup\\fixes.reg" \
    || die "reg.exe could not import the registry fixes."
}

# Small files 7th Heaven and FF7 look for in the prefix.
prefix_extras() {
  local compatdata=$1 appid=$2 drive=$1/pfx/drive_c dir docs
  [ "$DRY_RUN" = 1 ] && return 0
  for dir in system32 syswow64; do
    [ -d "$drive/windows/$dir" ] && cp -f "$ASSETS_DIR/timeout.exe" "$drive/windows/$dir/timeout.exe"
  done
  if [ ${#CD_DRIVES[@]} -eq 0 ]; then
    [ -f "$drive/.windows-label" ] || echo FF7DISC1 > "$drive/.windows-label"
    [ -f "$drive/.windows-serial" ] || echo 44000000 > "$drive/.windows-serial"
  fi
  if [ "$appid" = "$FF7_STEAM_2013" ]; then
    for docs in "$drive"/users/steamuser/Documents "$drive"/users/steamuser/My\ Documents; do
      [ -d "$docs" ] || mkdir -p "$docs"
      dir="$docs/Square Enix/FINAL FANTASY VII Steam"
      compgen -G "$dir/user_*" >/dev/null || mkdir -p "$dir/user_12345678"
      break
    done
  fi
}
