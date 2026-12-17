# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# Backups, restores, uninstalling after a failed backup, and saving logs.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

backup_and_restore_2026_release_copied_into_the_prefix_with() {
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
mkdir -p "$STEAM_ROOT/steamapps/common/FINAL FANTASY VII/ff7/workingdir"
check "installer succeeds" installer
CD=$(own_prefix)
WD="$CD/pfx/drive_c/FINAL FANTASY VII/ff7/workingdir"
WS="$CD/pfx/drive_c/7thDroid/7thWorkshop"
MODS="$CD/pfx/drive_c/7thDroid/mods"
mkdir -p "$WD/save" "$WS/profiles" "$MODS/Mod A" "$MODS/temp"
echo slot1 > "$WD/save/save00.ff7"
printf 'renderer_backend = 5\n' > "$WD/FFNx.toml"
echo '<Profile/>' > "$WS/profiles/Favourite.xml"
echo '<Library>A</Library>' > "$WS/library.xml"
echo mod > "$MODS/Mod A/mod.xml"
echo junk > "$MODS/temp/junk"
mkdir -p "$CD/pfx/drive_c/7thDroid/Resources/Controls"
echo bindings > "$CD/pfx/drive_c/7thDroid/Resources/Controls/Custom.cfg"
printf '{"show_fps": true}' > "$T/.local/share/7thdroid/prefs.json"
sed -i 's#<AppLanguage>en</AppLanguage>#<AppLanguage>de</AppLanguage>#' "$WS/settings.xml"
check "--backup with mods" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --mods > '$T/out.log' 2>&1"
B=$(backups | tail -n1)
check "one backup in the backup folder" test "$(backups | wc -l)" -eq 1
NAMES=$(tar_names "$B")
check "the backup has saves, settings, profiles and mods" has_entries manifest.env workshop/settings.xml workshop/library.xml \
  workshop/profiles/Favourite.xml saves/save00.ff7 "mods/Mod A/mod.xml"
check "FFNx.toml is not in it: it is written again at each launch" lacks_prefix "game/FFNx.toml" "$NAMES"
check "and 7thDroid's settings and controls presets" has_entries prefs.json controls/Custom.cfg
check "7th Heaven's temp folder left out" lacks_prefix "mods/temp" "$NAMES"
check "the manifest names the release" bash -c "python3 '$REPO/lib/backup.py' manifest '$B' | grep -qx 'FF7_VERSION=SteamReRelease'"
ARGS=(--uninstall)
# back up first: yes; include the mods: yes; remove: yes
check "uninstall, backing up first" windowed 7thdroid.sh yes yes yes
check "the backup and mods questions come first" bash -c "grep '^question' '$T/ui.log' | head -n 2 | tail -n 1 | grep -q 'Include.*your.*mods'"
check "the backup step says what it does" grep -q '^progress-line Collecting the files |' "$T/ui.log"
check "the backup step is not the page heading" bash -c "! grep -q '^progress-line Backing up |' '$T/ui.log'"
check "the uninstall step says what it does" grep -q '^progress-line Preparing to uninstall |' "$T/ui.log"
check "the uninstall step is not the page heading" bash -c "! grep -q '^progress-line Uninstalling |' '$T/ui.log'"
check "a second backup" test "$(backups | wc -l)" -eq 2
check "the done text names it" grep -q "Your.*backup.*is.*$T/backups/7thDroid-" "$T/ui.log"
check "prefix removed" test ! -e "$CD"
check "backups kept" test -f "$B"
ARGS=(--install)
# warning: Continue; the Steam copy; restore: the older backup (the list is newest first after "Don't restore")
check "reinstall with a restore" windowed 7thdroid.sh yes 0 2
check "the restore was offered" grep -qF "Don't restore" "$T/ui.log"
check "the restore step says what it does" grep -q '^progress-line Unpacking the backup |' "$T/ui.log"
check "the restore step is not the page heading" bash -c "! grep -q '^progress-line Restoring a backup |' '$T/ui.log'"
check "the done window names the release as people do" grep -q 'set.*up.*for.*FINAL.*FANTASY.*VII.*Steam.*2026.*release' "$T/ui.log"
check "and never by 7th Heaven's internal name" bash -c "! grep -q SteamReRelease '$T/ui.log'"
check "saves restored into workingdir" grep -qx slot1 "$WD/save/save00.ff7"
check "profiles restored" test -f "$WS/profiles/Favourite.xml"
check "7th Heaven settings restored" grep -q '<AppLanguage>de</AppLanguage>' "$WS/settings.xml"
check "FF7Exe still this install's" grep -qF '<FF7Exe>C:\FINAL FANTASY VII\FFVII.exe</FF7Exe>' "$WS/settings.xml"
check "mods restored" grep -qx mod "$MODS/Mod A/mod.xml"
check "7thDroid's settings restored" grep -qF '"show_fps": true' "$T/.local/share/7thdroid/prefs.json"
check "controls presets restored" grep -qx bindings "$CD/pfx/drive_c/7thDroid/Resources/Controls/Custom.cfg"
check "the mod list restored" grep -qF '<Library>A</Library>' "$WS/library.xml"
check "FFNx.toml does not come back with a restore" test ! -e "$WD/FFNx.toml" -a ! -e "$WD/FFNx.toml.7thdroid-restore"
printf 'renderer_backend = 0\nshow_fps = false\nnew_key = 1\n' > "$WD/FFNx.toml.7thdroid-default"
touch "$WD/AF3DN.P" "$WD/FFNx_steam_api.dll"
printf 'stub' > "$WD/ff7_en.exe"
printf 'stub' > "$WD/ff7_ja.exe"
mkdir -p "$WD/data/field"
touch "$WD/data/field/flevel.lgp"
check "play" play
check "FFNx.toml written from the default and the restored settings" grep -qx 'renderer_backend = 5' "$WD/FFNx.toml"
check "the restored 7thDroid settings in it" grep -qx 'show_fps = true' "$WD/FFNx.toml"
check "FFNx's own options kept" grep -qx 'new_key = 1' "$WD/FFNx.toml"
: > "$STUB_LOG"
ARGS=(--install)
# warning: Continue; the Steam copy; back up first: yes; include the mods: no
check "update or repair" windowed 7thdroid.sh yes 0 yes cancel
check "it doesn't ask again whether to update" bash -c "! grep -q 'Run.*its.*installer.*again' '$T/ui.log'"
check "the bundled files were refreshed" test -f "$CD/pfx/drive_c/7thDroid/Resources/Controls/[Default] Steam KB+PlayStation (Stock).cfg"
check "7th Heaven's installer did not run" bash -c "! grep -q 7thHeaven '$STUB_LOG'"
cleanup
}
section "Backup and restore: 2026 release copied into the prefix, with mods" backup_and_restore_2026_release_copied_into_the_prefix_with

