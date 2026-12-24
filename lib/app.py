#!/usr/bin/env python3
"""7thDroid's app: the menu and manager pages, and the parent of its bash tasks.

The app owns the window. A task runs as `bash 7thdroid.sh <task>` and attaches to this window
through the same FIFO protocol lib/ui.sh uses, so install/backup questions and progress appear
here. A task that fails or is cancelled ends; the menu comes back.

Run it from 7thdroid.sh, or directly: python3 lib/app.py
"""

import faulthandler
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import ui_gtk  # noqa: E402
import log_archive  # noqa: E402
import log_index  # noqa: E402
import ui_model  # noqa: E402
from manager import (catalog, catalog_store, controls, dlqueue, install, paths, prefs,
                     preview_cache, workshop)  # noqa: E402
from manager.model import OptionValue  # noqa: E402
from ui_gtk import label, styled  # noqa: E402
import preview_gtk  # noqa: E402

APP_NAME = "7thDroid"
NOT_SET_UP = "%s isn't set up yet." % APP_NAME
# Catalog rows built at first and then added at a time as the list is read.
CATALOG_BATCH = 60
# How long typing in the catalog search rests before the list follows it.
SEARCH_PAUSE_MS = 300


# Tasks that change the library, the game install or FFNx: they wait while mods are downloading.
# `--play` is not one of them (the Play page asks instead); backups, logs and the Steam shortcut
# touch neither the library nor the catalogs.
QUEUE_GATED_TASKS = ("--install", "--install-ffnx", "--restore", "--uninstall")

# The general options kept in settings.xml: (name, title, detail)
GENERAL_OPTIONS = (
    ("AutoActiveNewMods", "Activate newly installed mods automatically",
     "New mods are switched on as soon as they're installed"),
    ("AutoImportMods", "Import mods from library automatically",
     "Mods copied into the library folder are added to the list"),
    ("warn_mod_code", "Warn when mod contains code", "Ask before enabling a mod that can run code"),
    ("AutoSortMods", "Auto sort mods by default", "Load order follows each mod's category"),
    ("AutoUpdateMods", "Auto update mods by default",
     "Installs updates for your mods without asking"),
    ("BypassCompatibility", "Ignore mod compatibility restrictions",
     "Enable mods their authors say don't work together"),
)

CONTROL_SWITCHES = (
    ("enable_analogue_controls", "Analog controls",
     "Move with the left stick in any direction, and turn the camera with the right"),
    ("enable_auto_run", "Auto run",
     "Tilt the left stick a little to walk, or all the way to run"),
    ("enable_inverted_horizontal_camera_controls", "Invert camera left/right",
     "Right stick, in battles and on the world map. Needs Analog controls"),
    ("enable_inverted_vertical_camera_controls", "Invert camera up/down",
     "Right stick, in battles and on the world map. Needs Analog controls"),
)
# These do nothing in FFNx while "Analog controls" is off, so they are grayed out then.
ANALOG_ONLY = ("enable_inverted_horizontal_camera_controls", "enable_inverted_vertical_camera_controls")

DEBUG_SWITCHES = (
    ("show_app_version", "Show 7thDroid version",
     "Shows the build version in the top-right corner of the header"),
    ("ffnx_debug_logging", "Detailed logs",
     "Adds FFNx traces, the mod loader's log, the whole environment and a record of the pages you opened "
     "in 7thDroid to the logs for problem reports; "
     "slows the game a little and makes the logs larger"),
)

def ordinal(number):
    """1st, 2nd, 3rd, 4th, ... 11th, 12th, 13th, 21st."""
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return "%d%s" % (number, suffix)


