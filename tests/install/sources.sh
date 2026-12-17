# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# Finding FF7 and installing it: each store and release, and what the installer takes as a source.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

steam_2026_release_in_a_second_library() {
fixture
mkdir -p "$T/sd"
printf '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' "$STEAM_ROOT" "$T/sd" > "$STEAM_ROOT/steamapps/libraryfolders.vdf"
steam_game "$T/sd" 3837340 "FINAL FANTASY VII" FFVII.exe
before=$(other_prefixes)
check "status says not installed yet" test "$(status | field installed)" = False
check "status succeeds without an install" test "$(status | field version)" = "$(cat "$REPO/VERSION")"
check "installer succeeds" installer
CD=$(own_prefix)
check "status says installed" test "$(status | field installed)" = True
check "status names the prefix" test "$(status | field compatdata)" = "$CD"
check "status names the game release" test "$(status | field ff7_version)" = SteamReRelease
check "status says it is not under Steam" test "$(status | field steam)" = False
check "status says when it is" test "$(SteamGameId=1 status | field steam)" = True
check "Steam's FF7 prefix untouched" test "$(other_prefixes)" = "$before"
check "7th Heaven's installer did not run" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
check "7th Heaven's settings written" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "controls presets copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "language files copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Languages/7H_GameDriver_UI.de.xml"
check "no Square Enix 1998 patch" test ! -e "$CD/pfx/drive_c/7thDroid/Resources/FF7_1.02_Eng_Patch"
check "nothing ran in another prefix" bash -c "! cut -f2 '$STUB_LOG' | grep -vqx '${CD##*/}'"
check "installers ran with full x87 precision" bash -c "! cut -f4 '$STUB_LOG' | grep -vqx 0"
# Pinned, or already DroidDeck's default (newer DroidDecks make it so); the Valve-default case tests the pin.
check "the prefix runs with DroidDeck-Proton" grep -q "Prefix ${CD##*/} runs with DroidDeck-Proton" "$T/.local/state/7thdroid/install.log"
check "no AppWrapper files" bash -c "ls '$CD/pfx/drive_c/7thDroid' | grep -qE 'App(Wrapper|Proxy|Loader)|nethost|SharpCompress' && exit 1 || exit 0"
check "no .NET runtime" test ! -e "$CD/pfx/drive_c/Program Files (x86)/dotnet"
check "no .NET runtime step" bash -c "! grep -q 'Runtime' '$T/.local/state/7thdroid/install.log'"
check "no Avalon.Graphics in user.reg" bash -c "! grep -q Avalon.Graphics '$CD/pfx/user.reg'"
check "dinput override in user.reg" grep -q '"dinput"="native,builtin"' "$CD/pfx/user.reg"
check "FF7Exe is the copy in the prefix" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$CD")
check "game copied into the prefix" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
check "the original game folder was not changed" test "$(ls -A "$T/sd/steamapps/common/FINAL FANTASY VII")" = FFVII.exe
check "version SteamReRelease" grep -q '<FF7InstalledVersion>SteamReRelease</FF7InstalledVersion>' <(settings "$CD")
check "timeout.exe" test -f "$CD/pfx/drive_c/windows/system32/timeout.exe"
APP=$T/.local/share/7thdroid/7thDroid.sh
check "no Start Menu shortcuts to 7th Heaven" test ! -e "$CD/pfx/drive_c/users/steamuser/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/7th Heaven"
check "7th Heaven's own programs are removed" test ! -e "$CD/pfx/drive_c/7thDroid/7th Heaven.exe" -a ! -e "$CD/pfx/drive_c/7thDroid/7th Heaven.dll" -a ! -e "$CD/pfx/drive_c/7thDroid/TurBoLog.exe" -a -d "$CD/pfx/drive_c/7thDroid/Resources"
check "Steam launcher written" test -x "$APP"
check "it opens the 7thDroid that installed it" test "$(cat "$T/.local/share/7thdroid/steam-target")" = "$REPO"
check "no copy of 7thDroid is made" test ! -e "$T/.local/share/7thdroid/7thdroid"
check "no 7th Heaven launchers" test ! -e "$T/.local/share/7thdroid/7th Heaven.sh" -a ! -e "$T/.local/share/7thdroid/7th Heaven.play.sh"
check "one Steam entry, for 7thDroid" test "$(shortcuts)" = "$(printf '7thDroid\t%s' "$APP")"
# A second run refreshes the bundled files without asking about 7th Heaven's installer. Settings that
# name Steam's own folder must not lead it there: that folder keeps what is in it, and FF7Exe goes back
# to the copy in the prefix.
GAME="$T/sd/steamapps/common/FINAL FANTASY VII"
touch "$GAME/dinput.dll"
python3 - "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml" "$GAME/FFVII.exe" <<'PY'
import re, sys
path, exe = sys.argv[1:]
text = open(path, encoding="utf-8-sig").read()
win = "Z:" + exe.replace("/", "\\")
text = re.sub(r"<FF7Exe>.*?</FF7Exe>", lambda m: "<FF7Exe>%s</FF7Exe>" % win, text, count=1)
open(path, "w", encoding="utf-8").write(text)
PY
check "the settings name Steam's folder" bash -c "grep -q '<FF7Exe>Z:' '$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml'"
check "second run succeeds" installer
check "Steam's folder is left as it was" test "$(ls -A "$GAME")" = "$(printf 'FFVII.exe\ndinput.dll')"
check "FF7Exe is the copy in the prefix again" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$CD")
check "no 7th Heaven installer on the second run either" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
check "the controls presets are still there" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
cleanup
}
section "Steam 2026 release in a second library" steam_2026_release_in_a_second_library

