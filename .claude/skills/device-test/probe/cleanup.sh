#!/bin/bash
# Stops the processes a 7thDroid test launch leaves behind (game, wine helpers, nested gamescope, the script).
me=$$
pids=$(ps -eo pid=,ppid=,comm=,args= | while read -r pid ppid comm args; do
  [ "$pid" = "$me" ] && continue
  case "$comm" in
    gamescope-wl|gamescopereaper|ff7_en.exe|wineserver) echo "$pid"; continue ;;
    steam.exe|services.exe|winedevice.exe|svchost.exe|plugplay.exe|explorer.exe|rpcss.exe)
      [ "$ppid" = 1850 ] && echo "$pid"; continue ;;
  esac
  case "$args" in
    *"7thDroid-dev/7thdroid.sh --play"*|*"droiddeck-gpu bash /root/Storage/Download/7thDroid-dev"*) echo "$pid" ;;
  esac
done)
[ -n "$pids" ] && kill $pids 2>/dev/null
sleep 3
for p in $pids; do [ -d /proc/$p ] && kill -9 $p 2>/dev/null; done
sleep 1
echo "left: $(ps -eo comm= | grep -cE '^(ff7_en.exe|gamescope-wl|wineserver|steam.exe)$')"
