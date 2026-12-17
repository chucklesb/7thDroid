# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# DroidDeck and DroidDeck-Proton: which build a prefix runs with, and what is missing or too old.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

droiddeck_proton_missing_installed_when_accepted() {
fixture no-proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
check "DroidDeck-Proton installed and registered" test -f "$STEAM_ROOT/compatibilitytools.d/DroidDeck-Proton-11-11.9/droiddeck-proton-wrap"
check "7th Heaven's files installed" test -f "$(own_prefix)/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
check "DroidDeck made it the default, so no per-game pin" test ! -e "$T/.local/share/droiddeck-compat/games.json"
cleanup
}
section "DroidDeck-Proton missing: installed when accepted" droiddeck_proton_missing_installed_when_accepted

droiddeck_proton_missing_install_fails() {
fixture no-proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
export STUB_PROTON_EXTRA_FAIL=1
check "stops" bash -c "! bash '$REPO/7thdroid.sh' --install --yes >'$T/out.log' 2>&1"
check "explains how to install it" grep -q 'droiddeck-proton-extra .* droiddeck' "$T/out.log"
check "no prefix made" test ! -e "$(own_prefix)"
cleanup
}
section "DroidDeck-Proton missing: install fails" droiddeck_proton_missing_install_fails

two_droiddeck_proton_builds_of_one_version_the_arm64_one_win() {
fixture
x86_64_proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
check "the newest build search skips x86-64" test "$(python3 "$REPO/lib/proton_tool.py" find "$DD_BIN" "$STEAM_ROOT" | cut -f2)" = "DroidDeck-Proton-11-11.9"
check "the prefix uses the ARM64 build" test "$(proton_for "${CD##*/}")" = "DroidDeck-Proton-11-11.9"
check "the log names the ARM64 build" grep -q "Using DroidDeck-Proton-11-11.9$" "$T/.local/state/7thdroid/install.log"
cleanup
}
section "Two DroidDeck-Proton builds of one version: the ARM64 one wins" two_droiddeck_proton_builds_of_one_version_the_arm64_one_win

only_the_x86_64_droiddeck_proton_the_arm64_one_is_installed() {
fixture no-proton
x86_64_proton
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
check "says why the ARM64 build is needed" grep -q "Only the x86-64 DroidDeck-Proton is installed" "$T/out.log"
check "the ARM64 build was installed" test -d "$STEAM_ROOT/compatibilitytools.d/DroidDeck-Proton-11-11.9"
check "DroidDeck registered it" test -f "$STEAM_ROOT/compatibilitytools.d/DroidDeck-Proton-11-11.9/droiddeck-proton-wrap"
check "the prefix uses it" test "$(proton_for "${CD##*/}")" = "DroidDeck-Proton-11-11.9"
cleanup
}
section "Only the x86-64 DroidDeck-Proton: the ARM64 one is installed" only_the_x86_64_droiddeck_proton_the_arm64_one_is_installed

play_moves_a_prefix_pinned_to_the_x86_64_build_to_the_arm64() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix) ID=${CD##*/}
x86_64_proton
python3 "$REPO/lib/proton_tool.py" request "$DD_BIN" "$ID" "DroidDeck-Proton-11-11.9 x86-64" \
  && python3 "$DD_BIN/steam-compatibility" "$STEAM_ROOT" > /dev/null
check "the prefix starts on the x86-64 build" test "$(proton_for "$ID")" = "DroidDeck-Proton-11-11.9 x86-64"
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
touch "$GAME/AF3DN.P" "$GAME/FFNx_steam_api.dll"
printf 'renderer_backend = 0\nenable_steam_achievements = false\n' > "$GAME/FFNx.toml"
check "play succeeds" play
check "the log says it switched" grep -q "switching it to DroidDeck-Proton-11-11.9" "$T/.local/state/7thdroid/launch.log"
check "the prefix now uses the ARM64 build" test "$(proton_for "$ID")" = "DroidDeck-Proton-11-11.9"
check "the request names the ARM64 build" test "$(pinned_dir "$ID")" = "DroidDeck-Proton-11-11.9"
check "the game started" grep -q $'^waitforexitandrun\t'"$ID"$'\tff7_en.exe' "$STUB_LOG"
cleanup
}
section "Play moves a prefix pinned to the x86-64 build to the ARM64 one" play_moves_a_prefix_pinned_to_the_x86_64_build_to_the_arm64

valve_proton_kept_as_the_user_s_default_only_7thdroid_s_pref() {
fixture
python3 "$REPO/tests/stubs/fake_proton.py" prefer-valve "$T"
check "installer succeeds" installer --source "$REPO/tests/fixtures/game"
ID=$(basename "$(own_prefix)")
check "games.json asks for DroidDeck-Proton for the prefix" python3 -c '
import json, sys
games = json.load(open(sys.argv[1]))["games"]
assert games == {sys.argv[2]: {"valve": False, "dir": "DroidDeck-Proton-11-11.9"}}, games' \
  "$T/.local/share/droiddeck-compat/games.json" "$ID"
check "CompatToolMapping for the prefix" bash -c "grep -A2 '\"$ID\"' '$STEAM_ROOT/config/config.vdf' | grep -q DroidDeck-Proton-11-11.9"
check "user's default still Valve Proton" bash -c "grep -A2 '\"0\"' '$STEAM_ROOT/config/config.vdf' | grep -q droiddeck-proton-arm64"
cleanup
}
section "Valve Proton kept as the user's default: only 7thDroid's prefix is pinned" valve_proton_kept_as_the_user_s_default_only_7thdroid_s_pref

re_run_after_an_older_7thdroid_installed_into_steam_s_ff7_pr() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
mkdir -p "$T/.local/share/7thdroid"
printf 'COMPATDATA=%q\n' "$STEAM_ROOT/steamapps/compatdata/39140" > "$T/.local/share/7thdroid/install.env"
before=$(other_prefixes)
check "installer succeeds" installer
check "says the old prefix is left alone" grep -qF "older 7thDroid installed into $STEAM_ROOT/steamapps/compatdata/39140" "$T/out.log"
check "old prefix untouched" test "$(other_prefixes)" = "$before"
cleanup
}
section "Re-run after an older 7thDroid installed into Steam's FF7 prefix" re_run_after_an_older_7thdroid_installed_into_steam_s_ff7_pr

