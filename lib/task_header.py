#!/usr/bin/env python3
"""The facts every log starts with, so a log says what it is about without the reader asking.

    task_header.py header TASK [--dry-run]    a "Task details" block for a task's log
    task_header.py facts                      the same shared facts as "Label: value" lines (Save logs' info.txt)

The shared facts are the 7thDroid and DroidDeck versions, the system, how 7thDroid was started and the
DroidDeck session it runs in. A launch has a longer report of its own (launch_info.py), so launches do
not print this header. Nothing here may fail a task: a fact that cannot be read is left out.
"""
import argparse
import os
import platform
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_info  # noqa: E402
import launch_info  # noqa: E402

TASK_NAMES = {
    "install": "Install or update",
    "install-ffnx": "FFNx install",
    "uninstall": "Uninstall",
    "backup": "Backup",
    "restore": "Restore",
    "save-logs": "Save logs",
    "steam-shortcut": "Steam shortcut",
    "play": "Launch",
}
# These act on an existing install, so they say which one.
INSTALL_TASKS = ("install", "install-ffnx", "uninstall", "backup", "restore", "steam-shortcut")


def task_name(task, dry_run=False):
    name = TASK_NAMES.get(task, task)
    return name + (" (dry run)" if dry_run else "")


def shared_facts(env=None, now=None):
    """(label, value) pairs for what is true of every task: versions, system, how it was started."""
    env = dict(os.environ if env is None else env)
    now = time.time() if now is None else now
    facts = [("7thDroid", build_info.version_text() + (" (AppImage)" if env.get("SEVENTHDROID_APPIMAGE") else ""))]
    uname = platform.uname()
    facts.append(("System", " ".join(part for part in (uname.system, uname.release, uname.machine) if part)))
    session = launch_info.safely("DroidDeck session", launch_info.droiddeck_session, env, now)
    if session.get("unreadable") or not session:
        facts.append(("DroidDeck", "no session log folder to read its version from"))
        facts.append(("Started from", launch_info.launch_kind({}, env)))
        return facts
    facts.append(("DroidDeck", "%s, %s" % (session.get("app_version", "?"), session.get("session_mode", "?"))))
    facts.append(("Started from", launch_info.launch_kind(session, env)))
    facts.append(("Session", "%s (%s %s), %s" % (session.get("folder", "?"), session.get("mode", "?"),
                                                  session.get("command", ""), session.get("size", "?"))))
    return facts


def free_space(path):
    """A readable free-space figure for the disk PATH is on, or nothing."""
    while path and not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            return ""
        path = parent
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return ""
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if free < 1024 or unit == "TB":
            return "%d %s" % (free, unit) if unit == "bytes" else "%.1f %s" % (free, unit)
        free /= 1024.0
    return ""


def earlier_install(env=None):
    """What install.env says about the install the task starts from (empty when there is none)."""
    from manager import paths, workshop
    facts = launch_info.install_env(os.path.join(paths.data_dir(), "install.env"))
    if not facts.get("FF7_VERSION") and not facts.get("COMPATDATA"):
        return "", ""
    version = facts.get("FF7_VERSION", "?")
    text = "%s [%s], %s%s" % (workshop.release_label(version), version, facts.get("SOURCE_KIND", "?"),
                              ", app " + facts["APPID"] if facts.get("APPID") else "")
    prefix = os.path.basename(facts.get("COMPATDATA", "").rstrip("/")) or "?"
    return text, prefix


def header_lines(task, dry_run=False, env=None, now=None):
    now = time.time() if now is None else now
    lines = ["Task details (%s)" % time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(now))]

    def line(label, value):
        lines.append("  %-14s %s" % (label + ":", value))
    line("Task", task_name(task, dry_run))
    for label, value in shared_facts(env, now):
        line(label, value)
    if task in INSTALL_TASKS:
        try:
            ff7, prefix = earlier_install(env)
        except Exception:  # a task must never fail on its own header
            ff7 = prefix = ""
        line("Install", "FF7 %s, prefix %s" % (ff7, prefix) if ff7 else "none found")
    try:
        from manager import paths
        space = free_space(paths.data_dir())
    except Exception:
        space = ""
    if space:
        line("Free space", space + " (on the disk with 7thDroid's data)")
    return lines


def main(argv):
    parser = argparse.ArgumentParser(prog="task_header.py")
    sub = parser.add_subparsers(dest="command", required=True)
    head = sub.add_parser("header")
    head.add_argument("task")
    head.add_argument("--dry-run", action="store_true")
    sub.add_parser("facts")
    args = parser.parse_args(argv[1:])
    if args.command == "header":
        print("\n".join(header_lines(args.task, args.dry_run)))
    else:
        print("\n".join("%s: %s" % pair for pair in shared_facts()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
