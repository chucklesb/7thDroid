#!/usr/bin/env python3
"""Open choice popups, scroll them and close them mid-fade, over and over, in the real app window.

    MALLOC_PERTURB_=165 python3 -I popup_stress.py <lib dir> [--cycles 400] [--seed 1]

Run it where 7thdroid.sh would start the app (a DroidDeck `run` session, in place of `7thdroid.sh`),
on the real install. GTK 3 starts a 500 ms timer when an overlay scrollbar shows; destroying the
scrolled window while it fades orphans that timer, and it fires on freed memory later. This loop makes
that happen on purpose: a popup with a long list opens, its list scrolls, and it closes within a
random 20-600 ms (the fade-out starts two seconds after the last scroll, so every close is mid-fade).
MALLOC_PERTURB_ fills freed memory, so a stale timer crashes at once instead of reading old bytes.
A build with the fix runs every cycle; one without it dies within a few hundred cycles.

The app turns the fault handler on the way app.main() does, so a crash leaves a Python and C stack on
stderr. Every cycle is printed to stderr; "done" ends a run that did not crash.
"""

import argparse
import gc
import os
import random
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lib")
    parser.add_argument("--cycles", type=int, default=400)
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

    def scroller_of(widget):
        if isinstance(widget, Gtk.ScrolledWindow):
            return widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                found = scroller_of(child)
                if found is not None:
                    return found
        return None

    def open_popup():
        cycle[0] += 1
        if cycle[0] > args.cycles:
            say("done after %d cycles" % (cycle[0] - 1))
            GLib.timeout_add(3000, Gtk.main_quit)  # the stale timers get their chance
            return False
        options = [(n, "Option %02d of a long list" % n) for n in range(rng.randint(20, 80))]
        window.choose_value("Stress %d" % cycle[0], options, 0, lambda value: None, "A list that scrolls")
        GLib.timeout_add(rng.randint(40, 300), scroll_popup)
        return False

    def scroll_popup():
        popup = window.popup["widget"] if window.popup else None
        scroller = scroller_of(popup) if popup is not None else None
        if scroller is not None:
            adjustment = scroller.get_vadjustment()
            adjustment.set_value(rng.uniform(0, max(0.0, adjustment.get_upper() - adjustment.get_page_size())))
        GLib.timeout_add(rng.randint(20, 600), close_popup)
        return False

    def close_popup():
        way = rng.choice(("cancel", "cancel", "pad"))
        if way == "pad":
            window.pad_action("cancel")
        else:
            window.cancel()
        if cycle[0] % 25 == 0:
            gc.collect()
            say("cycle %d" % cycle[0])
        GLib.timeout_add(rng.randint(20, 300), open_popup)
        return False

    GLib.timeout_add(2000, open_popup)  # the window settles first
    Gtk.main()


if __name__ == "__main__":
    main()