backup_and_restore_steam_2013_release_without_mods() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
SAVE="$CD/pfx/drive_c/users/steamuser/Documents/Square Enix/FINAL FANTASY VII Steam/user_12345678"
WS="$CD/pfx/drive_c/7thDroid/7thWorkshop"
MODS="$CD/pfx/drive_c/7thDroid/mods"
echo slot1 > "$SAVE/save00.ff7"
mkdir -p "$MODS/Mine"
echo '<Library>mine</Library>' > "$WS/library.xml"
check "Update or repair with --yes backs up first" installer
check "the backup is made before anything else" bash -c "a=\$(grep -n 'Backed up to' '$T/out.log' | cut -d: -f1); b=\$(grep -n 'Choosing the Proton prefix' '$T/out.log' | cut -d: -f1); [ -n \"\$a\" ] && [ \"\$a\" -lt \"\$b\" ]"
check "--no-backup skips it" bash -c "n=\$(find '$T/backups' -name '*.tar' | wc -l); bash '$REPO/7thdroid.sh' --install --yes --no-backup >/dev/null 2>&1 && [ \$(find '$T/backups' -name '*.tar' | wc -l) -eq \$n ]"
rm -f "$T/backups"/*.tar
check "--backup --no-mods" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
B=$(backups | tail -n1)
NAMES=$(tar_names "$B")
check "the saves come from the prefix's Documents" has_entries saves/user_12345678/save00.ff7
check "no mods in it" lacks_prefix "mods" "$NAMES"
rm -f "$SAVE/save00.ff7"
echo new > "$MODS/Mine/new"
echo '<Library>current</Library>' > "$WS/library.xml"
check "--restore FILE" bash -c "bash '$REPO/7thdroid.sh' --restore '$B' --yes > '$T/out.log' 2>&1"
check "the save is back" grep -qx slot1 "$SAVE/save00.ff7"
check "a backup without mods keeps the current mods" test -f "$MODS/Mine/new"
check "and the current mod list" grep -qF '<Library>current</Library>' "$WS/library.xml"
# a backup from another FF7 release: its saves are left out unless asked for
printf 'BACKUP_DATE=2026-11-01 10:00\nFF7_VERSION=SteamReRelease\nPARTS=workshop saves game\nMODS_KB=\n' > "$T/manifest"
mkdir -p "$T/other/save"
echo other > "$T/other/save/save00.ff7"
python3 "$REPO/lib/backup.py" create "$T/backups/7thDroid-2026-11-01_100000.tar" "$T/manifest" "workshop/settings.xml=$WS/settings.xml" "saves=$T/other/save"
check "restore from another release" bash -c "bash '$REPO/7thdroid.sh' --restore '$T/backups/7thDroid-2026-11-01_100000.tar' --yes > '$T/out.log' 2>&1"
check "its saves were left out" grep -qx slot1 "$SAVE/save00.ff7"
check "says why" grep -qF "saves are from FF7's Steam (2026 release); this install uses Steam (2013 release)" "$T/out.log"
rm -f "$SAVE/save00.ff7"
ARGS=(--restore)
# the newest backup (the Steam 2013 one); restore: yes
check "restore from a list" windowed 7thdroid.sh 0 yes
check "the backups listed newest first" bash -c "grep -m1 '^choose' '$T/ui.log' | grep -q 'option: [^|]*without[^|]*mods[^|]* | option: 2026-11-01'"
check "the save is back from the list" grep -qx slot1 "$SAVE/save00.ff7"
head -c "$(( $(stat -c %s "$B") / 2 ))" "$B" > "$T/backups/7thDroid-2026-11-09_235959.tar"
echo changed > "$SAVE/save00.ff7"
before=$(md5sum "$WS/settings.xml" "$SAVE/save00.ff7")
check "a damaged backup is refused" bash -c "! bash '$REPO/7thdroid.sh' --restore '$T/backups/7thDroid-2026-11-09_235959.tar' --yes > '$T/out.log' 2>&1"
check "says nothing was restored" grep -q 'damaged or incomplete, so nothing was restored' "$T/out.log"
check "and nothing was" test "$(md5sum "$WS/settings.xml" "$SAVE/save00.ff7")" = "$before"
cleanup
}
section "Backup and restore: Steam 2013 release, without mods" backup_and_restore_steam_2013_release_without_mods

backups_made_in_the_same_second_are_both_kept() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
# a date whose clock stands still until something sleeps
mkdir -p "$T/shim"
# shellcheck disable=SC2016 # $1 and $(...) are for the shim to expand
printf '#!/bin/sh\ncase "$1" in +%%Y-%%m-%%d_%%H%%M%%S) echo "2026-01-01_00000$(cat "%s")" ;; *) exec %s "$@" ;; esac\n' \
  "$T/clock" "$(command -v date)" > "$T/shim/date"
# shellcheck disable=SC2016 # likewise
printf '#!/bin/sh\necho $(($(cat "%s") + 1)) > "%s"\n' "$T/clock" "$T/clock" > "$T/shim/sleep"
chmod +x "$T/shim/date" "$T/shim/sleep"
echo 0 > "$T/clock"
check "a backup" bash -c "PATH='$T/shim':\$PATH bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
first=$(md5sum < "$(backups)")
printf '{"show_fps": true}' > "$T/.local/share/7thdroid/prefs.json"
check "another in the same second" bash -c "PATH='$T/shim':\$PATH bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
check "has a name of its own" test "$(backups | wc -l)" -eq 2
check "and the first is unchanged" test "$(md5sum < "$(backups | head -n1)")" = "$first"
cleanup
}
section "Backups made in the same second are both kept" backups_made_in_the_same_second_are_both_kept

uninstall_stops_when_the_backup_fails() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
touch "$T/not-a-folder"
export SEVENTHDROID_BACKUP_DIR=$T/not-a-folder/backups
ARGS=(--uninstall)
windowed 7thdroid.sh yes yes
check "uninstall stops" test $? -ne 0
check "says so" grep -q 'The backup failed, so nothing was removed' "$T/out.log"
check "a die that names the log still points to Save logs" bash -c "grep '^error' '$T/ui.log' | grep -q 'Save.*logs.*collects.*every.*log'"
check "and does not name the path twice" test "$(grep '^error' "$T/ui.log" | sed 's/ | log: [^|]*//' | grep -o 'install\.log' | wc -l)" -eq 1
check "nothing removed" test -f "$(own_prefix)/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
cleanup
}
section "Uninstall stops when the backup fails" uninstall_stops_when_the_backup_fails

