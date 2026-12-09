# shellcheck shell=bash
# Getting, installing and configuring 7th Heaven's AppWrapper.

SEVENTH_REPO=tsunamods-codes/7th-Heaven
SEVENTH_API=${SEVENTH_API:-https://api.github.com/repos/$SEVENTH_REPO}
SEVENTH_DIR_WIN='C:\7th Heaven'
# The stable AppWrapper files that are bundled with 7thDroid, in assets/7th-heaven.
SEVENTH_BUNDLED_TAG=4.6.1
SEVENTH_BUNDLE=$ASSETS_DIR/7th-heaven

# seventh_release stable|canary -> SEVENTH_TAG, SEVENTH_FILE, SEVENTH_URL
seventh_release() {
  local channel=$1 api line stamp
  [ "$channel" = stable ] && api=releases/latest || api=releases/tags/canary
  line=$(curl -fsSL --retry 3 -H 'Accept: application/vnd.github+json' "$SEVENTH_API/$api" | python -c '
import json, re, sys
release = json.load(sys.stdin)
exes = [a for a in release.get("assets", []) if a["name"].lower().endswith(".exe")]
exes.sort(key=lambda a: (not re.search(r"_(release|canary)\.exe$", a["name"], re.I), a["name"]))
if exes:
    a = exes[0]
    stamp = re.sub(r"[^0-9]", "", a.get("updated_at", ""))[:12]
    print("\t".join((release.get("tag_name", ""), a["name"], a["browser_download_url"], stamp)))
') || true
  [ -n "$line" ] || die "Could not look up the $channel 7th Heaven release on GitHub."
  IFS=$'\t' read -r SEVENTH_TAG SEVENTH_FILE SEVENTH_URL stamp <<< "$line"
  # canary keeps its tag and file name across builds; the asset date keeps cached copies apart
  [ "$channel" = canary ] && SEVENTH_FILE=canary-$stamp-$SEVENTH_FILE
  return 0
}

# select_seventh_heaven -> SEVENTH_CHANNEL, SEVENTH_TAG, SEVENTH_URL, SEVENTH_FILE (downloaded later)
select_seventh_heaven() {
  step "Choosing the 7th Heaven version"
  if [ -z "$SEVENTH_CHANNEL" ]; then
    local pick
    choose pick "Which 7th Heaven build?" \
      "Stable (bundled AppWrapper $SEVENTH_BUNDLED_TAG)" \
      "Canary (runs 7th Heaven's installer)"
    SEVENTH_CHANNEL=$(printf 'stable\ncanary\n' | sed -n "$((pick + 1))p")
  fi
  [ "$SEVENTH_CHANNEL" = latest ] && SEVENTH_CHANNEL=stable
  case $SEVENTH_CHANNEL in
    stable)
      SEVENTH_TAG=$SEVENTH_BUNDLED_TAG
      SEVENTH_URL='' SEVENTH_FILE='' ;;
    canary)
      seventh_release canary ;;
    *) die "Unknown 7th Heaven version '$SEVENTH_CHANNEL' (use stable or canary)." ;;
  esac
  ok "7th Heaven $SEVENTH_TAG ($SEVENTH_CHANNEL)"
}

# The file that says 7th Heaven's parts are in a prefix: 7thDroid keeps AppWrapper and the resources only.
seventh_wrapper() { printf '%s\n' "$1/pfx/drive_c/7th Heaven/AppWrapper.dll"; }

# ask_seventh_install COMPATDATA -> SEVENTH_RUN: 1 to install the AppWrapper, 0 to keep what is there.
# The bundled stable files are refreshed every time; the canary build and the 1998 patch still come
# from 7th Heaven's installer, so those ask. --update runs its installer without asking.
ask_seventh_install() {
  SEVENTH_RUN=1
  if [ "$SEVENTH_CHANNEL" = canary ] || [ "$FF7_VERSION" = Original98 ]; then
    if [ -f "$(seventh_wrapper "$1")" ] && [ "$UPDATE_SEVENTH" != 1 ] \
       && ! ask_yn "7th Heaven is already installed in this prefix. Run its installer again (update or repair)?" y; then
      SEVENTH_RUN=0
    fi
  fi
  return 0
}

# 7th Heaven's own programs and the Start Menu shortcuts to them, which DroidDeck lists among the desktop's
# programs. A launch loads AppProxy and AppWrapper, which need neither.
remove_seventh_front_end() {
  local dir="$1/pfx/drive_c/7th Heaven" name
  for name in "7th Heaven" TurBoLog; do
    run rm -f -- "$dir/$name.exe" "$dir/$name.dll" "$dir/$name.deps.json" "$dir/$name.runtimeconfig.json"
  done
  run rm -rf -- "$1/pfx/drive_c/users/steamuser/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/7th Heaven"
}

