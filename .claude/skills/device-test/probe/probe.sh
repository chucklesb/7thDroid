#!/bin/bash
# Records what a guest program can learn about the screen. Read-only.
out=${1:-/root/Storage/Download/7thdroid-probe/out.txt}
exec >"$out" 2>&1
echo "## date $(date -Is)"
echo "## env (display related)"
env | grep -iE '^(DD_|DROIDDECK|GAMESCOPE|DISPLAY|WAYLAND|XDG_SESSION|SDL_|GDK_|QT_|STEAM|SteamGameId|XWAYLAND|WINE|PROTON|SESSION_)' | sort
echo "## gamescope cmdline"
for p in /proc/[0-9]*; do
  c=$(tr '\0' ' ' <"$p/cmdline" 2>/dev/null)
  case "$c" in *gamescope*) case "$c" in *probe.sh*|*grep*) ;; *) echo "${p#/proc/}: $c";; esac;; esac
done
echo "## xrandr"
for d in $DISPLAY :0 :1; do echo "-- $d"; DISPLAY=$d xrandr --query 2>&1 | head -12; done
echo "## xdpyinfo"
for d in $DISPLAY :1; do echo "-- $d"; DISPLAY=$d xdpyinfo 2>&1 | grep -E "dimensions|resolution"; done
echo "## xwininfo root"
for d in $DISPLAY :1; do echo "-- $d"; DISPLAY=$d xwininfo -root 2>&1 | grep -E "Width|Height|Absolute"; done
echo "## xprop root GAMESCOPE_*"
for d in $DISPLAY :1; do echo "-- $d"; DISPLAY=$d xprop -root 2>&1 | grep -E "^GAMESCOPE|STEAM"; done
echo "## Gdk"
python3 - <<'PY'
import gi
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk
d = Gdk.Display.get_default()
print("display", d.get_name() if d else None)
if d:
    n = d.get_n_monitors()
    for i in range(n):
        m = d.get_monitor(i)
        g = m.get_geometry()
        print(i, "geometry", g.x, g.y, g.width, g.height, "workarea", tuple(m.get_workarea().__getattribute__(a) for a in ("width","height")),
              "scale", m.get_scale_factor(), "mm", m.get_width_mm(), m.get_height_mm(), "refresh", m.get_refresh_rate(), "primary", m.is_primary(), m.get_model())
s = Gdk.Screen.get_default()
print("screen", s.get_width(), s.get_height(), "res", s.get_resolution())
PY
echo "## tools"
for t in xrandr xdpyinfo xwininfo xprop wlr-randr gamescope python3 vulkaninfo; do printf '%s ' $t; command -v $t || echo none; done
echo "## done"
