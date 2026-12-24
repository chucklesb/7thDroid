# shellcheck shell=bash
# 7thDroid's entry in Steam's library, so a game played from it runs under Steam, with the overlay and
# achievements. Steam starts a script in $DATA_DIR, which opens the 7thDroid named in $STEAM_TARGET:
# DroidDeck keeps a tile unpacked at a fixed path and updates it in place, so nothing is copied.

# These two name 7thDroid's Proton prefix (dedicated_prefix_id), so they must never change.
# 0.2.0 started 7th Heaven with a script at this path, which its Steam entry ran (lib/old_install.sh).
LAUNCHER_NAME="7th Heaven"
LAUNCHER=$DATA_DIR/$LAUNCHER_NAME.sh

APP_LAUNCHER=$DATA_DIR/$APP_NAME.sh
# The folder holding the 7thdroid.sh to open. The path alone, on one line.
STEAM_TARGET=$DATA_DIR/steam-target
TILES_DIR=${SEVENTHDROID_TILES_DIR:-/opt/appimages/user}
ICON=$DATA_DIR/7thdroid.png

# The id of the prefix for a game that is not from Steam: the id Steam gives a shortcut to the launcher,
# so the prefix and the shortcut share compatdata/<id> as they would for any non-Steam game.
dedicated_prefix_id() {
  python "$LIB_DIR/steam_shortcut.py" appid "$LAUNCHER" "$LAUNCHER_NAME"
}

# The Steam app id of the FF7 copy in use, when it is one from Steam; nothing otherwise.
ff7_steam_appid() {
  [ "${SOURCE_KIND:-}" = steam ] && [ -n "${APPID:-}" ] && printf '%s\n' "$APPID"
  return 0
}

# is_tile_root DIR - DIR is the tree of an AppImage tile. A checkout or a temporary mount is not.
is_tile_root() {
  local id=${1#"$TILES_DIR"/}
  id=${id%/app/share/7thdroid}
  case $id in ''|*/*) return 1 ;; esac
  [ "$1" = "$TILES_DIR/$id/app/share/7thdroid" ]
}

# write_steam_target DIR - makes DIR the 7thDroid that the Steam entry opens.
write_steam_target() {
  local temp=$STEAM_TARGET.$$
  if printf '%s\n' "$1" > "$temp" && mv -f -- "$temp" "$STEAM_TARGET"; then
    return 0
  fi
  rm -f -- "$temp"
  return 1
}

# The text of $APP_LAUNCHER. It stands alone: when it runs, there may be no 7thDroid left to call into.
app_launcher_script() {
  printf '#!/bin/bash\n'
  printf '# Opens %s under Steam. Written by %s, which replaces it when it changes.\n' "$APP_NAME" "$APP_NAME"
  printf 'target_file=%q\n' "$STEAM_TARGET"
  cat <<'EOF'
tiles=${SEVENTHDROID_TILES_DIR:-/opt/appimages/user}

usable() { [ -f "$1/7thdroid.sh" ] && [ -f "$1/lib/app.py" ]; }

# Any installed 7thDroid tile, a release before a Canary.
find_tile() (
  LC_ALL=C
  other=''
  for dir in "$tiles"/*/app/share/7thdroid; do
    usable "$dir" || continue
    version=''
    [ -f "$dir/VERSION" ] && read -r version < "$dir/VERSION"
    case $version in
      ''|*-*) [ -n "$other" ] || other=$dir ;;
      *) printf '%s\n' "$dir"; exit ;;
    esac
  done
  printf '%s\n' "$other"
)

