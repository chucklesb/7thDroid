"""What 7thDroid's window shows, without GTK: kept apart from lib/ui_gtk.py so it is tested anywhere."""

import fnmatch
import os


def friendly_path(path):
    """Android's shared storage as people know it: Downloads/..., Documents/..., Phone storage/..."""
    for prefix, name in (("/root/Storage/Download", "Downloads"), ("/root/Storage/Documents", "Documents"),
                         ("/root/Storage", "Phone storage")):
        if path == prefix or path.startswith(prefix + "/"):
            return name + path[len(prefix):]
    return path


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
    if "--install" in args:
        return "Cancel installation", "Installation cancelled"
    return "", ""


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