a_backup_that_doesn_t_read_back_is_removed() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
# python3 that cuts every backup it writes in half, as a full card would
REAL_PYTHON=$(command -v python3)
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<EOF
#!/bin/bash
"$REAL_PYTHON" "\$@"; rc=\$?
prev=''
for a in "\$@"; do
  if [ "\$prev" = create ]; then head -c 3000 "\$a" > "\$a.cut" && mv -f "\$a.cut" "\$a"; fi
  prev=\$a
done
exit \$rc
EOF
chmod +x "$T/shim/python3"
check "--backup fails" bash -c "! PATH='$T/shim':\$PATH bash '$REPO/7thdroid.sh' --backup --yes --no-mods > '$T/out.log' 2>&1"
check "says why" grep -q 'could not be checked after saving' "$T/out.log"
check "the bad backup is removed" test "$(backups | wc -l)" -eq 0
ARGS=(--uninstall)
# back up first: yes; remove: yes
(PATH=$T/shim:$PATH windowed 7thdroid.sh yes yes)
check "an uninstall that asked for a backup stops" test $? -ne 0
check "says so" grep -q 'The backup failed, so nothing was removed' "$T/out.log"
check "nothing removed" test -f "$(own_prefix)/pfx/drive_c/7thDroid/7thWorkshop/settings.xml"
cleanup
}
section "A backup that doesn't read back is removed" a_backup_that_doesn_t_read_back_is_removed

