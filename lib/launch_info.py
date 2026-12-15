#!/usr/bin/env python3
"""What a launch was given, for a bug report: versions, how it was started, the DroidDeck session, the
screen, the mods, 7thDroid's settings and the FFNx settings the game got.

    launch_info.py snapshot COMPATDATA STATE_DIR [--proton NAME] [--ffnx-state STATE] [--steam]
                            [--vanilla] [--detailed] [--dry-run]

Prints a text block (the launch log keeps it) and writes STATE_DIR/launch-info.json, the same facts for
tools. Nothing here may fail a launch: a fact that cannot be read is reported as "unknown", and a
section that raises is reported as unreadable.

DroidDeck's settings are not visible to a guest. What it does write into the session's log folder is
read instead: device.txt (app version, session mode), session.log (how the session was started) and
graphics-report.txt (drivers, frame generation, Mali bridge). Other DroidDeck settings, such as zero-copy
presentation, are in none of them and are left out.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_info  # noqa: E402
import ffnx  # noqa: E402
import log_index  # noqa: E402
import screen  # noqa: E402

INFO_FILE = "launch-info.json"
# Environment names worth reading in a report: DroidDeck's session setup, gamescope's and Steam's.
ENV_PREFIXES = ("DROIDDECK_", "GAMESCOPE_", "STEAM", "SteamGameId", "SteamAppId", "SteamOverlay", "BL_",
                "APPIMAGE")
ENV_NAMES = ("DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "WINEDLLOVERRIDES",
             "SEVENTHDROID_RUNTIME_DEBUG",
             # DroidDeck's session: size, device, driver and sync settings (it sets many more, such as
             # download URLs and process lists, that say nothing about how the game runs).
             "DD_WIDTH", "DD_HEIGHT", "DD_REFRESH", "DD_DEVICE_NAME", "DD_SOC_NAME", "DD_VK_DRIVER",
             "DD_VALVE_PROTON", "DD_SYNC", "DD_SYNC_FALLBACK", "DD_FSYNC_FIRST", "DD_ZRAM", "DD_PACE_CORES",
             "DD_GAMESCOPE_REALTIME", "DD_STEAM_LANGUAGE")
# Never printed, whatever their prefix: tokens and Steam's own secrets.
ENV_HIDDEN = re.compile(r"(TOKEN|SECRET|PASSWORD|KEY|SENTINEL)", re.I)
DEVICE_KEYS = {"Session mode": "session_mode", "Version": "app_version", "App build": "app_build",
               "Panel refresh modes": "panel_refresh_modes", "Panel refresh now": "panel_refresh",
               "Session refresh": "session_refresh"}
GRAPHICS_KEYS = {"path": "path", "driver mode": "driver_mode", "display driver (compositor)": "display_driver",
                 "runtime driver": "runtime_driver", "frame generation": "frame_generation",
                 "mali bridge setting": "mali_bridge"}
SESSION_MODES = {"run": "app tile or program", "lxqt": "desktop", "steam": "Steam"}


# ---- DroidDeck's session folder ------------------------------------------------------------------

def parse_device(text):
    """The labelled lines of device.txt that matter: 'Label    value'."""
    found = {}
    for line in text.splitlines():
        for label, key in DEVICE_KEYS.items():
            if line.startswith(label) and key not in found:
                rest = line[len(label):]
                if rest[:1] in (" ", "\t"):
                    found[key] = rest.strip()
    return found


def parse_session(text):
    """How the session started, from session.log: its mode and command, and its size."""
    found = {}
    for line in text.splitlines()[:12]:
        match = re.search(r"droiddeck-session .* mode=(\w+)\s*(.*)$", line)
        if match and "mode" not in found:
            found["mode"], found["command"] = match.group(1), match.group(2).strip()
        match = re.match(r"== uid=\d+ size=(\d+x\d+)", line)
        if match:
            found["size"] = match.group(1)
    return found


def parse_graphics(text):
    """'key: value' lines of graphics-report.txt that matter."""
    found = {}
    for line in text.splitlines():
        key, sep, value = line.partition(": ")
        if sep and key in GRAPHICS_KEYS and GRAPHICS_KEYS[key] not in found:
            found[GRAPHICS_KEYS[key]] = value.split(" (")[0].strip() if key == "frame generation" else value.strip()
    return found


def read_text(path, limit=1 << 20):
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def droiddeck_session(env, now):
    """What the newest DroidDeck session that began before NOW says about itself."""
    root = log_index.droiddeck_log_dir(env)
    folder = None
    for start, path in log_index.sessions(root):
        if start <= now:
            folder = path
    if folder is None:
        return {}
    info = {"folder": os.path.basename(folder)}
    info.update(parse_device(read_text(os.path.join(folder, "device.txt"))))
    info.update(parse_session(read_text(os.path.join(folder, "session.log"))))
    info.update(parse_graphics(read_text(os.path.join(folder, "graphics-report.txt"))))
    return info


def launch_kind(session, env):
    """How 7thDroid was started: Steam, the desktop, or an app tile. The session says it; Steam's own
    variables are the fallback when no session folder can be read."""
    if env.get("SteamGameId") or env.get("SteamOverlayGameId"):
        return "Steam"
    return SESSION_MODES.get(session.get("mode", ""), "unknown")


def selected_env(env, everything=False):
    """The environment variables that bear on how the game runs, or every one with EVERYTHING (detailed
    logs). Names that look like secrets are hidden either way, and Save logs redacts the rest."""
    out = {}
    for name in sorted(env):
        if everything or name in ENV_NAMES or name.startswith(ENV_PREFIXES):
            out[name] = "<hidden>" if ENV_HIDDEN.search(name) else env[name][:200]
    return out


# ---- the game side ----------------------------------------------------------------------------------

def reduce_toml(text):
    """FFNx.toml as 'key = value' lines only: comments, blank lines and extra whitespace removed."""
    lines = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, rest = stripped.partition("=")
        if not sep:
            lines.append(stripped)  # a [section] header
            continue
        value, _comment = ffnx.split_value(rest.strip())
        lines.append("%s = %s" % (key.strip(), value.strip()))
    return lines


def prefs_report(prefs):
    """Every 7thDroid setting with its value, and whether it differs from the default."""
    from manager import prefs as prefs_module
    out = {}
    for key in (list(prefs_module.CHOICES) + list(prefs_module.SWITCHES) + list(prefs_module.APP_FLAGS)):
        value = prefs.get(key)
        out[key] = {"value": value, "default": value == prefs.default(key)}
    return out


def mods_report(shop):
    view = shop.installed_view()
    # The profile's order is the load order: the loader reads the active mods first to last.
    active = [{"load_order": number, "id": mod.id, "name": mod.name, "version": mod.version}
              for number, mod in enumerate(view.active, start=1)]
    return {"profile": view.profile_name, "active": active, "disabled": len(view.disabled),
            "missing": len(view.missing)}


def ffnx_report(folder, state):
    found = {"state": state or "unknown", "bundle": None, "last_run": None}
    try:
        with open(os.path.join(ffnx.bundle_dir(), "version.json"), encoding="utf-8") as f:
            found["bundle"] = json.load(f).get("tag")
    except (OSError, ValueError, TypeError):
        pass
    match = re.search(r"FFNx driver version ([0-9][0-9.]*)", read_text(os.path.join(folder, "FFNx.log")))
    if match:
        found["last_run"] = match.group(1)
    return found


def install_env(path):
    """KEY=value lines of install.env (written with printf %q, so values are simple words or quoted)."""
    out = {}
    for line in read_text(path).splitlines():
        key, sep, value = line.partition("=")
        if sep and re.fullmatch(r"[A-Z0-9_]+", key):
            out[key] = value.strip("'\"")
    return out


def safely(label, function, *args):
    try:
        return function(*args)
    except Exception as e:  # a launch must never fail on its own diagnostics
        return {"unreadable": "%s: %s" % (label, e)}


def collect(compatdata, state_dir, env=None, now=None, proton=None, ffnx_state=None, steam=False,
            vanilla=False, detailed=False):
    """The facts, as a dict ready for render_text and json."""
    import time
    from manager import paths, prefs as prefs_module, workshop
    import launch
    env = dict(os.environ if env is None else env)
    now = time.time() if now is None else now
    session = droiddeck_session(env, now)
    data = {"time": time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(now)), "epoch": int(now)}
    data["app"] = {"version": build_info.version_text(), "appimage": bool(env.get("SEVENTHDROID_APPIMAGE")),
                   "runtime_debug": env.get("SEVENTHDROID_RUNTIME_DEBUG") == "1", "detailed_logs": bool(detailed)}
    data["launch"] = {"kind": launch_kind(session, env), "steam_overlay": bool(steam), "vanilla": bool(vanilla),
                      "steam_app_id": env.get("SteamAppId", ""), "steam_game_id": env.get("SteamGameId", "")}
    data["droiddeck"] = session or {"unreadable": "no session log folder"}
    data["screen"] = safely("screen", screen.describe, env)
    data["env"] = selected_env(env, detailed)
    data["proton"] = proton or "unknown"
    shop = safely("workshop", lambda: workshop.Workshop(compatdata).load())
    if isinstance(shop, dict):
        data["game"] = shop
        data["mods"] = shop
        folder = ""
    else:
        folder = safely("game folder", launch.game_folder_for, shop)
        if isinstance(folder, dict):
            data["game"], folder = folder, ""
        else:
            facts = install_env(os.path.join(paths.data_dir(), "install.env"))
            data["game"] = {"folder": folder, "version": shop.settings.ff7_version,
                            "release": workshop.release_label(shop.settings.ff7_version),
                            "source": facts.get("SOURCE_KIND", "unknown")}
        data["mods"] = safely("mods", mods_report, shop)
    data["settings"] = safely("settings", prefs_report, prefs_module.Prefs())
    data["ffnx"] = safely("ffnx", ffnx_report, folder, ffnx_state) if folder else {"state": ffnx_state or "unknown"}
    toml = os.path.join(folder, "FFNx.toml") if folder else ""
    data["ffnx_toml"] = reduce_toml(read_text(toml)) if toml else []
    return data


# ---- output ------------------------------------------------------------------------------------------

def render_text(data):
    """The report as lines, for the launch log."""
    def line(label, value):
        return "  %-14s %s" % (label + ":", value)
    lines = ["Launch details (%s)" % data.get("time", "")]
    app, launch_ = data.get("app", {}), data.get("launch", {})
    lines.append(line("7thDroid", "%s%s%s" % (app.get("version", "?"), " (AppImage)" if app.get("appimage") else "",
                                              ", runtime debug" if app.get("runtime_debug") else "")))
    started = launch_.get("kind", "unknown")
    if launch_.get("steam_overlay"):
        started += ", Steam overlay on (app %s, game id %s)" % (launch_.get("steam_app_id") or "?",
                                                                 launch_.get("steam_game_id") or "?")
    lines.append(line("Started from", started + (", without mods" if launch_.get("vanilla") else "")))
    dd = data.get("droiddeck", {})
    if "unreadable" in dd:
        lines.append(line("DroidDeck", dd["unreadable"]))
    else:
        lines.append(line("DroidDeck", "%s, %s" % (dd.get("app_version", "?"), dd.get("session_mode", "?"))))
        lines.append(line("Session", "%s (%s %s), %s" % (dd.get("folder", "?"), dd.get("mode", "?"),
                                                           dd.get("command", ""), dd.get("size", "?"))))
        lines.append(line("Graphics", "%s; display driver %s; runtime driver %s" % (
            dd.get("path", "?"), dd.get("display_driver", "?"), dd.get("runtime_driver", "?"))))
        lines.append(line("Frame gen", "%s; Mali bridge %s" % (
            dd.get("frame_generation", "?"), dd.get("mali_bridge", "?"))))
    lines.append(line("Proton", data.get("proton", "?")))
    game = data.get("game", {})
    if "unreadable" in game:
        lines.append(line("FF7", game["unreadable"]))
    else:
        lines.append(line("FF7", "%s [%s], %s, %s" % (game.get("release", "?"), game.get("version", "?"),
                                                       game.get("source", "?"), game.get("folder", "?"))))
    mods = data.get("mods", {})
    if "unreadable" in mods:
        lines.append(line("Mods", mods["unreadable"]))
    else:
        lines.append(line("Profile", "%s: %d active, %d off, %d missing" % (
            mods.get("profile", "?"), len(mods.get("active", [])), mods.get("disabled", 0), mods.get("missing", 0))))
        if mods.get("active"):
            lines.append("    Active mods in load order:")
        for mod in mods.get("active", []):
            lines.append("    %2d. %s %s [%s]" % (mod["load_order"], mod["name"], mod["version"], mod["id"]))
    ffnx_ = data.get("ffnx", {})
    lines.append(line("FFNx", "%s; bundled %s; last run %s" % (ffnx_.get("state", "?"), ffnx_.get("bundle") or "?",
                                                               ffnx_.get("last_run") or "none")))
    settings = data.get("settings", {})
    if "unreadable" in settings:
        lines.append(line("Settings", settings["unreadable"]))
    else:
        lines.append(line("Settings", "%d, * marks a change from the default" % len(settings)))
        for key, item in sorted(settings.items()):
            lines.append("    %s = %s%s" % (key, item["value"], "" if item["default"] else "  *"))
    lines.append(line("Environment", "every variable, as detailed logs are on" if app.get("detailed_logs") else ""))
    for name, value in data.get("env", {}).items():
        lines.append("    %s=%s" % (name, value))
    lines.append(line("FFNx.toml", "%d settings" % len(data.get("ffnx_toml", []))))
    for entry in data.get("ffnx_toml", []):
        lines.append("    " + entry)
    return lines


def write_json(data, state_dir):
    path = os.path.join(state_dir, INFO_FILE)
    part = path + ".part"
    os.makedirs(state_dir, exist_ok=True)
    with open(part, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(part, path)
    return path


def main(argv):
    parser = argparse.ArgumentParser(prog="launch_info.py")
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("compatdata")
    snap.add_argument("state_dir")
    snap.add_argument("--proton")
    snap.add_argument("--ffnx-state")
    snap.add_argument("--steam", action="store_true")
    snap.add_argument("--vanilla", action="store_true")
    snap.add_argument("--detailed", action="store_true")
    snap.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv[1:])
    data = collect(args.compatdata, args.state_dir, proton=args.proton, ffnx_state=args.ffnx_state,
                   steam=args.steam, vanilla=args.vanilla, detailed=args.detailed)
    print("\n".join(render_text(data)))
    if not args.dry_run:
        write_json(data, args.state_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