a_fresh_install_and_a_play_dry_run_need_no_net_and_no_appwra() {
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "installer succeeds" bash -c "bash '$REPO/7thdroid.sh' --install --yes > '$T/out.log' 2>&1"
CD=$(own_prefix)
check "status says installed" test "$(status | field installed)" = True
check "settings written" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "controls presets copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "language files copied" test -f "$CD/pfx/drive_c/7thDroid/Resources/Languages/7H_GameDriver_UI.de.xml"
check "no AppWrapper files" bash -c "ls '$CD/pfx/drive_c/7thDroid' | grep -qE 'App(Wrapper|Proxy|Loader)|nethost|SharpCompress' && exit 1 || exit 0"
check "no .NET runtime" test ! -e "$CD/pfx/drive_c/Program Files (x86)/dotnet"
check "no .NET runtime step" bash -c "! grep -q 'Runtime' '$T/out.log'"
check "the prefix was still made" test -f "$CD/pfx/user.reg"
check "dinput override in user.reg" grep -q '"dinput"="native,builtin"' "$CD/pfx/user.reg"
check "no .NET registry keys" bash -c "! grep -qi dotnet '$CD/pfx/system.reg'"
RE="$CD/pfx/drive_c/FINAL FANTASY VII/ff7"
mkdir -p "$RE/workingdir/data/field" "$RE/resources/ff7_1.02"
touch "$RE/workingdir/data/field/flevel.lgp"
printf 'stub' > "$RE/resources/ff7_1.02/ff7_en"
printf 'stub' > "$RE/resources/ff7_1.02/ff7_ja"
ffnx_bundles
check "play: the dry run sets the dinput override" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes > '$T/play.log' 2>&1 && grep -q 'WINEDLLOVERRIDES=dinput=n.,b' '$T/play.log'"
check "play: and no .NET location" bash -c "! grep -q DOTNET_ROOT '$T/play.log'"
cleanup
}
section "A fresh install and a Play dry run need no .NET and no AppWrapper" a_fresh_install_and_a_play_dry_run_need_no_net_and_no_appwra

steam_2013_release() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
before=$(other_prefixes)
check "installer succeeds" installer
CD=$(own_prefix)
check "Steam's FF7 prefix untouched" test "$(other_prefixes)" = "$before"
check "C: path to the copy of ff7_en.exe" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7_en.exe</FF7Exe>' <(settings "$CD")
check "version Steam" grep -q '<FF7InstalledVersion>Steam</FF7InstalledVersion>' <(settings "$CD")
ffnx_bundles
check "play dry run" play --dry-run
check "play reports app 39140" grep -qF 'SteamAppId=39140' "$T/play.log"
check "user slot" test -d "$CD/pfx/drive_c/users/steamuser/Documents/Square Enix/FINAL FANTASY VII Steam/user_12345678"
cleanup
}
section "Steam 2013 release" steam_2013_release