droiddeck_older_than_0_6_9_asks_for_an_update() {
fixture
mkdir -p "$T/ddbin"
cp "$DD_BIN"/* "$T/ddbin/" 2>/dev/null
sed -i 's/^def build_key(/def _old_build_key(/' "$T/ddbin/steam-compatibility"
export DROIDDECK_BIN=$T/ddbin DROIDDECK_PROTON_EXTRA=$T/must-not-run
check "stops" bash -c "! bash '$REPO/7thdroid.sh' --install --yes >'$T/out.log' 2>&1"
check "asks for DroidDeck 0.6.9 or newer" grep -q "needs DroidDeck 0.6.9 or newer" "$T/out.log"
check "the missing piece is in the log" grep -q "steam-compatibility: build_key" "$T/.local/state/7thdroid/install.log"
check "nothing downloaded or made" test ! -e "$(own_prefix)"
cleanup
}
section "DroidDeck older than 0.6.9: asks for an update" droiddeck_older_than_0_6_9_asks_for_an_update

missing_droiddeck() {
fixture
export DROIDDECK_PROTON_RUN=$T/none
check "names what is missing" bash -c "! bash '$REPO/7thdroid.sh' --install --yes >'$T/out.log' 2>&1 && grep -q 'droiddeck-proton-run' '$T/out.log'"
cleanup
}
section "Missing DroidDeck" missing_droiddeck

the_wait_for_the_prefix_settles_only_after_this_run_started() {
# idle_wait WINE_STARTED -> the sleeps of one wait_prefix_idle on an idle prefix
idle_wait() {
  # shellcheck disable=SC2016 # $1 and $2 are for the inner bash
  bash -c 'source "$1/lib/droiddeck.sh"
    sleep() { echo "sleep $1"; }
    prefix_busy() { return 1; }
    DRY_RUN=0
    [ -z "$2" ] || WINE_STARTED=$2
    wait_prefix_idle /nowhere' - "$REPO" "$1"
}
check "no Wine started: no wait" test -z "$(idle_wait 0)"
check "a task that never runs Wine: no wait" test -z "$(idle_wait '')"
check "Wine started: a moment for wineserver to appear" test "$(idle_wait 1)" = "sleep 2"
}
section "The wait for the prefix settles only after this run started Wine" the_wait_for_the_prefix_settles_only_after_this_run_started
