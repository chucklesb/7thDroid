#!/bin/bash
# usage: grun.sh 'shell commands'  - runs them in a tile-like run session, prints the output
CTL=~/dev/refs/DroidDeck/tools/droiddeckctl
D=/tmp/claude-1000/s/268956742258/scratchpad/probe
printf '#!/bin/bash\nexec >/root/Storage/Download/7thdroid-probe/cmd.out 2>&1\n%s\n' "$1" > $D/cmd.sh
adb push $D/cmd.sh /sdcard/Download/7thdroid-probe/cmd.sh >/dev/null
adb shell rm -f /sdcard/Download/7thdroid-probe/cmd.out
python3 $CTL run /usr/bin/bash /root/Storage/Download/7thdroid-probe/cmd.sh >/dev/null 2>&1
for i in $(seq 1 60); do sleep 2; adb shell test -s /sdcard/Download/7thdroid-probe/cmd.out && break; done
sleep 3
adb shell cat /sdcard/Download/7thdroid-probe/cmd.out
