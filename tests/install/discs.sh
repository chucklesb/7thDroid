# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# The 1998 release: CD-ROM folders and images, assembling the game, converting a French copy.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

1998_cd_rom_from_disc_folders() {
fixture
mkdir -p "$T/cd1/FF7" "$T/cd2/FF7"
echo stub > "$T/cd1/SETUP.EXE"
check "installer succeeds" installer --source "$T/cd1" --source "$T/cd2"
check "7th Heaven's installer did not run for the 1998 release" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
ID=$(python3 "$REPO/lib/steam_shortcut.py" appid "$T/.local/share/7thdroid/7th Heaven.sh" "7th Heaven")
PFX=$STEAM_ROOT/steamapps/compatdata/$ID/pfx
check "disc 2 mapped to e: through a link folder" test "$(readlink "$PFX/dosdevices/e:")" = "$T/.local/share/7thdroid/cd/drive2"
check "link folder reaches the disc" test "$(readlink "$T/.local/share/7thdroid/cd/drive2/FF7")" = "$T/cd2/FF7"
check "disc labels" test "$(cat "$T/.local/share/7thdroid/cd/drive2/.windows-label")" = FF7DISC2
check "the user's disc folders were not written to" test -z "$(find "$T/cd1" "$T/cd2" -name '.windows-*')"
check "CD drive type" grep -q '"e:"="cdrom"' "$PFX/system.reg"
check "version Original98" grep -q '<FF7InstalledVersion>Original98</FF7InstalledVersion>' <(settings "${PFX%/pfx}")
check "no Steam app id for the CD-ROM" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes > '$T/play.log' 2>&1; ! grep -q SteamAppId '$T/play.log'"
cleanup
}
section "1998 CD-ROM from disc folders" 1998_cd_rom_from_disc_folders

1998_cd_rom_assembled_from_the_four_discs() {
fixture
four_discs "$T"
# A previous install's state must not redirect the patch away from --game-dir.
mkdir -p "$T/fakecompat" "$T/other"
# the 1.02 patch table is the test's own: the fixture's "stock exe" becomes "patched exe"
PYTHONPATH="$REPO/lib" python3 - "$T/patches" <<'PY'
import hashlib, json, os, sys
from manager import binpatch
root = sys.argv[1]
os.makedirs(root)
entries = []
for name, old, new in (("ff7.exe", b"stock exe", b"patched exe"),
                       ("FF7Config.exe", b"stock config", b"patched config")):
    with open(os.path.join(root, name + ".bd"), "wb") as f:
        f.write(binpatch.make(old, new))
    entries.append({"file": name, "from": hashlib.sha1(old).hexdigest(),
                    "to": hashlib.sha1(new).hexdigest(), "patch": name + ".bd", "note": "test"})
with open(os.path.join(root, "manifest.json"), "w") as f:
    json.dump({"patches": entries}, f)
PY
export SEVENTHDROID_PATCH_DIR=$T/patches
printf 'keep' > "$T/other/ff7.exe"
mkdir -p "$T/.local/share/7thdroid"
printf 'COMPATDATA=%s\nGAME_DIR=%s\n' "$T/fakecompat" "$T/other" > "$T/.local/share/7thdroid/install.env"
check "assemble succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --assemble-1998 --yes --source "$T/discs" --game-dir "$T/game"
check "game assembled" test -f "$T/game/ff7.exe" -a -f "$T/game/data/field/flevel.lgp"
check "movies copied" test -f "$T/game/data/movies/bike.avi"
check "patch went to the target" test "$(cat "$T/game/ff7.exe")" = "patched exe"
check "the config was patched too" test "$(cat "$T/game/FF7Config.exe")" = "patched config"
check "stock executables kept" test "$(cat "$T/game/"7H2.0-BACKUP/*/ff7.exe)" = "stock exe"
unset SEVENTHDROID_PATCH_DIR
check "the installed game was not patched" test "$(cat "$T/other/ff7.exe")" = keep
check "7th Heaven is not installed" test ! -e "$(own_prefix)"
cleanup
}
section "1998 CD-ROM assembled from the four discs" 1998_cd_rom_assembled_from_the_four_discs

1998_dry_run_leaves_nothing_behind() {
fixture
four_discs "$T"
check "dry run succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --assemble-1998 --dry-run --yes --source "$T/discs" --game-dir "$T/game"
check "dry run wrote nothing" test ! -e "$T/game"
cleanup
}
section "1998 dry run leaves nothing behind" 1998_dry_run_leaves_nothing_behind

1998_cd_rom_images_one_picked_image_finds_the_other_discs() {
fixture
disc_images "$T"
check "a dry run succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --install --dry-run --yes --source "$T/images/FF7DISC1.iso"
check "the dry run wrote nothing" test ! -e "$(own_prefix)"
ARGS=(--install --source "$T/images/FF7DISC1.iso")
# warning: Continue
check "install succeeds" windowed 7thdroid.sh yes
CD=$(own_prefix)
TARGET="$CD/pfx/drive_c/FINAL FANTASY VII"
check "the game is assembled in the prefix" test -f "$TARGET/ff7.exe"
check "all three play discs were read" test -f "$TARGET/data/movies/bike.avi" -a -f "$TARGET/data/movies/ending2.avi" -a -f "$TARGET/data/movies/ending3.avi"
check "nothing was assembled outside the prefix" test ! -e "$T/Games" -a ! -e "$T/Storage/Games"
check "no disc question was asked" bash -c "! grep -q '^paths' '$T/ui.log'"
check "settings point at the prefix copy" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7.exe</FF7Exe>' <(settings "$CD")
cleanup
}
section "1998 CD-ROM images: one picked image finds the other discs" 1998_cd_rom_images_one_picked_image_finds_the_other_discs

