#!/bin/bash
# 7thDroid: installs the 7th Heaven mod manager for FINAL FANTASY VII on DroidDeck, then offers a menu to
# launch 7th Heaven (with or without Steam), update or repair it, read the log or uninstall it.
# Run it as: bash 7thdroid.sh   (Android shared storage is mounted noexec)

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SELF=$ROOT_DIR/7thdroid.sh
LIB_DIR=$ROOT_DIR/lib
ASSETS_DIR=$ROOT_DIR/assets

# shellcheck source=lib/common.sh
. "$LIB_DIR/common.sh"
# shellcheck source=lib/droiddeck.sh
. "$LIB_DIR/droiddeck.sh"
# shellcheck source=lib/sources.sh
. "$LIB_DIR/sources.sh"
# shellcheck source=lib/game_import.sh
. "$LIB_DIR/game_import.sh"
# shellcheck source=lib/prefix.sh
. "$LIB_DIR/prefix.sh"
# shellcheck source=lib/seventh_heaven.sh
. "$LIB_DIR/seventh_heaven.sh"
# shellcheck source=lib/ffnx.sh
. "$LIB_DIR/ffnx.sh"
# shellcheck source=lib/backup.sh
. "$LIB_DIR/backup.sh"
# shellcheck source=lib/logs.sh
. "$LIB_DIR/logs.sh"
# shellcheck source=lib/shortcuts.sh
. "$LIB_DIR/shortcuts.sh"
# shellcheck source=lib/uninstall.sh
. "$LIB_DIR/uninstall.sh"
# shellcheck source=lib/installer.sh
. "$LIB_DIR/installer.sh"
# shellcheck source=lib/menu.sh
. "$LIB_DIR/menu.sh"
# shellcheck source=lib/launch.sh
. "$LIB_DIR/launch.sh"
# shellcheck source=lib/status.sh
. "$LIB_DIR/status.sh"

