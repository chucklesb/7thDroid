# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# The app's own runs with its window, and small checks that need no install.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

install_and_play_as_the_app_runs_them_with_its_window() {
fixture
heroic_game
GAME_SRC="$T/Games/Heroic/FINAL FANTASY VII"
mkdir -p "$GAME_SRC/ff7/workingdir/data/field" "$GAME_SRC/ff7/workingdir/data/lang-ja/kernel" \
  "$GAME_SRC/ff7/resources/ff7_1.02"
touch "$GAME_SRC/ff7/workingdir/data/field/flevel.lgp"
printf 'stub' > "$GAME_SRC/ff7/resources/ff7_1.02/ff7_en"
printf 'stub' > "$GAME_SRC/ff7/resources/ff7_1.02/ff7_ja"
ARGS=(--install)
# warning: Continue; the Heroic copy
check "installer succeeds" windowed 7thdroid.sh yes 0
CD=$(own_prefix)
check "the warning comes first" bash -c "grep -m1 '^question' '$T/ui.log' | grep -F 'THIS SOFTWARE IS EXPERIMENTAL' | grep -qF 'ok: Continue'"
check "copies offered in a list" grep -q '^choose ' "$T/ui.log"
check "progress window shows the steps" grep -q "^progress-line Installing 7thDroid's files |" "$T/ui.log"
check "a step is not repeated in its own detail" bash -c "! grep -qE '^progress-line ([^|]+) \| \\1' '$T/ui.log'"
check "backslashes reach the window as they are" grep -qF 'to C:\7thDroid.' "$T/ui.log"
check "no 'close it to continue' note" bash -c "! grep -q 'close it to continue' '$T/ui.log'"
check "game copied into the prefix" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
ffnx_bundles
check "play: dry run builds the vanilla launch" bash -c "bash '$REPO/7thdroid.sh' --play --dry-run --yes > '$T/play.log' 2>&1"
check "play: no active mods means no mods loaded" grep -q 'No mods are enabled in the selected profile' "$T/play.log"
check "play: names the game folder once" test "$(grep -c 'Game folder:.*FINAL FANTASY VII' "$T/play.log")" -eq 1
check "play: would start FF7 in its prefix" grep -q 'droiddeck-proton-run.*--prefix' "$T/play.log"
check "play: dry run starts nothing" grep -q 'Dry run: FINAL FANTASY VII was not started' "$T/play.log"
check "every question before any work" bash -c "awk '/^progress-line Preparing the prefix/ { work = 1 } work && /^(question|choose|entry|paths) / { bad = 1 } /^done / { exit } END { exit bad || !work }' '$T/ui.log'"
check "FF7Exe is the copy, on C:" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' <(settings "$CD")
check "no Steam entry for a GOG copy" test ! -e "$STEAM_ROOT/userdata/12345/config/shortcuts.vdf"
check "says it is done" grep -qF 'done | text: 7thDroid is set up for FINAL FANTASY VII, GOG' "$T/ui.log"
WD="$CD/pfx/drive_c/FINAL FANTASY VII/ff7/workingdir"
ffnx_bundle_fixture FFNx-Steam
: > "$STUB_LOG"
check "play installs FFNx and starts the game" play
check "the launch is named as a launch" grep -q 'Launching the game' "$T/play.log"
check "the exit status is shown" grep -q 'The game has exited (status 0). Cleaning up…' "$T/play.log"
check "the end says finished" bash -c "tail -n 1 '$T/play.log' | grep -qx '    Finished\.'"
check "FFNx installed" test -f "$WD/FFNx_steam_api.dll"
check "the game started" grep -q $'^waitforexitandrun\t'"${CD##*/}"$'\tff7_en.exe' "$STUB_LOG"
check "Vulkan in place of Auto" grep -q '^renderer_backend = 5' "$WD/FFNx.toml"
check "the game starts message is not doubled" bash -c "! grep -q 'Starting FINAL FANTASY VII' '$T/play.log'"
# an active mod: Play with mods loads the loader, Play without mods does not
mkdir -p "$T/mod/direct" "$CD/pfx/drive_c/7thDroid/Resources"
echo x > "$T/mod/direct/a.tex"
printf '<ModInfo><ID>00000000-0000-0000-0000-000000000001</ID><Name>Test mod</Name><Version>1</Version></ModInfo>' > "$T/mod/mod.xml"
check "a mod is added" env PYTHONPATH="$REPO/lib" python3 -c '
import sys
from manager import install, workshop
install.Installer(workshop.Workshop(sys.argv[1]).load()).import_local(sys.argv[2])' "$CD" "$T/mod"
check "play with mods" play --dry-run
check "loads the mod" grep -q '1 mod(s) from the selected profile' "$T/play.log"
check "play without mods" play --vanilla --dry-run
check "starts without them" grep -q 'Starting without mods' "$T/play.log"
check "and loads no mod" bash -c "! grep -q 'mod(s) from the selected profile' '$T/play.log'"
ARGS=(--uninstall)
windowed 7thdroid.sh cancel cancel
check "declining keeps everything" test -f "$CD/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "the uninstall warning" grep -qF "WARNING: THIS WILL PERMANENTLY DELETE ANY FF7 SAVES IN 7THDROID'S PREFIX." "$T/ui.log"
before=$(other_prefixes)
check "uninstall, backing up first" windowed 7thdroid.sh yes yes yes
check "prefix removed" test ! -e "$CD"
check "launcher and state removed" test ! -e "$T/.local/share/7thdroid"
check "status says not installed after uninstall" test "$(status | field installed)" = False
check "downloads removed" test ! -e "$T/.cache/7thdroid"
check "game files kept" test -f "$T/Games/Heroic/FINAL FANTASY VII/FFVII.exe"
check "other prefixes untouched" test "$(other_prefixes)" = "$before"
check "DroidDeck's Proton choice for the prefix removed" bash -c "! grep -qs '${CD##*/}' '$T/.local/share/droiddeck-compat/games.json'"
cleanup
}
section "Install and play as the app runs them, with its window" install_and_play_as_the_app_runs_them_with_its_window