save_logs_every_log_redacted() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
ARGS=(--save-logs)
check "save logs before installing" windowed 7thdroid.sh
check "the save logs step says what it does" grep -q '^progress-line Collecting the logs |' "$T/ui.log"
check "the save logs step is not the page heading" bash -c "! grep -q '^progress-line Saving logs |' '$T/ui.log'"
check "a bundle without an install" bash -c "python3 -c 'import sys, zipfile; print(zipfile.ZipFile(sys.argv[1]).read(\"info.txt\").decode())' \"\$(find '$T/logs' -name '*.zip' | head -n1)\" | grep -q '7thDroid is not set up'"
rm -f "$T/logs"/*.zip
check "installer succeeds" installer
check "the install log starts with the task details" grep -q 'Task details (' "$T/.local/state/7thdroid/install.log"
check "the header names the task" grep -q 'Task: *Install or update' "$T/.local/state/7thdroid/install.log"
check "the header has the versions and the session" bash -c "grep -q '7thDroid: ' '$T/.local/state/7thdroid/install.log' && grep -q 'DroidDeck: ' '$T/.local/state/7thdroid/install.log'"
check "the header names the prefix's Proton" grep -q 'Proton for the prefix: ' "$T/.local/state/7thdroid/install.log"
check "a second run keeps the first run's log" bash -c "bash '$REPO/7thdroid.sh' --install --yes --no-backup >/dev/null 2>&1 && test -f '$T/.local/state/7thdroid/install.log.1'"
check "a third keeps two" bash -c "bash '$REPO/7thdroid.sh' --install --yes --no-backup >/dev/null 2>&1 && test -f '$T/.local/state/7thdroid/install.log.2' -a ! -e '$T/.local/state/7thdroid/install.log.3'"
check "a backup keeps a log of its own" bash -c "bash '$REPO/7thdroid.sh' --backup --yes --dry-run >/dev/null 2>&1; grep -q 'Task: *Backup' '$T/.local/state/7thdroid/backup.log' && ! grep -q 'Task: *Backup' '$T/.local/state/7thdroid/install.log'"
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
mkdir -p "$T/ddlogs/2026-11-09-01-desktop" "$T/ddlogs/2026-11-09-02-steam/steam" "$T/ddlogs/tools" "$T/ddlogs/not-a-session" \
  "$T/root/.local/share/Steam/config"
echo "start access_token=abcdef123456 for maskedplayer" > "$T/ddlogs/2026-11-09-01-desktop/session.log"
printf '\177ELF\0\0\0' > "$T/ddlogs/2026-11-09-01-desktop/core"
echo "SteamUI: OnLoginStateChange someone 2 1 0 0" > "$T/ddlogs/2026-11-09-02-steam/steam/connection_log.txt"
echo "Flushed store 'userlocal' to '/root/.local/share/Steam/userdata/39734273/config/localconfig.vdf'"   > "$T/ddlogs/2026-11-09-02-steam/steam/configstore_log.txt"
echo "tool ran" > "$T/ddlogs/tools/droiddeck-epic.log"
for s in 2026-11-09-03-7thdroid-canary 2026-11-08-04-steam 2026-11-08-03-desktop 2026-11-07-12-desktop; do
  mkdir -p "$T/ddlogs/$s" && echo "$s" > "$T/ddlogs/$s/session.log"
done
echo "not a session" > "$T/ddlogs/not-a-session/x.log"
printf '"users" { "76561198000000001" { "AccountName" "maskedplayer" } }' > "$T/root/.local/share/Steam/config/loginusers.vdf"
echo "7th Heaven started, password=hunter2hunter2" > "$CD/pfx/drive_c/7thDroid/7thWorkshop/applog.txt"
printf '[00000000] INFO: FFNx driver version 1.25.2.0\n[00000001] TRACE: user 76561198012341234\n' > "$GAME/FFNx.log"
: > "$STUB_LOG"
touch "$GAME/AF3DN.P" "$GAME/FFNx_steam_api.dll"
check "play" play
check "play again" play
check "the launch log, with the previous one kept" test -f "$T/.local/state/7thdroid/launch.log" -a -f "$T/.local/state/7thdroid/launch.log.1"
check "save logs" windowed 7thdroid.sh
L=$(log_bundles | tail -n1)
check "one bundle in Documents' 7thDroid Logs" test "$(log_bundles | wc -l)" -eq 1
NAMES=$(zip_names "$L")
check "it has 7thDroid's, 7th Heaven's, FFNx's and DroidDeck's logs" has_entries info.txt index.txt 7thdroid/install.log \
  7thdroid/install.log.1 7thdroid/launch.log 7thdroid/launch.log.1 7thdroid/install.env 7th-heaven/applog.txt \
  7th-heaven/settings.xml game/FFNx.log droiddeck/2026-11-09-01-desktop/session.log \
  droiddeck/2026-11-09-02-steam/steam/connection_log.txt droiddeck/tools/droiddeck-epic.log
check "only DroidDeck's session folders" bash -c "! grep -q not-a-session <<< '$NAMES'"
check "the newest three sessions" has_entries droiddeck/2026-11-09-03-7thdroid-canary/session.log
check "and no older ones" bash -c "! grep -qE '2026-11-0[78]-' <<< '$NAMES'"
TEXT=$(zip_text "$L")
check "binaries left out, and listed" grep -q $'droiddeck/2026-11-09-01-desktop/core\t7\tleft out: binary' <<< "$TEXT"
check "no token, password, account name, Steam ID or account ID left" bash -c "! grep -qE 'abcdef123456|hunter2|maskedplayer|someone 2|76561198012341234|39734273' <<< \"\$1\"" _ "$TEXT"
check "the account ID masked in Steam's userdata paths" grep -q 'userdata/\*\*\*\*4273/config' <<< "$TEXT"
check "redacted, not dropped" grep -q 'access_token=<redacted:token> for <redacted:account>' <<< "$TEXT"
check "info.txt describes the install" grep -q '^7th Heaven: 4.6.1$' <<< "$TEXT"
check "info.txt names the release" grep -q '^FF7: Steam (2013 release) \[Steam\] (steam, app 39140)' <<< "$TEXT"
check "info.txt gives FFNx's version, not its log line" grep -q '^FFNx: 1.25.2.0 (' <<< "$TEXT"
check "save logs keeps its own log" test -f "$T/.local/state/7thdroid/save-logs.log"
cleanup
}
section "Save logs: every log, redacted" save_logs_every_log_redacted
