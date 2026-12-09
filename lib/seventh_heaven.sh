# shellcheck shell=bash
# Getting, installing and configuring the files 7thDroid keeps from 7th Heaven: its controls presets
# and language files.

SEVENTH_DIR_WIN='C:\7th Heaven'
# The 7th Heaven files that are bundled with 7thDroid, in assets/7th-heaven.
SEVENTH_BUNDLED_TAG=4.6.1
SEVENTH_BUNDLE=$ASSETS_DIR/7th-heaven

# select_seventh_heaven -> SEVENTH_CHANNEL, SEVENTH_TAG. Stable, the bundled files, is the only build.
select_seventh_heaven() {
  step "Choosing the 7th Heaven version"
  case ${SEVENTH_CHANNEL:-stable} in
    stable|latest) SEVENTH_CHANNEL=stable ;;
    *) die "Unknown 7th Heaven version '$SEVENTH_CHANNEL' (only stable is available)." ;;
  esac
  SEVENTH_TAG=$SEVENTH_BUNDLED_TAG
  ok "7th Heaven $SEVENTH_TAG ($SEVENTH_CHANNEL)"
}

# The file that says 7thDroid's setup is in a prefix: 7th Heaven's settings, which every install writes
# (the loader is copied into the game folder at each launch, so there is no file of it to look for).
seventh_installed_marker() { printf '%s\n' "$1/pfx/drive_c/7th Heaven/7thWorkshop/settings.xml"; }

# 7th Heaven's own programs and the Start Menu shortcuts to them, which DroidDeck lists among the desktop's
# programs. A launch needs neither.
remove_seventh_front_end() {
  local dir="$1/pfx/drive_c/7th Heaven" name
  for name in "7th Heaven" TurBoLog; do
    run rm -f -- "$dir/$name.exe" "$dir/$name.dll" "$dir/$name.deps.json" "$dir/$name.runtimeconfig.json"
  done
  run rm -rf -- "$1/pfx/drive_c/users/steamuser/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/7th Heaven"
}

# The files of 7th Heaven's AppWrapper loader chain that earlier versions of 7thDroid copied into its
# install folder; an update removes them.
LEGACY_LOADER_FILES=(AppProxy.runtimeconfig.json AppProxy.dll SharpCompress.dll AppWrapper.dll AppLoader.dll
                     nethost.dll System.Runtime.Serialization.Formatters.dll)

# install_seventh_resources COMPATDATA - the folders 7thDroid works in and the bundled controls presets
# and language files, without 7th Heaven's installer.
install_seventh_resources() {
  local compatdata=$1 source=$SEVENTH_BUNDLE target=$1/pfx/drive_c/7th\ Heaven
  [ -d "$source" ] || die "The bundled 7th Heaven files are missing ($source). Reinstall $APP_NAME."
  run mkdir -p "$target/7thWorkshop/profiles" "$target/mods" "$target/Resources/Controls" "$target/Resources/Languages"
  run cp -rf -- "$source/Resources/Controls/." "$target/Resources/Controls/"
  run cp -rf -- "$source/Resources/Languages/." "$target/Resources/Languages/"
}

# remove_legacy_loader COMPATDATA - an update removes the AppWrapper files an older 7thDroid copied into
# the install folder, and any a game folder still holds. The .NET runtime it installed stays in the
# prefix: other programs in it may use it, and removing it gains the user little.
remove_legacy_loader() {
  local compatdata=$1 dir=$1/pfx/drive_c/7th\ Heaven name found=0 game_folder
  for name in "${LEGACY_LOADER_FILES[@]}"; do
    [ -e "$dir/$name" ] && found=1
  done
  if [ "$DRY_RUN" != 1 ] && game_folder=$(python "$LIB_DIR/launch.py" folder "$compatdata" 2>/dev/null) \
     && [ -n "$game_folder" ] && [ -f "$game_folder/AppWrapper.dll" ]; then
    found=1
    python "$LIB_DIR/launch.py" cleanup "$game_folder" || warn "Could not clean $game_folder."
  fi
  [ "$found" = 1 ] || return 0
  for name in "${LEGACY_LOADER_FILES[@]}"; do
    run rm -f -- "$dir/$name"
  done
  info "Removed 7th Heaven's AppWrapper files, which 7thDroid's own mod loader replaces."
  if compgen -G "$compatdata/pfx/drive_c/Program Files (x86)/dotnet/shared/Microsoft.NETCore.App/*" >/dev/null; then
    info "The .NET runtime in the prefix is no longer used. It is left in place; its folder is C:\\Program Files (x86)\\dotnet."
  fi
}

install_seventh_heaven() {
  local compatdata=$1 what="7th Heaven's controls presets and language files"
  if [ "$DRY_RUN" = 1 ]; then
    info "Would copy $what to $SEVENTH_DIR_WIN."
    return 0
  fi
  info "Copying $what to $SEVENTH_DIR_WIN."
  install_seventh_resources "$compatdata"
  remove_legacy_loader "$compatdata"
  remove_seventh_front_end "$compatdata"
  ok "$what installed."
}

# configure_seventh_heaven COMPATDATA GAME_EXE FF7_VERSION
configure_seventh_heaven() {
  local compatdata=$1 game_exe=$2 version=$3 workshop
  workshop=$compatdata/pfx/drive_c/7th\ Heaven/7thWorkshop
  info "Pointing 7th Heaven at $game_exe ($(ff7_release_label "$version"))"
  [ "$DRY_RUN" = 1 ] && return 0
  mkdir -p "$workshop/profiles" "$compatdata/pfx/drive_c/7th Heaven/mods"
  python - "$ASSETS_DIR/settings.xml.in" "$workshop/settings.xml" "$(prefix_winpath "$compatdata" "$game_exe")" "$version" \
    "$SEVENTH_DIR_WIN\\mods" <<'EOF'
import os, re, sys
template, target, exe, version, library = sys.argv[1:]
values = {"FF7Exe": exe, "FF7InstalledVersion": version}
if os.path.exists(target):
    with open(target, encoding="utf-8-sig") as f:
        text = f.read()
else:
    with open(template, encoding="utf-8") as f:
        text = f.read()
    values.update(LibraryLocation=library)
for tag, value in values.items():
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if re.search(r"<%s>.*?</%s>|<%s\s*/>" % (tag, tag, tag), text, re.S):
        text = re.sub(r"<%s>.*?</%s>|<%s\s*/>" % (tag, tag, tag), lambda m: "<%s>%s</%s>" % (tag, value, tag), text, count=1, flags=re.S)
    else:
        text = text.replace("</Settings>", "  <%s>%s</%s>\n</Settings>" % (tag, value, tag))
with open(target, "w", encoding="utf-8") as f:
    f.write(text)
EOF
}
