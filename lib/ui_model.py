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


def group_tabs(items):
    """Menu items [{"label", "tab"}] -> [(tab, [(index, label), ...])], tabs in order of first appearance.
    The index is the item's place in ITEMS, which is what the menu answers with."""
    tabs = []
    for index, item in enumerate(items):
        tab = item.get("tab") or "Menu"
        for name, entries in tabs:
            if name == tab:
                entries.append((index, item["label"]))
                break
        else:
            tabs.append((tab, [(index, item["label"])]))
    return tabs