steam_2013_release_copied_into_the_prefix() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
COPY="$CD/pfx/drive_c/FINAL FANTASY VII"
check "game copied into the prefix" test -f "$COPY/ff7_en.exe"
check "FF7Exe is the copy, on C:" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\ff7_en.exe</FF7Exe>' <(settings "$CD")
check "still the Steam release" grep -q '<FF7InstalledVersion>Steam</FF7InstalledVersion>' <(settings "$CD")
ffnx_bundles
check "play still reports app 39140" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes 2>&1 | grep -qF 'SteamAppId=39140'"
check "the copy is in the saved state" grep -qx 'GAME_COPY=1' "$T/.local/share/7thdroid/install.env"
check "original game folder unchanged" test "$(ls -A "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII")" = ff7_en.exe
touch "$COPY/modded"
check "a re-run reuses the copy" bash -c "bash '$REPO/7thdroid.sh' --install --yes >/dev/null 2>&1 && test -f '$COPY/modded' && grep -qF 'C:\\FINAL FANTASY VII' '$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml'"
cleanup
}
section "Steam 2013 release copied into the prefix" steam_2013_release_copied_into_the_prefix

gog_through_heroic_flatpak() {
fixture
mkdir -p "$T/Games/Heroic/FINAL FANTASY VII" "$T/.var/app/com.heroicgameslauncher.hgl/config/heroic/gog_store"
touch "$T/Games/Heroic/FINAL FANTASY VII/FFVII.exe"
printf '{"installed":[{"appName":"1698970154","install_path":"%s","platform":"windows"}]}' "$T/Games/Heroic/FINAL FANTASY VII" \
  > "$T/.var/app/com.heroicgameslauncher.hgl/config/heroic/gog_store/installed.json"
rerelease_files "$T/Games/Heroic/FINAL FANTASY VII"
GOG_TREE=$(cd "$T/Games/Heroic/FINAL FANTASY VII" && find . -type f -exec md5sum {} + | sort | md5sum)
check "installer succeeds" installer
check "the original GOG folder is unchanged" test "$(cd "$T/Games/Heroic/FINAL FANTASY VII" && find . -type f -exec md5sum {} + | sort | md5sum)" = "$GOG_TREE"
check "detected as Heroic Flatpak" grep -q "GOG via Heroic (Flatpak)" "$T/out.log"
ID=$(python3 "$REPO/lib/steam_shortcut.py" appid "$T/.local/share/7thdroid/7th Heaven.sh" "7th Heaven")
check "dedicated prefix named after the shortcut id" test -f "$STEAM_ROOT/steamapps/compatdata/$ID/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "version GOG" grep -q '<FF7InstalledVersion>GOG</FF7InstalledVersion>' <(settings "$STEAM_ROOT/steamapps/compatdata/$ID")
ffnx_bundles
check "play dry run" play --dry-run
check "no Steam app id for GOG" bash -c "! grep -q SteamAppId '$T/play.log'"
check "drive label" test "$(cat "$STEAM_ROOT/steamapps/compatdata/$ID/pfx/drive_c/.windows-label")" = FF7DISC1
cleanup
}
section "GOG through Heroic (Flatpak)" gog_through_heroic_flatpak

gog_through_lutris_and_through_the_droiddeck_app() {
fixture
mkdir -p "$T/Games/final-fantasy-vii/drive_c/GOG Games/FF7" "$T/.local/share/lutris" "$T/Games/Stores/GOG/FINAL FANTASY VII"
touch "$T/Games/final-fantasy-vii/drive_c/GOG Games/FF7/FFVII.exe" "$T/Games/Stores/GOG/FINAL FANTASY VII/FFVII.exe"
python3 -c "
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute('CREATE TABLE games (id INTEGER, slug TEXT, directory TEXT, installed INTEGER, service TEXT, service_id TEXT)')
con.execute('INSERT INTO games VALUES (1, ?, ?, 1, ?, ?)', ('final-fantasy-vii', sys.argv[2], 'gog', '1698970154'))
con.commit()" "$T/.local/share/lutris/pga.db" "$T/Games/final-fantasy-vii"
printf '{"version":1,"store":"gog","id":"1698970154","title":"FINAL FANTASY VII","exe":"FFVII.exe"}' > "$T/Games/Stores/GOG/FINAL FANTASY VII/.droiddeck-store.json"
check "installer succeeds" installer
check "DroidDeck store found" grep -q "GOG via the DroidDeck app" "$T/out.log"
check "Lutris found, game folder inside its prefix" grep -qF "GOG via Lutris (native/AppImage) - $T/Games/final-fantasy-vii/drive_c/GOG Games/FF7" "$T/out.log"
cleanup
}
section "GOG through Lutris and through the DroidDeck app" gog_through_lutris_and_through_the_droiddeck_app