usage() {
  cat <<EOF
Usage: bash 7thdroid.sh [task] [options]

With no task, 7thDroid shows its menu: Install 7th Heaven until it is installed, then launching,
updating, backing up and restoring, the logs and uninstalling. A task runs on its own instead:

  --install                        Install 7th Heaven, or update or repair it (--yes implies this)
  --assemble-1998                  Assemble a 1998 PC install from --source discs into --game-dir,
                                   without installing 7th Heaven
  --steam-shortcut                 Add 7th Heaven's Steam entry, for "Launch 7th Heaven with Steam"
  --update-ffnx                    Update FFNx in the game folder if it is too old for 7th Heaven
  --backup                         Back up FF7's saves, 7th Heaven's settings and profiles, FFNx's
                                   settings and (asked) the mods, to Android's Documents folder
  --restore [FILE]                 Restore a backup (asked which when FILE is left out)
  --save-logs                      Save DroidDeck's, 7thDroid's, 7th Heaven's and FFNx's logs, redacted,
                                   in one file in Android's Documents folder
  --uninstall                      Remove 7th Heaven's prefix, launcher, Steam entry and downloads
  --status                         Print the install state as JSON (the app and scripts use this)
  --launch                         Prepare FFNx and start 7th Heaven's launcher (the app uses this)
  --launch-steam                   The same through Steam, for a Steam copy of FF7
  --play                           Start FINAL FANTASY VII directly through AppWrapper, without
                                   opening 7th Heaven (the app's Play uses this)
  --play-steam                     The same with FFNx's Steam Compatibility on; the Steam play entry
                                   runs this (the overlay and achievements need Steam)
  --play-via-steam                 Start FINAL FANTASY VII by asking Steam to run the play entry

Options:
  --version stable|canary          7th Heaven build: the newest release, or the newest development build
                                   (asked when not given)
  --source PATH                    Use this game instead of searching: an installed FF7 folder, a GOG
                                   installer, CD images (.iso) or disc folders. Repeat for several discs.
  --game-dir DIR                   Where a GOG installer puts the game (default ~/Games/FINAL FANTASY VII)
  --copy-game / --no-copy-game     Copy (or don't) an installed game into 7th Heaven's prefix, so the
                                   original is never changed (asked when not given)
  --mods / --no-mods               Include (or leave out) the mods in a backup (asked when not given)
  --no-backup                      Don't offer a backup before updating or uninstalling, or a restore
                                   after a fresh install
  --winetricks-dinput              Also run winetricks' dinput verb, when a Proton with protonfixes exists
  --update                         With --install over an existing 7th Heaven: run its installer again
                                   (update or repair) without asking
  --reinstall                      Run every step again, even ones that look done
  --runtime-debug                  Write AppWrapper's detailed startup log to log.txt in the game
                                   folder during --play (the mods, conditionals and folders it loads)
  --yes                            Accept every default without asking
  --dry-run                        Print what would run without changing anything
  -h, --help                       Show this help
EOF
}

TASK='' ARGS=("$@")
SEVENTH_CHANNEL='' SOURCES=() GAME_DIR='' REINSTALL=0 UPDATE_SEVENTH=0 WINETRICKS_DINPUT=0
RUNTIME_DEBUG=${SEVENTHDROID_RUNTIME_DEBUG:-0}
WANT_GAME_COPY='' WANT_MODS='' NO_BACKUP=0 RESTORE_FILE=''
CD_DISCS=() CD_DRIVES=() ASSEMBLED_1998=''

# shellcheck disable=SC2034 # WANT_GAME_COPY and WANT_MODS are read by name in want_entry
while [ $# -gt 0 ]; do
  case $1 in
    --install) TASK=install ;;
    --assemble-1998) TASK=assemble-1998 ;;
    --steam-shortcut) TASK=steam-shortcut ;;
    --update-ffnx) TASK=update-ffnx ;;
    --uninstall) TASK=uninstall ;;
    --status) TASK=status ;;
    --launch) TASK=launch ;;
    --launch-steam) TASK='launch-steam' ;;
    --play) TASK=play ;;
    --play-steam) TASK='play-steam' ;;
    --play-via-steam) TASK='play-via-steam' ;;
    --backup) TASK=backup ;;
    --save-logs) TASK='save-logs' ;;
    --restore)
      TASK=restore
      case ${2:-} in ''|-*) ;; *) RESTORE_FILE=$2; shift ;; esac ;;
    --restore=*) TASK=restore RESTORE_FILE=${1#*=} ;;
    --mods) WANT_MODS=1 ;;
    --no-mods) WANT_MODS=0 ;;
    --no-backup) NO_BACKUP=1 ;;
    --version) SEVENTH_CHANNEL=${2:?--version needs a value}; shift ;;
    --version=*) SEVENTH_CHANNEL=${1#*=} ;;
    --source) SOURCES+=("${2:?--source needs a path}"); shift ;;
    --source=*) SOURCES+=("${1#*=}") ;;
    --game-dir) GAME_DIR=${2:?--game-dir needs a path}; shift ;;
    --game-dir=*) GAME_DIR=${1#*=} ;;
    --copy-game) WANT_GAME_COPY=1 ;;
    --no-copy-game) WANT_GAME_COPY=0 ;;
    --winetricks-dinput) WINETRICKS_DINPUT=1 ;;
    --reinstall) REINSTALL=1 ;;
    --runtime-debug) RUNTIME_DEBUG=1 ;;
    --update) UPDATE_SEVENTH=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "Unknown option $1" ;;
  esac
  shift
done
case $SEVENTH_CHANNEL in
  ''|stable|latest|canary) ;;
  *) die "Unknown 7th Heaven version '$SEVENTH_CHANNEL' (use stable or canary)." ;;
esac
export SEVENTHDROID_RUNTIME_DEBUG=$RUNTIME_DEBUG
# A menu can't take its defaults, so --yes on its own means installing.
[ -z "$TASK" ] && [ "$ASSUME_YES" = 1 ] && TASK=install