1998_cd_rom_images_only_the_missing_disc_is_asked_for() {
fixture
disc_images "$T"
mkdir -p "$T/other"
mv "$T/images/FF7DISC2.iso" "$T/other/"
ARGS=(--install --source "$T/images/FF7DISC1.iso")
# warning: Continue; the missing Disc 2
check "install succeeds" windowed 7thdroid.sh yes "$T/other/FF7DISC2.iso"
CD=$(own_prefix)
TARGET="$CD/pfx/drive_c/FINAL FANTASY VII"
check "the game is assembled in the prefix" test -f "$TARGET/ff7.exe"
check "all three play discs were read" test -f "$TARGET/data/movies/ending2.avi" -a -f "$TARGET/data/movies/ending3.avi"
check "the question named only Disc 2" bash -c "grep '^paths' '$T/ui.log' | grep -qF 'Disc 2' && ! grep '^paths' '$T/ui.log' | grep -qF 'Disc 3'"
cleanup
}
section "1998 CD-ROM images: only the missing disc is asked for" 1998_cd_rom_images_only_the_missing_disc_is_asked_for

1998_cd_rom_images_a_headless_run_names_the_missing_discs() {
fixture
disc_images "$T"
mkdir -p "$T/other"
mv "$T/images/FF7DISC2.iso" "$T/images/FF7DISC3.iso" "$T/other/"
check "stops" bash -c "! bash '$REPO/7thdroid.sh' --install --yes --source '$T/images/FF7DISC1.iso' > '$T/out.log' 2>&1"
check "names Disc 2 and Disc 3" grep -qF 'Disc 2, Disc 3' "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup
}
section "1998 CD-ROM images: a headless run names the missing discs" 1998_cd_rom_images_a_headless_run_names_the_missing_discs

1998_cd_rom_is_assembled_into_the_prefix_and_removed_with_it() {
fixture
four_discs "$T"
check "installer succeeds" installer --source "$T/discs"
CD=$(own_prefix)
TARGET="$CD/pfx/drive_c/FINAL FANTASY VII"
check "the game is in the prefix" test -f "$TARGET/ff7.exe"
check "nothing was assembled outside it" test ! -e "$T/Games" -a ! -e "$T/Storage/Games"
check "FF7Exe is the prefix copy, on C:" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7.exe</FF7Exe>' <(settings "$CD")
check "the game is marked as the prefix copy" grep -qx 'GAME_COPY=1' "$T/.local/share/7thdroid/install.env"
check "a second install keeps the assembled game" installer --source "$T/discs"
check "and says so" grep -qF "already assembled in 7thDroid's prefix" "$T/out.log"
ARGS=(--uninstall)
# back up first: no; remove: yes
check "uninstall succeeds" windowed 7thdroid.sh cancel yes
check "the game folder went with the prefix" test ! -e "$TARGET"
check "reinstall succeeds" installer --source "$T/discs"
check "the game is assembled again" test -f "$TARGET/ff7.exe"
cleanup
}
section "1998 CD-ROM is assembled into the prefix and removed with it" 1998_cd_rom_is_assembled_into_the_prefix_and_removed_with_it

french_1998_discs_are_converted_to_english() {
fixture
PYTHONPATH="$REPO/lib:$REPO/tests" python3 - "$T" <<'PY'
import os, sys
from test_game_install import install_folder, play_folder
from test_game_convert import language_files
root = os.path.join(sys.argv[1], "discs")
install = os.path.join(root, "install")
install_folder(install)
open(os.path.join(install, "SETUP.EXE"), "wb").close()
language_files(install, "fr")
for number in (1, 2, 3):
    play_folder(os.path.join(root, "play%d" % number))
PY
check "converted assembly succeeds" logged "$T/out.log" bash "$REPO/7thdroid.sh" --assemble-1998 --yes --source "$T/discs" --game-dir "$T/game"
check "field data converted" test "$(cat "$T/game/data/field/flevel.lgp")" = field
check "disc archive converted" python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from manager import lgp; names={e.name for e in lgp.read(sys.argv[2])}; raise SystemExit(0 if {"disk1_a.tex", "e_over_a.tex"} <= names else 1)' "$REPO/lib" "$T/game/data/cd/disc_us.lgp"
check "condor models kept" python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from manager import lgp; names={e.name for e in lgp.read(sys.argv[2])}; raise SystemExit(0 if {"ehelp.tim", "fa.p"} <= names else 1)' "$REPO/lib" "$T/game/data/minigame/condor.lgp"
check "language files kept" test -f "$T/game/data/field/fflevel.lgp"
cleanup
}
section "French 1998 discs are converted to English" french_1998_discs_are_converted_to_english
