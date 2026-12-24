"""What 7thDroid's window shows, without GTK: kept apart from lib/ui_gtk.py so it is tested anywhere."""

import fnmatch
import os
import re


def friendly_path(path):
    """Android's shared storage as people know it: Downloads/..., Documents/..., Phone storage/..."""
    for prefix, name in (("/root/Storage/Download", "Downloads"), ("/root/Storage/Documents", "Documents"),
                         ("/root/Storage", "Phone storage")):
        if path == prefix or path.startswith(prefix + "/"):
            return name + path[len(prefix):]
    return path


def task_env(env):
    """ENV for a task's process: without Steam's overlay, which Steam preloads into all it starts.

    In a shell script it writes a line to the log for each subshell that ends. The game needs it, so
    lib/launch.sh gets the original LD_PRELOAD in SEVENTHDROID_GAME_PRELOAD to start the game with."""
    env = dict(env)
    env.pop("SEVENTHDROID_GAME_PRELOAD", None)
    preload = env.get("LD_PRELOAD", "")
    libraries = [entry for entry in re.split(r"[:\s]+", preload) if entry]  # ld.so takes both separators
    kept = [entry for entry in libraries if os.path.basename(entry) != "gameoverlayrenderer.so"]
    if kept != libraries:
        env["SEVENTHDROID_GAME_PRELOAD"] = preload
        env["LD_PRELOAD"] = ":".join(kept)
        if not kept:
            del env["LD_PRELOAD"]
    return env


def list_folder(path, patterns, want_files, show_hidden=False):
    """(folders, files) in PATH, sorted without regard to case. Files only when WANT_FILES, and only those
    matching one of PATTERNS (fnmatch, case-sensitive like the patterns 7thDroid sends) when any are given."""
    folders, files = [], []
    try:
        names = os.listdir(path)
    except OSError:
        return folders, files
    for name in names:
        if name.startswith(".") and not show_hidden:
            continue
        full = os.path.join(path, name)
        if os.path.isdir(full):
            folders.append(name)
        elif want_files and (not patterns or any(fnmatch.fnmatchcase(name, p) for p in patterns)):
            files.append(name)
    return sorted(folders, key=str.casefold), sorted(files, key=str.casefold)


def human_size(size):
    """1536 -> '1.5 KB'."""
    if size < 1024:
        return "%d bytes" % size
    for unit in ("KB", "MB", "GB"):
        size /= 1024.0
        if size < 1024 or unit == "GB":
            return "%.1f %s" % (size, unit)
    return ""


def cancel_words(args):
    """(button label, result title) for a task that can be cancelled; ("", "") for the others."""
    if "--install-ffnx" in args:
        return "Cancel FFNx install", "FFNx installation cancelled"
    if "--install" in args:
        return "Cancel installation", "Installation cancelled"
    return "", ""


def setup_steps(status, steam_shortcut, steam_skipped):
    """The first-run steps as dictionaries; only steam is optional."""
    return [
        {"key": "game", "title": "FINAL FANTASY VII",
         "done": bool(status.get("installed")), "optional": False},
        {"key": "ffnx", "title": "FFNx",
         "done": status.get("ffnx_state") == "current", "optional": False},
        {"key": "steam", "title": "Steam shortcut",
         "done": bool(steam_shortcut or steam_skipped), "optional": True},
    ]


def setup_required_done(steps):
    """True when every step that is not optional is done."""
    return all(step["done"] for step in steps if not step["optional"])


def setup_next(steps):
    """The first unfinished step, optional ones included, or None."""
    for step in steps:
        if not step["done"]:
            return step
    return None


LOG_EXCERPT_LINES = 100
LOG_EXCERPT_BYTES = 256 * 1024


def log_excerpt(path, lines=LOG_EXCERPT_LINES, max_bytes=LOG_EXCERPT_BYTES):
    """The last LINES lines of PATH, and whether anything before them was left out.

    Reads only the end of the file, so a big log stays cheap. A read that starts mid-line drops that
    partial line rather than showing half of it."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            start = max(0, f.tell() - max_bytes)
            f.seek(start)
            data = f.read()
    except OSError:
        return "", False
    text = data.decode("utf-8", "replace")
    truncated = start > 0
    rows = text.splitlines()
    if truncated and rows:
        rows = rows[1:]
    if len(rows) > lines:
        rows = rows[-lines:]
        truncated = True
    return "\n".join(rows), truncated


STEP_MARK = "==> "  # step() in lib/common.sh


# The launch log's snapshot for problem reports (render_text in lib/launch_info.py): this line, then over
# 200 lines indented further than any other output.
DETAILS_START = "    Launch details ("
DETAILS_INDENT = " " * 6


def without_details(text, inside=False):
    """TEXT, whole lines of a task's log, without the launch details. INSIDE says whether it starts among
    them; returns (the rest, whether it ends among them)."""
    kept = []
    for line in text.split("\n")[:-1]:
        if line.startswith(DETAILS_START):
            inside = True
        elif not inside or (line.strip() and not line.startswith(DETAILS_INDENT)):
            inside = False
            kept.append(line + "\n")
    return "".join(kept), inside


def log_lines(text, last=None):
    """Whole lines of a task's log as (line, is a step) for its page: a step loses its mark and gets one
    blank line above it. Of a line redrawn with carriage returns only the final version counts. LAST is
    the line shown before these, None at the top."""
    shown = []
    for raw in text.split("\n")[:-1]:
        line = raw.rstrip("\r").rpartition("\r")[2].rstrip()
        step = line.startswith(STEP_MARK)
        if step:
            line = line[len(STEP_MARK):]
            if last:
                shown.append(("", False))
        elif not line and not last:
            continue
        shown.append((line, step))
        last = line
    return shown


def tabs_fit(widths, spacing, available):
    """True when tab buttons WIDTHS wide, SPACING apart, fit in AVAILABLE pixels."""
    if not widths:
        return True
    return sum(widths) + spacing * (len(widths) - 1) <= available


def tab_label(name, badges):
    """The text of a tab: its name, and its badge (a count or '!') after it when it has one."""
    badge = (badges or {}).get(name)
    return "%s %s" % (name, badge) if badge else name


def pill_badge(names, index, badges):
    """The badge shown on the collapsed tab pill: the text of the first badge on a tab other than
    the current one, or '' (the current tab's own badge is already visible on the page)."""
    for position, name in enumerate(names):
        if position != index and (badges or {}).get(name):
            return badges[name]
    return ""


def downloads_badge(counts):
    """The Downloads tab's badge from the queue's counts: the number of downloads still to do, a '!'
    when one failed, both ("2 !") when both, else ''."""
    parts = []
    if counts.get("active"):
        parts.append(str(counts["active"]))
    if counts.get("failed"):
        parts.append("!")
    return " ".join(parts)