# install_appwrapper COMPATDATA - the bundled AppWrapper and resources, without 7th Heaven's installer.
install_appwrapper() {
  local compatdata=$1 source=$SEVENTH_BUNDLE target=$1/pfx/drive_c/7th\ Heaven name
  [ -d "$source" ] || die "The bundled 7th Heaven files are missing ($source). Reinstall $APP_NAME."
  run mkdir -p "$target/7thWorkshop/profiles" "$target/mods" "$target/Resources/Controls" "$target/Resources/Languages"
  for name in AppProxy.runtimeconfig.json AppProxy.dll SharpCompress.dll AppWrapper.dll AppLoader.dll \
              nethost.dll System.Runtime.Serialization.Formatters.dll; do
    run cp -f -- "$source/$name" "$target/$name"
  done
  run cp -rf -- "$source/Resources/Controls/." "$target/Resources/Controls/"
  run cp -rf -- "$source/Resources/Languages/." "$target/Resources/Languages/"
}

install_seventh_heaven() {
  local compatdata=$1 wrapper
  wrapper=$(seventh_wrapper "$compatdata")
  if [ "$SEVENTH_CHANNEL" = stable ] && [ "$FF7_VERSION" != Original98 ]; then
    if [ "$DRY_RUN" = 1 ]; then
      info "Would copy 7th Heaven's AppWrapper $SEVENTH_BUNDLED_TAG to $SEVENTH_DIR_WIN."
      return 0
    fi
    info "Copying 7th Heaven's AppWrapper $SEVENTH_BUNDLED_TAG to $SEVENTH_DIR_WIN."
    install_appwrapper "$compatdata"
    remove_seventh_front_end "$compatdata"
    ok "7th Heaven's AppWrapper $SEVENTH_BUNDLED_TAG installed."
    return 0
  fi
  if [ "$SEVENTH_RUN" != 1 ]; then
    info "Keeping the 7th Heaven already installed."
    remove_seventh_front_end "$compatdata"
    return 0
  fi
  # A stable 1998 install still needs the 1.02 patch from 7th Heaven's installer; look it up now.
  [ -n "$SEVENTH_URL" ] || seventh_release stable
  SEVENTH_INSTALLER=$(download "$SEVENTH_URL" "$SEVENTH_FILE")
  info "Copying its files to $SEVENTH_DIR_WIN."
  fex_run "$compatdata" "$SEVENTH_INSTALLER" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- \
    /DIR="$SEVENTH_DIR_WIN" /LOG="C:\\$APP_ID-7thHeaven-install.log" || warn "The 7th Heaven installer reported an error."
  [ "$DRY_RUN" = 1 ] || [ -f "$wrapper" ] \
    || die "7th Heaven did not install. Its log is $compatdata/pfx/drive_c/$APP_ID-7thHeaven-install.log"
  remove_seventh_front_end "$compatdata"
  ok "7th Heaven installed."
}

# configure_seventh_heaven COMPATDATA GAME_EXE FF7_VERSION
configure_seventh_heaven() {
  local compatdata=$1 game_exe=$2 version=$3 workshop channel=Stable
  workshop=$compatdata/pfx/drive_c/7th\ Heaven/7thWorkshop
  [ "$SEVENTH_CHANNEL" = canary ] && channel=Canary
  info "Pointing 7th Heaven at $game_exe ($(ff7_release_label "$version"))"
  [ "$DRY_RUN" = 1 ] && return 0
  mkdir -p "$workshop/profiles" "$compatdata/pfx/drive_c/7th Heaven/mods"
  python - "$ASSETS_DIR/settings.xml.in" "$workshop/settings.xml" "$(prefix_winpath "$compatdata" "$game_exe")" "$version" \
    "$SEVENTH_DIR_WIN\\mods" "$channel" <<'EOF'
import os, re, sys
template, target, exe, version, library, channel = sys.argv[1:]
values = {"FF7Exe": exe, "FF7InstalledVersion": version}
if os.path.exists(target):
    with open(target, encoding="utf-8-sig") as f:
        text = f.read()
else:
    with open(template, encoding="utf-8") as f:
        text = f.read()
    values.update(LibraryLocation=library, FFNxUpdateChannel=channel, AppUpdateChannel=channel)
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