windows_quit_at_the_warning() {
fixture
heroic_game
ARGS=(--install)
windowed 7thdroid.sh cancel
check "Quit stops the installer" test $? -eq 130
check "no prefix made" test ! -e "$(own_prefix)"
cleanup
}
section "Windows: Quit at the warning" windows_quit_at_the_warning

no_window() {
fixture
heroic_game
check "refuses instead of taking defaults" bash -c "! bash '$REPO/7thdroid.sh' < /dev/null > '$T/out.log' 2>&1"
check "says why" grep -q "needs a display and GTK 3" "$T/out.log"
check "a task that needs an answer stops" bash -c "! bash '$REPO/7thdroid.sh' --install < /dev/null > '$T/out.log' 2>&1"
check "and says why" grep -q "no window to ask in" "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup
}
section "No window" no_window

sizes_in_sensible_units() {
check "KB, MB and GB" bash -c "source '$REPO/lib/common.sh' && [ \"\$(human_size 207)\" = '207 KB' ] && [ \"\$(human_size 4608)\" = '4.5 MB' ] && [ \"\$(human_size 122880)\" = '120 MB' ] && [ \"\$(human_size 3774874)\" = '3.6 GB' ]"
}
section "Sizes in sensible units" sizes_in_sensible_units

error_windows_name_the_log_once() {
fixture
export DROIDDECK_PROTON_RUN=$T/none
ARGS=(--install)
windowed 7thdroid.sh yes
check "installer stops" test $? -ne 0
check "the log is named once in the text" test "$(grep '^error' "$T/ui.log" | sed 's/ | log: [^|]*//' | grep -o 'install\.log' | wc -l)" -eq 1
check "the error page receives the log" grep -q '^error | log: .*/install\.log' "$T/ui.log"
check "the error window points to Save logs" bash -c "grep '^error' '$T/ui.log' | grep -q 'Save.*logs.*collects.*every.*log'"
cleanup
}
section "Error windows name the log once" error_windows_name_the_log_once