# The app reads the state without starting it; a task answers for itself.
if [ "$TASK" = status ]; then
  status_json
  exit 0
fi

# The AppImage starts the Python app (lib/app.py) for the menu when GTK is there. A parent
# task or the test window stub keeps the shell menu.
if [ -z "$TASK" ] && [ "${SEVENTHDROID_GUI_APP:-0}" = 1 ] && [ -z "${SEVENTHDROID_UI:-}" ] \
   && [ -z "${SEVENTHDROID_UI_HELPER:-}" ]; then
  exec python3 -I "$LIB_DIR/app.py"
fi

# A task started by the app passes its own flag in ARGS. The tasks it starts in turn
# (run_task: --update-ffnx, --steam-shortcut) must not inherit that flag, or they recurse.
FILTERED_ARGS=()
skip_next=0
for arg in "${ARGS[@]}"; do
  if [ "$skip_next" = 1 ]; then skip_next=0; continue; fi
  case $arg in
    --restore) skip_next=1 ;;
    --restore=*|--install|--launch|--launch-steam|--play|--play-steam|--play-via-steam|--steam-shortcut|--update-ffnx|--backup|--save-logs|--uninstall|--runtime-debug) ;;
    *) FILTERED_ARGS+=("$arg") ;;
  esac
done
ARGS=("${FILTERED_ARGS[@]}")

ui_init
if [ -z "$TASK" ]; then
  trap ui_close EXIT
  run_menu
  exit 0
fi

# Saving logs keeps a log of its own, so install.log stays the last install's.
case $TASK in
  save-logs) LOG_FILE=$STATE_DIR/save-logs.log ;;
  launch|launch-steam|play-via-steam) LOG_FILE=$STATE_DIR/launch-prep.log ;;
  play|play-steam) LOG_FILE=$STATE_DIR/launch.log ;;
esac
start_log
case $TASK in
  install) title="Installing 7th Heaven" ;;
  uninstall) title="Uninstalling 7th Heaven" ;;
  backup) title="Backing up 7th Heaven" ;;
  restore) title="Restoring a backup" ;;
  save-logs) title="Saving logs" ;;
  steam-shortcut) title="Adding 7th Heaven to Steam" ;;
  launch) title="Starting 7th Heaven" ;;
  launch-steam) title="Starting 7th Heaven with Steam" ;;
  play) title="Starting FINAL FANTASY VII" ;;
  play-steam) title="Starting FINAL FANTASY VII with Steam" ;;
  play-via-steam) title="Starting FINAL FANTASY VII with Steam" ;;
  *) title="Updating FFNx" ;;
esac
[ "$DRY_RUN" = 1 ] && title="$title (dry run)"
ui_progress_start "$title"
trap 'ui_progress_stop; ui_close; finish_log' EXIT
printf '%s%s%s - 7th Heaven for FINAL FANTASY VII on DroidDeck\n' "$C_BOLD" "$APP_NAME" "$C_RESET"
[ "$TASK" = install ] && show_warning
info "Log: $LOG_FILE"
[ "$DRY_RUN" = 1 ] && info "Dry run: nothing will be changed."

# Saving logs needs nothing from DroidDeck: a broken setup is when logs matter most.
if [ "$TASK" = save-logs ]; then
  load_state 2>/dev/null || true
  save_logs || die "The logs could not be saved."
  ui_done "Logs saved to $LOGS_FILE

Tokens, passwords, account names, emails, Steam IDs and network addresses were removed. Even so, look through the files before you share them."
  exit 0
fi

step "Checking the environment"
preflight

PREFIX_ID=$(dedicated_prefix_id) || die "Could not work out 7thDroid's prefix id."
DEDICATED=$(compatdata_for "$PREFIX_ID")

case $TASK in
  uninstall)
    uninstall && ui_done "7th Heaven is uninstalled. Your FF7 game files were not touched.${BACKUP_FILE:+

