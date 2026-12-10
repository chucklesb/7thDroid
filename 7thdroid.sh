#!/bin/bash
# 7thDroid: a mod manager for FINAL FANTASY VII on DroidDeck. With no task it opens the app (lib/app.py);
# the app runs each task below as its own process, so a task that fails or is cancelled ends there.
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
# shellcheck source=lib/launch.sh
. "$LIB_DIR/launch.sh"
# shellcheck source=lib/status.sh
. "$LIB_DIR/status.sh"

usage() {
  cat <<EOF
$APP_NAME is a window: start it with no arguments (the AppImage does).
The options in this script are how the app and the tests drive its tasks; they are not a supported
command line.
EOF
}

TASK=''
SEVENTH_CHANNEL='' SOURCES=() GAME_DIR=''
RUNTIME_DEBUG=${SEVENTHDROID_RUNTIME_DEBUG:-0}
WANT_MODS='' NO_BACKUP=0 RESTORE_FILE='' VANILLA=0
CD_DISCS=() CD_DRIVES=() CD_INSTALL='' CD_PLAY=() CD_MISSING=() ASSEMBLED_1998=''

# shellcheck disable=SC2034 # WANT_MODS is read by name in want_entry
while [ $# -gt 0 ]; do
  case $1 in
    --install) TASK=install ;;
    --install-ffnx) TASK=install-ffnx ;;
    --update-ffnx) TASK=update-ffnx ;;
    --assemble-1998) TASK=assemble-1998 ;;
    --steam-shortcut) TASK='steam-shortcut' ;;
    --uninstall) TASK=uninstall ;;
    --status) TASK=status ;;
    --play) TASK=play ;;
    --vanilla) VANILLA=1 ;;
    --backup) TASK=backup ;;
    --save-logs) TASK='save-logs' ;;
    --restore)
      TASK=restore
      case ${2:-} in ''|-*) ;; *) RESTORE_FILE=$2; shift ;; esac ;;
    --mods) WANT_MODS=1 ;;
    --no-mods) WANT_MODS=0 ;;
    --no-backup) NO_BACKUP=1 ;;
    --version) SEVENTH_CHANNEL=${2:?--version needs a value}; shift ;;
    --source) SOURCES+=("${2:?--source needs a path}"); shift ;;
    --game-dir) GAME_DIR=${2:?--game-dir needs a path}; shift ;;
    --runtime-debug) RUNTIME_DEBUG=1 ;;
    --yes) ASSUME_YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "Unknown option $1" ;;
  esac
  shift
done
case $SEVENTH_CHANNEL in
  ''|stable|latest) ;;
  *) die "Unknown version '$SEVENTH_CHANNEL' (only stable is available)." ;;
esac
export SEVENTHDROID_RUNTIME_DEBUG=$RUNTIME_DEBUG

# The app reads the state without starting it; a task answers for itself.
if [ "$TASK" = status ]; then
  status_json
  exit 0
fi

if [ -z "$TASK" ]; then
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] \
     || ! python3 -I -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null; then
    printf '%s needs a display and GTK 3 for Python, which DroidDeck 0.6.9 and newer provide. Start it from DroidDeck.\n' "$APP_NAME" >&2
    exit 1
  fi
  exec python3 -I "$LIB_DIR/app.py"
fi

ui_init
# Saving logs keeps a log of its own, so install.log stays the last install's.
case $TASK in
  save-logs) LOG_FILE=$STATE_DIR/save-logs.log ;;
  play) LOG_FILE=$STATE_DIR/launch.log ;;
esac
start_log
case $TASK in
  install) title="Installing" ;;
  install-ffnx) title="Installing FFNx" ;;
  update-ffnx) title="Updating FFNx" ;;
  uninstall) title="Uninstalling" ;;
  backup) title="Backing up" ;;
  restore) title="Restoring a backup" ;;
  save-logs) title="Saving logs" ;;
  steam-shortcut) title="Adding $APP_NAME to Steam" ;;
  play) title="FINAL FANTASY VII" ;;
  *) title="$APP_NAME" ;;
esac
[ "$DRY_RUN" = 1 ] && title="$title (dry run)"
ui_progress_start "$title"
# lib/common.sh: a signal stops the task and rolls back this run; EXIT closes the way out.
trap 'cancel_task' INT TERM
trap 'finish_task' EXIT
printf '%s%s%s - FINAL FANTASY VII mods on DroidDeck\n' "$C_BOLD" "$APP_NAME" "$C_RESET"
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
# Before anything can touch the prefix (the migration below included), remember what was here first,
# so a cancelled task never rolls back an install it did not make.
START_PREFIX_EXISTED=0 START_STATE_EXISTED=0
[ -d "$DEDICATED" ] && START_PREFIX_EXISTED=1
[ -f "$STATE_FILE" ] && START_STATE_EXISTED=1
# An install from before the folder was renamed keeps its workshop at C:\7th Heaven; move it once.
migrate_install "$DEDICATED"

case $TASK in
  uninstall)
    uninstall && ui_done "$APP_NAME's install is removed. Your FF7 game files were not touched.${BACKUP_FILE:+

Your backup is $BACKUP_FILE. Install again to restore it.}" ;;
  install-ffnx)
    load_state || die "No earlier install found ($STATE_FILE). Install first."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run Update or repair once."
    ensure_ffnx "$COMPATDATA" || die "FFNx could not be installed. See the log."
    ui_done "FFNx is installed and ready." ;;
  update-ffnx)
    load_state || die "No earlier install found ($STATE_FILE). Install first."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run Update or repair once."
    update_ffnx "$COMPATDATA" || die "FFNx could not be updated. See the log."
    ui_done "FFNx was updated to the newest stable release." ;;
  steam-shortcut)
    load_state || die "No earlier install found ($STATE_FILE). Install first."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run Update or repair once."
    write_app_launcher
    step "Adding $APP_NAME to Steam"
    add_steam_shortcut ask || exit 1
    remove_old_entries
    ui_done "$APP_NAME is in Steam's library. Play from there for the overlay and achievements." ;;
  backup)
    load_state || die "There is no install to back up ($STATE_FILE)."
    ask_backup_mods
    make_backup || die "The backup failed. See the log."
    ui_done "Backed up to $BACKUP_FILE" ;;
  restore)
    load_state || die "$APP_NAME isn't installed yet. Install first; the installer offers to restore a backup."
    if [ -z "$RESTORE_FILE" ]; then
      choose_backup RESTORE_FILE "Which backup should be restored?" \
        || die "There are no backups in $(backup_dir)."
    fi
    [ -f "$RESTORE_FILE" ] || die "$RESTORE_FILE does not exist."
    ask_yn "Restore the backup from $(manifest_value "$RESTORE_FILE" BACKUP_DATE)? It replaces your FF7 saves, settings, profiles and, if it has them, your mods." y \
      || { info "Nothing was restored."; exit 1; }
    status=0
    restore_backup "$RESTORE_FILE" || status=$?
    case $status in
      0) ;;
      2) die "This backup is damaged or incomplete, so nothing was restored. Choose another backup." ;;
      *) die "The backup could not be fully restored. See the log." ;;
    esac
    ui_done "The backup from $(manifest_value "$RESTORE_FILE" BACKUP_DATE) is restored." ;;
  play)
    load_state || die "$APP_NAME isn't installed yet ($STATE_FILE)."
    [ "$COMPATDATA" = "$DEDICATED" ] || die "The last install was made by an older $APP_NAME. Run Update or repair once."
    play_game "$VANILLA"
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