root=''
[ -f "$target_file" ] && IFS= read -r root < "$target_file"
case $root in
  /*) usable "$root" || root='' ;;
  *) root='' ;;
esac
[ -n "$root" ] || root=$(find_tile)

if [ -n "$root" ]; then
  appdir=${root%/share/7thdroid}
  if [ "$appdir" != "$root" ] && [ -f "$appdir/AppRun" ]; then
    export APPDIR=$appdir
    exec bash "$APPDIR/AppRun" "$@"
  fi
  exec bash "$root/7thdroid.sh" "$@"
fi

message="7thDroid isn't installed any more. Add it again in DroidDeck, open it once, then try again."
printf '%s\n' "$message" >&2
# GTK does not read controllers, so A and B are read from the gamepad devices.
python3 -I -c '
import glob, os, struct, sys, time
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

if not Gtk.init_check(sys.argv)[0]:
    sys.exit(1)
window = Gtk.Window(title="7thDroid")
window.connect("destroy", Gtk.main_quit)
window.connect("key-press-event", lambda w, e: e.keyval == Gdk.KEY_Escape and Gtk.main_quit())
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=32)
box.set_halign(Gtk.Align.CENTER)
box.set_valign(Gtk.Align.CENTER)
label = Gtk.Label()
label.set_markup("<span size=\"x-large\">%s</span>" % GLib.markup_escape_text(sys.argv[1]))
label.set_line_wrap(True)
label.set_max_width_chars(44)
label.set_justify(Gtk.Justification.CENTER)
button = Gtk.Button(label="OK")
button.set_size_request(240, 72)
button.set_halign(Gtk.Align.CENTER)
button.connect("clicked", Gtk.main_quit)
box.add(label)
box.add(button)
window.add(box)

pads = []
for path in glob.glob("/dev/input/event*"):
    try:
        pads.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK))
    except OSError:
        pass
event = struct.Struct("llHHi")
opened = time.monotonic()
def poll():
    for fd in list(pads):
        try:
            data = os.read(fd, event.size * 64)
        except BlockingIOError:
            continue
        except OSError:
            data = b""
        if not data:
            pads.remove(fd)
            os.close(fd)
            continue
        for offset in range(0, len(data) - event.size + 1, event.size):
            kind, code, value = event.unpack_from(data, offset)[2:]
            # the press that started this from Steam must not dismiss it
            if kind == 1 and code in (304, 305) and value == 1 and time.monotonic() - opened > 1:
                Gtk.main_quit()
    return True
GLib.timeout_add(50, poll)

window.fullscreen()
window.show_all()
button.grab_focus()
Gtk.main()
' "$message"
exit 1
EOF
}

# install_app_launcher - writes $APP_LAUNCHER, unless it is already current.
install_app_launcher() {
  local temp=$APP_LAUNCHER.$$
  if app_launcher_script > "$temp"; then
    if cmp -s -- "$temp" "$APP_LAUNCHER" && [ -x "$APP_LAUNCHER" ]; then
      rm -f -- "$temp"
      return 0
    fi
    chmod +x "$temp" && mv -f -- "$temp" "$APP_LAUNCHER" && return 0
  fi
  rm -f -- "$temp"
  return 1
}

# write_app_launcher - points Steam's "7thDroid" entry at this 7thDroid, tile or checkout.
write_app_launcher() {
  info "Steam launcher: $APP_LAUNCHER"
  if [ "$DRY_RUN" = 1 ]; then
    info "Would point $APP_NAME's Steam entry at $ROOT_DIR."
    return 0
  fi
  mkdir -p "$DATA_DIR"
  cp -f "$ASSETS_DIR/7thdroid.png" "$ICON"
  if ! write_steam_target "$ROOT_DIR" || ! install_app_launcher; then
    die "The Steam launcher could not be written. See the log."
  fi
}

# refresh_steam_launcher - run when the app opens. A tile makes itself what the Steam entry opens, and
# brings the entry's script up to date. Never stops the app from opening.
refresh_steam_launcher() {
  [ "$DRY_RUN" != 1 ] && is_tile_root "$ROOT_DIR" && [ -f "$APP_LAUNCHER" ] || return 0
  if ! write_steam_target "$ROOT_DIR" || ! install_app_launcher; then
    warn "Could not point the Steam entry at this $APP_NAME."
  fi
  return 0
}

# Is 7thDroid in Steam's library?
has_steam_shortcut() {
  local -a roots
  [ -f "$SHORTCUTS_TOOL" ] || return 1
  mapfile -t roots < <(steam_roots)
  python "$LIB_DIR/steam_shortcut.py" has "$SHORTCUTS_TOOL" "$APP_LAUNCHER" "${roots[@]}" 2>/dev/null
}

# Takes 7thDroid, and 0.2.0's "7th Heaven" entry, out of every Steam client that has them.
remove_steam_shortcuts() {
  local -a roots
  mapfile -t roots < <(steam_roots)
  run python "$LIB_DIR/steam_shortcut.py" remove "$SHORTCUTS_TOOL" "$LAUNCHER" "${roots[@]}" >/dev/null \
    && run python "$LIB_DIR/steam_shortcut.py" remove "$SHORTCUTS_TOOL" "$APP_LAUNCHER" "${roots[@]}" >/dev/null
}

# steam_client_label ROOT - the client's name as the user knows it.
steam_client_label() {
  if [ "$1" = "$(steam_x64_root)" ] && [ "$1" != "$STEAM_ROOT" ]; then
    echo "Steam (x86_64)"
  else
    echo "Steam (arm64)"
  fi
}

# add_steam_shortcut [ask] - adds 7thDroid to every Steam client that has been signed in, since DroidDeck
# shows the shortcuts of whichever client is selected. Steam rewrites its shortcuts when it exits, so it
# has to be closed. With "ask", a running Steam is a question to close it and retry; without, the entry
# is left for later.
add_steam_shortcut() {
  [ "$HAVE_SHORTCUTS_TOOL" = 1 ] || { warn "droiddeck-steam-shortcuts is missing; skipping the Steam shortcut."; return 1; }
  while steam_running; do
    if [ "${1:-}" != ask ]; then
      info "Steam is running, so $APP_NAME was not added to Steam. Add it later with Manage > Add to Steam."
      return 1
    fi
    warn "Steam is running. It rewrites its shortcuts when it exits, so it has to be closed first."
    if [ "$ASSUME_YES" = 1 ] || ! ask_yn "Close Steam now, then answer yes to retry (no skips this step)" y; then
      info "Skipped."
      return 1
    fi
  done
  info "Steam: non-Steam game \"$APP_NAME\""
  [ "$DRY_RUN" = 1 ] && return 0
  local id root
  local -a roots
  mapfile -t roots < <(steam_roots)
  remove_steam_shortcuts 2>/dev/null || true
  id=$(python "$LIB_DIR/steam_shortcut.py" add "$SHORTCUTS_TOOL" "$APP_NAME" "$APP_LAUNCHER" "$DATA_DIR" "$ICON" "${roots[@]}") \
    || { warn "Could not add the Steam shortcut."; return 1; }
  debug "Steam shortcut id $id"
  while IFS= read -r root; do
    [ -n "$root" ] && info "Added to $(steam_client_label "$root")."
  done < <(python "$LIB_DIR/steam_shortcut.py" roots "$SHORTCUTS_TOOL" "${roots[@]}")
  info "If Steam starts it with Proton, turn off Properties > Compatibility for it: it is a Linux script."
}

want_entry() {
  case ${!1} in
    1) return 0 ;;
    0) return 1 ;;
  esac
  ask_yn "$2" "${3:-y}"
}
