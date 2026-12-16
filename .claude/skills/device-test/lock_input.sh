#!/bin/sh
# Keep people from disturbing a device test: hold the touchscreen and the pad, and freeze the rotation.
#
#   lock_input.sh [--serial SERIAL] on [SECONDS]   hold the inputs (default 900 s), freeze the rotation
#   lock_input.sh [--serial SERIAL] off            release them, restore the rotation setting
#   lock_input.sh [--serial SERIAL] status
#
# What it holds: the touchscreen ("fts_ts") and the pad ("Xbox Wireless Controller"), by an exclusive
# grab from a root helper (inputhold.c): Android and DroidDeck stop seeing their events, while the test
# pad the bot makes inside the guest is a different device and keeps working. The power button, volume
# keys and the Odin's own buttons are left alone, so the device can still be switched off by hand.
# The grab ends by itself when SECONDS pass, when the helper is killed, or when the device reboots.
# The rotation is frozen at whatever it is now (auto-rotate off); `off` restores the old setting.
# Needs root adb. Builds the helper on first use (build_inputhold.sh, needs nix).
set -eu

SERIAL=${ANDROID_SERIAL:-}
if [ "${1:-}" = "--serial" ]; then SERIAL=$2; shift 2; fi
cmd=${1:?usage: lock_input.sh [--serial SERIAL] on [SECONDS] | off | status}
seconds=${2:-900}
here=$(cd "$(dirname "$0")" && pwd)
remote=/data/local/tmp/inputhold
state=/data/local/tmp/inputhold.state

# Runs the script on stdin as root on the device (no quoting layers: adb gets it as a file on stdin).
sh_su() { ADB_STDIN=1 adb ${SERIAL:+-s "$SERIAL"} shell su -c sh | tr -d '\r'; }
holder_pid() { echo 'pidof inputhold' | sh_su 2>/dev/null | awk '{print $1}'; }

case "$cmd" in
on)
    [ -x "$here/inputhold-arm64" ] || "$here/build_inputhold.sh"
    adb ${SERIAL:+-s "$SERIAL"} push "$here/inputhold-arm64" /data/local/tmp/inputhold.new >/dev/null
    if [ -n "$(holder_pid)" ]; then echo "already holding"; exit 0; fi
    # Remember the rotation settings once, and freeze at the rotation the display has now.
    rot=$(echo "dumpsys window displays | grep -m1 -o 'mCurrentRotation=ROTATION_[0-9]*'" | sh_su 2>/dev/null | sed 's/.*_//')
    rot=$(( ${rot:-0} / 90 ))  # the window service says degrees; the setting wants 0-3
    sh_su <<EOS
mv /data/local/tmp/inputhold.new $remote; chmod 755 $remote
[ -f $state ] || echo \$(settings get system accelerometer_rotation) \$(settings get system user_rotation) > $state
settings put system accelerometer_rotation 0
settings put system user_rotation $rot
nohup setsid $remote $seconds fts_ts 'Xbox Wireless Controller' >/data/local/tmp/inputhold.log 2>&1 &
sleep 1
cat /data/local/tmp/inputhold.log
EOS
    [ -n "$(holder_pid)" ] || { echo "the helper did not stay up" >&2; exit 1; }
    echo "locked for $seconds s (rotation frozen at $rot)"
    ;;
off)
    pid=$(holder_pid)
    [ -z "$pid" ] || echo "kill $pid" | sh_su
    sleep 1
    sh_su <<EOS
cat /data/local/tmp/inputhold.log 2>/dev/null
if [ -f $state ]; then
  set -- \$(cat $state)
  settings put system accelerometer_rotation \$1
  settings put system user_rotation \$2
  rm $state
fi
EOS
    echo "unlocked"
    ;;
status)
    pid=$(holder_pid)
    if [ -n "$pid" ]; then echo "locked (helper pid $pid)"; echo "cat /data/local/tmp/inputhold.log" | sh_su; else echo "not locked"; fi
    echo 'echo auto-rotate $(settings get system accelerometer_rotation), rotation $(settings get system user_rotation)' | sh_su
    ;;
*)
    echo "unknown command: $cmd" >&2; exit 2 ;;
esac
