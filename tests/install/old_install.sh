# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# Updating from 7thDroid 0.2.0, which kept its mods and settings in C:\7th Heaven.

# old_install - turns the fixture's install into one 0.2.0 left behind
old_install() {
  CD=$(own_prefix) DATA=$T/.local/share/7thdroid
  mv "$CD/pfx/drive_c/7thDroid" "$CD/pfx/drive_c/7th Heaven"
  WORKSHOP="$CD/pfx/drive_c/7th Heaven/7thWorkshop"
  sed -i 's/C:\\7thDroid/C:\\7th Heaven/' "$WORKSHOP/settings.xml"
  mkdir -p "$CD/pfx/drive_c/7th Heaven/mods/Kept mod" "$WORKSHOP/profiles"
  echo kept > "$CD/pfx/drive_c/7th Heaven/mods/Kept mod/mod.xml"
  echo library > "$WORKSHOP/library.xml"
  echo mine > "$WORKSHOP/profiles/Mine.xml"
  rm -f "$DATA/7thDroid.sh" "$DATA/7thdroid.png" "$DATA/steam-target"
  printf '#!/bin/bash\nexit 3\n' > "$DATA/7th Heaven.sh"
  echo icon > "$DATA/7th-heaven.png"
  local root
  for root in "$STEAM_ROOT" "$X64_ROOT"; do
    python3 "$REPO/lib/steam_shortcut.py" remove "$DD_BIN/droiddeck-steam-shortcuts" "$DATA/7thDroid.sh" "$root"
  done
  python3 "$REPO/lib/steam_shortcut.py" add "$DD_BIN/droiddeck-steam-shortcuts" "7th Heaven" \
    "$DATA/7th Heaven.sh" "$DATA" "$DATA/7th-heaven.png" "$STEAM_ROOT" > /dev/null
  # Opening 7thDroid, with a python3 that stands in for GTK and the window only.
  mkdir -p "$T/pyshim"
  printf '#!/bin/sh\ncase "$*" in *app.py*) echo opened > "%s"; exit 0 ;; *Gtk*) exit 0 ;; esac\nexec %q "$@"\n' \
    "$T/opened" "$(command -v python3)" > "$T/pyshim/python3"
  chmod +x "$T/pyshim/python3"
}
open_app() { rm -f "$T/opened"; PATH=$T/pyshim:$PATH DISPLAY=:99 bash "$REPO/7thdroid.sh" > "$T/open.log" 2>&1 && test -e "$T/opened"; }

updating_from_0_2_0() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
old_install
check "Steam has the old entry" test "$(shortcuts)" = "$(printf '7th Heaven\t%s' "$DATA/7th Heaven.sh")"
before=$(other_prefixes)
check "a dry run changes nothing" bash -c "bash '$REPO/7thdroid.sh' --backup --no-mods --yes --dry-run > '$T/out.log' 2>&1; test -e '$WORKSHOP/settings.xml'"
check "the app opens" open_app
check "status finds the install" test "$(status | field installed)" = True
check "the old folder is gone" test ! -e "$CD/pfx/drive_c/7th Heaven"
check "the mods are there" test -f "$CD/pfx/drive_c/7thDroid/mods/Kept mod/mod.xml"
check "the profiles are there" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/profiles/Mine.xml"
check "the settings name the new folder" bash -c "grep -qF 'C:\\7thDroid\\mods' '$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml'"
check "Steam's entry is 7thDroid now" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$DATA/7thDroid.sh")"
check "its script exists" test -x "$DATA/7thDroid.sh"
check "the old script and icon are gone" test ! -e "$DATA/7th Heaven.sh" -a ! -e "$DATA/7th-heaven.png"
check "no other prefix was touched" test "$(other_prefixes)" = "$before"
check "Update or repair works" installer
check "and keeps the mods" test -f "$CD/pfx/drive_c/7thDroid/mods/Kept mod/mod.xml"
check "opening it again" open_app
check "has nothing left to move" bash -c "! grep -q Moved '$T/open.log'"

old_install
check "a task converts the install too" bash -c "bash '$REPO/7thdroid.sh' --backup --no-mods --yes > '$T/out.log' 2>&1 && test -f '$CD/pfx/drive_c/7thDroid/mods/Kept mod/mod.xml'"

old_install
printf 'COMPATDATA=%q\n' "$STEAM_ROOT/steamapps/compatdata/39140" > "$DATA/install.env"
mkdir -p "$STEAM_ROOT/steamapps/compatdata/39140/pfx/drive_c/7th Heaven/7thWorkshop"
echo settings > "$STEAM_ROOT/steamapps/compatdata/39140/pfx/drive_c/7th Heaven/7thWorkshop/settings.xml"
check "the app opens with an install in a Steam game's prefix" open_app
check "which is left alone" test -e "$STEAM_ROOT/steamapps/compatdata/39140/pfx/drive_c/7th Heaven/7thWorkshop/settings.xml"
cleanup
}
section "Updating from 7thDroid 0.2.0" updating_from_0_2_0

updating_from_0_2_0_while_steam_runs() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
old_install
printf '#!/bin/bash\nwhile :; do sleep 1; done\n' > "$T/steam"
chmod +x "$T/steam"
"$T/steam" & steam_pid=$!
check "the app opens" open_app
check "the mods are moved" test -f "$CD/pfx/drive_c/7thDroid/mods/Kept mod/mod.xml"
check "Steam's list is left alone" test "$(shortcuts)" = "$(printf '7th Heaven\t%s' "$DATA/7th Heaven.sh")"
check "the old entry opens 7thDroid" grep -qF "$DATA/7thDroid.sh" "$DATA/7th Heaven.sh"
kill "$steam_pid"; wait "$steam_pid" 2>/dev/null
check "the app opens after Steam closed" open_app
check "and replaces the entry" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$DATA/7thDroid.sh")"
check "and removes the old script" test ! -e "$DATA/7th Heaven.sh"
cleanup
}
section -x "Updating from 7thDroid 0.2.0 while Steam runs" updating_from_0_2_0_while_steam_runs
