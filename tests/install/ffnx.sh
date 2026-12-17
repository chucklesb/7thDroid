# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# FFNx: installed with the app, updated when old or not the bundled build, from the bundle with no network.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

an_install_brings_ffnx_with_it() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
ffnx_bundle_fixture FFNx-Steam
before=$(find "$STEAM_ROOT/steamapps" -type f -exec md5sum {} + | sort | md5sum)
check "a dry run succeeds" installer --dry-run
check "it says FFNx would be installed" grep -q 'Would install FFNx' "$T/out.log"
check "and does not warn about settings.xml" bash -c "! grep -q 'settings.xml is missing' '$T/out.log'"
check "and changes nothing" test "$(find "$STEAM_ROOT/steamapps" -type f -exec md5sum {} + | sort | md5sum)" = "$before"
check "a fresh install succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
check "FFNx is in the game folder" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "status calls it current" test "$(status | field ffnx_state)" = current
check "the original game folder has no FFNx" test "$(ls -A "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII")" = ff7_en.exe
cleanup
}
section "An install brings FFNx with it" an_install_brings_ffnx_with_it

an_install_without_a_bundled_ffnx_still_succeeds() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "the install succeeds" installer
check "it says FFNx is left to do" grep -q 'FFNx could not be installed or updated now. Play tries again.' "$T/out.log"
check "status says installed" test "$(status | field installed)" = True
check "status says there is no FFNx yet" test "$(status | field ffnx_state)" = none
cleanup
}
section "An install without a bundled FFNx still succeeds" an_install_without_a_bundled_ffnx_still_succeeds

an_ffnx_too_old_for_7th_heaven_4_6_is_updated() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
check "no FFNx yet: nothing to update" bash -c "! grep -q 'Updating FFNx' '$T/out.log'"
old_ffnx "$GAME"
check "Update or repair succeeds" installer
check "says why it updates FFNx" grep -q 'is too old (FFNx 1.25 or newer is needed)' "$T/out.log"
check "no download progress bar in the log" bash -c "! grep -qE '#=#|###' '$T/.local/state/7thdroid/install.log'"
check "FFNx_steam_api.dll installed" test -f "$GAME/FFNx_steam_api.dll"
check "the driver replaced" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "subfolders unpacked" test -f "$GAME/shaders/a.bin"
check "FFNx's own FFNx.toml installed" grep -q '^bundle_key = true' "$GAME/FFNx.toml"
check "nothing of the old FFNx.toml carried over" bash -c "! grep -q '^renderer_backend = 5' '$GAME/FFNx.toml'"
check "its copy kept as the template" cmp -s "$GAME/FFNx.toml" "$GAME/FFNx.toml.7thdroid-default"
check "no copy of the old FFNx.toml" test ! -e "$GAME/FFNx.toml.7thdroid-bak"
check "a current FFNx is left alone" bash -c "bash '$REPO/7thdroid.sh' --install --yes > '$T/out.log' 2>&1 && ! grep -q 'Updating FFNx' '$T/out.log'"
old_ffnx "$GAME"
: > "$STUB_LOG"
check "play with an old FFNx" play
check "FFNx updated before the game" test -f "$GAME/FFNx_steam_api.dll"
check "then the game started" grep -q $'^waitforexitandrun\t.*\tff7_en.exe' "$STUB_LOG"
old_ffnx "$GAME"
rm -rf "$SEVENTHDROID_FFNX_DIR"
: > "$STUB_LOG"
ARGS=(--play)
windowed 7thdroid.sh
check "play stops when FFNx can't be updated and there is no bundle" test $? -ne 0
check "says why" grep -qF 'FFNx could not be installed or updated' "$T/ui.log"
check "the game is not started" bash -c "! grep -q $'^waitforexitandrun' '$STUB_LOG'"
cleanup
}
section "An FFNx too old for 7th Heaven 4.6 is updated" an_ffnx_too_old_for_7th_heaven_4_6_is_updated

ffnx_installs_from_the_bundled_copy_with_the_network_off() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
ffnx_bundle_fixture FFNx-Steam
check "install-ffnx succeeds offline" bash -c "bash '$REPO/7thdroid.sh' --install-ffnx --yes > '$T/out.log' 2>&1"
check "says the bundled copy was used" grep -q 'Using the bundled FFNx 1.25.2' "$T/out.log"
check "the bundle's driver is installed" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "the bundle's API is installed" grep -qx 'bundled api' "$GAME/FFNx_steam_api.dll"
check "the bundle's subfolders are unpacked" test -f "$GAME/shaders/a.bin"
check "the bundle's PDB is skipped" test ! -e "$GAME/FFNx.pdb"
check "status reports the bundled tag and a current FFNx" bash -c "bash '$REPO/7thdroid.sh' --status | python3 -c 'import json, sys; d = json.load(sys.stdin); assert d[\"ffnx_bundle_tag\"] == \"1.25.2\", d; assert d[\"ffnx_state\"] == \"current\", d; assert d[\"ffnx_installed\"], d'"
echo "An FFNx that is not the bundled build is replaced"
other_ffnx() { printf 'upstream steam driver\n' > "$GAME/AF3DN.P"; }
other_ffnx
check "status calls it stale" bash -c "bash '$REPO/7thdroid.sh' --status | python3 -c 'import json, sys; d = json.load(sys.stdin); assert d[\"ffnx_state\"] == \"stale\", d'"
check "Update or repair replaces it" installer
check "says it is updating to the bundled version" grep -q 'Updating FFNx to the bundled version' "$T/out.log"
check "the bundled driver is back" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "the same build is left alone" bash -c "bash '$REPO/7thdroid.sh' --install --yes > '$T/out.log' 2>&1 && ! grep -q 'Updating FFNx' '$T/out.log'"
other_ffnx
: > "$STUB_LOG"
check "play replaces it before the game" play
check "the bundled driver is back after play" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "then the game started" grep -q $'^waitforexitandrun\t.*\tff7_en.exe' "$STUB_LOG"
rm -rf "$SEVENTHDROID_FFNX_DIR"
other_ffnx
check "without a bundle an installed FFNx is never stale" bash -c "bash '$REPO/7thdroid.sh' --status | python3 -c 'import json, sys; d = json.load(sys.stdin); assert d[\"ffnx_state\"] == \"current\", d'"
cleanup
}
section "FFNx installs from the bundled copy with the network off" ffnx_installs_from_the_bundled_copy_with_the_network_off

play_repairs_an_old_ffnx_from_the_bundle_with_the_network_of() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
old_ffnx "$GAME"
ffnx_bundle_fixture FFNx-Steam
check "play with an old FFNx uses the bundle" play
check "the bundled driver replaced the old one" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
check "the bundle's FFNx.toml is what play generated from" grep -q '^bundle_key = true' "$GAME/FFNx.toml"
cleanup
}
section "Play repairs an old FFNx from the bundle with the network off" play_repairs_an_old_ffnx_from_the_bundle_with_the_network_of
