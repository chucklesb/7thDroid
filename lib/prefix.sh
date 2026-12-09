# shellcheck shell=bash
# Preparing the Proton prefix: creating it, registry fixes and the small files FF7 expects, plus the
# .NET runtime for the legacy loader.

# The legacy loader's AppLoader runs inside 32-bit FF7 and starts the host from
# AppProxy.runtimeconfig.json, which asks for Microsoft.NETCore.App 10.0. Only the x86 base runtime is
# needed; Microsoft serves it as a zip, which unpacks without the installer (whose x64 Desktop MSIs
# hang under the ARM64 Proton). The native loader needs no .NET.
DOTNET_CHANNEL=10.0
DOTNET_DOWNLOAD=${DOTNET_DOWNLOAD:-https://aka.ms/dotnet/$DOTNET_CHANNEL}
DOTNET_RUNTIME_ZIP=dotnet-runtime-$DOTNET_CHANNEL-win-x86.zip
LIB_DIR=${LIB_DIR:-$(dirname "${BASH_SOURCE[0]}")}

# dotnet_installed COMPATDATA MAJOR.MINOR
dotnet_installed() {
  local root=$1/pfx/drive_c/Program\ Files\ \(x86\)/dotnet
  if compgen -G "$root/shared/Microsoft.NETCore.App/$2.*" >/dev/null; then
    debug ".NET runtime $2 found in $root"
    return 0
  fi
  return 1
}

# init_prefix COMPATDATA - Wine's own wineboot creates the prefix, without an installer.
# droiddeck-proton-run's game environment waits for a desktop program to end, so call Proton's
# runinprefix directly.
init_prefix() {
  local compatdata=$1 tool=$STEAM_ROOT/compatibilitytools.d/$PROTON_DIR waited=0
  [ -x "$tool/proton" ] || die "DroidDeck-Proton has no proton script in $tool."
  run mkdir -p "$compatdata"
  run env STEAM_COMPAT_DATA_PATH="$compatdata" STEAM_COMPAT_CLIENT_INSTALL_PATH="$STEAM_ROOT" \
    "$tool/proton" runinprefix wineboot -u || die "Could not create the prefix. See $LOG_FILE."
  # wineboot writes the registry files just after it returns.
  while [ ! -f "$compatdata/pfx/user.reg" ] && [ "$waited" -lt 60 ]; do
    sleep 1
    waited=$((waited + 1))
  done
}

# ensure_prefix COMPATDATA - make sure the prefix exists (the legacy path's .NET install makes it too).
ensure_prefix() {
  [ "$DRY_RUN" = 1 ] && return 0
  [ -f "$1/pfx/user.reg" ] || init_prefix "$1"
  [ -f "$1/pfx/user.reg" ] || die "The prefix was not created. See $LOG_FILE."
}

# install_dotnet COMPATDATA - the x86 .NET base runtime of DOTNET_CHANNEL, unpacked from its zip
install_dotnet() {
  local compatdata=$1 root=$1/pfx/drive_c/Program\ Files\ \(x86\)/dotnet archive
  if dotnet_installed "$compatdata" "$DOTNET_CHANNEL"; then
    ok ".NET Runtime $DOTNET_CHANNEL (x86) is already installed."
    return 0
  fi
  archive=$(download "$DOTNET_DOWNLOAD/dotnet-runtime-win-x86.zip" "$DOTNET_RUNTIME_ZIP")
  info "Installing .NET Runtime $DOTNET_CHANNEL (x86)"
  if [ "$DRY_RUN" = 1 ]; then
    info "Would unpack $archive into $root."
    return 0
  fi
  run mkdir -p "$root"
  run python -m zipfile -e "$archive" "$root" || die "Could not unpack the .NET runtime. See $LOG_FILE."
  dotnet_installed "$compatdata" "$DOTNET_CHANNEL" \
    || die ".NET Runtime $DOTNET_CHANNEL (x86) did not install. See $LOG_FILE."
  init_prefix "$compatdata"
  [ -f "$compatdata/pfx/user.reg" ] \
    || die "The prefix was not created. See $LOG_FILE."
}

# apply_registry COMPATDATA - with the prefix idle, edit user.reg and system.reg directly.
apply_registry() {
  local compatdata=$1 pfx=$1/pfx user_ops system_ops drive
  user_ops=(
    'Software\Wine\DllOverrides' dinput 'str:native,builtin'
  )
  system_ops=()
  if ! native_loader; then
    system_ops+=(
      'Software\dotnet\Setup\InstalledVersions\x86' InstallLocation "str:C:\\Program Files (x86)\\dotnet\\"
      'Software\WOW6432Node\dotnet\Setup\InstalledVersions\x86' InstallLocation "str:C:\\Program Files (x86)\\dotnet\\"
    )
  fi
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
    if ! native_loader; then
      printf '[HKEY_LOCAL_MACHINE\\SOFTWARE\\dotnet\\Setup\\InstalledVersions\\x86]\r\n"InstallLocation"="C:\\\\Program Files (x86)\\\\dotnet\\\\"\r\n\r\n'
      printf '[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\dotnet\\Setup\\InstalledVersions\\x86]\r\n"InstallLocation"="C:\\\\Program Files (x86)\\\\dotnet\\\\"\r\n\r\n'
    fi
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