class App(ui_gtk.Window):
    def __init__(self):
        self.root = os.path.dirname(HERE)
        self.script = os.path.join(self.root, "7thdroid.sh")
        self.status = {}
        self.task = None
        self.task_args = []
        self.task_done = None
        self.task_failed = None
        self.cancel_timer = None
        self.menu_tab = 0
        self.startup_note = None
        self.catalog_cache_store = None
        self.catalog_loading = False
        self.catalog_waiter = None  # what to do once the catalog cache has been read
        self.catalog_search = ""
        self.catalog_limit = CATALOG_BATCH
        self.catalog_category = ""
        self.catalog_language = ""
        self.catalog_install_filter = "all"
        self.catalog_update_filter = "all"
        self.catalog_sort = "name"
        self.catalog_sort_desc = False
        self.catalog_run = None  # the background refresh that is running
        self.catalog_again = None  # the refresh to start once that has ended: {"force", "manual"}
        self.catalog_merge = None  # what a refresh learned about the subscriptions, not saved yet
        self.catalog_result = None  # how the last refresh went, for the Catalogs page
        self.catalog_note = None  # the result of a refresh the user asked for, until a page shows it
        self.catalog_show_timer = None
        self.update_timer = None  # a check for mod updates is waiting for a quiet moment
        self.updates_shown = {}  # the updates the pages were last told about: mod id -> version
        self.updates_told = {}  # the same for the toast: each start tells the player again
        self.toast_timer = None  # the toast about updates is on its way
        self.previews = preview_cache.PreviewCache()
        self.control_edit = None
        self.dlq = None  # the download queue and its runner, made when the library is known
        self.dlq_runner = None
        self.dlq_compat = None
        self.dlq_refresh = False  # a page refresh is waiting for the GTK thread
        self.dl_widgets = {}  # item id -> the widgets of its row on the Downloads tab
        self.catalog_button = None  # (mod id, button) of the catalog page on screen
        self.fifo_dir = tempfile.mkdtemp(prefix="7thdroid-app-")
        request = os.path.join(self.fifo_dir, "req")
        reply = os.path.join(self.fifo_dir, "resp")
        os.mkfifo(request, 0o600)
        os.mkfifo(reply, 0o600)
        super().__init__((request, reply), owner=0, read_write=True, ready=False)
        self.trace_path = self.trace_path or self.ui_trace_path()
        self.win.set_title(APP_NAME)
        self.refresh()
        self.startup_note = None
        self.startup_note = self.auto_import()
        self.keep_game_logs()
        self.show_start()
        self.catalogs_at_start()

    def keep_game_logs(self):
        """Recover the last launch's game and DroidDeck logs, if a killed 7thDroid left them unkept
        (lib/log_archive.py). It runs beside the window: copying must not hold up the first page."""
        folders = self.game_log_folders()
        state = self.status.get("state_dir") or paths.state_dir()
        if not folders:
            return

        def work():
            try:
                log_archive.archive(state, folders, log_index.droiddeck_log_dir())
            except Exception:  # keeping logs is best effort
                pass
        threading.Thread(target=work, name="keep-game-logs", daemon=True).start()

    # ---- status and tasks -------------------------------------------------------------------

    def refresh(self):
        """Read the install's state again. This runs a script, which holds the window up, so it is for
        the app's start and the end of a task: nothing else changes what it reports."""
        env = dict(os.environ)
        env.pop("SEVENTHDROID_UI", None)
        try:
            result = subprocess.run(["bash", self.script, "--status"], env=env,
                                    capture_output=True, text=True, timeout=30)
            if result.returncode != 0:
                raise RuntimeError(result.stderr.strip() or "status failed")
            self.status = json.loads(result.stdout)
        except (OSError, ValueError, RuntimeError) as e:
            self.status = {"installed": False, "status_error": str(e)}

    def ensure_status(self):
        """For a page being opened: read the state only while there is no install to show."""
        if not self.status.get("installed"):
            self.refresh()

    def task_log(self):
        """7thdroid.log: the output of this session's tasks and the window's own diagnostics."""
        state = paths.state_dir()
        os.makedirs(state, exist_ok=True)
        return os.path.join(state, log_index.LOG_NAME)

    def start_task(self, args, on_success=None, on_failure=None):
        if self.task is not None:
            return
        if args and args[0] in QUEUE_GATED_TASKS and self.queue_busy():
            return
        self.drain_replies()
        env = ui_model.task_env(os.environ)
        env["SEVENTHDROID_UI"] = "%d %d %d" % (os.getpid(), self.channel.request_fd,
                                               self.channel.reply_fd)
        env.pop("SEVENTHDROID_UI_HELPER", None)
        log = open(self.task_log(), "a", encoding="utf-8")
        log.write("\n%s 7thdroid.sh %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(args)))
        log.flush()
        try:
            process = subprocess.Popen(["bash", self.script] + args, env=env,
                                       pass_fds=(self.channel.request_fd, self.channel.reply_fd),
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                       close_fds=True, start_new_session=True)
        except OSError as e:
            log.close()
            self.show_message("Could not start 7thDroid's task", str(e))
            return
        log.close()
        self.previews.pause()  # an install or the game gets the network and the disk to itself
        self.hide_toast()
        if args[:1] == ["--uninstall"]:
            # Uninstall removes the cache folder. If it is declined, both start over.
            self.previews.reset()
            if self.catalog_run is not None:
                self.cancel_catalog_run()
        self.task = process.pid
        self.task_args = list(args)
        self.task_done = on_success
        self.task_failed = on_failure
        self.cancelling = False
        self.show(self.waiting_page(), title=APP_NAME, activity=True)
        self.on_cancel = self.request_cancel
        GLib.child_watch_add(process.pid, self.on_task_done)

    def waiting_page(self, text="Working…"):
        """The page shown before a task's first progress report, with a way to stop it."""
        page = super().waiting_page(text)
        cancel = self.task_cancel_label()
        if not cancel:
            return page
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.pack_start(page, True, True, 0)
        outer.pack_start(self.column(self.buttons(self.button(cancel, self.request_cancel)),
                                     scroll=False), False, False, 0)
        return outer

    def task_cancel_label(self):
        if self.task is None or self.cancelling:
            return ""
        return ui_model.cancel_words(self.task_args)[0]

    def request_cancel(self):
        """Ask before stopping the task, so a stray touch does not throw the work away."""
        if self.task is None or self.cancelling:
            return
        _, title = ui_model.cancel_words(self.task_args)
        if not title:
            return
        stop = self.button("Stop", self.cancel_task, primary=True)
        keep = self.button("Keep installing", self.resume_task)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Stop the installation?", "page-title"),
            self.text_card("Partial files from this attempt are removed. What was already installed "
                           "stays as it is.")), True, True, 0)
        page.pack_start(self.column(self.buttons(stop, keep), scroll=False), False, False, 0)
        self.show(page, title=APP_NAME, focus=keep)
        self.on_cancel = self.resume_task

    def resume_task(self):
        """Back from the cancel question, to wherever the task was showing."""
        if self.task is None:
            self.resume_page()
        elif self.progress is not None:
            self.render_progress()
        else:
            self.show(self.waiting_page(), title=APP_NAME, activity=True)
            self.on_cancel = self.request_cancel

    def cancel_task(self):
        """Stop the task and everything it started; the task rolls back its own partial work."""
        if self.task is None or self.cancelling:
            return
        self.cancelling = True
        try:
            os.killpg(self.task, signal.SIGTERM)
        except OSError as e:
            print("could not signal the task: %s" % e, file=sys.stderr)
        self.show(self.waiting_page("Cancelling…"), title=APP_NAME, activity=True)
        self.on_cancel = None
        self.cancel_timer = GLib.timeout_add_seconds(12, self.force_stop)

    def force_stop(self):
        """The task did not stop in time; take its whole session down."""
        self.cancel_timer = None
        if self.task is not None and self.cancelling:
            try:
                os.killpg(self.task, signal.SIGKILL)
            except OSError:
                pass
        return False

    def show_cancelled(self):
        _, title = ui_model.cancel_words(self.task_args)
        title = title or "Task cancelled"
        done = self.button("Continue", self.after_cancel, primary=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label(title, "page-title"),
                                    self.text_card("The task was stopped. You can start it again "
                                                   "when you like.")), True, True, 0)
        page.pack_start(self.column(self.buttons(done), scroll=False), False, False, 0)
        self.show(page, title=APP_NAME, focus=done)
        self.on_cancel = self.after_cancel

    def after_cancel(self):
        """Back to the page the cancelled task was started from: the checklist for a setup step."""
        self.resume_page()

    def drain_replies(self):
        """Drop replies a previous task died before reading, so the next one isn't confused."""
        fd = self.channel.reply_fd
        os.set_blocking(fd, False)
        try:
            while os.read(fd, 65536):
                pass
        except OSError:
            pass
        finally:
            os.set_blocking(fd, True)

    def on_task_done(self, pid, status):
        try:
            code = os.waitstatus_to_exitcode(status)
        except ValueError:
            code = status
        cancelled = self.cancelling and code != 0
        self.cancelling = False
        if self.cancel_timer is not None:
            GLib.source_remove(self.cancel_timer)
            self.cancel_timer = None
        self.task = None
        GLib.idle_add(self.catalogs_after_task, list(self.task_args), code)
        self.pending = None
        self.on_cancel = None
        self.release_pad_after_game()  # a task that died during the game never reported the exit
        self.stop_progress()
        try:
            self.win.show_all()
        except Exception:
            pass
        if cancelled:
            self.task_done = self.task_failed = None
            self.refresh()
            self.show_cancelled()
            return
        callback, self.task_done = self.task_done, None
        failure, self.task_failed = self.task_failed, None
        if code == 0 and callback is not None:
            try:
                callback()
            except Exception:
                import traceback
                traceback.print_exc()
                self.refresh()
                self.resume_page()
            return
        if code != 0 and failure is not None:
            self.refresh()
            try:
                failure(code)
            except Exception:
                import traceback
                traceback.print_exc()
                self.resume_page()
            return
        self.refresh()
        self.resume_page()

    def quit(self):
        if self.dlq_runner is not None:
            self.dlq_runner.stop_for_quit(4)  # a download pauses and carries on next time
        self.win.destroy()
        shutil.rmtree(self.fifo_dir, ignore_errors=True)
        Gtk.main_quit()

    def confirm_quit(self):
        leave = self.button("Exit 7thDroid", self.quit, primary=True)
        stay = self.button("Stay", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lines = [label("Are you sure you want to exit 7thDroid?", "page-title")]
        queue = self.queue()
        if queue is not None and queue.active():
            lines.append(label("Downloads in progress pause and continue next time.", "muted"))
        page.pack_start(self.column(*lines), True, True, 0)
        page.pack_start(self.column(self.buttons(leave, stay), scroll=False), False, False, 0)
        self.show(page, title=APP_NAME, focus=stay)
        self.on_cancel = self.go_back

    # ---- first-run setup --------------------------------------------------------------------

    def go_root(self):
        self.show_start()

    def show_start(self):
        self.history.reset()
        if self.setup_needed():
            self.show_setup()
        else:
            self.show_menu()

    def setup_steps(self):
        return ui_model.setup_steps(
            self.status, bool(self.status.get("steam_shortcut")),
            prefs.Prefs().get("setup_steam_skipped"))

    def setup_required_done(self):
        return ui_model.setup_required_done(self.setup_steps())

    def setup_needed(self):
        if not self.status.get("installed"):
            return True
        if prefs.Prefs().get("setup_later"):
            return False
        return not self.setup_required_done()

    def setup_summary(self):
        steps = self.setup_steps()
        required = [step for step in steps if not step["optional"]]
        done = len([step for step in required if step["done"]])
        return "%d of %d setup steps done" % (done, len(required))

    def setup_detail(self, step):
        key = step["key"]
        if key == "game":
            if step["done"]:
                return "%s. Tap to update or repair." % (
                    self.status.get("ff7_release") or "FINAL FANTASY VII is installed")
            return "Choose your copy of FINAL FANTASY VII."
        if key == "ffnx":
            if not self.status.get("installed"):
                return "Install the game first."
            tag = self.status.get("ffnx_bundle_tag")
            included = ("FFNx %s is included." % tag if tag else "The bundled FFNx is included.")
            state = self.status.get("ffnx_state")
            if state == "current":
                return "Installed. " + included
            if state == "old":
                return "An older FFNx is installed; tap to update it. " + included
            if state == "stale":
                return "A different build of FFNx is installed; tap to replace it. " + included
            if self.status.get("ffnx_bundle"):
                return "Not installed yet. " + included
            return "Not installed yet, and 7thDroid's bundled FFNx is missing."
        if key == "steam":
            if not self.status.get("installed"):
                return "Install the game first."
            if self.status.get("steam_shortcut"):
                return "7thDroid is in Steam's library."
            if not self.status.get("shortcuts_tool"):
                return "DroidDeck's Steam shortcut helper is missing."
            return "Optional: add 7thDroid to Steam for the overlay and achievements."
        return ""

    def setup_action(self, step):
        key = step["key"]
        if key == "game":
            return self.setup_install_game
        if key == "ffnx":
            return self.setup_install_ffnx if self.status.get("installed") else None
        if key == "steam":
            if (not self.status.get("installed") or step["done"]
                    or not self.status.get("shortcuts_tool")):
                return None
            return self.setup_add_steam
        return None

    def show_setup(self, note=None):
        self.ensure_status()
        if not self.status.get("installed"):
            self.history.reset()  # nothing to go back to until the game is installed
        steps = self.setup_steps()
        required_done = ui_model.setup_required_done(steps)
        next_step = ui_model.setup_next(steps)
        content = [label("Set up 7thDroid", "page-title"),
                   label("FINAL FANTASY VII and FFNx. Only the game is required.",
                         "muted")]
        if self.status.get("status_error"):
            content.append(self.hero("!", "Could not read the install",
                                     self.status["status_error"], ready=False))
        if note:
            content.append(self.text_card(note))
        for index, step in enumerate(steps, 1):
            status = "Done" if step["done"] else (
                "Optional" if step["optional"] else
                ("Next" if step is next_step else "To do"))
            title = "%d. %s" % (index, step["title"])
            action = self.setup_action(step)
            detail = self.setup_detail(step)
            if action is None:
                content.append(self.info_row(title, detail, value=status))
            else:
                content.append(self.row(title, action, detail=detail,
                                        suffix=label(status, "value")))
        primary = None
        secondary = None
        if not self.status.get("installed"):
            primary = self.button("Install FINAL FANTASY VII", self.setup_install_game, primary=True)
            content.append(self.buttons(primary))
            content.append(self.buttons(self.button("Quit", self.confirm_quit)))
        elif not required_done:
            key = next((step["key"] for step in steps
                        if not step["done"] and not step["optional"]), "")
            if key == "ffnx":
                primary = self.button("Install FFNx", self.setup_install_ffnx, primary=True)
            else:
                primary = self.button("Continue setup", self.show_setup, primary=True)
            secondary = self.button("Later", self.later_setup)
            content.append(self.buttons(primary, secondary))
        elif next_step is not None and next_step["key"] == "steam":
            primary = self.button("Add to Steam", self.setup_add_steam, primary=True)
            secondary = self.button("Not now", self.setup_skip_steam)
            content.append(self.buttons(primary, secondary))
        else:
            primary = self.button("Play with mods", self.play, primary=True)
            secondary = self.button("Go to 7thDroid", self.go_to_menu)
            content.append(self.buttons(primary, secondary))
        if self.log_runs():
            content.append(self.row("Save logs", self.save_logs,
                                    detail="A redacted bundle in Documents/7thDroid Logs"))
        self.show(self.column(*content), title=APP_NAME, focus=primary, key="setup",
                  reopen=self.show_setup)
        self.on_cancel = self.setup_cancel

    def setup_cancel(self):
        if self.history.depth > 1:  # opened from Play's "Finish setup"
            self.go_back()
        elif self.status.get("installed"):
            self.later_setup()
        else:
            self.confirm_quit()

    def later_setup(self):
        prefs.Prefs().set("setup_later", True)
        if self.history.depth > 1:
            self.show_menu(0)
        else:
            self.go_to_menu()

    def go_to_menu(self):
        """Leave the checklist for the menu, which becomes the first page."""
        self.history.reset()
        self.show_menu(0)

    def setup_finished(self):
        prefs.Prefs().set("setup_later", False)
        self.refresh()
        self.show_setup()

    def setup_failed(self, _code):
        self.refresh()
        self.show_setup(note="That setup step did not finish. The log has the details; you can "
                             "try again or continue later.")

    def setup_install_game(self):
        self.start_task(["--install"], on_success=self.setup_finished,
                        on_failure=self.setup_failed)

    def setup_install_ffnx(self):
        self.start_task(["--install-ffnx"], on_success=self.setup_finished,
                        on_failure=self.setup_failed)

    def setup_add_steam(self):
        self.start_task(["--steam-shortcut"], on_success=self.setup_finished,
                        on_failure=self.setup_failed)

    def setup_skip_steam(self):
        prefs.Prefs().set("setup_steam_skipped", True)
        self.show_setup(note="The Steam entry is optional. You can add it later from Manage > "
                             "Add to Steam.")

    # ---- menu -------------------------------------------------------------------------------

    def tab_names(self):
        if self.status.get("installed"):
            return ["Play", "Downloads", "Manage", "Settings", "Logs"]
        return ["Install", "Logs"]

    def show_menu(self, index=None, focus_key=None):
        """The tab INDEX of the menu. FOCUS_KEY selects a control by its key (after an action)."""
        if not self.status.get("installed"):
            self.show_setup()
            return
        if index is None:
            index = self.menu_tab or 0
        names = self.tab_names()
        index = max(0, min(index, len(names) - 1))
        self.menu_tab = index
        name = names[index]

        def keep(key, widget):
            """Name WIDGET KEY for the page memory, so coming back to this tab returns to it."""
            widget.nav_key = key
            return widget

        content = getattr(self, "tab_" + name.lower())(keep)
        key = "menu/" + name
        page = self.column(*content)
        if self.history.depth_of(key) > 1:  # a link led here: touch needs a way back too
            column = page
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.pack_start(column, True, True, 0)
            page.pack_start(self.column(self.buttons(self.button("← Back", self.go_back, key="back")),
                                        scroll=False), False, False, 0)
        self.show(page, tabs=names, tab_index=index, on_tab=self.open_tab,
                  title=APP_NAME, key=key, badges=self.tab_badges(),
                  focus=self.find_control(content, focus_key),
                  reopen=lambda: self.show_tab(name), alive=self.is_installed)
        self.on_cancel = self.tab_cancel

    def open_tab(self, index):
        """A tab chosen in the header (LB/RB, a tap, the tab list): the history starts over there."""
        self.history.reset()
        self.show_menu(index)

    def show_tab(self, name):
        names = self.tab_names()
        self.show_menu(names.index(name) if name in names else None)

    def tab_cancel(self):
        """B on a tab: the page that led here, then the Play tab, and there the question to exit."""
        if self.history.depth > 1:
            self.go_back()
        elif self.menu_tab:
            self.open_tab(0)
        else:
            self.confirm_quit()

    def go_home(self):
        """The header's icon: the Play tab from any page, or the setup while that is needed. It does
        nothing while a task runs or waits for an answer, or on a page that can't be left yet."""
        if self.task is not None or self.pending is not None or self.popup is not None \
                or self.on_cancel is None:
            return
        self.menu_tab = 0
        self.go_root()

    def is_installed(self):
        return bool(self.status.get("installed"))

    def menu_row(self, keep, text, callback, detail=None):
        return keep(text, self.row(text, callback, detail=detail))

    def status_card(self, keep):
        if self.status.get("status_error"):
            return self.hero("!", "Could not read the install", self.status["status_error"], ready=False)
        if not self.status.get("installed"):
            return self.hero("1", "Not set up yet",
                             "Choose your copy of FINAL FANTASY VII and %s does the rest." % APP_NAME,
                             ready=False)
        detail = [self.status.get("ff7_release") or "FINAL FANTASY VII"]
        profile = self.profiles_detail()
        if profile:
            detail.append(profile)
        if self.status.get("steam"):
            detail.append("Steam overlay and achievements on")
        return self.hero("✓", "Ready to play", " · ".join(detail))

    def quit_button(self, keep):
        return keep("Quit", self.button("Quit", self.confirm_quit))

    def tab_install(self, keep):
        install_button = keep("Install", self.button(
            "Install", lambda: self.start_task(["--install"]), primary=True))
        return [self.status_card(keep), install_button, self.quit_button(keep)]

    def tab_play(self, keep):
        modded = keep("Play with mods", self.button("Play with mods", self.play, primary=True))
        vanilla = keep("Play without mods", self.button("Play without mods",
                                                        lambda: self.play(vanilla=True)))
        content = [self.status_card(keep)]
        if self.startup_note:
            content.append(self.text_card(self.startup_note))
        content += [self.buttons(modded, vanilla)]
        if not self.setup_required_done():
            content.append(self.menu_row(keep, "Finish setup", self.show_setup,
                                         self.setup_summary()))
        content += [
            self.section("Mods"),
            self.menu_row(keep, "Installed mods", self.show_installed, self.profile_detail()),
            self.menu_row(keep, "Profiles", self.show_profiles, self.profiles_detail()),
            self.menu_row(keep, "Catalogs", self.show_catalogs, self.catalog_detail()),
            self.gap(),  # Quit is not one of the mod pages
            self.quit_button(keep),
        ]
        return content

    def tab_manage(self, keep):
        bundle = self.status.get("ffnx_bundle_tag")
        install_detail = "Run the installer again to refresh 7thDroid's files and FFNx"
        if bundle:
            install_detail += " (FFNx %s)" % bundle
        return [
            self.section("Install"),
            self.menu_row(keep, "Update or repair",
                          lambda: self.start_task(["--install"]),
                          install_detail),
            self.menu_row(keep, "Add to Steam", lambda: self.start_task(["--steam-shortcut"]),
                          "Play from Steam for the overlay and achievements"),
            self.section("Backup"),
            self.menu_row(keep, "Back up", lambda: self.start_task(["--backup"]),
                          "Saves, settings, profiles and, if you like, mods"),
            self.menu_row(keep, "Restore a backup", lambda: self.start_task(["--restore"])),
            self.section("Remove"),
            self.menu_row(keep, "Uninstall", lambda: self.start_task(["--uninstall"]),
                          "Your own game files are not touched"),
        ]

    def game_log_folders(self):
        """The game folder that holds FFNx.log and AppLoader.log, when the install can tell."""
        if not self.status.get("installed"):
            return []
        try:
            import launch
            return [launch.game_folder_for(self.shop())]
        except Exception:  # a broken install must not hide the other logs
            return []

    def log_runs(self):
        """Every run with a log, newest first (lib/log_index.py)."""
        return log_index.runs(self.status.get("state_dir") or paths.state_dir(),
                              self.game_log_folders(), log_index.droiddeck_log_dir(),
                              self.status.get("log") or None)

    def clear_groups(self):
        return log_index.clear_plan(self.status.get("state_dir") or paths.state_dir())

    def confirm_clear_logs(self):
        """Clear logs is all or nothing: everything 7thDroid keeps, after one question that lists it."""
        groups = self.clear_groups()
        if not groups:
            self.show_message("Clear logs", "There are no logs to clear.", save_logs=False)
            return
        lines = ["%s: %s" % (g.label, ui_model.human_size(g.size)) for g in groups]
        text = ("This removes 7thDroid's own logs, %s in all:\n\n%s\n\nThe game's own logs, DroidDeck's logs "
                "and the bundles you saved in Documents are not touched. Save logs first if you want to keep "
                "these." % (ui_model.human_size(sum(g.size for g in groups)), "\n".join(lines)))
        self.confirm("Clear the logs?", text, "Clear logs", self.clear_logs)

    def clear_logs(self):
        cleared, freed, errors = log_index.clear(self.status.get("state_dir") or paths.state_dir())
        text = "Removed %d log%s, %s." % (cleared, "" if cleared == 1 else "s", ui_model.human_size(freed))
        if errors:
            self.error_page("Some logs could not be removed",
                            "%s\n\n%s" % (text, "\n".join(errors[:5])))
            return
        self.show_message("Logs cleared", text, save_logs=False)

    def tab_logs(self, keep):
        content = []
        if self.log_runs():
            content.append(self.menu_row(keep, "View logs", self.show_logs,
                                         "Install, launch and game logs"))
        content.append(self.menu_row(keep, "Save logs", self.save_logs,
                                     "A redacted bundle in Documents/7thDroid Logs"))
        groups = self.clear_groups()
        if groups:
            content.append(self.menu_row(keep, "Clear logs", self.confirm_clear_logs,
                                         "Remove 7thDroid's own logs · %s"
                                         % ui_model.human_size(sum(g.size for g in groups))))
        if not self.status.get("installed"):
            content.append(self.quit_button(keep))
        return content

    def profile_detail(self):
        try:
            w = workshop.Workshop(self.status["compatdata"]).load()
            profile = w.load_profile()
            library = w.load_library()
        except (KeyError, workshop.WorkshopError):
            return None
        installed = library.by_id()
        count = len([item for item in profile.items if item.mod_id in installed])
        if not count:
            return "no mods installed"
        detail = "%s · %d installed" % (profile.name, count)
        updates = len(self.mod_updates())
        if updates:
            detail += " · %d update%s available" % (updates, "" if updates == 1 else "s")
        return detail

    def profiles_detail(self):
        try:
            profile = workshop.Workshop(self.status["compatdata"]).load().load_profile()
        except (KeyError, workshop.WorkshopError):
            return None
        active = len(profile.active_items)
        return "%s · %d active mod%s" % (profile.name, active, "" if active == 1 else "s")

    def catalog_detail(self):
        try:
            subscriptions = self.shop().settings.subscriptions
            sources = self.catalog_cache().sources()
        except (KeyError, workshop.WorkshopError):
            return None
        if not subscriptions:
            return "no subscriptions"
        return "%d subscribed · %d cached" % (len(subscriptions), len(sources))

    # ---- settings ---------------------------------------------------------------------------

    def tab_settings(self, keep):
        try:
            shop = self.shop()
            options = shop.settings.options
            language = shop.game_language()
            preset = shop.settings.game_launch_settings.get("InGameConfigOption", "").strip()
        except (KeyError, workshop.WorkshopError) as e:
            return [self.text_card("Could not read the settings: %s" % e)]
        stored = prefs.Prefs()
        content = []

        def switch(key, title, detail=None, on=None, change=None):
            row = self.switch_row(title, stored.get(key) if on is None else on,
                                  change or (lambda value: self.save_pref(key, value)), detail=detail)
            content.append(keep(key, row))
            return row

        def choice(key, title, detail=None, choices=None, change=None):
            row = self.choice_row(title, choices or prefs.CHOICES[key][1], stored.get(key),
                                  change or (lambda value: self.save_pref(key, value)), detail=detail)
            content.append(keep(key, row))

        content.append(self.section("General"))
        for name, title, detail in GENERAL_OPTIONS:
            if name in prefs.SWITCHES:
                switch(name, title, detail)
            else:
                switch(name, title, detail, on=name in options,
                       change=lambda value, name=name: self.save_option(name, value))
        if shop.settings.ff7_version in workshop.LANGUAGE_EDITIONS:
            content.append(keep("language", self.choice_row(
                "Game language", workshop.GAME_LANGUAGES, language, self.set_game_language,
                description="Mods that don't support the selected language can't be enabled. "
                            "Changing it deactivates the active ones that don't.")))
        else:
            content.append(self.info_row("Game language", "This release is English only", "English"))
        choice("dark_theme", "Theme", choices=((False, "Light"), (True, "Dark")), change=self.set_theme)

        content.append(self.section("Controls"))
        analog_only = []

        def save_analog(value):
            if self.save_pref("enable_analogue_controls", value) is False:
                return False
            for row in analog_only:
                row.set_sensitive(value)
            return True

        for key, title, detail in CONTROL_SWITCHES:
            row = switch(key, title, detail, change=save_analog if key == "enable_analogue_controls" else None)
            if key in ANALOG_ONLY:
                row.set_sensitive(stored.get("enable_analogue_controls"))
                analog_only.append(row)
        content.append(self.menu_row(keep, "Key bindings", self.show_bindings,
                                     os.path.splitext(preset)[0] or "No preset selected"))

        content.append(self.section("Graphics"))
        choice("internal_resolution_scale", "Internal resolution scaler",
               "Multiplies the game's original 640x480. Auto fits your screen; higher is sharper but slower")
        choice("aspect_ratio", "Aspect ratio",
               "Widescreen shows more of the scene; Stretch distorts the picture")
        choice("enable_antialiasing", "Antialiasing",
               "Smooths jagged edges, but can potentially have a large performance impact")
        switch("enable_uncrop", "Vertical uncrop",
               "Shows the strips at the top and bottom that FF7 normally hides")
        switch("enable_anisotropic", "Anisotropic filtering",
               "Keeps distant ground sharp on the world map")
        switch("enable_lighting", "Advanced lighting",
               "Adds real-time lighting and shadows, but can potentially have a large performance impact")
        switch("enable_ntscj_gamut_mode", "NTSC-J gamut mode",
               "Imitates the colors of 1990s Japanese TVs, which FF7 was designed for")
        choice("ff7_field_autosize_text_box", "Auto-size field text box",
               "Fits dialogue boxes to their text")

        content.append(self.section("Debug"))
        for key, title, detail in DEBUG_SWITCHES:
            switch(key, title, detail)

        content.append(self.section("Reset"))
        content.append(self.menu_row(keep, "Reset settings to defaults", self.confirm_reset_settings,
                                     "Your mods, saves and game language stay as they are"))
        return content

    def confirm_reset_settings(self):
        self.confirm("Reset settings to defaults?",
                     "Everything on the Settings page goes back to how 7thDroid came, and the default key "
                     "bindings are selected.\n\nYour mods and their options, profiles, saves, catalogs, "
                     "custom key bindings and the game language stay as they are.",
                     "Reset settings", self.reset_settings)

    def reset_settings(self):
        try:
            self.shop().reset_settings()
            stored = prefs.Prefs()
            stored.reset()
        except (KeyError, OSError, workshop.WorkshopError) as e:
            self.settings_error("Could not reset the settings", str(e))
            return
        self.set_version_visible(stored.get("show_app_version"))
        if not os.environ.get("SEVENTHDROID_UI_TRACE"):
            self.trace_path = self.ui_trace_path()
        if self.dark != stored.get("dark_theme"):
            self.set_dark(stored.get("dark_theme"))
        self.go_back()
        self.show_toast("Settings are back to their defaults")

    def save_pref(self, key, value):
        try:
            prefs.Prefs().set(key, value)
        except OSError as e:
            self.settings_error("Could not save the setting", str(e))
            return False
        if key == "show_app_version":
            self.set_version_visible(value)
        if key == "ffnx_debug_logging" and not os.environ.get("SEVENTHDROID_UI_TRACE"):
            self.trace_path = self.ui_trace_path()
        return True

    def ui_trace_path(self):
        """With Detailed logs: ui-trace.jsonl in the state folder, a record of every page and input of
        this session (the trace device tests read), so a problem report shows how the user got there."""
        if not prefs.Prefs().get("ffnx_debug_logging"):
            return None
        state = paths.state_dir()
        os.makedirs(state, exist_ok=True)
        return os.path.join(state, log_index.TRACE_NAME)

    def save_option(self, name, value):
        try:
            self.shop().set_option(name, value)
        except (KeyError, OSError, workshop.WorkshopError) as e:
            self.settings_error("Could not save the setting", str(e))
            return False
        return True

    def set_theme(self, dark):
        if not self.save_pref("dark_theme", dark):
            return False
        self.set_dark(dark)
        return True

    def settings_error(self, title, message):
        self.error_page(title, message)

    def set_game_language(self, code):
        try:
            w = self.shop()
            w.set_game_language(code)
            removed = w.deactivate_unsupported_language_mods()
        except (KeyError, workshop.WorkshopError) as e:
            self.settings_error("Could not change the game language", str(e))
            return False
        if removed:
            self.show_message("Game language", "Deactivated mods that don't support this "
                              "language: %s." % ", ".join(removed), save_logs=False)
        return True

    # ---- key bindings -----------------------------------------------------------------------

    def show_bindings(self, note=None, focus_action=None):
        try:
            w = self.shop()
            presets = w.control_presets()
            current = w.settings.game_launch_settings.get("InGameConfigOption", "").strip()
        except (KeyError, workshop.WorkshopError) as e:
            self.settings_error("Could not read the controls presets", str(e))
            return
        content = [label("Key bindings", "page-title"),
                   label("The selected preset becomes the game's ff7input.cfg each time it starts. "
                         "Changing a built-in preset saves the change as a Custom one.", "muted")]
        if not presets:
            content.append(label("No .cfg presets were found in 7thDroid/Resources/Controls.", "muted"))
            self.page_with_back("Key bindings", content, key="bindings", reopen=self.show_bindings,
                                alive=self.is_installed)
            return
        preset_row = self.choice_row("Preset", [(file, display) for display, file in presets], current,
                                     self.set_input_config)
        content += [self.section("Preset"), preset_row]
        if current and current not in controls.BUILT_IN_PRESETS:
            content.append(self.row("Delete this preset", lambda: self.confirm_delete_preset(current),
                                    chevron=False))
        focus = None  # the page memory's, unless a binding was just changed
        try:
            bindings = w.read_control_config(current) if current else None
        except workshop.WorkshopError as e:
            bindings = None
            content.append(self.text_card(str(e)))
        if bindings:
            content.append(self.section("Map keys", "keyboard · controller"))
            for action in controls.ACTIONS:
                entry = bindings[action]
                value = "%s · %s" % (controls.describe(entry["keyboard"], "keyboard"),
                                     controls.describe(entry["gamepad"], "gamepad"))
                row = self.row(controls.ACTION_LABELS[action].upper(),
                               lambda action=action: self.capture_binding(action),
                               suffix=label(value, "value", wrap=False))
                if action == focus_action:
                    focus = row
                content.append(row)
        self.page_with_back("Key bindings", content, focus=focus, footer=note, key="bindings",
                            reopen=self.show_bindings, alive=self.is_installed)

    def set_input_config(self, filename):
        try:
            self.shop().set_input_config(filename)
        except (KeyError, workshop.WorkshopError) as e:
            self.settings_error("Could not change the controls preset", str(e))
            return False
        self.show_bindings()
        return True

    def confirm_delete_preset(self, filename):
        def delete():
            try:
                self.shop().delete_control_preset(filename)
            except (KeyError, workshop.WorkshopError) as e:
                self.settings_error("Could not delete the preset", str(e))
                return
            self.show_bindings()

        self.confirm("Delete the preset \"%s\"?" % os.path.splitext(filename)[0],
                     "Its bindings are lost. The built-in presets stay.", "Delete preset", delete)

    CAPTURE_SECONDS = 12

    def capture_binding(self, action):
        """Wait for the next key or controller press and bind it to ACTION."""
        name = controls.ACTION_LABELS[action].upper()
        countdown = label("", "muted")
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10))
        body.pack_start(label("Press a key or a controller button. FF7's controls have no mouse "
                              "buttons."), False, False, 0)
        body.pack_start(countdown, False, False, 0)
        left = {"seconds": self.CAPTURE_SECONDS, "timer": None}

        def tick():
            left["seconds"] -= 1
            if left["seconds"] <= 0:
                left["timer"] = None
                self.close_popup()
                return False
            countdown.set_text("Closes in %d s." % left["seconds"])
            return True

        def stop():
            if left["timer"] is not None:
                GLib.source_remove(left["timer"])
                left["timer"] = None

        def bind(values):
            self.close_popup()
            self.bind_control(action, values)

        def pick(kind):
            self.close_popup()
            choices = [(value, controls.describe(value, kind)) for value, _name in controls.inputs(kind)]
            self.choose_value(name, choices, None, lambda value: self.bind_control(action, {kind: value}))

        def pad(event_type, code, value, ranges):
            bound = controls.pad_value(event_type, code, value, ranges)
            if bound is not None and self.pad_capture is pad:
                bind({"gamepad": bound})

        def key(code):
            bound = controls.key_value(code)
            if bound is not None:
                bind({"keyboard": bound})

        countdown.set_text("Closes in %d s." % left["seconds"])
        self.open_popup(name, body, on_close=stop, scroll=False, buttons=[
            self.button("Pick a key", lambda: pick("keyboard")),
            self.button("Pick a button", lambda: pick("gamepad")),
            self.button("Clear", lambda: bind({"keyboard": 0, "gamepad": 0})),
            self.button("Cancel", self.close_popup)])
        self.pad_capture, self.key_capture = pad, key
        left["timer"] = GLib.timeout_add_seconds(1, tick)

    def bind_control(self, action, values):
        try:
            w = self.shop()
            before = w.settings.game_launch_settings.get("InGameConfigOption", "").strip()
            preset, cleared = w.change_control(action, values)
        except (KeyError, workshop.WorkshopError) as e:
            self.settings_error("Could not change the binding", str(e))
            return
        notes = []
        if preset != before:
            notes.append("Saved as the preset %s." % os.path.splitext(preset)[0])
        if cleared:
            notes.append("The same input was removed from: %s."
                         % ", ".join(controls.ACTION_LABELS[item] for item in cleared))
        self.show_bindings(" ".join(notes) or None, focus_action=action)

    # ---- installed mods ---------------------------------------------------------------------

    def confirm(self, title, text, action_text, action):
        """A yes/no page for something that can't be undone; the safe button has the focus."""
        go = self.button(action_text, action, primary=True)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label(title, "page-title"), self.text_card(text)), True, True, 0)
        page.pack_start(self.column(self.buttons(go, cancel), scroll=False), False, False, 0)
        self.show(page, title=action_text, focus=cancel)
        self.on_cancel = self.go_back

    def page_with_back(self, title, content, back_text="← Back", extra=None, focus=None,
                       footer=None, key=None, reopen=None, alive=None):
        """CONTENT in a scrolling column over a bar with the way back. KEY names the page for the
        selection memory; REOPEN and ALIVE make it an entry of the history (see ui_gtk.Window.show)."""
        widget = self.button(back_text, self.go_back, key="back")
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(*content), True, True, 0)
        note = label(footer, "muted") if footer else None  # stays in view however far down the page is
        page.pack_start(self.column(note, self.buttons(widget, *(extra or [])), scroll=False),
                        False, False, 0)
        self.show(page, title=title, focus=focus, key=key, reopen=reopen, alive=alive)
        self.on_cancel = self.go_back
        return page

    def auto_import(self):
        """Add mods found in the library folder, when that option is on. Returns what happened."""
        queue = self.queue()
        if not self.status.get("installed") or (queue is not None and queue.installing()):
            return None
        try:
            shop = self.shop()
            if "AutoImportMods" not in shop.settings.options:
                return None
            imported, failed = install.Installer(shop).auto_import()
        except Exception as e:  # a broken mod must not keep the app from opening
            return "Could not check the library folder for new mods: %s" % e
        lines = []
        if imported:
            lines.append("Imported from the library folder: %s." % ", ".join(imported))
        lines += [str(failure) for failure in failed]
        return "\n".join(lines) or None

    def show_installed(self, note=None, focus_key=None):
        """The current profile's mods. FOCUS_KEY selects a control by its key (after a move)."""
        self.ensure_status()
        if not self.status.get("installed"):
            self.show_message("Installed mods", NOT_SET_UP)
            return
        found = self.auto_import()
        if found:
            note = "\n".join(filter(None, (note, found)))
        try:
            w = workshop.Workshop(self.status["compatdata"]).load()
            view = w.installed_view()
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the mods", str(e))
            return
        content = []
        heading = label("%s · %d installed" % (view.profile_name,
                                                len([m for m in view.mods if m.found])),
                        "page-title")
        content.append(heading)
        if note:
            content.append(self.text_card(note))
        if view.missing:
            content.append(label("%d mod%s in the profile could not be found." % (
                len(view.missing), "" if len(view.missing) == 1 else "s"), "muted"))
        if not view.mods:
            content.append(label("No mods are installed in this profile yet.", "muted"))
        active = [m for m in view.mods if m.active]
        updates = self.mod_updates()
        for group, title in ((active, "Active · load order"),
                             ([m for m in view.mods if not m.active], "Not active")):
            if group:
                content.append(self.section(title, str(len(group))))
                for mod in group:
                    if mod.active:
                        rank = active.index(mod) + 1
                        content.append(self.mod_row(mod, rank, len(active), updates=updates))
                    else:
                        content.append(self.mod_row(mod, updates=updates))
        sort = None
        if [mod for mod in view.mods if mod.in_profile]:
            sort = self.button("Sort by category", self.sort_mods)
        content += [self.section("Tools"),
                    self.buttons(self.button("Import a mod", self.show_import), sort)]
        self.page_with_back("Installed mods", content, key="installed",
                            focus=self.find_control(content, focus_key),
                            reopen=self.show_installed, alive=self.is_installed)

    @staticmethod
    def find_control(content, key):
        """The control called KEY among the widgets in CONTENT, or None."""
        if key is None:
            return None
        found = []

        def walk(widget):
            if getattr(widget, "nav_key", None) == key:
                found.append(widget)
            elif isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    walk(child)

        for widget in content:
            if widget is not None:
                walk(widget)
        return found[0] if found else None

    def mod_row(self, mod, rank=None, count=0, updates=None):
        """A row of the Installed list; an active mod's has ▲▼ to move it in the load order. UPDATES
        are the mods with one (see mod_updates)."""
        if not mod.found:
            detail = "missing: %s" % mod.missing_reason
        elif not mod.in_profile:
            detail = "v%s · not in the current profile" % mod.version
        elif mod.active:
            detail = "v%s · %s" % (mod.version, mod.category or "no category")
        else:
            detail = "v%s · disabled · %s" % (mod.version, mod.category or "no category")
        newer = (updates or {}).get(mod.id.strip().casefold())
        if newer is not None:
            detail += " · update v%s available" % newer.latest.version
        title = "%d. %s" % (rank, mod.name) if rank else mod.name
        row = self.row(title, lambda m=mod: self.show_mod(m.id), detail=detail,
                       key="mod/%s" % mod.id)
        if rank is None:
            return row
        up = self.button("▲", lambda m=mod: self.move_in_list(m.id, -1), key="mod/%s/up" % mod.id)
        down = self.button("▼", lambda m=mod: self.move_in_list(m.id, 1),
                           key="mod/%s/down" % mod.id)
        up.set_sensitive(rank > 1)
        down.set_sensitive(rank < count)
        up.set_tooltip_text("Load earlier")
        down.set_tooltip_text("Load later")
        return self.arrow_row(row, [up, down])

    def move_in_list(self, mod_id, direction):
        """▲ or ▼ on the Installed list: the selection stays on the moved mod's arrow, or on its
        other arrow once it reaches the top or the bottom."""
        try:
            shop = self.shop()
            rank = shop.move_active(mod_id, direction)
            count = len(shop.load_profile().active_items)
        except workshop.OrderConstraintError as e:
            self.alert("That move would break the load order", str(e))
            return
        except (KeyError, workshop.WorkshopError) as e:
            self.alert("Could not move the mod", str(e))
            return
        side = "up" if direction < 0 else "down"
        if (direction < 0 and rank <= 1) or (direction > 0 and rank >= count):
            side = "down" if direction < 0 else "up"
        self.show_installed(focus_key="mod/%s/%s" % (mod_id, side))

    def alert(self, title, text):
        """A message over the page; closing it returns to the control that led to it."""
        self.open_popup(title, label(text), buttons=[self.button("OK", self.close_popup)])

    def mod_page(self, mod_id):
        """The installed mod with MOD_ID, from a freshly read view, or None."""
        try:
            view = self.shop().installed_view()
        except (KeyError, workshop.WorkshopError):
            return None
        for mod in view.mods:
            if mod.id.strip().casefold() == str(mod_id).strip().casefold():
                return mod
        return None

    def show_mod(self, mod_id, note=None):
        mod = self.mod_page(mod_id)
        if mod is None:
            self.show_installed()
            return
        try:
            shop = self.shop()
            code = shop.mod_code_files(mod.id) if mod.found else []
            unsupported = shop.mod_unsupported(mod.id) if mod.found else ""
            readme = shop.read_readme(mod.id) if mod.found else None
            rank = shop.active_rank(mod.id) if mod.active else None
        except (KeyError, workshop.WorkshopError):
            shop, code, unsupported, readme, rank = None, [], "", None, None
        listed = self._catalog_entry(mod.id)
        if not mod.in_profile:
            status = "Not in the current profile"
        elif mod.active:
            status = "Active · %s in the load order" % (ordinal(rank) if rank else "placed")
        else:
            status = "Not active"
        # Beside the preview (or under it): what the mod is, what is wrong, what to do with it.
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10))
        summary = " · ".join(filter(None, ["v%s" % mod.version,
                                           "by %s" % mod.author if mod.author else "",
                                           mod.category]))
        side.pack_start(label(summary, "summary"), False, False, 0)
        side.pack_start(label(status, "row-title"), False, False, 0)
        if not mod.found:
            side.pack_start(self.text_card("Missing: %s" % mod.missing_reason), False, False, 0)
        if note:
            side.pack_start(self.text_card(note), False, False, 0)
        if unsupported:
            side.pack_start(self.text_card(unsupported), False, False, 0)
        if code:
            side.pack_start(self.text_card(
                "This mod can run code. Only enable it if you trust its author."), False, False, 0)
        if mod.found:
            side.pack_start(self.button("Disable" if mod.active else "Enable",
                                        lambda: self.toggle_mod(mod.id), primary=not mod.active,
                                        key="toggle"), False, False, 0)
        self.catalog_button = None
        newer = self.mod_updates().get(mod.id.strip().casefold())
        if self._waiting(mod.id):
            button = self.button(self.queued_button_text(self.queue().for_mod(mod.id)),
                                 self.go_to_downloads, key="install")
            self.catalog_button = (mod.id, button)
            side.pack_start(button, False, False, 0)
        elif newer is not None:
            side.pack_start(self.button("Update to v%s" % newer.latest.version,
                                        lambda: self.start_install(mod.id), primary=mod.active,
                                        key="install"), False, False, 0)
        rows = []
        if mod.found and mod.in_profile and mod.options:
            rows.append(self.row("Configure", lambda: self.show_configure(mod.id)))
        if readme is not None:
            rows.append(self.row("Readme", lambda: self.show_readme(mod.id)))
        if listed is not None:
            rows.append(self.row("Catalog page", lambda: self.show_catalog_mod(mod.id),
                                 detail="Updates and the update setting"))
        if rows:
            side.pack_start(self.group(rows), False, False, 0)
        content = [label(mod.name, "page-title"),
                   self.media_box(self.mod_preview(mod, shop, listed), side)]
        if mod.description:
            content += [self.section("Description"), self.text_card(mod.description)]
        content.append(self.section("Details"))
        content.append(self.info_row("Version", value=str(mod.version)))
        if mod.author:
            content.append(self.info_row("Author", value=mod.author))
        if mod.category:
            content.append(self.info_row("Category", value=mod.category))
        if mod.location:
            content.append(self.info_row("Files", ui_gtk.friendly_path(mod.location)))
        if code:
            content.append(self.info_row("Runs code", ", ".join(code)))
        if mod.in_profile or mod.found:
            content.append(self.section("Remove"))
            if mod.found and not mod.in_profile:
                content.append(self.row("Remove from the library",
                                        lambda: self.confirm_remove_mod(mod.id), chevron=False))
            else:
                content.append(self.row("Remove", lambda: self.confirm_remove_mod(mod.id),
                                        chevron=False,
                                        detail="From the profile, and its files from the library"))
        self.page_with_back(mod.name, content, key="mod/%s" % mod.id,
                            reopen=lambda: self.show_mod(mod.id),
                            alive=lambda: self.mod_page(mod.id) is not None)
        store = self.catalog_cache()
        if listed is None and not store.loaded and store.sources():
            self.read_catalogs(lambda error: self._mod_catalogs_read(mod.id, note, store, error))

    def _mod_catalogs_read(self, mod_id, note, store, error):
        """Show the mod's page again, with its Catalog page row and the catalog's preview, if it is
        still on screen and the catalogs have something for it."""
        if error or not self.on_entry or self.page_key != "mod/%s" % mod_id:
            return False
        if self.popup is not None:  # a new page would close it
            GLib.timeout_add(300, self._mod_catalogs_read, mod_id, note, store, error)
        elif store is not self.catalog_cache() or self._catalog_entry(mod_id) is not None:
            self.show_mod(mod_id, note)
        return False

    def mod_has(self, mod_id, read):
        """Whether READ(workshop, mod_id) finds something: the mod's options or its readme."""
        if self.mod_page(mod_id) is None:
            return False
        try:
            return bool(read(self.shop(), mod_id))
        except (KeyError, workshop.WorkshopError):
            return False

    def _catalog_entry(self, mod_id):
        """The catalog's entry for MOD_ID when the catalogs are already read, else None. Reading
        them can take seconds, so the info page opens without it (see _mod_catalogs_read)."""
        store = self.catalog_cache()
        if not store.loaded:
            return None
        try:
            return store.mod(mod_id)
        except Exception:
            return None

    def mod_preview(self, mod, shop, listed):
        """A preview for an installed mod: its own picture, else the catalog's, else None."""
        data = None
        if shop is not None and mod.found:
            try:
                data = shop.read_preview(mod.id)
            except (KeyError, workshop.WorkshopError):
                data = None
        url = ""
        if data is None:
            for candidate in (listed.latest.preview_image if listed is not None else "", mod.preview):
                if (candidate or "").lower().startswith(("http://", "https://")):
                    url = candidate
                    break
        if data is None and not url:
            return None
        preview = preview_gtk.Preview(self.media_bounds)
        if data is not None:
            GLib.idle_add(preview.show_data, data)
        else:
            self._load_preview(url, preview)
        return preview

    def toggle_mod(self, mod_id):
        mod = self.mod_page(mod_id)
        if mod is None:
            self.show_installed()
            return
        if mod.active:
            self.enable_mod(mod_id, False)
            return
        try:
            code = self.shop().mod_code_files(mod_id)
        except (KeyError, workshop.WorkshopError):
            code = []
        if code and prefs.Prefs().get("warn_mod_code"):
            self.confirm_enable_code(mod_id, code)
            return
        self.enable_mod(mod_id, True)

    def enable_mod(self, mod_id, active):
        try:
            warnings = self.shop().set_mod_active(mod_id, active)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not change the mod", str(e))
            return
        note = "\n".join(warnings) if warnings else None
        self.show_mod(mod_id, note=note)

    def confirm_enable_code(self, mod_id, code):
        mod = self.mod_page(mod_id)
        name = mod.name if mod else mod_id
        enable = self.button("Enable anyway", lambda: self.enable_mod(mod_id, True),
                             primary=True)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Enable %s?" % name, "page-title"),
            self.text_card("This mod can run code:\n\n%s\n\nOnly enable it if you trust "
                           "its author." % "\n".join(code))), True, True, 0)
        page.pack_start(self.column(self.buttons(enable, cancel), scroll=False), False, False, 0)
        self.show(page, title="Code mod", focus=cancel)
        self.on_cancel = self.go_back

    def show_readme(self, mod_id):
        try:
            readme = self.shop().read_readme(mod_id)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not read the readme", str(e))
            return
        if readme is None:
            self.error_page("No readme", "This mod has no readme.md, readme.txt or "
                                                "readme.html.")
            return
        name, text = readme
        view, scroller, box = self.text_view(text)
        back = self.button("← Back", self.go_back)
        body = self.column(label(name, "page-title"), box, scroll=False,
                           expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(back), scroll=False), False, False, 0)
        self.show(page, title="Readme", key="readme/%s" % mod_id,
                  reopen=lambda: self.show_readme(mod_id),
                  alive=lambda: self.mod_has(mod_id, lambda w, m: w.read_readme(m) is not None))
        self.on_cancel = self.go_back

    def sort_mods(self):
        try:
            self.shop().auto_sort()
        except workshop.OrderConstraintError as e:
            self.show_message("Could not sort the mods", str(e))
            return
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not sort the mods", str(e))
            return
        self.show_installed()

    def show_configure(self, mod_id):
        try:
            options = self.shop().mod_options(mod_id)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not read the mod's options", str(e))
            return
        mod = self.mod_page(mod_id)
        name = mod.name if mod else "Configure"
        if not options:
            self.error_page("No options", "This mod has no options to configure.")
            return
        content = [label(name, "page-title"),
                   label("Settings are saved in the current profile and applied when you play.", "muted")]
        for entry in options:
            heading = workshop.option_heading(entry.option)
            if heading is not None:
                content.append(self.section(heading or "Options"))
            else:
                content.append(self.option_row(mod_id, entry))
        self.page_with_back(name, content, key="configure/%s" % mod_id,
                            reopen=lambda: self.show_configure(mod_id),
                            alive=lambda: self.mod_has(mod_id, lambda w, m: w.mod_options(m)))

    def option_row(self, mod_id, entry):
        option = entry.option
        title = option.name or option.id
        description = (option.description or "").strip()
        if description.casefold() == title.casefold():
            description = ""
        hint = description if len(description) <= 90 else None
        names = [(value.name or "").strip().casefold() for value in option.values]
        save = lambda value: self.set_option(mod_id, option.id, value)
        if option.type.strip().lower() == "bool" and names in ([], ["off", "on"], ["no", "yes"]):
            return self.switch_row(title, bool(entry.value), lambda on: save(int(on)), detail=hint)
        values = list(option.values) or [OptionValue(value=0, name="Off"), OptionValue(value=1, name="On")]
        choices = [(value.value, value.name or str(value.value)) for value in values]
        return self.choice_row(title, choices, entry.value, save, detail=hint,
                               description=description or None)

    def set_option(self, mod_id, option_id, value):
        try:
            w = self.shop()
            current = {entry.option.id: entry.value for entry in w.mod_options(mod_id)}
            current[option_id] = value
            w.set_mod_settings(mod_id, current)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not save the option", str(e))
            return False
        return True

    def confirm_remove_mod(self, mod_id):
        mod = self.mod_page(mod_id)
        name = mod.name if mod else mod_id
        if mod is None or not mod.found:
            text = ("Remove %s from the current profile? Its library entry is gone, so no files "
                    "are deleted." % name)
        else:
            text = ("Remove %s from the current profile and delete its files from the mod "
                    "library? This can't be undone. Files the game or another program is using "
                    "are queued and retried later." % name)
        remove = self.button("Remove", lambda: self.remove_mod(mod_id), primary=True)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label("Remove %s?" % name, "page-title"),
                                    self.text_card(text)), True, True, 0)
        page.pack_start(self.column(self.buttons(remove, cancel), scroll=False), False, False, 0)
        self.show(page, title="Remove mod", focus=cancel)
        self.on_cancel = self.go_back

    def remove_mod(self, mod_id):
        mod = self.mod_page(mod_id)
        name = mod.name if mod else mod_id
        try:
            result = self.shop().remove_mod(mod_id)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not remove the mod", str(e))
            return
        gone = {"%s/%s" % (kind, str(mod_id).strip().casefold())
                for kind in ("mod", "configure", "readme")}
        self.history.drop(lambda key: key.strip().casefold() in gone)
        note = "%s was removed." % name
        if result.pending_delete:
            note += ("\n\nStill in use, so %s will be deleted later: %s." % (
                "it" if len(result.pending_delete) == 1 else "they",
                ", ".join(result.pending_delete)))
        self.show_installed(note=note)

    # ---- profiles ---------------------------------------------------------------------------

    def shop(self):
        return workshop.Workshop(self.status["compatdata"]).load()

    def show_profiles(self):
        self.ensure_status()
        if not self.status.get("installed"):
            self.show_message("Profiles", NOT_SET_UP)
            return
        try:
            w = self.shop()
            names = w.profile_names()
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the profiles", str(e))
            return
        current = w.settings.current_profile
        content = [label("Profiles", "page-title"),
                   label("The current profile is the one Play loads. Creating a profile starts it "
                         "empty; the mods stay installed in the library.", "muted")]
        if not names:
            content.append(label("There are no profiles yet.", "muted"))
        for name in names:
            try:
                active = len(w.load_profile(name).active_items)
            except workshop.WorkshopError:
                active = 0
            detail = "%d active mod%s" % (active, "" if active == 1 else "s")
            if name == current:
                detail = "current · " + detail
            content.append(self.row(name, lambda n=name: self.show_profile(n), detail=detail))
        content.append(self.button("Create a new profile", self.show_new_profile))
        self.page_with_back("Profiles", content, key="profiles", reopen=self.show_profiles,
                            alive=self.is_installed)

    def show_profile(self, name):
        try:
            w = self.shop()
            profile = w.load_profile(name)
            current = w.settings.current_profile
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the profile", str(e))
            return
        active = len(profile.active_items)
        lines = ["%d mod%s active" % (active, "" if active == 1 else "s")]
        if name == current:
            lines.append("This is the current profile: Play loads it.")
        content = [label(name, "page-title"), label("\n".join(lines))]
        if name != current:
            content.append(self.button("Use this profile",
                                       lambda: self.select_profile(name), primary=True))
            content.append(self.button("Delete this profile",
                                       lambda: self.confirm_delete_profile(name)))
        self.page_with_back(name, content, key="profile/%s" % name,
                            reopen=lambda: self.show_profile(name),
                            alive=lambda: self.profile_exists(name))

    def profile_exists(self, name):
        try:
            return name in self.shop().profile_names()
        except (KeyError, workshop.WorkshopError):
            return False

    def select_profile(self, name):
        try:
            self.shop().select_profile(name)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not select the profile", str(e))
            return
        self.show_profiles()

    def suggest_profile_name(self):
        try:
            names = {name.casefold() for name in self.shop().profile_names()}
        except (KeyError, workshop.WorkshopError):
            names = set()
        number = 1
        while ("profile %d" % number).casefold() in names:
            number += 1
        return "Profile %d" % number

    def show_new_profile(self):
        entry = self.text_entry(self.suggest_profile_name())
        entry.connect("activate", lambda *_: self.create_profile(entry.get_text()))
        create = self.button("Create profile", lambda: self.create_profile(entry.get_text()),
                             primary=True)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label("New profile", "page-title"),
                                    label("Give the new profile a name. It starts with no mods; "
                                          "the mods stay installed in the library.", "muted"),
                                    entry.field), True, True, 0)
        page.pack_start(self.column(self.buttons(create, cancel), scroll=False), False, False, 0)
        self.show(page, title="New profile", focus=entry)
        self.on_cancel = self.go_back

    def create_profile(self, name):
        try:
            w = self.shop()
            name = w.create_profile(name)
            w.select_profile(name)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not create the profile", str(e))
            return
        self.show_profile(name)

    def confirm_delete_profile(self, name):
        delete = self.button("Delete profile", lambda: self.delete_profile(name), primary=True)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Delete the profile \"%s\"?" % name, "page-title"),
            self.text_card("Its file and its list of active mods are removed. The mods stay "
                           "installed in the library, and the current profile is not touched."),
        ), True, True, 0)
        page.pack_start(self.column(self.buttons(delete, cancel), scroll=False), False, False, 0)
        self.show(page, title="Delete profile", focus=cancel)
        self.on_cancel = self.go_back

    def delete_profile(self, name):
        try:
            self.shop().delete_profile(name)
        except (KeyError, workshop.WorkshopError) as e:
            self.error_page("Could not delete the profile", str(e))
            return
        self.history.drop(lambda key: key == "profile/%s" % name)
        self.show_profiles()

    def show_logs(self, selected=0):
        """The runs by date and time, newest first; the files of the selected run listed below them."""
        runs = self.log_runs()
        if not runs:
            self.show_message("Logs", "There are no logs yet.", save_logs=False)
            return
        selected = max(0, min(selected, len(runs) - 1))
        content = [label("Logs", "page-title"), self.section("Runs")]
        for i, run in enumerate(runs):
            content.append(self.row(run.title(), lambda n=i: self.show_logs(n),
                                    chevron=False,
                                    suffix=label("●", "chevron", wrap=False) if i == selected else None,
                                    key="run%d" % i))
        content.append(self.section("Files", runs[selected].title()))
        for entry in runs[selected].entries:
            content.append(self.row(entry.label, lambda e=entry: self.show_log(e, selected),
                                    detail=ui_model.human_size(entry.size)))
        self.page_with_back("Logs", content, key="logs", reopen=lambda: self.show_logs(selected),
                            alive=lambda: bool(self.log_runs()))

    def show_log(self, entry, selected=0):
        try:
            with open(entry.path, "rb") as f:
                size = f.seek(0, os.SEEK_END)
                f.seek(max(0, size - 1048576))
                text = f.read().decode("utf-8", "replace")
        except OSError as e:
            text = "Could not read %s: %s" % (entry.path, e.strerror)
            size = 0
        view, scroller, box = self.text_view(text)
        back = self.button("← Back", self.go_back)
        note = label("Showing the last 1 MiB of %s." % ui_model.human_size(size), "muted") \
            if size > 1048576 else None
        body = self.column(label(entry.label, "page-title"), label(entry.path, "muted"), note, box,
                           scroll=False, expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(back), scroll=False), False, False, 0)
        self.page_scroller = scroller
        self.show(page, title=entry.label, key="log/" + entry.path,
                  reopen=lambda: self.show_log(entry, selected),
                  alive=lambda: os.path.isfile(entry.path))
        self.on_cancel = self.go_back

    def show_message(self, title, text, save_logs=True):
        card = self.text_card(text)
        extra = [self.button("Save logs", self.save_logs)] if save_logs else None
        self.page_with_back(title, [label(title, "page-title"), card], back_text="OK", extra=extra)

    def error_page(self, title, message, extra=None):
        """A failure: what happened, the way back, and Save logs."""
        buttons = list(extra or []) + [self.button("Save logs", self.save_logs)]
        self.page_with_back(title, [label(title, "page-title error-title"), self.text_card(message)],
                            back_text="OK", extra=buttons)

    def save_logs(self):
        self.start_task(["--save-logs"])  # the task's own page names the bundle

    # ---- local mods -------------------------------------------------------------------------

    def show_import(self, folder=None):
        self.ensure_status()
        if not self.status.get("installed"):
            self.show_message("Import a mod", NOT_SET_UP)
            return
        folder = folder or getattr(self, "import_folder", "") \
            or os.path.join(os.path.expanduser("~"), "Storage", "Download")
        if not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        self.import_folder = folder
        folders, files = ui_gtk.list_folder(folder, ["*.iro", "*.IRO", "*.zip", "*.ZIP", "*.7z",
                                        "*.7Z"], True)
        content = [label("Import a mod", "page-title"),
                   label("Pick an .iro, .zip, .7z or a folder with mod.xml. A local import is "
                         "copied into the mod library; the original stays where it is.",
                         "muted"),
                   label(ui_gtk.friendly_path(folder), "pathbar")]
        parent = os.path.dirname(folder.rstrip("/")) or "/"
        if folder != "/":
            content.append(self.row("← Up to %s" % (os.path.basename(parent) or "/"),
                                    lambda: self.show_import(parent), chevron=False))
        for name in folders:
            content.append(self.row(name, lambda f=os.path.join(folder, name): self.show_import(f),
                                    detail="Folder"))
        for name in files:
            content.append(self.row(name, lambda f=os.path.join(folder, name): self.import_mod(f),
                                    detail="Import this archive"))
        if os.path.isfile(os.path.join(folder, "mod.xml")):
            content.append(self.button("Import this folder", lambda: self.import_mod(folder),
                                       primary=True))
        else:
            content.append(self.button("Import this folder", lambda: self.import_mod(folder)))
        if not folders and not files and not os.path.isfile(os.path.join(folder, "mod.xml")):
            content.append(label("Nothing here to import.", "muted"))
        self.page_with_back("Import a mod", content, key="import/%s" % folder,
                            reopen=lambda: self.show_import(folder),
                            alive=lambda: os.path.isdir(folder))

    def import_mod(self, path):
        queue = self.queue()
        if queue is not None and queue.installing():
            self.show_message("Busy", "Wait for the current install to finish.",
                              save_logs=False)
            return
        name = os.path.basename(path.rstrip("/\\")) or path
        self.show_loading_page("Importing %s" % name,
                               "Copying the mod into the library.")
        threading.Thread(target=self._import_worker, args=(path,), daemon=True).start()

    def _import_worker(self, path):
        try:
            shop = workshop.Workshop(self.status["compatdata"]).load()
            result = install.Installer(shop).import_local(path)
        except Exception as e:
            GLib.idle_add(self._import_finished, None, str(e))
        else:
            GLib.idle_add(self._import_finished, result, None)

    def _import_finished(self, result, error):
        if error:
            self.error_page("The mod was not imported", str(error),
                            extra=[self.button("Choose another", self.show_import)])
            return False
        else:
            # The picker has done its work: Back from the result goes to Installed mods.
            self.history.drop(lambda key: key.startswith("import/"))
            name = result.mod.name or result.mod.id
            lines = ["Imported %s v%s." % (name, result.version), "Files: %s" % result.location]
            if result.updated:
                lines.append("The previous version was replaced.")
            if result.pending_delete:
                lines.append("Old files still in use will be deleted later: %s."
                             % ", ".join(result.pending_delete))
            content = [label(name, "page-title"), self.text_card("\n".join(lines))]
            if result.warnings:
                content.append(self.text_card("\n".join(result.warnings)))
            content.append(self.button("Open Installed mods", self.show_installed, primary=True))
        self.show(self.column(*content), title="Import a mod")
        self.on_cancel = self.go_back
        return False

    # ---- catalogs ---------------------------------------------------------------------------

    def catalog_cache(self):
        if self.catalog_cache_store is None:
            self.catalog_cache_store = catalog_store.CatalogStore()
        return self.catalog_cache_store

    def show_loading_page(self, title, note=None):
        content = [label(title, "page-title")]
        if note:
            content.append(label(note, "muted"))
        self.show(self.column(*content), title=APP_NAME, activity=True)
        self.on_cancel = None

    def show_catalogs(self, note=None, search=None):
        self.ensure_status()
        if not self.status.get("installed"):
            self.show_message("Catalogs", NOT_SET_UP)
            return
        if search is not None:
            self.catalog_search = search
            self.catalog_limit = CATALOG_BATCH
            self.forget("catalogs")
        else:
            self.leave_lists()  # the page may be on screen already and is built again in place
        store = self.catalog_cache()
        if self.catalog_loading or (not store.loaded and store.sources()):
            self.show_loading_page("Reading the catalog cache",
                                   "The catalogs are kept in the app's cache; this only happens "
                                   "once per start.")
            self.read_catalogs(self._catalogs_read)
            return
        try:
            merged = store.load()
            w = self.shop()
            subscriptions = w.settings.subscriptions
            library = w.load_library()
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the catalogs", str(e))
            return
        installed = {record.mod_id.strip().casefold(): record
                     for record in library.items}
        if self.catalog_run is None:
            self.queue_auto_updates(catalog_store.auto_update_candidates(merged.mods, installed),
                                    installed)
        def fill_results(box):
            """The part of the page that follows the search: the count, the filter summary and the
            rows. It is swapped in place as the search changes, so the keyboard stays open."""
            mods = catalog_store.filter_mods(
                merged.mods, category=self.catalog_category, language=self.catalog_language,
                installed=installed, install_filter=self.catalog_install_filter,
                update_filter=self.catalog_update_filter)
            mods = catalog_store.search(mods, self.catalog_search)
            mods = catalog_store.sort_mods(mods, self.catalog_sort, self.catalog_sort_desc)
            self.previews.prioritize([mod.latest.preview_image for mod in mods[:self.catalog_limit]])
            widgets = [self.section("Mods", detail="%d" % len(mods) if mods else None)]
            if not subscriptions:
                widgets.append(label("Subscribe to a catalog to browse and install mods.", "muted"))
            elif not merged.mods and not cached:
                if self.catalog_run is not None:
                    widgets.append(label("Downloading the catalogs…", "muted"))
                else:
                    widgets.append(self.text_card(self.catalog_problem()
                                                  or "The catalogs have not been downloaded yet."))
                    widgets.append(self.buttons(self.button("Try again", self.refresh_catalogs,
                                                            primary=True, key="retry")))
            elif not mods:
                widgets.append(label("No matching mods in the catalogs.", "muted"))
            else:
                def mod_row(mod):
                    record = installed.get(mod.id.strip().casefold())
                    size = self._catalog_size(mod) if mod.latest.download_size else "size unknown"
                    details = "%s · %s · %s" % (
                        mod.author or "unknown author", mod.category or "Unknown category", size)
                    if record is not None:
                        details += " · installed v%s" % record.version
                        if catalog_store.has_update(mod, record):
                            details += " · update v%s" % mod.latest.version
                    return self.row(mod.name or mod.id,
                                    lambda m=mod: self.show_catalog_mod(m.id),
                                    detail=details, key="catalog/%s" % mod.id)

                widgets.append(self.lazy_group(mods, mod_row, self.catalog_limit, CATALOG_BATCH,
                                               on_leave=self.catalog_left))
            self.swap_contents(box, widgets)

        cached = store.has_cache()
        results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10))
        timer = {"id": None}

        def search_now(*_):
            """Show the results for what the entry holds, unless they already are."""
            if timer["id"] is not None:
                GLib.source_remove(timer["id"])
                timer["id"] = None
            text = entry.get_text()
            if text != self.catalog_search and entry.get_mapped():
                self.catalog_search = text
                self.catalog_limit = CATALOG_BATCH
                fill_results(results)
            return False

        def fire():
            timer["id"] = None  # this source ends with the call
            search_now()
            return False

        def typed(*_):
            # Typing waits for a pause; emptying the field shows everything again at once.
            if timer["id"] is not None:
                GLib.source_remove(timer["id"])
                timer["id"] = None
            if not entry.get_text():
                search_now()
            else:
                timer["id"] = GLib.timeout_add(SEARCH_PAUSE_MS, fire)

        entry = self.text_entry(self.catalog_search, placeholder="Search mods", nav_key="search")
        entry.connect("changed", typed)
        entry.connect("activate", search_now)
        entry.connect("destroy", lambda *_: timer["id"] is not None and GLib.source_remove(timer["id"]))
        filtered = bool(self.catalog_filter_parts())
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(12))
        toolbar.pack_start(entry.field, True, True, 0)
        toolbar.pack_start(self.icon_button("funnel", self.show_catalog_filters, "filter",
                                            active=filtered), False, False, 0)
        toolbar.pack_start(self.icon_button("sort-desc" if self.catalog_sort_desc else "sort-asc",
                                            self.show_catalog_sort, "sort"), False, False, 0)
        names = ", ".join(subscription.name or subscription.url
                          for subscription in subscriptions) or "no subscriptions"
        fill_results(results)
        # Search and narrow first, then where the mods come from, then the mods: a list that loads
        # as it is read has no bottom to keep the subscriptions at.
        content = [label("Catalogs", "page-title"), toolbar]
        if note:
            content.append(self.text_card(note))
        if cached and subscriptions:
            problem = self.catalog_problem()
            if self.catalog_run is not None:
                content.append(label("Refreshing the catalogs…", "muted"))
            elif problem:
                content.append(self.text_card(problem + "\nThe list is from the last download."))
        content += [self.row("Subscriptions", self.show_subscriptions, detail=names), results]
        self.page_with_back("Catalogs", content, key="catalogs", reopen=self.show_catalogs,
                            alive=self.is_installed)

    def catalog_left(self, count):
        """Coming back to the page takes COUNT rows; the others follow while it is open."""
        self.catalog_limit = max(CATALOG_BATCH, count)

    SORT_LABELS = {"name": "Name", "author": "Author", "release": "Release date",
                   "category": "Category", "size": "Size"}

    def catalog_filter_parts(self):
        """What the filters narrow the list to, in words; empty when none is on. The funnel button
        is tinted when there is any."""
        parts = []
        if self.catalog_category:
            parts.append("category %s" % self.catalog_category)
        if self.catalog_language:
            parts.append("language %s" % self.catalog_language)
        if self.catalog_install_filter != "all":
            parts.append("installed" if self.catalog_install_filter == "installed"
                         else "not installed")
        if self.catalog_update_filter == "available":
            parts.append("update available")
        elif self.catalog_update_filter == "none":
            parts.append("no update")
        return parts

    def show_catalog_filters(self):
        store = self.catalog_cache()
        try:
            mods = store.load().mods
        except Exception as e:
            self.show_message("Could not read the catalogs", str(e))
            return
        content = [label("Filter catalogs", "page-title"),
                   label("Filters apply to the catalog list; the current search is kept.",
                         "muted")]
        content.append(self.section("Category"))
        content.append(self.row("✓ All categories" if not self.catalog_category else "All categories",
                                lambda: self.set_catalog_filter("category", "")))
        for category in catalog_store.categories(mods):
            mark = "✓ " if category.casefold() == self.catalog_category.casefold() else ""
            content.append(self.row(mark + category,
                                    lambda category=category: self.set_catalog_filter(
                                        "category", category)))
        content.append(self.section("Game language"))
        content.append(self.row("✓ All languages" if not self.catalog_language else "All languages",
                                lambda: self.set_catalog_filter("language", "")))
        for language in catalog_store.language_options(mods):
            mark = "✓ " if language.casefold() == self.catalog_language.casefold() else ""
            content.append(self.row(mark + language,
                                    lambda language=language: self.set_catalog_filter(
                                        "language", language)))
        content.append(self.section("Installed"))
        for value, text in (("all", "All mods"), ("installed", "Installed"),
                            ("not-installed", "Not installed")):
            mark = "✓ " if self.catalog_install_filter == value else ""
            content.append(self.row(mark + text,
                                    lambda value=value: self.set_catalog_filter(
                                        "install_filter", value)))
        content.append(self.section("Updates"))
        for value, text in (("all", "All mods"), ("available", "Update available"),
                            ("none", "No update")):
            mark = "✓ " if self.catalog_update_filter == value else ""
            content.append(self.row(mark + text,
                                    lambda value=value: self.set_catalog_filter(
                                        "update_filter", value)))
        content.append(self.button("Clear all filters", self.clear_catalog_filters))
        self.page_with_back("Filter catalogs", content, key="catalog-filters",
                            reopen=self.show_catalog_filters, alive=self.is_installed)

    def set_catalog_filter(self, name, value):
        attribute = {
            "category": "catalog_category",
            "language": "catalog_language",
            "install_filter": "catalog_install_filter",
            "update_filter": "catalog_update_filter",
        }[name]
        setattr(self, attribute, value)
        self.catalog_limit = CATALOG_BATCH
        self.forget("catalogs")
        self.show_catalogs()

    def clear_catalog_filters(self):
        self.catalog_category = ""
        self.catalog_language = ""
        self.catalog_install_filter = "all"
        self.catalog_update_filter = "all"
        self.catalog_limit = CATALOG_BATCH
        self.forget("catalogs")
        self.show_catalogs()

    def show_catalog_sort(self):
        content = [label("Sort catalogs", "page-title")]
        for key in ("name", "author", "release", "category", "size"):
            mark = "✓ " if self.catalog_sort == key else ""
            content.append(self.row(mark + self.SORT_LABELS[key],
                                    lambda key=key: self.set_catalog_sort(key)))
        content.append(self.section("Direction"))
        content.append(self.row("✓ Ascending" if not self.catalog_sort_desc else "Ascending",
                                lambda: self.set_catalog_sort_direction(False)))
        content.append(self.row("✓ Descending" if self.catalog_sort_desc else "Descending",
                                lambda: self.set_catalog_sort_direction(True)))
        self.page_with_back("Sort catalogs", content, key="catalog-sort",
                            reopen=self.show_catalog_sort, alive=self.is_installed)

    def set_catalog_sort(self, key):
        self.catalog_sort = key
        self.catalog_limit = CATALOG_BATCH
        self.forget("catalogs")
        self.show_catalogs()

    def set_catalog_sort_direction(self, descending):
        self.catalog_sort_desc = descending
        self.catalog_limit = CATALOG_BATCH
        self.forget("catalogs")
        self.show_catalogs()

    def read_catalogs(self, then):
        """Read the catalog cache off the GTK thread and call THEN(error) on it. One read runs at a
        time, and only the page that asked last hears about it."""
        self.catalog_waiter = then
        if self.catalog_loading:
            return
        self.catalog_loading = True
        threading.Thread(target=self._load_catalog_worker, args=(self.catalog_cache(),),
                         daemon=True).start()

    def _load_catalog_worker(self, store):
        try:
            store.load()
        except Exception as e:
            GLib.idle_add(self._catalog_loaded, str(e))
        else:
            GLib.idle_add(self._catalog_loaded, None)

    def _catalog_loaded(self, error):
        self.catalog_loading = False
        self.prefetch_previews()
        then, self.catalog_waiter = self.catalog_waiter, None
        if then is not None:
            then(error)
        self.check_updates()
        return False

    # ---- mod updates ------------------------------------------------------------------------

    def mod_updates(self):
        """The installed mods with an update to offer: id (case-folded) -> the catalog's mod. Not those
        that ignore updates or whose update is in the download queue. Empty until the catalogs are read."""
        store = self.catalog_cache()
        if not store.loaded:
            return {}
        try:
            installed = {record.mod_id.strip().casefold(): record
                         for record in self.shop().load_library().items}
        except (KeyError, workshop.WorkshopError):
            return {}
        return {mod.id.strip().casefold(): mod for mod in store.load().mods
                if catalog_store.has_update(mod, installed.get(mod.id.strip().casefold()))
                and not self._waiting(mod.id)}

    def check_updates(self):
        """The catalogs were read or refreshed: start the updates of the mods set to install them, and
        tell the player about the others. Waits while a task or the game runs, or a popup is open."""
        if self.update_timer is None and self._check_updates():
            self.update_timer = GLib.timeout_add(1000, self._check_updates_again)

    def _check_updates_again(self):
        if self._check_updates():
            return True
        self.update_timer = None
        return False

    def _check_updates(self):
        """One try of check_updates; True when it has to wait."""
        store = self.catalog_cache()
        if self.catalog_run is not None or not store.loaded or not self.status.get("installed"):
            return False  # a running refresh ends with a check of its own
        if self.task is not None or self.popup is not None or self.keyboard.is_open():
            return True
        try:
            installed = {record.mod_id.strip().casefold(): record
                         for record in self.shop().load_library().items}
        except (KeyError, workshop.WorkshopError):
            return False
        self.queue_auto_updates(catalog_store.auto_update_candidates(store.load().mods, installed), installed)
        updates = {mod_id: str(mod.latest.version) for mod_id, mod in self.mod_updates().items()}
        if updates != self.updates_shown:
            self.updates_shown = updates
            self.show_catalog_change()
        if self.toast_timer is None and self._untold(updates):
            self.toast_timer = GLib.timeout_add(self.UPDATE_TOAST_MS, self._tell_updates)
        return False

    UPDATE_TOAST_MS = 1000  # at a start the catalogs are read at once; let the player see the page first

    def _untold(self, updates):
        return any(self.updates_told.get(mod_id) != version for mod_id, version in updates.items())

    def _tell_updates(self):
        if self.task is not None or self.popup is not None or self.keyboard.is_open():
            return True  # try again in a moment
        self.toast_timer = None
        updates = {mod_id: str(mod.latest.version) for mod_id, mod in self.mod_updates().items()}
        if self._untold(updates):  # none may be left by now
            self.updates_told.update(updates)
            self.show_toast("%d mod update%s available · see Downloads"
                            % (len(updates), "" if len(updates) == 1 else "s"))
        return False

    def _catalogs_read(self, error):
        if error:
            self.show_message("Could not read the catalog cache", error)
        else:
            self.show_catalogs()

    def _installed_record(self, mod_id):
        try:
            return self.shop().load_library().get(mod_id)
        except (KeyError, workshop.WorkshopError):
            return None

    @staticmethod
    def _catalog_size(mod):
        """What the catalog says; many authors don't keep it up to date, hence "about"."""
        return "about " + ui_gtk.human_size(mod.latest.size_bytes) if mod.latest.download_size \
            else "Unknown"

    def _catalog_details(self, mod, installed):
        rows = [
            ("Release date", mod.latest.release_date or "Unknown"),
            ("Size", self._catalog_size(mod)),
        ]
        if mod.game_languages:
            rows.append(("Game languages", ", ".join(mod.game_languages)))
        if mod.tags:
            rows.append(("Tags", ", ".join(mod.tags)))
        rows.append(("Status", "Installed v%s" % installed.version
                     if installed is not None else "Not installed"))
        return rows

    UPDATE_TYPES = (("Notify", "Notify me"), ("Install", "Install automatically"),
                    ("Ignore", "Ignore updates"))

    def show_catalog_mod(self, mod_id):
        store = self.catalog_cache()
        mod = store.mod(mod_id)
        if mod is None:
            self.show_catalogs()
            return
        installed = self._installed_record(mod.id)
        queue = self.queue()
        queued = queue.for_mod(mod.id) if queue is not None else None
        waiting = self._waiting(mod.id)
        missing = self._missing_requirements(mod)
        self.catalog_button = None
        # Beside the preview (or under it): what the mod is, what it needs, and what to do.
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10))
        summary = " · ".join([mod.author or "unknown author", mod.category or "Unknown category",
                              "v%s" % mod.latest.version, self._catalog_size(mod)])
        side.pack_start(label(summary, "summary"), False, False, 0)
        if missing:
            side.pack_start(self.text_card("\n".join(
                ("This mod needs %s, which is queued for download." if is_queued
                 else "This mod needs %s, which is not installed.") % description
                for description, _mod_id, is_queued in missing)), False, False, 0)
        if queued is not None and queued.state == dlqueue.FAILED:
            side.pack_start(self.text_card("The last download failed: %s" % (
                queued.error or "unknown error")), False, False, 0)
        newer = installed is None or installed.version < mod.latest.version
        if newer and waiting:
            button = self.button(self.queued_button_text(queued), self.go_to_downloads,
                                 primary=True, key="install")
            self.catalog_button = (mod.id, button)
            side.pack_start(button, False, False, 0)
        elif newer:
            side.pack_start(self.button(
                "Update to v%s" % mod.latest.version if installed else "Install",
                lambda: self.start_install(mod.id), primary=True, key="install"), False, False, 0)
            if [needed for needed in self.required_mods(mod) if not self._waiting(needed.id)]:
                side.pack_start(self.button(
                    "Install with required mods",
                    lambda: self.start_install(mod.id, with_requirements=True),
                    key="install-with-requirements"), False, False, 0)
        if installed is not None:
            if not newer:
                side.pack_start(label("Installed v%s; there is no newer version in the catalog."
                                      % installed.version, "muted"), False, False, 0)
            side.pack_start(self.group([self.choice_row(
                "Updates", self.UPDATE_TYPES, installed.update_type or "Notify",
                lambda value: self.set_update_type(mod.id, value),
                description="Notify tells you about updates, Install downloads them by itself, and "
                            "Ignore doesn't mention them."),
                self.row("Open Installed mods", self.show_installed)]), False, False, 0)
        preview = None
        if mod.latest.preview_image.lower().startswith(("http://", "https://")):
            preview = preview_gtk.Preview(self.media_bounds)
            self._load_preview(mod.latest.preview_image, preview)
        content = [label(mod.name or mod.id, "page-title"), self.media_box(preview, side)]
        if mod.description:
            content += [self.section("Description"), self.text_card(mod.description)]
        if mod.latest.release_notes:
            content += [self.section("Release notes"),
                        self.text_card(mod.latest.release_notes)]
        content.append(self.section("Details"))
        for name, value in self._catalog_details(mod, installed):
            content.append(self.info_row(name, value=value))
        if mod.link or mod.donation_link:
            content.append(self.section("Links"))
            link_buttons = []
            if mod.link:
                link = Gtk.LinkButton.new_with_label(mod.link, "Open mod page")
                link.set_tooltip_text(mod.link)
                link_buttons.append(link)
            if mod.donation_link:
                donation = Gtk.LinkButton.new_with_label(mod.donation_link, "Donate")
                donation.set_tooltip_text(mod.donation_link)
                link_buttons.append(donation)
            content.append(self.buttons(*link_buttons))
        self.page_with_back(mod.name or mod.id, content, key="catalog-mod/%s" % mod.id,
                            reopen=lambda: self.show_catalog_mod(mod.id),
                            alive=lambda: self.catalog_cache().mod(mod.id) is not None)

    def set_update_type(self, mod_id, value):
        """Save a mod's update setting; False keeps the chip as it was."""
        try:
            self.shop().set_update_type(mod_id, value)
        except (KeyError, workshop.WorkshopError) as e:
            self.alert("Could not save the update setting", str(e))
            return False
        return True

    def _missing_requirements(self, mod):
        """(description, mod id, queued) for each requirement that is not installed; QUEUED is true
        when its download is waiting, running or paused."""
        try:
            library = self.shop().load_library()
        except (KeyError, workshop.WorkshopError):
            library = None
        missing = []
        for requirement in mod.requirements:
            if library is None or library.get(requirement.mod_id) is None:
                missing.append((requirement.description or requirement.mod_id, requirement.mod_id,
                                self._waiting(requirement.mod_id)))
        return missing

    def _waiting(self, mod_id):
        """True when MOD_ID is in the download queue and still to come (queued, running or paused)."""
        queue = self.queue()
        item = queue.for_mod(mod_id) if queue is not None else None
        return item is not None and item.state in dlqueue.ACTIVE + (dlqueue.PAUSED,)

    def _load_preview(self, url, preview):
        def worker():
            GLib.idle_add(preview.show_data, self.previews.load(url))
        threading.Thread(target=worker, daemon=True).start()

    def prefetch_previews(self):
        """Have the pictures of the catalogs' mods downloaded in the background, once the catalogs
        have been read."""
        store = self.catalog_cache()
        if self.status.get("installed") and store.loaded:
            self.previews.prefetch([mod.latest.preview_image for mod in store.load().mods])

    def prune_previews(self):
        """Delete the cached pictures that neither a catalog nor an installed mod names any more."""
        try:
            library = self.shop().load_library()
        except (KeyError, workshop.WorkshopError):
            return  # without the installed mods' pictures there is no telling what is unused
        keep = [mod.latest.preview_image for mod in self.catalog_cache().load().mods]
        for item in library.items:
            keep.append(item.mod.latest.preview_image)
            keep += [version.details.preview_image for version in item.versions]
        self.previews.prune(keep)

    # ---- downloads --------------------------------------------------------------------------

    def queue(self):
        """The download queue of this install's mod library, or None before there is one."""
        if not self.status.get("installed") or not self.status.get("compatdata"):
            return None
        if self.dlq is not None and self.dlq_compat == self.status["compatdata"]:
            return self.dlq
        try:
            folder = self.shop().library_folder()
        except (KeyError, workshop.WorkshopError):
            return None
        if not folder:
            return None
        if self.dlq_runner is not None:
            self.dlq_runner.stop_for_quit(2)  # the old library's download stops first
        self.dlq = dlqueue.Queue(folder, on_change=lambda: GLib.idle_add(self.queue_changed),
                                 on_progress=lambda item_id: GLib.idle_add(self.queue_progress, item_id))
        self.dlq_compat = self.status["compatdata"]
        self.dlq_runner = dlqueue.Runner(self.dlq, self._catalog_mod,
                                         lambda: workshop.Workshop(self.status["compatdata"]).load())
        if self.dlq.load_note:
            self.startup_note = "\n".join(filter(None, (self.startup_note, self.dlq.load_note)))
        if self.dlq.counts()["queued"]:
            self.dlq_runner.kick()
        return self.dlq

    def _catalog_mod(self, mod_id):
        """The catalog's mod, read on the download thread (the cache is already loaded)."""
        return self.catalog_cache().mod(mod_id)

    def queue_busy_message(self):
        return ("Mods are being downloaded. Pause or cancel them on the Downloads tab, or wait for "
                "them to finish, then try again.")

    def queue_busy(self):
        """Tell the user why a task must wait, and return True, when the queue has work to do."""
        queue = self.queue()
        if queue is None or not queue.active():
            return False
        self.show_message("Downloads in progress", self.queue_busy_message(), save_logs=False)
        return True

    def tab_badges(self):
        queue = self.queue()
        badge = ui_model.downloads_badge(queue.counts()) if queue is not None else ""
        return {"Downloads": badge} if badge else {}

    def queue_changed(self):
        """A download changed state (on the GTK thread): refresh what shows it."""
        if self.dlq_refresh:
            return False
        self.dlq_refresh = True
        GLib.idle_add(self._queue_refresh)
        return False

    def _queue_refresh(self):
        self.dlq_refresh = False
        if not self.status.get("installed"):
            return False
        self.update_tab_badges(self.tab_badges())
        if self.popup is not None or self.keyboard.is_open() or self.task is not None:
            return False
        if self.page_key == "menu/Downloads":
            self.show_menu(self.menu_tab)
        elif self.page_key and self.page_key.startswith("catalog-mod/"):
            self.show_catalog_mod(self.page_key.split("/", 1)[1])
        elif self.page_key and self.page_key.startswith("mod/") and self.catalog_button is not None:
            self.show_mod(self.page_key.split("/", 1)[1])
        elif self.page_key in ("menu/Play", "installed"):
            self.show_catalog_change()
        return False

    def queue_progress(self, item_id):
        """Move a running download's bar and its catalog button without rebuilding the page."""
        queue = self.queue()
        item = queue.get(item_id) if queue is not None else None
        if item is None:
            return False
        widgets = self.dl_widgets.get(item_id)
        if widgets is not None and widgets["bar"].get_mapped():
            self.fill_progress(widgets["bar"], item, queue.speed(item_id))
            widgets["detail"].set_text(self.download_detail(item))
        if self.catalog_button is not None and self.catalog_button[0].casefold() == item.mod_id.casefold():
            self.catalog_button[1].set_label(self.queued_button_text(item))
        return False

    @staticmethod
    def fill_progress(bar, item, speed=0):
        bar.set_fraction(min(max(item.done / item.total, 0.0), 1.0) if item.total else 0.0)
        if item.total:
            text = "%s / %s" % (ui_gtk.human_size(item.done), ui_gtk.human_size(item.total))
        else:
            text = ui_gtk.human_size(item.done) if item.done else ""
        if speed and item.state == dlqueue.DOWNLOADING:
            text += " · %s/s" % ui_gtk.human_size(speed)
        bar.set_text(text)

    def queue_mod(self, mod, installed=None):
        """Put MOD's install or update in the queue. Returns (item, added); raises QueueError."""
        queue = self.queue()
        if queue is None:
            raise dlqueue.QueueError("No mod library folder is set.")
        kind, filename = dlqueue.describe(mod, installed)
        item, added = queue.add(mod.id, mod.name or mod.id, mod.latest.version, kind, filename)
        if added:
            self.dlq_runner.kick()
        return item, added

    def queue_auto_updates(self, candidates, installed):
        """Queue the updates of mods set to install updates, unless the last try failed or was
        cancelled (clearing it from the Downloads tab asks again). One cancelled in an earlier run
        waits for the next version, or for the player to press Update."""
        queue = self.queue()
        if queue is None:
            return
        for mod in candidates:
            last = queue.for_mod(mod.id)
            if last is not None and last.state in (dlqueue.FAILED, dlqueue.CANCELLED):
                continue
            if queue.declined(mod.id, mod.latest.version):
                continue
            if not catalog.download_links(mod.latest.links):
                continue
            try:
                self.queue_mod(mod, installed.get(mod.id.strip().casefold()))
            except dlqueue.QueueError:
                return

    def start_install(self, mod_id, with_requirements=False):
        """Queue a catalog mod (and, when asked, the catalog mods it needs first)."""
        mod = self.catalog_cache().mod(mod_id)
        if mod is None:
            self.show_catalogs()
            return
        chain = self.required_mods(mod) if with_requirements else []
        for entry in chain + [mod]:
            if not catalog.download_links(entry.latest.links):
                self.show_message("No download link",
                                  "%s has no HTTP or Google Drive download link in the catalog."
                                  % (entry.name or entry.id))
                return
        try:
            for entry in chain + [mod]:
                self.queue_mod(entry, self._installed_record(entry.id))
        except dlqueue.QueueError as e:
            self.show_message("Could not queue the download", str(e))
            return
        self.show_catalog_mod(mod.id)

    def required_mods(self, mod):
        """The catalog mods MOD needs that are not installed, those they need first, without
        repeats. A requirement that is not in any catalog is left out."""
        found, seen = [], {mod.id.casefold()}

        def visit(wanted):
            for requirement in wanted.requirements:
                key = requirement.mod_id.casefold()
                if not key or key in seen:
                    continue
                seen.add(key)
                if self._installed_record(requirement.mod_id) is not None:
                    continue
                needed = self.catalog_cache().mod(requirement.mod_id)
                if needed is None:
                    continue
                visit(needed)
                found.append(needed)

        visit(mod)
        return found

    def go_to_downloads(self):
        names = self.tab_names()
        self.show_menu(names.index("Downloads") if "Downloads" in names else None)

    STATE_TEXT = {dlqueue.QUEUED: "Queued", dlqueue.DOWNLOADING: "Downloading",
                  dlqueue.INSTALLING: "Installing", dlqueue.PAUSED: "Paused",
                  dlqueue.FAILED: "Failed", dlqueue.CANCELLED: "Cancelled", dlqueue.DONE: "Installed"}

    def download_detail(self, item):
        """The line under an item's name: version and what it is doing."""
        request = self.queue().requested(item.id) if self.queue() is not None else None
        if item.state == dlqueue.DOWNLOADING and request:
            state = "Pausing…" if request == "pause" else "Cancelling…"
        elif item.state == dlqueue.DOWNLOADING and item.kind == "patch":
            state = "Downloading patch"
        else:
            state = self.STATE_TEXT[item.state]
        parts = ["v%s" % item.version, state]
        if item.state == dlqueue.FAILED and item.error:
            parts.append(item.error)
        return " · ".join(parts)

    def queued_button_text(self, item):
        """The catalog page's button for a mod that is in the queue."""
        if item.state == dlqueue.DOWNLOADING and item.total:
            state = "Downloading %d%%" % min(100, int(100 * item.done / item.total))
        else:
            state = self.STATE_TEXT[item.state]
        return "%s · View downloads" % state

    def tab_downloads(self, keep):
        updates = self.updates_section()
        queue = self.queue()
        # "No downloads" would be all there is to read above the updates.
        content = [] if updates and queue is not None and not queue.items() else self.downloads_section(keep)
        return content + updates

    def pending_updates(self):
        """The updates the Downloads tab offers, by name: not those it already lists with Retry."""
        queue = self.queue()
        if queue is None:
            return []
        retry = {item.mod_id.strip().casefold() for item in queue.items()
                 if item.state in (dlqueue.FAILED, dlqueue.CANCELLED)}
        return sorted((mod for key, mod in self.mod_updates().items() if key not in retry),
                      key=lambda mod: (mod.name or mod.id).casefold())

    def updates_section(self):
        """The mods with an update, under the queue on the Downloads tab."""
        updates = self.pending_updates()
        if not updates:
            return []
        content, ready = [self.section("Available updates", str(len(updates)))], 0
        for mod in updates:
            linked = bool(catalog.download_links(mod.latest.links))
            detail = "v%s → v%s" % (self._installed_record(mod.id).version, mod.latest.version)
            if mod.latest.download_size:
                detail += " · " + self._catalog_size(mod)
            if not linked:
                detail += " · no direct download"
            if [entry for entry in self._missing_requirements(mod) if not entry[2]]:
                detail += " · needs a mod that is not installed"  # a note: it may have run without it
            card = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10)), "card")
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            texts.pack_start(label(mod.name or mod.id, "row-title"), False, False, 0)
            texts.pack_start(label(detail, "row-detail"), False, False, 0)
            card.pack_start(texts, False, False, 0)
            update = None
            if linked:
                ready += 1
                update = self.button("Update", lambda m=mod: self.queue_updates([m]),
                                     key="update/%s" % mod.id)
            card.pack_start(self.buttons(update, self.button(
                "Details", lambda m=mod: self.show_catalog_mod(m.id), key="update/%s/details" % mod.id)),
                False, False, 0)
            card.grouped = False
            content.append(card)
        if ready > 1:
            content.append(self.buttons(self.button("Update all", self.queue_all_updates, key="update/all")))
        return content

    def queue_all_updates(self):
        self.queue_updates([mod for mod in self.pending_updates() if catalog.download_links(mod.latest.links)])

    def queue_updates(self, mods):
        """Queue the updates of MODS; the selection goes to the next update, else to the download."""
        item = None
        try:
            for mod in mods:
                item, _added = self.queue_mod(mod, self._installed_record(mod.id))
        except dlqueue.QueueError as e:
            self.show_message("Could not queue the download", str(e))
            return
        left = [mod for mod in self.pending_updates() if catalog.download_links(mod.latest.links)]
        if left:
            self.downloads_changed("update/%s" % left[0].id)
        elif item is not None:
            self.downloads_changed("download/%s/pause" % item.id)

    def downloads_section(self, keep=None):
        """The queue's rows and its footer, for the Downloads tab (or a screen that embeds them)."""
        queue = self.queue()
        self.dl_widgets = {}
        if queue is None:
            return [label("Downloads need a mod library folder, which is set up with the game "
                          "install.", "muted")]
        items = queue.items()
        if not items:
            return [label("No downloads", "page-title"),
                    label("Mods you install from Catalogs, on the Play tab, wait here. They carry on "
                          "after the app is closed.", "muted")]
        movable = [item.id for item in items if item.state in dlqueue.MOVABLE]
        content = [self.download_row(queue, item, movable) for item in items]
        if any(item.state in dlqueue.FINISHED for item in items):
            content.append(self.buttons(self.button("Clear finished", self.clear_finished,
                                                    key="download/clear")))
        return content

    def download_row(self, queue, item, movable):
        card = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10)), "card")
        detail = label(self.download_detail(item), "row-detail")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.pack_start(label(item.name, "row-title"), False, False, 0)
        texts.pack_start(detail, False, False, 0)
        if item.note and item.state == dlqueue.DONE:
            texts.pack_start(label(item.note, "row-detail"), False, False, 0)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(8))
        head.pack_start(texts, True, True, 0)
        if item.state in dlqueue.MOVABLE:
            position = movable.index(item.id)
            up = self.button("▲", lambda i=item: self.move_download(i.id, -1), key="download/%s/up" % item.id)
            down = self.button("▼", lambda i=item: self.move_download(i.id, 1),
                               key="download/%s/down" % item.id)
            up.set_sensitive(position > 0)
            down.set_sensitive(position < len(movable) - 1)
            up.set_tooltip_text("Download earlier")
            down.set_tooltip_text("Download later")
            for arrow in (up, down):
                styled(arrow, "arrow")
                arrow.set_valign(Gtk.Align.CENTER)
                head.pack_start(arrow, False, False, 0)
        card.pack_start(head, False, False, 0)
        if item.state in (dlqueue.DOWNLOADING, dlqueue.INSTALLING, dlqueue.PAUSED):
            bar = Gtk.ProgressBar()
            bar.set_show_text(True)
            self.fill_progress(bar, item, queue.speed(item.id))
            if item.state == dlqueue.INSTALLING:
                bar.set_fraction(1.0)
                bar.set_text("")
            card.pack_start(bar, False, False, 0)
            self.dl_widgets[item.id] = {"bar": bar, "detail": detail}
        card.pack_start(self.buttons(*self.download_buttons(queue, item)), False, False, 0)
        card.grouped = False
        return card

    def download_buttons(self, queue, item):
        def act(name, callback, focus=None):
            return self.button(name, lambda: callback(item.id), key="download/%s/%s" % (item.id, name.lower()))

        pending = queue.requested(item.id) is not None
        if item.state in (dlqueue.QUEUED, dlqueue.DOWNLOADING):
            pause, cancel = act("Pause", self.pause_download), act("Cancel", self.cancel_download)
            pause.set_sensitive(not pending)
            cancel.set_sensitive(queue.requested(item.id) != "cancel")
            return [pause, cancel]
        if item.state == dlqueue.PAUSED:
            return [act("Resume", self.resume_download), act("Cancel", self.cancel_download)]
        if item.state in (dlqueue.FAILED, dlqueue.CANCELLED):
            return [act("Retry", self.retry_download), act("Clear", self.clear_download)]
        if item.state == dlqueue.INSTALLING:
            cancel = act("Cancel", self.cancel_download)
            cancel.set_sensitive(False)
            return [cancel]
        return []

    def downloads_changed(self, focus_key=None):
        """Show the Downloads tab again after the user's action, selecting FOCUS_KEY."""
        if self.page_key == "menu/Downloads":
            self.show_menu(self.menu_tab, focus_key=focus_key)

    def pause_download(self, item_id):
        self.queue().pause(item_id)
        self.downloads_changed("download/%s/resume" % item_id)

    def resume_download(self, item_id):
        if self.queue().resume(item_id):
            self.dlq_runner.kick()
        self.downloads_changed("download/%s/pause" % item_id)

    def cancel_download(self, item_id):
        self.queue().cancel(item_id)
        self.downloads_changed()

    def retry_download(self, item_id):
        if self.queue().retry(item_id):
            self.dlq_runner.kick()
        self.downloads_changed("download/%s/pause" % item_id)

    def clear_download(self, item_id):
        self.queue().remove(item_id)
        self.downloads_changed()

    def clear_finished(self):
        self.queue().clear_finished()
        self.downloads_changed()

    def move_download(self, item_id, direction):
        """▲ or ▼ on the Downloads tab: the selection stays on the moved item's arrow, or on its
        other arrow once it reaches the top or the bottom of the movable items."""
        queue = self.queue()
        if queue.move(item_id, direction) is None:
            return
        movable = [item.id for item in queue.items() if item.state in dlqueue.MOVABLE]
        position = movable.index(item_id)
        side = "up" if direction < 0 else "down"
        if (direction < 0 and position == 0) or (direction > 0 and position == len(movable) - 1):
            side = "down" if direction < 0 else "up"
        self.downloads_changed("download/%s/%s" % (item_id, side))

    # ---- subscriptions ----------------------------------------------------------------------

    def show_subscriptions(self, note=None):
        self.ensure_status()
        try:
            w = self.shop()
            subscriptions = w.settings.subscriptions
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the subscriptions", str(e))
            return
        note = note or self.take_catalog_note()
        content = [label("Catalog subscriptions", "page-title"),
                   label("Catalogs refresh by themselves about once a day. The last good copy "
                         "stays when one can't be reached.", "muted")]
        if note:
            content.append(self.text_card(note))
        if not subscriptions:
            content.append(label("There are no subscriptions yet.", "muted"))
        for subscription in subscriptions:
            detail = "last checked %s" % subscription.last_check if subscription.last_check \
                else "never checked"
            if subscription.failures:
                detail += " · %d failed check%s" % (
                    subscription.failures, "" if subscription.failures == 1 else "s")
            content.append(self.row(subscription.name or subscription.url,
                                    lambda url=subscription.url: self.show_subscription(url),
                                    detail=detail))
        content.append(self.buttons(
            self.refresh_button("Refresh all catalogs"),
            self.button("Add a subscription", self.show_add_subscription)))
        self.page_with_back("Subscriptions", content, key="subscriptions",
                            reopen=self.show_subscriptions, alive=self.is_installed)

    def subscription(self, url):
        """The subscription with URL, or None. Raises like shop()."""
        return next((item for item in self.shop().settings.subscriptions if item.url == url), None)

    def subscribed(self, url):
        try:
            return self.subscription(url) is not None
        except (KeyError, workshop.WorkshopError):
            return False

    def show_subscription(self, url, note=None):
        try:
            subscription = self.subscription(url)
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the subscription", str(e))
            return
        if subscription is None:
            self.show_subscriptions(note=note)
            return
        note = note or self.take_catalog_note()
        lines = [subscription.url]
        if subscription.last_check:
            lines.append("Last successful check: %s" % subscription.last_check)
        else:
            lines.append("Never checked successfully.")
        if subscription.failures:
            lines.append("Failed checks in a row: %d" % subscription.failures)
        content = [label(subscription.name or "Catalog", "page-title"),
                   label("\n".join(lines))]
        if note:
            content.append(self.text_card(note))
        content.append(self.buttons(
            self.refresh_button("Refresh now"),
            self.button("Remove", lambda: self.confirm_remove_subscription(url))))
        self.page_with_back(subscription.name or "Catalog", content, key="subscription/%s" % url,
                            reopen=lambda note=None: self.show_subscription(url, note),
                            alive=lambda: self.subscribed(url))

    def confirm_remove_subscription(self, url):
        try:
            subscription = self.subscription(url)
        except (KeyError, workshop.WorkshopError):
            subscription = None
        if subscription is None:
            self.show_subscriptions()
            return
        remove = self.button("Remove subscription",
                             lambda: self.remove_subscription(url), primary=True)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Remove this subscription?", "page-title"),
            self.text_card("%s\n\nThe cached catalog and the installed mods stay; only the "
                           "subscription list changes." % (subscription.name or subscription.url))),
            True, True, 0)
        page.pack_start(self.column(self.buttons(remove, cancel), scroll=False), False, False, 0)
        self.show(page, title="Remove subscription", focus=cancel)
        self.on_cancel = self.go_back

    def remove_subscription(self, url):
        try:
            w = self.shop()
            subscription = next(item for item in w.settings.subscriptions if item.url == url)
            w.settings.remove_subscription(url)
            w.settings.save()
        except StopIteration:
            self.show_subscriptions()
            return
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not remove the subscription", str(e))
            return
        self.history.drop(lambda key: key == "subscription/%s" % url)
        self.catalog_cache_store = None
        if self.catalog_run is not None:  # it would write the removed catalog back into the cache
            self.cancel_catalog_run()
        self.show_subscriptions(note="Removed %s." % (subscription.name or subscription.url))

    def show_add_subscription(self):
        name = self.text_entry("")
        url = self.text_entry("", placeholder="iros://Url/https$example.com/catalog.xml or https://…")
        create = self.button("Add subscription", lambda: self.add_subscription(name.get_text(),
                                                                              url.get_text()),
                             primary=True)
        cancel = self.button("Cancel", self.go_back)
        url.connect("activate", lambda *_: self.add_subscription(name.get_text(), url.get_text()))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Add a subscription", "page-title"),
            label("The name is only for this list; the URL is the catalog's address, as "
                  "its authors publish it. A plain https link is accepted too.", "muted"),
            label("Name"), name.field, label("Catalog URL"), url.field), True, True, 0)
        page.pack_start(self.column(self.buttons(create, cancel), scroll=False), False, False, 0)
        self.show(page, title="Add subscription", focus=name)
        self.on_cancel = self.go_back

    def add_subscription(self, name, url):
        url = url.strip()
        if not url:
            self.show_subscriptions(note="The catalog needs a URL.")
            return
        if not url.lower().startswith("iros://"):
            url = catalog.iros_url(url)
        if not catalog.http_url(url):
            self.show_subscriptions(note="That URL is not an HTTP catalog link this app can "
                                          "fetch.")
            return
        try:
            w = self.shop()
            w.settings.add_subscription(name.strip() or url, url)
            w.settings.save()
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not add the subscription", str(e))
            return
        self.catalog_cache_store = None
        if self.catalog_run is not None:  # it does not know about the new catalog
            self.cancel_catalog_run()
        else:
            self.request_catalog_refresh()
        self.show_subscriptions(note="Added the subscription. Its catalog downloads in the background.")

    # ---- the background catalog refresh -----------------------------------------------------
    #
    # One refresh runs at a time, on a thread that only writes the catalog cache. What it learns
    # about the subscriptions is saved to settings.xml on the GTK thread, while no task is running.

    def catalogs_at_start(self):
        store = self.catalog_cache()
        if self.status.get("installed") and not store.loaded and store.sources():
            self.read_catalogs(None)
        self.request_catalog_refresh()

    def refresh_catalogs(self):
        """Refresh all catalogs, Refresh now and Try again: fetch whether or not it is due."""
        self.ensure_status()
        if not self.status.get("installed"):
            self.show_message("Catalogs", NOT_SET_UP)
            return
        try:
            subscriptions = self.shop().settings.subscriptions
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the subscriptions", str(e))
            return
        if not subscriptions:
            self.show_subscriptions(note="Add a subscription first.")
            return
        self.catalog_note = None
        self.request_catalog_refresh(force=True, manual=True)
        self.show_catalog_change()

    def request_catalog_refresh(self, force=False, manual=False):
        """Start a refresh, if one is due or FORCE is set. While another is running, or an uninstall
        is, it waits for that to end."""
        compatdata = self.status.get("compatdata")
        if not self.status.get("installed") or not compatdata:
            return
        uninstalling = self.task is not None and self.task_args[:1] == ["--uninstall"]
        if self.catalog_run is not None or uninstalling:
            waiting = self.catalog_again or {"force": False, "manual": False}
            self.catalog_again = {"force": waiting["force"] or force,
                                  "manual": waiting["manual"] or manual}
            return
        store = catalog_store.CatalogStore()
        try:
            subscriptions = self.shop().settings.subscriptions
            if not subscriptions or not (force or store.refresh_due(subscriptions, time.time())):
                return
        except Exception as e:  # unreadable settings or index: the Catalogs pages say so
            print("catalog refresh not started: %s" % e, file=sys.stderr)
            return
        run = {"store": store, "subscriptions": subscriptions, "compatdata": compatdata,
               "force": force, "manual": manual, "cancel": catalog_store.Cancel()}
        self.catalog_run = run
        threading.Thread(target=self._refresh_worker, args=(run,), name="catalog-refresh",
                         daemon=True).start()

    def cancel_catalog_run(self):
        """Stop the running refresh before it writes anything more, and start over afterwards."""
        run = self.catalog_run
        run["cancel"].set()
        waiting = self.catalog_again or {"force": False, "manual": False}
        self.catalog_again = {"force": waiting["force"] or run["force"],
                              "manual": waiting["manual"] or run["manual"]}

    def _refresh_worker(self, run):
        result, error = None, None
        try:
            result = run["store"].refresh(run["subscriptions"], fetcher=catalog_store.fetch_url,
                                          cancel=run["cancel"])
        except catalog_store.RefreshCancelled:
            pass
        except Exception as e:
            error = str(e) or type(e).__name__
        GLib.idle_add(self._refresh_finished, run, result, error)

    def _refresh_finished(self, run, result, error):
        self.catalog_run = None
        current = (not run["cancel"].cancelled and self.status.get("installed")
                   and self.status.get("compatdata") == run["compatdata"])
        if current:
            self.catalog_result = {"fetched": len(result.fetched) if result else 0,
                                   "failed": list(result.failed) if result else [],
                                   "error": error}
            if result is not None:
                self.catalog_cache_store = run["store"]
                self.catalog_merge = (run["compatdata"], result.subscriptions)
                self.apply_catalog_merge()
                self.prefetch_previews()
                if not result.failed and result.catalog.mods:
                    self.prune_previews()
            if run["manual"]:
                fetched = self.catalog_result["fetched"]
                lines = [] if error else ["Updated %d catalog%s." % (fetched, "" if fetched == 1 else "s")]
                lines += [self.catalog_problem()] if self.catalog_problem() else []
                self.catalog_note = "\n".join(lines)
        again, self.catalog_again = self.catalog_again, None
        if again:
            self.request_catalog_refresh(**again)
        self.show_catalog_change()
        self.check_updates()
        return False

    def apply_catalog_merge(self):
        """Save each subscription's last check and failure count from the last refresh into the
        settings as they are now. A task may be rewriting or removing settings.xml, so this waits
        for it to end. True when something was saved."""
        if self.catalog_merge is None or self.task is not None:
            return False
        (compatdata, fetched), self.catalog_merge = self.catalog_merge, None
        if not self.status.get("installed") or self.status.get("compatdata") != compatdata:
            return False
        learned = {item.url.strip().casefold(): item for item in fetched}
        try:
            settings = self.shop().settings
            subscriptions = settings.subscriptions
            for subscription in subscriptions:
                found = learned.get(subscription.url.strip().casefold())
                if found is not None:
                    subscription.last_check = found.last_check
                    subscription.failures = found.failures
            settings.set_subscriptions(subscriptions)
            settings.save()
        except Exception as e:
            print("could not save the catalog check times: %s" % e, file=sys.stderr)
            return False
        return True

    def catalogs_after_task(self, args, code):
        """A task has ended: save what a refresh learned while it ran, and fetch the catalogs a new
        or restored install needs."""
        if self.task is not None:
            return False
        if args[:1] == ["--uninstall"]:
            if not self.status.get("installed"):
                self.catalog_cache_store = None
                self.catalog_result = self.catalog_note = self.catalog_again = None
            else:
                self.prefetch_previews()
        self.previews.resume()
        saved = self.apply_catalog_merge()
        if self.catalog_run is None:
            again, self.catalog_again = self.catalog_again, None
            if again:
                self.request_catalog_refresh(**again)
            elif code == 0 and args[:1] in (["--install"], ["--restore"]):
                self.request_catalog_refresh()
        if saved or self.catalog_run is not None:
            self.show_catalog_change()
        self.check_updates()
        return False

    def catalog_problem(self):
        """What went wrong in the last refresh, or an empty string."""
        result = self.catalog_result
        if not result:
            return ""
        if result["error"]:
            return "Could not refresh the catalogs: %s" % result["error"]
        if result["failed"]:
            return "\n".join(["Could not fetch:"] + ["· %s: %s" % (name, message)
                                                     for name, message in result["failed"]])
        return ""

    def take_catalog_note(self):
        note, self.catalog_note = self.catalog_note, None
        return note or None

    def refresh_button(self, text):
        running = self.catalog_run is not None
        # It stays selectable while it does nothing: a disabled button would hand the selection
        # to its neighbour, and the next press with it.
        return self.button("Refreshing…" if running else text,
                           (lambda: None) if running else self.refresh_catalogs,
                           primary=True, key="refresh")

    def show_catalog_change(self):
        """Build the page on screen again if it shows the catalogs or their refresh, with its
        selection and scroll kept. A popup or the keyboard is waited for; any other page is left
        alone and is up to date when it is next opened."""
        if self.catalog_show_timer is None:
            self._show_catalog_change()

    def _show_catalog_change(self):
        self.catalog_show_timer = None
        key = self.page_key or ""
        shows = key in ("catalogs", "subscriptions", "installed", "menu/Play", "menu/Downloads") \
            or key.startswith("subscription/")
        if not shows or not self.on_entry or self.task is not None or not self.status.get("installed"):
            return False
        if self.popup is not None or self.keyboard.is_open():
            self.catalog_show_timer = GLib.timeout_add(300, self._show_catalog_change)
            return False
        entry = self.history.top()
        if entry is not None and entry.key == key and entry.alive():
            entry.reopen()
        return False

    # ---- launch -----------------------------------------------------------------------------

    def play(self, vanilla=False):
        """Start FF7. Its window covers the app; the menu returns when the game exits."""
        if self.task is not None:
            return
        queue = self.queue()
        if not vanilla and queue is not None:
            if queue.installing():
                self.show_message("A mod is being installed", "Try again in a moment.",
                                  save_logs=False)
                return
            downloads = queue.counts()["active"]
            problems = self.launch_problem_lines(queue)
            if downloads or problems:
                self.show_play_check(downloads, problems)
                return
        self.start_play(vanilla)

    def start_play(self, vanilla=False):
        self.startup_note = None
        self.start_task(["--play"] + (["--vanilla"] if vanilla else []), on_success=self.after_play)

    def launch_problem_lines(self, queue):
        """What is wrong with the active mods, one sentence each. A requirement whose download is
        queued or running reads as such."""
        try:
            entries = self.shop().launch_problem_entries()
        except (KeyError, workshop.WorkshopError):
            return []
        lines = []
        for entry in entries:
            item = queue.for_mod(entry["other_id"])
            if entry["kind"] == "missing" and item is not None and item.state in dlqueue.ACTIVE:
                lines.append("%s needs %s, which is queued for download." % (entry["name"], entry["needed"]))
            else:
                lines.append(entry["text"])
        return list(dict.fromkeys(lines))

    def show_play_check(self, downloads, problems):
        """Ask before playing while downloads are still to come or active mods have problems."""
        content = [label("Play with mods?", "page-title")]
        if downloads:
            content.append(self.text_card(
                "%d download%s still in progress. Mods that finish after the game starts are not "
                "in this session." % (downloads, " is" if downloads == 1 else "s are")))
        if problems:
            content += [self.section("Mod problems"),
                        self.group([self.info_row(line) for line in problems])]
        go = self.button("Play anyway", lambda: self.start_play(False), primary=True)
        pause = None
        if downloads:
            def pause_and_play():
                self.queue().pause_all()
                self.start_play(False)
            pause = self.button("Pause downloads and play", pause_and_play)
        cancel = self.button("Cancel", self.go_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(*content), True, True, 0)
        page.pack_start(self.column(self.buttons(go, pause, cancel), scroll=False), False, False, 0)
        self.show(page, title="Play", focus=go)
        self.on_cancel = self.go_back

    def after_play(self):
        self.refresh()
        top = self.history.top()
        if top is not None and top.key == "setup" and not self.setup_needed():
            self.go_to_menu()
        else:
            self.resume_page()


def reset_log():
    """Empty 7thdroid.log, so it only ever holds the current session, and drop the last session's
    UI trace."""
    state = paths.state_dir()
    os.makedirs(state, exist_ok=True)
    open(os.path.join(state, log_index.LOG_NAME), "w").close()
    try:
        os.remove(os.path.join(state, log_index.TRACE_NAME))
    except FileNotFoundError:
        pass


def start_fault_log():
    """Have a fatal signal (SIGSEGV, SIGABRT, ...) leave every thread's Python stack on stderr.

    DroidDeck keeps the app's stderr in the session's own log folder, which Save logs bundles, so the
    stack survives the next start (reset_log empties 7thdroid.log then). 7thdroid.sh starts the app
    with `python3 -I`, which ignores PYTHONFAULTHANDLER, so it is enabled here.
    """
    try:
        faulthandler.enable(all_threads=True)
    except (RuntimeError, ValueError):
        pass  # no usable stderr: nothing to write to


def main():
    reset_log()
    start_fault_log()
    App()
    Gtk.main()


if __name__ == "__main__":
    main()