Your backup is $BACKUP_FILE. Install 7th Heaven again to restore it.}" ;;
  steam-shortcut)
    load_state || die "No earlier install found ($STATE_FILE). Run the full installer first."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run the full installer once."
    write_launcher "$(seventh_exe "$COMPATDATA")" "$(ff7_steam_appid)"
    write_play_launcher "$(ff7_steam_appid)"
    step "Adding 7th Heaven to Steam"
    add_steam_shortcut ask || exit 1 ;;
  backup)
    load_state || die "No 7th Heaven install to back up ($STATE_FILE)."
    ask_backup_mods
    make_backup || die "The backup failed. See the log."
    ui_done "7th Heaven is backed up to $BACKUP_FILE" ;;
  restore)
    load_state || die "7th Heaven isn't installed. Install it first; the installer offers to restore a backup."
    if [ -z "$RESTORE_FILE" ]; then
      choose_backup RESTORE_FILE "Which backup should be restored?" \
        || die "There are no backups in $(backup_dir)."
    fi
    [ -f "$RESTORE_FILE" ] || die "$RESTORE_FILE does not exist."
    ask_yn "Restore the backup from $(manifest_value "$RESTORE_FILE" BACKUP_DATE)? It replaces your FF7 saves, 7th Heaven settings and profiles, FFNx settings and, if it has them, your mods." y \
      || { info "Nothing was restored."; exit 1; }
    status=0
    restore_backup "$RESTORE_FILE" || status=$?
    case $status in
      0) ;;
      2) die "This backup is damaged or incomplete, so nothing was restored. Choose another backup." ;;
      *) die "The backup could not be fully restored. See the log." ;;
    esac
    ui_done "The backup from $(manifest_value "$RESTORE_FILE" BACKUP_DATE) is restored." ;;
  update-ffnx)
    load_state || die "No earlier install found ($STATE_FILE). Run the full installer first."
    update_old_ffnx "$COMPATDATA" || die "FFNx could not be updated. In 7th Heaven, Settings > General Settings > FFNx: Check for Updates updates it too."
    ;;
  launch)
    load_state || die "No 7th Heaven install to start ($STATE_FILE)."
    ready_to_launch || exit 1
    apply_ffnx_settings 0
    ;;
  launch-steam)
    load_state || die "No 7th Heaven install to start ($STATE_FILE)."
    launch_with_steam
    ;;
  play)
    load_state || die "No 7th Heaven install to start ($STATE_FILE)."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run the full installer once."
    play_game 0
    ;;
  play-steam)
    load_state || die "No 7th Heaven install to start ($STATE_FILE)."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run the full installer once."
    [ -n "${SteamGameId:-}" ] && info "Steam started this launch (game $SteamGameId)."
    play_game 1
    ;;
  play-via-steam)
    load_state || die "No 7th Heaven install to start ($STATE_FILE)."
    play_with_steam
    ;;
  install)
    run_install ;;
  assemble-1998)
    if [ ${#SOURCES[@]} -gt 0 ]; then
      manual_source "${SOURCES[@]}"
    else
      manual_source
    fi
    [ "$SOURCE_KIND" = cd-assemble ] \
      || die "Give the 1998 Install Disc and play discs with --source."
    [ -n "$GAME_DIR" ] || GAME_DIR=$(default_1998_dir)
    GAME_DIR=${GAME_DIR/#\~/$HOME}
    # load_state later replaces GAME_DIR with the installed game, so keep the target here.
    ASSEMBLED_1998=$GAME_DIR
    assemble_1998 "$ASSEMBLED_1998"
    if [ -f "$STATE_FILE" ]; then
      load_state
      apply_1998_patch "$ASSEMBLED_1998" "$COMPATDATA"
    fi
    GAME_DIR=$ASSEMBLED_1998
    ui_done "FINAL FANTASY VII (1998) is assembled in $GAME_DIR" ;;
esac
exit 0