gog_installer_run_because_innoextract_is_missing() {
fixture
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "GOG installer ran with full x87 precision" grep -q $'\tsetup_final_fantasy_vii_2.0_(gog).exe\t0\t' "$STUB_LOG"
check "game installed where asked" test -f "$T/Games/FF7/FFVII.exe"
cleanup
}
section "GOG installer, run because innoextract is missing" gog_installer_run_because_innoextract_is_missing

gog_installer_unpacked_with_innoextract() {
fixture
export DROIDDECK_INNOEXTRACT=$REPO/tests/stubs/innoextract
mkdir -p "$T/Download" "$T/Games/FF7"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
touch "$T/Games/FF7/webcache.zip"   # left by an earlier, failed unpack
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "the GOG installer was not run" bash -c "! grep -q setup_final_fantasy '$STUB_LOG'"
check "game at the top of the folder" test -f "$T/Games/FF7/FFVII.exe" -a -f "$T/Games/FF7/data/movies.lgp"
check "GOG support files merged in" test -f "$T/Games/FF7/goggame-1698970154.ico" -a -f "$T/Games/FF7/webcache.zip"
check "no app/ or tmp/ folder" test ! -e "$T/Games/FF7/app" -a ! -e "$T/Games/FF7/tmp"
check "no staging folder left" bash -c "! compgen -G '$T/Games/FF7.*'"
check "FF7Exe is the unpacked copy in the prefix" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$(own_prefix)")
cleanup
}
section "GOG installer unpacked with innoextract" gog_installer_unpacked_with_innoextract

gog_installer_unpacked_with_the_game_under_app() {
fixture
export DROIDDECK_INNOEXTRACT=$REPO/tests/stubs/innoextract STUB_INNO_LAYOUT=app
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "game moved out of app/" test -f "$T/Games/FF7/FFVII.exe" -a -f "$T/Games/FF7/goggame-1698970154.ico"
check "no tmp/ folder" test ! -e "$T/Games/FF7/tmp"
cleanup
}
section "GOG installer unpacked with the game under app/" gog_installer_unpacked_with_the_game_under_app

gog_installer_whose_unpacked_files_have_no_game() {
fixture
export DROIDDECK_INNOEXTRACT=$REPO/tests/stubs/innoextract STUB_INNO_LAYOUT=empty
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
check "installer succeeds" installer --source "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" --game-dir "$T/Games/FF7"
check "the GOG installer was run instead" grep -q $'\tsetup_final_fantasy_vii_2.0_(gog).exe\t0\t' "$STUB_LOG"
check "the unpacked files are listed in the log" grep -q "goggame-1698970154.ico" "$T/.local/state/7thdroid/install.log"
cleanup
}
section "GOG installer whose unpacked files have no game" gog_installer_whose_unpacked_files_have_no_game

windows_picking_a_gog_installer() {
fixture
mkdir -p "$T/Download"
echo stub > "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe"
ARGS=(--install)
check "installer succeeds" windowed 7thdroid.sh yes 1 "$T/Download/setup_final_fantasy_vii_2.0_(gog).exe" "$T/Games/FF7"
check "file picker filtered to installers" grep -q '^paths .*filter: GOG installer' "$T/ui.log"
check "game installed where chosen" test -f "$T/Games/FF7/FFVII.exe"
check "and copied into the prefix" test -f "$(own_prefix)/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
cleanup
}
section "Windows: picking a GOG installer" windows_picking_a_gog_installer

a_folder_given_on_the_command_line() {
fixture
mkdir -p "$T/My FF7"
touch "$T/My FF7/FFVII.exe" "$T/My FF7/goggame-1698970154.info"
check "installer succeeds" installer --source "$T/My FF7"
check "uses the folder" grep -qF "Game: $T/My FF7/FFVII.exe" "$T/out.log"
cleanup
}
section "A folder given on the command line" a_folder_given_on_the_command_line
