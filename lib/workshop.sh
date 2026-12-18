# shellcheck shell=bash
# Installing and configuring 7thDroid's workshop: the folders it works in, the bundled controls presets
# and its settings.

# The folder inside the prefix (lib/manager/paths.py has the same names for Python).
WORKSHOP_FOLDER=7thDroid
SEVENTH_DIR_WIN="C:\\$WORKSHOP_FOLDER"
# The version of the bundled files, and the folder holding the controls presets.
SEVENTH_BUNDLED_TAG=4.6.1
SEVENTH_BUNDLE=$ASSETS_DIR

# seventh_dir COMPATDATA -> the folder holding the workshop, mods and resources.
seventh_dir() { printf '%s\n' "$1/pfx/drive_c/$WORKSHOP_FOLDER"; }

# The file that says 7thDroid's setup is in a prefix: its settings, which every install writes
# (the loader is copied into the game folder at each launch, so there is no file of it to look for).
seventh_installed_marker() { printf '%s\n' "$1/pfx/drive_c/$WORKSHOP_FOLDER/7thWorkshop/settings.xml"; }

# select_bundled_files -> SEVENTH_TAG, the version of the bundled files.
select_bundled_files() {
  step "Choosing the bundled files"
  SEVENTH_TAG=$SEVENTH_BUNDLED_TAG
  ok "7th Heaven $SEVENTH_TAG"
}

# 7th Heaven's own programs and the Start Menu shortcuts to them, which DroidDeck lists among the desktop's
# programs. A launch needs neither.
remove_seventh_front_end() {
  local dir name
  dir=$(seventh_dir "$1")
  for name in "7th Heaven" TurBoLog; do
    run rm -f -- "$dir/$name.exe" "$dir/$name.dll" "$dir/$name.deps.json" "$dir/$name.runtimeconfig.json"
  done
  run rm -rf -- "$1/pfx/drive_c/users/steamuser/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/7th Heaven"
}

# install_workshop_files COMPATDATA - the folders 7thDroid works in and the bundled controls presets.
install_workshop_files() {
  local compatdata=$1 source=$SEVENTH_BUNDLE target=$1/pfx/drive_c/$WORKSHOP_FOLDER
  [ -d "$source" ] || die "The bundled files are missing ($source). Reinstall $APP_NAME."
  run mkdir -p "$target/7thWorkshop/profiles" "$target/mods" "$target/Resources/Controls"
  run cp -rf -- "$source/controls/." "$target/Resources/Controls/"
}

install_workshop() {
  local compatdata=$1 what="the controls presets"
  if [ "$DRY_RUN" = 1 ]; then
    info "Would copy $what to $SEVENTH_DIR_WIN."
    return 0
  fi
  info "Copying $what to $SEVENTH_DIR_WIN."
  install_workshop_files "$compatdata"
  remove_seventh_front_end "$compatdata"
  ok "$what installed."
}

# configure_workshop COMPATDATA GAME_EXE FF7_VERSION
configure_workshop() {
  local compatdata=$1 game_exe=$2 version=$3 workshop
  workshop=$compatdata/pfx/drive_c/$WORKSHOP_FOLDER/7thWorkshop
  info "Pointing 7thDroid at $game_exe ($(ff7_release_label "$version"))"
  [ "$DRY_RUN" = 1 ] && return 0
  mkdir -p "$workshop/profiles" "$compatdata/pfx/drive_c/$WORKSHOP_FOLDER/mods"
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
with open(target + ".7thdroid", "w", encoding="utf-8") as f:
    f.write(text)
os.replace(target + ".7thdroid", target)
EOF
}
