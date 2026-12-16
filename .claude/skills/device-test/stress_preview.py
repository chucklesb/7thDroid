#!/usr/bin/env python3
"""Walk the real app window through mod pages, over and over, to look for a crash.

    python3 -I stress_preview.py <lib dir> [--mods m01,m02 | --mods installed] [--favour ID]
        [--catalog] [--cycles 200] [--dwell-min 0] [--dwell-max 2500] [--gap 300] [--turn]

Run it where 7thdroid.sh would start the app (a DroidDeck `run` session, with the same HOME and
XDG_* folders as the scratch home, or none for the real install), in place of `7thdroid.sh`. It turns
the fault handler on the way app.main() does, so a crash leaves a Python stack on stderr (the
session's session.log). It only looks at pages: nothing is installed, changed or saved.

Each cycle picks a mod (FAVOUR half of the time when given, else any of --mods; "installed" is every
mod of the current profile), opens its Installed-mods page, or with --catalog sometimes its catalog
page, stays a random time between --dwell-min and --dwell-max ms (a short stay leaves the page
before its preview arrives), then leaves by one of: the Installed list, the menu, or straight on to
the next mod's page, as the "Open Installed mods" row does. --turn also resizes the window between
landscape and portrait shapes while the page is up (only meaningful with SEVENTHDROID_UI_WINDOWED=1;
a full-screen window ignores it). Every step is appended to 7thdroid.log as "stress: ..." and
printed to stderr, so the last line says how far a run got; "done" ends a run that did not crash.
"""

import argparse
import os
import random
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lib")
    parser.add_argument("--mods", default="installed")
    parser.add_argument("--favour", default="")
    parser.add_argument("--catalog", action="store_true", help="also visit catalog pages")
    parser.add_argument("--cycles", type=int, default=200)
    parser.add_argument("--dwell-min", type=int, default=0, help="ms on a page, at least")
    parser.add_argument("--dwell-max", type=int, default=2500, help="ms on a page, at most")
    parser.add_argument("--gap", type=int, default=300, help="ms on the list between pages")
    parser.add_argument("--turn", action="store_true", help="resize the window while a page is up")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    sys.path.insert(0, os.path.abspath(args.lib))

    import app
    from gi.repository import GLib, Gtk

    rng = random.Random(args.seed)
    app.reset_log()
    app.start_fault_log()
    window = app.App()
    cycle = [0]

    def say(text):
        print(text, file=sys.stderr, flush=True)
        with open(window.task_log(), "a", encoding="utf-8") as f:
            f.write("stress: %s\n" % text)

    def mod_ids():
        if args.mods != "installed":
            return [m for m in args.mods.split(",") if m]
        try:
            return [m.id for m in window.shop().installed_view().mods]
        except Exception as e:  # the profile is not readable: nothing to visit
            say("cannot list the installed mods: %r" % (e,))
            return []

    def open_page():
        cycle[0] += 1
        ids = mod_ids()
        if cycle[0] > args.cycles or not ids:
            say("done after %d cycles" % (cycle[0] - 1))
            Gtk.main_quit()
            return False
        mod = args.favour if args.favour and rng.random() < 0.5 else rng.choice(ids)
        catalog = args.catalog and rng.random() < 0.4
        say("cycle %d: %s page of %s" % (cycle[0], "catalog" if catalog else "installed", mod))
        try:
            (window.show_catalog_mod if catalog else window.show_mod)(mod)
        except Exception as e:  # a page that cannot be built is a finding too
            say("  page failed: %r" % (e,))
        dwell = rng.randint(args.dwell_min, args.dwell_max)
        if args.turn:
            GLib.timeout_add(dwell // 2, turn)
        GLib.timeout_add(dwell, leave_page)
        return False

    def turn():
        width, height = window.win.get_size()
        window.win.resize(height, width)
        return False

    def leave_page():
        way = rng.choice(("list", "list", "menu", "next"))
        say("  leave by %s" % way)
        if way == "next":
            return open_page()
        (window.show_installed if way == "list" else window.show_menu)()
        GLib.timeout_add(args.gap, open_page)
        return False

    GLib.timeout_add(2000, open_page)  # the window settles first
    Gtk.main()


if __name__ == "__main__":
    main()
