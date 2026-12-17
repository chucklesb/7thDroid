# shellcheck shell=bash
# shellcheck source=tests/install/helpers.sh
# shellcheck disable=SC2034 # ARGS is read by windowed and windowed_start, in helpers.sh
# Cancelling a task: what is rolled back, what is kept, and that a retry works.
# Each section runs on its own, in a fixture home of its own (see tests/test_install.sh).

cancel_during_the_game_copy_rolls_the_new_prefix_back_and_a() {
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
mkdir -p "$T/shim"
cat > "$T/shim/cp" <<'EOF'
#!/bin/bash
if [ "${SLOW_COPY:-}" = 1 ] && [ "$1" = "-a" ]; then
  : > "$SLOW_COPY_STARTED"
  sleep 60
fi
exec /bin/cp "$@"
EOF
chmod +x "$T/shim/cp"
export SLOW_COPY=1 SLOW_COPY_STARTED=$T/copy-started
PATH=$T/shim:$PATH
ARGS=(--install --yes)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the copy starts" wait_file "$SLOW_COPY_STARTED" 60
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 60
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 30
check "the new prefix is gone" test ! -e "$(own_prefix)"
check "the Proton choice for it is gone" test -z "$(pinned_dir "$(basename "$(own_prefix)")" 2>/dev/null)"
check "no install state is left" test ! -e "$T/.local/share/7thdroid/install.env"
check "no partial game copy is left" test ! -e "$(own_prefix)/pfx/drive_c/FINAL FANTASY VII" -a ! -e "$(own_prefix)/pfx/drive_c/FINAL FANTASY VII.part"
PATH=${PATH#"$T/shim:"}
unset SLOW_COPY SLOW_COPY_STARTED
check "a retry succeeds" installer
CD=$(own_prefix)
check "the retry installed the game" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
cleanup
}
section "Cancel during the game copy rolls the new prefix back and a retry works" cancel_during_the_game_copy_rolls_the_new_prefix_back_and_a

cancel_during_an_update_keeps_the_existing_prefix_and_state() {
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "the first install succeeds" installer
CD=$(own_prefix)
rm -rf "$CD/pfx/drive_c/FINAL FANTASY VII"
mkdir -p "$T/shim"
cat > "$T/shim/cp" <<'EOF'
#!/bin/bash
if [ "${SLOW_COPY:-}" = 1 ] && [ "$1" = "-a" ]; then
  : > "$SLOW_COPY_STARTED"
  sleep 60
fi
exec /bin/cp "$@"
EOF
chmod +x "$T/shim/cp"
export SLOW_COPY=1 SLOW_COPY_STARTED=$T/copy-started
PATH=$T/shim:$PATH
ARGS=(--install --yes)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the copy starts" wait_file "$SLOW_COPY_STARTED" 60
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 60
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 30
check "the prefix is kept" test -f "$CD/pfx/user.reg"
check "the install state is kept" test -f "$T/.local/share/7thdroid/install.env"
check "the partial game copy is gone" test ! -e "$CD/pfx/drive_c/FINAL FANTASY VII" -a ! -e "$CD/pfx/drive_c/FINAL FANTASY VII.part"
PATH=${PATH#"$T/shim:"}
unset SLOW_COPY SLOW_COPY_STARTED
check "a retry succeeds" installer
check "the game is back" test -f "$CD/pfx/drive_c/FINAL FANTASY VII/FFVII.exe"
cleanup
}
section "Cancel during an update keeps the existing prefix and state" cancel_during_an_update_keeps_the_existing_prefix_and_state

cancel_during_the_ffnx_update_removes_its_temporary_files_an() {
fixture
steam_game "$STEAM_ROOT" 3837340 "FINAL FANTASY VII" FFVII.exe
check "the first install succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
old_ffnx "$GAME"
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<'EOF'
#!/bin/bash
case " $* " in
  *ffnx.py*install*)
    : > "$FFNX_PARTIAL"
    : > "$FFNX_STARTED"
    sleep 60
    ;;
esac
exec /usr/bin/python3 "$@"
EOF
chmod +x "$T/shim/python3"
export FFNX_STARTED=$T/ffnx-started FFNX_PARTIAL="$GAME/AF3DN.P.7thdroid"
PATH=$T/shim:$PATH
ARGS=(--install --yes --no-backup)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the FFNx step starts" wait_file "$FFNX_STARTED" 60
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 60
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 30
check "no FFNx temporary file is left" test ! -e "$GAME/AF3DN.P.7thdroid"
check "the existing install is kept" test -f "$CD/pfx/user.reg" -a -f "$T/.local/share/7thdroid/install.env"
check "the old FFNx is left as it was" test ! -e "$GAME/FFNx_steam_api.dll"
PATH=${PATH#"$T/shim:"}
unset FFNX_STARTED FFNX_PARTIAL
check "a retry succeeds" installer --no-backup
check "FFNx was updated" test -f "$GAME/FFNx_steam_api.dll"
cleanup
}
section "Cancel during the FFNx update removes its temporary files and a retry finishes it" cancel_during_the_ffnx_update_removes_its_temporary_files_an

cancel_during_the_1998_assembly_leaves_no_half_game_and_a_re() {
fixture
four_discs "$T"
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<'EOF'
#!/bin/bash
case " $* " in
  *"game_install.py install "*)
    mkdir -p "$ASM_PARTIAL_DIR"
    printf 'partial' > "$ASM_PARTIAL_DIR/ff7.exe"
    : > "$ASM_STARTED"
    sleep 60
    ;;
esac
exec /usr/bin/python3 "$@"
EOF
chmod +x "$T/shim/python3"
export ASM_STARTED=$T/asm-started ASM_PARTIAL_DIR=$T/game.part
PATH=$T/shim:$PATH
ARGS=(--assemble-1998 --yes --source "$T/discs" --game-dir "$T/game")
TASK_PID=$(windowed_start 7thdroid.sh)
check "the assembly starts" wait_file "$ASM_STARTED" 60
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 60
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 30
check "no half assembly is left" test ! -e "$T/game" -a ! -e "$T/game.part"
PATH=${PATH#"$T/shim:"}
unset ASM_STARTED ASM_PARTIAL_DIR
check "a retry succeeds" logged "$T/out2.log" bash "$REPO/7thdroid.sh" --assemble-1998 --yes --source "$T/discs" --game-dir "$T/game"
check "the retry assembled the game" test -f "$T/game/ff7.exe" -a -f "$T/game/data/field/flevel.lgp"
cleanup
}
section "Cancel during the 1998 assembly leaves no half game and a retry works" cancel_during_the_1998_assembly_leaves_no_half_game_and_a_re

cancel_during_install_ffnx_removes_its_temporary_files() {
fixture
steam_game "$STEAM_ROOT" 39140 "FINAL FANTASY VII" ff7_en.exe
check "installer succeeds" installer
CD=$(own_prefix)
GAME="$CD/pfx/drive_c/FINAL FANTASY VII"
ffnx_bundle_fixture FFNx-Steam
mkdir -p "$T/shim"
cat > "$T/shim/python3" <<'EOF'
#!/bin/bash
case " $* " in
  *ffnx.py*install*)
    : > "$FFNX_PARTIAL"
    : > "$FFNX_STARTED"
    sleep 60
    ;;
esac
exec /usr/bin/python3 "$@"
EOF
chmod +x "$T/shim/python3"
export FFNX_STARTED=$T/ffnx-install-started FFNX_PARTIAL="$GAME/AF3DN.P.7thdroid"
PATH=$T/shim:$PATH
ARGS=(--install-ffnx --yes)
TASK_PID=$(windowed_start 7thdroid.sh)
check "the FFNx install starts" wait_file "$FFNX_STARTED" 60
stop_task "$TASK_PID"
check "the task stops" wait_gone "$TASK_PID" 60
check "the log says it was cancelled" wait_text "$T/out.log" "Cancelled." 30
check "no FFNx temporary file is left" test ! -e "$FFNX_PARTIAL"
check "the driver is not half installed" test ! -e "$GAME/AF3DN.P"
PATH=${PATH#"$T/shim:"}
unset FFNX_STARTED FFNX_PARTIAL
check "a retry succeeds" bash -c "bash '$REPO/7thdroid.sh' --install-ffnx --yes > '$T/out.log' 2>&1"
check "the retry installed the bundle" grep -qx 'bundled steam driver' "$GAME/AF3DN.P"
cleanup
}
section "Cancel during install-ffnx removes its temporary files" cancel_during_install_ffnx_removes_its_temporary_files
