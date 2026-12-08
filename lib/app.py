#!/usr/bin/env python3
"""7thDroid's app: the menu and manager pages, and the parent of its bash tasks.

The app owns the window. A task runs as `bash 7thdroid.sh <task>` and attaches to this window
through the same FIFO protocol lib/ui.sh uses, so install/backup questions and progress appear
here. A task that fails or is cancelled ends; the menu comes back.

Run it from 7thdroid.sh, or directly: python3 lib/app.py
"""

import json
import os
import shutil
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
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

import launch  # noqa: E402
import ui_gtk  # noqa: E402
from manager import (catalog, catalog_store, controls, download, game_install, install, movies,
                     paths, prefs, workshop)  # noqa: E402
from manager.model import OptionValue  # noqa: E402
from ui_gtk import label, styled  # noqa: E402

APP_NAME = "7thDroid"
NOT_SET_UP = "%s isn't set up yet." % APP_NAME


# The general options kept in 7th Heaven's settings.xml: (name, title, detail)
GENERAL_OPTIONS = (
    ("AutoActiveNewMods", "Activate newly installed mods automatically", None),
    ("AutoImportMods", "Import mods from library automatically",
     "Mods copied into the library folder are added to the list"),
    ("warn_mod_code", "Warn when mod contains code", "Ask before enabling a mod that can run code"),
    ("AutoSortMods", "Auto sort mods by default", "Load order follows each mod's category"),
    ("AutoUpdateMods", "Auto update mods by default", None),
    ("BypassCompatibility", "Ignore mod compatibility restrictions",
     "Enable mods their authors say don't work together"),
)

CONTROL_SWITCHES = (
    ("enable_analogue_controls", "Analogue controls", None),
    ("enable_auto_run", "Auto run", None),
    ("enable_inverted_horizontal_camera_controls", "Invert horizontal controls", None),
    ("enable_inverted_vertical_camera_controls", "Invert vertical controls", None),
)

DEBUG_SWITCHES = (
    ("show_stats", "Show debug info", None),
    ("show_version", "Show driver version", None),
    ("show_renderer_backend", "Show graphics API", None),
)

# FFNx has no setting for these; they are switched in the game and start off at every launch.
CHEAT_HOTKEYS = (
    ("Random battles", "CTRL+B, or L3 then ○"),
    ("Auto-attack", "CTRL+A, or L3 then △"),
    ("Skip movies", "CTRL+S, or L3 then □"),
    ("Soft reset", "CTRL+R, or L3 then Select+Start"),
)


class App(ui_gtk.Window):
    def __init__(self):
        self.root = os.path.dirname(HERE)
        self.script = os.path.join(self.root, "7thdroid.sh")
        self.status = {}
        self.task = None
        self.task_done = None
        self.menu_tab = 0
        self.menu_item = {}
        self.startup_note = None
        self.catalog_cache_store = None
        self.catalog_loading = False
        self.catalog_search = ""
        self.catalog_limit = 60
        self.catalog_category = ""
        self.catalog_language = ""
        self.catalog_install_filter = "all"
        self.catalog_update_filter = "all"
        self.catalog_sort = "name"
        self.catalog_sort_desc = False
        self.catalog_refreshing = False
        self.auto_update_queue = []
        self.auto_update_failed = set()
        self.control_edit = None
        self.movie_folder = ""
        self.install1998_source = ""
        self.install1998_parent = ""
        self.download = None
        self.download_widgets = None
        self.fifo_dir = tempfile.mkdtemp(prefix="7thdroid-app-")
        request = os.path.join(self.fifo_dir, "req")
        reply = os.path.join(self.fifo_dir, "resp")
        os.mkfifo(request, 0o600)
        os.mkfifo(reply, 0o600)
        super().__init__((request, reply), owner=0, read_write=True, ready=False)
        self.win.set_title(APP_NAME)
        self.refresh()
        self.startup_note = self.auto_import()
        self.show_menu()

    # ---- status and tasks -------------------------------------------------------------------

    def refresh(self):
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

    def task_log(self):
        state = paths.state_dir()
        os.makedirs(state, exist_ok=True)
        return os.path.join(state, "app.log")

    def start_task(self, args, on_success=None):
        if self.task is not None:
            return
        if self.download is not None or self.catalog_refreshing:
            self.show_message("Busy", "Wait for the download or catalog refresh to finish first.",
                              save_logs=False)
            return
        self.drain_replies()
        env = dict(os.environ)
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
                                       close_fds=True)
        except OSError as e:
            log.close()
            self.show_message("Could not start 7thDroid's task", str(e))
            return
        log.close()
        self.task = process.pid
        self.task_done = on_success
        self.on_cancel = None
        self.show(self.waiting_page(), title=APP_NAME, activity=True)
        GLib.child_watch_add(process.pid, self.on_task_done)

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
        self.task = None
        self.pending = None
        self.on_cancel = None
        self.stop_progress()
        try:
            self.win.show_all()
        except Exception:
            pass
        callback, self.task_done = self.task_done, None
        if code == 0 and callback is not None:
            try:
                callback()
            except Exception:
                import traceback
                traceback.print_exc()
                self.refresh()
                self.show_menu(self.menu_tab)
            return
        self.refresh()
        self.show_menu(self.menu_tab)

    def quit(self):
        self.win.destroy()
        shutil.rmtree(self.fifo_dir, ignore_errors=True)
        Gtk.main_quit()

    def confirm_quit(self):
        leave = self.button("Exit 7thDroid", self.quit, primary=True)
        stay = self.button("Stay", lambda: self.show_menu(self.menu_tab or 0))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label("Exit 7thDroid?", "page-title"),
                                    label("Saves and mods are kept; only the window closes.", "muted")),
                        True, True, 0)
        page.pack_start(self.column(self.buttons(leave, stay), scroll=False), False, False, 0)
        self.show(page, title=APP_NAME, focus=stay)
        self.on_cancel = lambda: self.show_menu(self.menu_tab or 0)

    # ---- menu -------------------------------------------------------------------------------

    def tab_names(self):
        if self.status.get("installed"):
            return ["Play", "Manage", "Settings", "Logs"]
        return ["Install", "Logs"]

    def show_menu(self, index=None):
        if index is None:
            index = self.menu_tab or 0
        names = self.tab_names()
        index = max(0, min(index, len(names) - 1))
        self.menu_tab = index
        name = names[index]
        kept = {}

        def keep(key, widget):
            """Remember WIDGET under KEY, so coming back to this tab returns to it."""
            def remember(*_):
                self.menu_item[name] = key

            widget.connect("focus-in-event", lambda *_: remember() or False)
            widget.connect("clicked", remember)
            kept[key] = widget
            return widget

        content = getattr(self, "tab_" + name.lower())(keep)
        focus = kept.get(self.menu_item.get(name)) or next(iter(kept.values()), None)
        self.show(self.column(*content), tabs=names, tab_index=index, on_tab=self.show_menu,
                  title=APP_NAME, focus=focus)
        self.on_cancel = self.confirm_quit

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
        return keep("Quit", styled(self.button("Quit", self.quit), "flat-button"))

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
        content += [
            self.buttons(modded, vanilla),
            self.section("Mods"),
            self.menu_row(keep, "Installed mods", self.show_installed, self.profile_detail()),
            self.menu_row(keep, "Profiles", self.show_profiles, self.profiles_detail()),
            self.menu_row(keep, "Catalogs", self.show_catalogs, self.catalog_detail()),
            self.quit_button(keep),
        ]
        return content

    def tab_manage(self, keep):
        return [
            self.section("Install"),
            self.menu_row(keep, "Update or repair",
                          lambda: self.start_task(["--install", "--update"]),
                          "Run the installer again over this install"),
            self.menu_row(keep, "Add to Steam", lambda: self.start_task(["--steam-shortcut"]),
                          "Play from Steam for the overlay and achievements"),
            self.section("Game files"),
            self.menu_row(keep, "Prepare game files", self.show_game_files,
                          "Executables, patch, folders, controls"),
            self.menu_row(keep, "Movies", self.show_movies, self.movies_detail()),
            self.menu_row(keep, "Install a 1998 game", self.show_install_1998,
                          "From the four PC discs"),
            self.section("Backup"),
            self.menu_row(keep, "Back up", lambda: self.start_task(["--backup"]),
                          "Saves, settings, profiles and, if you like, mods"),
            self.menu_row(keep, "Restore a backup", lambda: self.start_task(["--restore"])),
            self.section("Remove"),
            self.menu_row(keep, "Uninstall", lambda: self.start_task(["--uninstall"]),
                          "Your own game files are not touched"),
        ]

    def tab_logs(self, keep):
        content = []
        if self.status.get("installed"):
            content.append(self.menu_row(keep, "Show the last log", self.show_log))
        content.append(self.menu_row(keep, "Save logs", self.save_logs,
                                     "A redacted bundle in Documents/7thDroid Logs"))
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
        return "%s · %d installed" % (profile.name, count)

    def profiles_detail(self):
        try:
            profile = workshop.Workshop(self.status["compatdata"]).load().load_profile()
        except (KeyError, workshop.WorkshopError):
            return None
        active = len(profile.active_items)
        return "%s · %d active mod%s" % (profile.name, active, "" if active == 1 else "s")

    def movies_detail(self):
        try:
            state = movies.status(launch.game_folder_for(self.shop()))
        except (KeyError, workshop.WorkshopError, launch.LaunchError):
            return None
        return "%d of %d present" % (state["present"], state["required"])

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

        def choice(key, title, detail=None, choices=None, change=None):
            row = self.choice_row(title, choices or prefs.CHOICES[key][1], stored.get(key),
                                  change or (lambda value: self.save_pref(key, value)), detail=detail)
            content.append(keep(key, row))
            return row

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

        content.append(self.section("Appearance"))
        switch("dark_theme", "Dark theme", change=self.set_theme)

        content.append(self.section("Controls"))
        for key, title, detail in CONTROL_SWITCHES:
            switch(key, title, detail)
        content.append(self.menu_row(keep, "Key bindings", self.show_bindings,
                                     os.path.splitext(preset)[0] or "No preset selected"))

        content.append(self.section("Graphics"))
        choice("renderer_backend", "Graphics API", "Auto uses Vulkan here")
        display = Gdk.Display.get_default()
        screens = display.get_n_monitors() if display else 1
        choice("display_index", "Display", choices=[(-1, "Primary display")] +
               [(number, "Display %d" % (number + 1)) for number in range(screens)])
        choice("resolution", "Resolution")
        choice("internal_resolution_scale", "Internal resolution scaler")
        switch("show_fps", "Show FPS")
        choice("window_mode", "Window mode")
        choice("aspect_ratio", "Aspect ratio")
        choice("enable_antialiasing", "Antialiasing")
        switch("enable_uncrop", "Vertical uncrop")
        switch("enable_anisotropic", "Anisotropic filtering")
        switch("enable_vsync", "Vertical sync")
        switch("enable_lighting", "Advanced lighting")
        switch("enable_ntscj_gamut_mode", "NTSC-J gamut mode")
        choice("ff7_field_autosize_text_box", "Auto-size field text box")

        content.append(self.section("Cheats"))
        for title, keys in CHEAT_HOTKEYS:
            content.append(self.info_row(title, "Off at every launch. In game: %s" % keys))
        speed = {}

        def set_speed(key, value):
            self.save_pref(key, value)
            current = prefs.Prefs()  # the step and the limit switch on and off together
            for name, row in speed.items():
                row.set_value(current.get(name))

        speed["speedhack_step"] = choice(
            "speedhack_step", "Speed hack stepping", "In game: CTRL+↑/↓, or L3 then L1/R1",
            change=lambda value: set_speed("speedhack_step", value))
        speed["speedhack_max"] = choice(
            "speedhack_max", "Speed hack max", "In game: CTRL+←/→, or L3 then L2/R2, turns it on",
            change=lambda value: set_speed("speedhack_max", value))

        content.append(self.section("Debug"))
        for key, title, detail in DEBUG_SWITCHES:
            switch(key, title, detail)
        content.append(label("Graphics, controls and debug settings are written to FFNx.toml when "
                             "the game starts.", "muted"))
        return content

    def save_pref(self, key, value):
        try:
            prefs.Prefs().set(key, value)
        except OSError as e:
            self.settings_error("Could not save the setting", str(e))
            return False
        return True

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
        self.error_page(title, message, back=self.show_menu)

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
            content.append(label("No .cfg presets were found in 7th Heaven/Resources/Controls.", "muted"))
            self.page_with_back("Key bindings", content, back_text="← Back to settings")
            return
        preset_row = self.choice_row("Preset", [(file, display) for display, file in presets], current,
                                     self.set_input_config)
        content += [self.section("Preset"), preset_row]
        if current and current not in controls.BUILT_IN_PRESETS:
            content.append(self.row("Delete this preset", lambda: self.confirm_delete_preset(current),
                                    chevron=False))
        focus = preset_row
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
        self.page_with_back("Key bindings", content, back_text="← Back to settings", focus=focus,
                            footer=note)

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
                     "Its bindings are lost. The built-in presets stay.", "Delete preset", delete,
                     self.show_bindings)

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

    # ---- game files -------------------------------------------------------------------------

    def show_game_files(self, note=None):
        try:
            w = self.shop()
            folder = launch.game_folder_for(w)
            english = os.path.isfile(os.path.join(folder, "data", "field", "flevel.lgp"))
            direct = os.path.isdir(os.path.join(folder, "direct"))
            target = launch.input_config_target(w, folder)
            controls = os.path.isfile(target)
            state = movies.status(folder)
        except (KeyError, workshop.WorkshopError, launch.LaunchError) as e:
            self.settings_error("Could not read the game files", str(e))
            return
        content = [label("Game files", "page-title"),
                   label("Play runs this preparation before a launch. You can run it here to see "
                         "what is missing or to prepare a newly installed game.", "muted")]
        if note:
            content.append(self.text_card(note))
        lines = [
            "Game folder: %s" % folder,
            "English game files: %s" % ("present" if english else "missing"),
            "Direct folders: %s" % ("present" if direct else "missing"),
            "ff7input.cfg: %s" % ("present" if controls else "not copied yet"),
            "Movies: %d of %d present" % (state["present"], state["required"]),
        ]
        content.append(self.text_card("\n".join(lines)))
        content.append(self.button("Prepare game files", self.prepare_game_files, primary=True))
        content.append(self.row("Movies", self.show_movies,
                                detail="%d of %d present" % (state["present"],
                                                              state["required"])))
        self.page_with_back("Game files", content, back_text="← Back to Manage")

    def prepare_game_files(self):
        self.show_loading_page("Preparing game files",
                               "Copying executables, checking the 4 GB patch and folders.")
        threading.Thread(target=self._prepare_worker, daemon=True).start()

    def _prepare_worker(self):
        try:
            report = launch.game_prepare(self.shop())
        except Exception as e:
            GLib.idle_add(self._prepare_done, None, str(e))
        else:
            GLib.idle_add(self._prepare_done, report, None)

    def _prepare_done(self, report, error):
        if error:
            self.settings_error("Could not prepare the game files", error)
        else:
            self.show_game_files(self._prepare_summary(report))
        return False

    @staticmethod
    def _prepare_summary(report):
        lines = []
        if report.get("rerelease"):
            lines.append("Copied: %s." % ", ".join(report["rerelease"]))
        else:
            lines.append("Game executables were already in place.")
        if report.get("directories"):
            lines.append("Created %d direct folders." % len(report["directories"]))
        else:
            lines.append("Direct folders were already present.")
        patch = report.get("4gb")
        lines.append({
            "patched": "Applied the 4 GB patch.",
            "already": "The launch executable already has the 4 GB patch.",
            "dry-run": "The 4 GB patch would be applied.",
            "not-pe": "The launch executable is not a Windows PE file.",
        }.get(patch, "4 GB patch: %s." % patch))
        if report.get("english") == "ok":
            lines.append("English game files are present.")
        else:
            lines.append("English game files are missing; mods will refuse to launch.")
        if report.get("steam_appid"):
            lines.append("steam_appid.txt: %s." % report["steam_appid"])
        input_state = {
            "copied": "Copied the selected controls preset.",
            "current": "ff7input.cfg already matches the selected controls preset.",
            "none": "No controls preset is selected.",
            "missing": "The selected controls preset is missing.",
            "no-user-folder": "The controls destination folder is missing.",
        }.get(report.get("input"), "Controls: %s." % report.get("input"))
        lines.append(input_state)
        return "\n".join(lines)

    def show_movies(self, note=None):
        try:
            w = self.shop()
            folder = launch.game_folder_for(w)
            state = movies.status(folder)
            available = movies.language_movies(folder)
        except (KeyError, workshop.WorkshopError, launch.LaunchError) as e:
            self.settings_error("Could not read the movies", str(e))
            return
        content = [label("Movies", "page-title"),
                   label("The game needs the pre-rendered .avi movies from the 1998 PC "
                         "discs. The game ships some language movies under data/lang-*/movies; "
                         "those can be copied here.", "muted")]
        if note:
            content.append(self.text_card(note))
        lines = ["%d of %d movies are present." % (state["present"], state["required"])]
        if state["missing"]:
            shown = state["missing"][:12]
            lines.append("Missing: %s%s" % (
                ", ".join(shown), " and %d more" % (len(state["missing"]) - len(shown))
                if len(state["missing"]) > len(shown) else ""))
        content.append(self.text_card("\n".join(lines)))
        if available:
            content.append(self.button(
                "Copy %d language movie%s" % (len(available),
                                              "" if len(available) == 1 else "s"),
                self.copy_language_movies, primary=not state["missing"]))
        if state["missing"]:
            content.append(self.button("Import from a folder or image", self.show_movie_source,
                                       primary=True))
        self.page_with_back("Movies", content, back_text="← Back to Manage")

    def copy_language_movies(self):
        self.show_loading_page("Copying movies",
                               "Copying the game's language copies into data/movies.")
        threading.Thread(target=self._copy_language_worker, daemon=True).start()

    def _copy_language_worker(self):
        try:
            w = self.shop()
            folder = launch.game_folder_for(w)
            copied = movies.copy_language_movies(folder)
        except Exception as e:
            GLib.idle_add(self._movies_copied, None, None, str(e))
        else:
            GLib.idle_add(self._movies_copied, copied, None, None)

    def _movies_copied(self, copied, missing, error):
        if error:
            self.settings_error("Could not copy the movies", error)
            return False
        if copied:
            note = "Copied %d movie%s: %s." % (
                len(copied), "" if len(copied) == 1 else "s", ", ".join(copied))
        else:
            note = "No language copies were available."
        self.show_movies(note)
        return False

    def show_movie_source(self, folder=None, note=None):
        folder = folder or self.movie_folder or os.path.join(
            os.path.expanduser("~"), "Storage", "Download")
        if not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        self.movie_folder = folder
        folders, files = ui_gtk.list_folder(
            folder, ["*.cue", "*.CUE", "*.bin", "*.BIN", "*.iso", "*.ISO"], True)
        content = [label("Movie source", "page-title"),
                   label("Pick a .cue, .bin or .iso image, a folder containing them, or a "
                         "folder with ff7/movies. The game's data/movies is never overwritten.",
                         "muted")]
        if note:
            content.append(self.text_card(note))
        content.append(label(ui_gtk.friendly_path(folder), "pathbar"))
        parent = os.path.dirname(folder.rstrip("/")) or "/"
        if folder != "/":
            content.append(self.row("← Up to %s" % (os.path.basename(parent) or "/"),
                                    lambda: self.show_movie_source(parent), chevron=False))
        for name in folders:
            content.append(self.row(name, lambda f=os.path.join(folder, name):
                                    self.show_movie_source(f), detail="Folder"))
        for name in files:
            content.append(self.row(name, lambda f=os.path.join(folder, name):
                                    self.import_movies(f), detail="Disc image"))
        content.append(self.button("Use this folder", lambda: self.import_movies(folder),
                                   primary=True))
        self.page_with_back("Movie source", content, back_text="← Back to movies",
                            back=self.show_movies)
        self.on_cancel = self.show_movies

    def import_movies(self, folder):
        self.show_loading_page("Importing movies",
                               "Copying missing movies from %s." %
                               ui_gtk.friendly_path(folder))
        threading.Thread(target=self._import_movies_worker, args=(folder,), daemon=True).start()

    def _import_movies_worker(self, folder):
        try:
            w = self.shop()
            game = launch.game_folder_for(w)
            copied, missing = movies.import_movies(folder, game)
        except Exception as e:
            GLib.idle_add(self._movies_imported, None, None, str(e))
        else:
            GLib.idle_add(self._movies_imported, copied, missing, None)

    def _movies_imported(self, copied, missing, error):
        if error:
            self.settings_error("Could not import the movies", error)
            return False
        if copied:
            note = "Copied %d movie%s." % (len(copied), "" if len(copied) == 1 else "s")
        else:
            note = "No missing movies were found in that folder."
        if missing:
            note += " %d still missing." % len(missing)
        self.show_movies(note)
        return False

    def install_1998_source(self):
        if self.install1998_source:
            return self.install1998_source
        default = os.path.join(os.path.expanduser("~"), "Storage", "Download", "ff7pc")
        if os.path.isdir(default):
            return default
        return os.path.join(os.path.expanduser("~"), "Storage", "Download")

    def install_1998_parent(self):
        if self.install1998_parent:
            return self.install1998_parent
        return os.path.join(os.path.expanduser("~"), "Storage", "Games")

    def install_1998_target(self):
        return os.path.join(self.install_1998_parent(), "FINAL FANTASY VII (1998)")

    def show_install_1998(self, note=None):
        source = self.install_1998_source()
        target = self.install_1998_target()
        try:
            found = game_install.find_discs(source)
        except Exception as e:
            self.install_1998_error("Could not read the disc folder", str(e))
            return
        install_name = os.path.basename(found["install"]) if found["install"] else "not found"
        play_names = [os.path.basename(path) for path in found["play"]]
        target_state = "new"
        if os.path.exists(target):
            target_state = "empty" if os.path.isdir(target) and not os.listdir(target) \
                else "not empty"
        content = [label("Install a 1998 game", "page-title"),
                   label("Assembles a 1998 PC install from the Install Disc and the three play "
                         "discs. French, German and Spanish installs are converted to English "
                         "file names. It does not change which game %s currently uses." % APP_NAME,
                         "muted")]
        if note:
            content.append(self.text_card(note))
        lines = [
            "Source: %s" % source,
            "Install Disc: %s" % install_name,
            "Play discs: %d of 3" % len(play_names),
            "Install to: %s" % target,
            "Target: %s" % target_state,
        ]
        content.append(self.text_card("\n".join(lines)))
        content.append(self.row("Disc folder", lambda: self.show_folder_picker(
            "Disc folder", source, self.set_install_1998_source, self.show_install_1998,
            "Choose the folder that holds the four .cue/.bin/.iso files or the extracted "
            "disc folders."),
            detail=ui_gtk.friendly_path(source)))
        content.append(self.row("Install folder", lambda: self.show_folder_picker(
            "Install folder", self.install_1998_parent(), self.set_install_1998_parent,
            self.show_install_1998,
            "Choose the parent folder; the game goes into FINAL FANTASY VII (1998) inside it."),
            detail=ui_gtk.friendly_path(self.install_1998_parent())))
        if found["install"]:
            primary = self.button("Install 1998 game", self.start_install_1998,
                                  primary=True)
            if target_state == "not empty":
                primary.set_sensitive(False)
                content.append(label("The install folder is not empty. Choose another folder or "
                                      "remove its contents.", "muted"))
            content.append(primary)
        else:
            content.append(label("No Install Disc (ff7install) was found in that folder.", "muted"))
        self.page_with_back("Install a 1998 game", content,
                            back_text="← Back to Manage")

    def set_install_1998_source(self, folder):
        self.install1998_source = folder
        self.show_install_1998()

    def set_install_1998_parent(self, folder):
        self.install1998_parent = folder
        self.show_install_1998()

    def install_1998_error(self, title, message):
        self.error_page(title, message, back=self.show_install_1998)

    def show_folder_picker(self, title, folder, on_use, back, note=None):
        if not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        folders, _files = ui_gtk.list_folder(folder, [], False)
        content = [label(title, "page-title"), label(note or "Choose a folder.", "muted"),
                   label(ui_gtk.friendly_path(folder), "pathbar")]
        parent = os.path.dirname(folder.rstrip("/")) or "/"
        if folder != "/":
            content.append(self.row("← Up to %s" % (os.path.basename(parent) or "/"),
                                    lambda: self.show_folder_picker(
                                        title, parent, on_use, back, note), chevron=False))
        for name in folders:
            content.append(self.row(name, lambda f=os.path.join(folder, name):
                                    self.show_folder_picker(title, f, on_use, back, note),
                                    detail="Folder"))
        content.append(self.button("Use this folder", lambda: on_use(folder), primary=True))
        self.page_with_back(title, content, back_text="← Back", back=back)
        self.on_cancel = back

    def start_install_1998(self):
        found = game_install.find_discs(self.install_1998_source())
        target = self.install_1998_target()
        if not found["install"]:
            self.install_1998_error("No Install Disc", "No ff7install disc was found in the "
                                                        "selected folder.")
            return
        if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
            self.install_1998_error("Install folder is not empty",
                                    "Choose another install folder first.")
            return
        try:
            w = self.shop()
        except (KeyError, workshop.WorkshopError) as e:
            self.install_1998_error("Could not read the installed patch files", str(e))
            return
        patched = os.path.join(w.drive_c, "7th Heaven", "Resources", "FF7_1.02_Eng_Patch")
        if not os.path.isdir(patched):
            patched = None
        resources = os.path.join(w.drive_c, "7th Heaven", "Resources", "Languages")
        if not os.path.isdir(resources):
            resources = None
        self.install1998_status = label("Preparing…", "muted")
        self.install1998_bar = Gtk.ProgressBar()
        self.install1998_bar.set_show_text(True)
        page = self.column(label("Installing FINAL FANTASY VII (1998)", "page-title"),
                           self.install1998_status, self.install1998_bar)
        self.show(page, title=APP_NAME)
        self.on_cancel = None
        threading.Thread(target=self._install_1998_worker,
                         args=(target, found["install"], found["play"], patched, resources),
                         daemon=True).start()

    def _install_1998_progress(self, done, total, message):
        if self.install1998_status is None:
            return False
        self.install1998_status.set_text(message or "Working…")
        if total:
            self.install1998_bar.set_fraction(min(1.0, float(done) / total))
        return False

    def _install_1998_worker(self, target, install_source, play_sources, patched, resources):
        def progress(done, total, message):
            GLib.idle_add(self._install_1998_progress, done, total, message)

        try:
            report = game_install.install_from_discs(
                target, install_source, play_sources, patched_dir=patched,
                resources_dir=resources, progress=progress)
        except Exception as e:
            GLib.idle_add(self._install_1998_done, None, str(e))
        else:
            GLib.idle_add(self._install_1998_done, report, None)

    def _install_1998_done(self, report, error):
        if error:
            self.install_1998_error("Could not install the 1998 game", error)
            return False
        languages = {"fr": "French", "de": "German", "es": "Spanish"}
        lines = [
            "Folder: %s" % report["target"],
            "Stock executables: %s" % report["backup"],
            "Patched: %s" % (", ".join(report["patched"]) or "not patched"),
            "Movies: %d copied, %d missing" % (len(report["movies"]),
                                               len(report["missing_movies"])),
            "Required data: %d files present" % report["required"],
        ]
        if report.get("language"):
            lines.insert(2, "Converted from %s: %d files" % (
                languages.get(report["language"], report["language"]), report["converted"]))
        content = [label("1998 game installed", "page-title"),
                   self.text_card("\n".join(lines)),
                   label("To use it, run Install or Update and choose this folder as the game "
                         "source.", "muted"),
                   self.button("Back to Manage", self.show_menu, primary=True)]
        self.page_with_back("1998 game installed", content,
                            back_text="← Back to Manage")
        return False

    # ---- installed mods ---------------------------------------------------------------------

    def back_button(self):
        return self.button("← Back to the menu", self.show_menu)

    def confirm(self, title, text, action_text, action, back):
        """A yes/no page for something that can't be undone; the safe button has the focus."""
        go = self.button(action_text, action, primary=True)
        cancel = self.button("Cancel", back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label(title, "page-title"), self.text_card(text)), True, True, 0)
        page.pack_start(self.column(self.buttons(go, cancel), scroll=False), False, False, 0)
        self.show(page, title=action_text, focus=cancel)
        self.on_cancel = back

    def page_with_back(self, title, content, back_text=None, back=None, extra=None, focus=None,
                       footer=None):
        on_back = back or self.show_menu
        widget = self.button(back_text or "← Back to the menu", on_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(*content), True, True, 0)
        note = label(footer, "muted") if footer else None  # stays in view however far down the page is
        page.pack_start(self.column(note, self.buttons(widget, *(extra or [])), scroll=False),
                        False, False, 0)
        self.show(page, title=title, focus=focus)
        self.on_cancel = on_back
        return page

    def auto_import(self):
        """Add mods found in the library folder, when that option is on. Returns what happened."""
        if not self.status.get("installed") or self.download is not None:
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

    def show_installed(self, note=None):
        self.refresh()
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
        for group, title in (([m for m in view.mods if m.active], "Active"),
                             ([m for m in view.mods if not m.active], "Not active")):
            if group:
                content.append(self.section(title, str(len(group))))
                for mod in group:
                    content.append(self.mod_row(mod))
        sort = None
        if [mod for mod in view.mods if mod.in_profile]:
            sort = self.button("Sort by category", self.sort_mods)
        content.append(self.buttons(self.button("Import a mod", self.show_import), sort))
        self.page_with_back("Installed mods", content)

    def mod_row(self, mod):
        if not mod.found:
            detail = "missing: %s" % mod.missing_reason
        elif not mod.in_profile:
            detail = "v%s · not in the current profile" % mod.version
        elif mod.active:
            detail = "v%s · active, %d · %s" % (mod.version, mod.order,
                                                mod.category or "no category")
        else:
            detail = "v%s · disabled · %s" % (mod.version, mod.category or "no category")
        return self.row(mod.name, lambda m=mod: self.show_mod(m.id), detail=detail)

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
        lines = ["Version %s" % mod.version]
        if mod.author:
            lines.append("by %s" % mod.author)
        if mod.category:
            lines.append("Category: %s" % mod.category)
        if not mod.in_profile:
            lines.append("Not in the current profile")
        elif mod.active:
            lines.append("Active, position %d" % mod.order)
        else:
            lines.append("Not active")
        if not mod.found:
            lines.append("Missing: %s" % mod.missing_reason)
        if mod.location:
            lines.append("Files: %s" % ui_gtk.friendly_path(mod.location))
        try:
            code = self.shop().mod_code_files(mod.id) if mod.found else []
        except (KeyError, workshop.WorkshopError):
            code = []
        if code:
            lines.append("Runs code: %s" % ", ".join(code))
        if mod.description:
            lines += ["", mod.description]
        content = [label(mod.name, "page-title"), self.text_card("\n".join(lines))]
        if note:
            content.append(self.text_card(note))
        if code:
            content.append(self.text_card(
                "This mod can run code. Only enable it if you trust its author.\n\n" +
                "\n".join(code)))
        if mod.found:
            content.append(self.button("Disable" if mod.active else "Enable",
                                       lambda: self.toggle_mod(mod.id), primary=not mod.active))
        if mod.found and mod.in_profile and mod.options:
            content.append(self.row("Configure", lambda: self.show_configure(mod.id)))
        if mod.found and mod.in_profile:
            content.append(self.row("Move up", lambda: self.move_mod(mod.id, -1), chevron=False))
            content.append(self.row("Move down", lambda: self.move_mod(mod.id, 1), chevron=False))
        if mod.found:
            try:
                readme = self.shop().read_readme(mod.id)
            except (KeyError, workshop.WorkshopError):
                readme = None
            if readme is not None:
                content.append(self.row("Readme", lambda: self.show_readme(mod.id)))
        if mod.found and not mod.in_profile:
            content.append(self.row("Remove from the library",
                                    lambda: self.confirm_remove_mod(mod.id), chevron=False))
        elif mod.in_profile:
            content.append(self.row("Remove", lambda: self.confirm_remove_mod(mod.id), chevron=False))
        self.page_with_back(mod.name, content, back_text="← Back to installed mods",
                            back=self.show_installed)
        self.on_cancel = self.show_installed

    def mod_error(self, mod_id, title, message):
        back = (lambda: self.show_mod(mod_id)) if self.mod_page(mod_id) else self.show_installed
        self.error_page(title, message, back=back)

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
            self.mod_error(mod_id, "Could not change the mod", str(e))
            return
        note = "\n".join(warnings) if warnings else None
        self.show_mod(mod_id, note=note)

    def confirm_enable_code(self, mod_id, code):
        mod = self.mod_page(mod_id)
        name = mod.name if mod else mod_id
        enable = self.button("Enable anyway", lambda: self.enable_mod(mod_id, True),
                             primary=True)
        cancel = self.button("Cancel", lambda: self.show_mod(mod_id))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Enable %s?" % name, "page-title"),
            self.text_card("This mod can run code:\n\n%s\n\nOnly enable it if you trust "
                           "its author." % "\n".join(code))), True, True, 0)
        page.pack_start(self.column(self.buttons(enable, cancel), scroll=False), False, False, 0)
        self.show(page, title="Code mod", focus=cancel)
        self.on_cancel = lambda: self.show_mod(mod_id)

    def show_readme(self, mod_id):
        try:
            readme = self.shop().read_readme(mod_id)
        except (KeyError, workshop.WorkshopError) as e:
            self.mod_error(mod_id, "Could not read the readme", str(e))
            return
        if readme is None:
            self.mod_error(mod_id, "No readme", "This mod has no readme.md, readme.txt or "
                                                "readme.html.")
            return
        name, text = readme
        view, scroller, box = self.text_view(text)
        back = self.button("← Back to the mod", lambda: self.show_mod(mod_id))
        body = self.column(label(name, "page-title"), box, scroll=False,
                           expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(back), scroll=False), False, False, 0)
        self.show(page, title="Readme")
        self.on_cancel = lambda: self.show_mod(mod_id)

    def move_mod(self, mod_id, offset):
        try:
            self.shop().move_mod(mod_id, offset)
        except workshop.OrderConstraintError as e:
            self.mod_error(mod_id, "That move would break the load order", str(e))
            return
        except (KeyError, workshop.WorkshopError) as e:
            self.mod_error(mod_id, "Could not move the mod", str(e))
            return
        self.show_mod(mod_id)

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
            self.mod_error(mod_id, "Could not read the mod's options", str(e))
            return
        mod = self.mod_page(mod_id)
        name = mod.name if mod else "Configure"
        if not options:
            self.mod_error(mod_id, "No options", "This mod has no options to configure.")
            return
        content = [label(name, "page-title"),
                   label("Settings are saved in the current profile and applied when you play.", "muted")]
        for entry in options:
            heading = workshop.option_heading(entry.option)
            if heading is not None:
                content.append(self.section(heading or "Options"))
            else:
                content.append(self.option_row(mod_id, entry))
        self.page_with_back(name, content, back_text="← Back to the mod",
                            back=lambda: self.show_mod(mod_id))
        self.on_cancel = lambda: self.show_mod(mod_id)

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
            self.mod_error(mod_id, "Could not save the option", str(e))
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
        cancel = self.button("Cancel", lambda: self.show_mod(mod_id))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label("Remove %s?" % name, "page-title"),
                                    self.text_card(text)), True, True, 0)
        page.pack_start(self.column(self.buttons(remove, cancel), scroll=False), False, False, 0)
        self.show(page, title="Remove mod", focus=cancel)
        self.on_cancel = lambda: self.show_mod(mod_id)

    def remove_mod(self, mod_id):
        mod = self.mod_page(mod_id)
        name = mod.name if mod else mod_id
        try:
            result = self.shop().remove_mod(mod_id)
        except (KeyError, workshop.WorkshopError) as e:
            self.mod_error(mod_id, "Could not remove the mod", str(e))
            return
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
        self.refresh()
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
        self.page_with_back("Profiles", content)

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
        self.page_with_back(name, content, back_text="← Back to profiles", back=self.show_profiles)

    def profile_error(self, title, message):
        self.error_page(title, message, back=self.show_profiles)

    def select_profile(self, name):
        try:
            self.shop().select_profile(name)
        except (KeyError, workshop.WorkshopError) as e:
            self.profile_error("Could not select the profile", str(e))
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
        entry = Gtk.Entry()
        entry.set_text(self.suggest_profile_name())
        entry.connect("activate", lambda *_: self.create_profile(entry.get_text()))
        create = self.button("Create profile", lambda: self.create_profile(entry.get_text()),
                             primary=True)
        cancel = self.button("Cancel", self.show_profiles)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label("New profile", "page-title"),
                                    label("Give the new profile a name. It starts with no mods; "
                                          "the mods stay installed in the library.", "muted"),
                                    entry), True, True, 0)
        page.pack_start(self.column(self.buttons(create, cancel), scroll=False), False, False, 0)
        self.show(page, title="New profile", focus=entry)
        self.on_cancel = self.show_profiles

    def create_profile(self, name):
        try:
            w = self.shop()
            name = w.create_profile(name)
            w.select_profile(name)
        except (KeyError, workshop.WorkshopError) as e:
            self.profile_error("Could not create the profile", str(e))
            return
        self.show_profile(name)

    def confirm_delete_profile(self, name):
        delete = self.button("Delete profile", lambda: self.delete_profile(name), primary=True)
        cancel = self.button("Cancel", lambda: self.show_profile(name))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Delete the profile \"%s\"?" % name, "page-title"),
            self.text_card("Its file and its list of active mods are removed. The mods stay "
                           "installed in the library, and the current profile is not touched."),
        ), True, True, 0)
        page.pack_start(self.column(self.buttons(delete, cancel), scroll=False), False, False, 0)
        self.show(page, title="Delete profile", focus=cancel)
        self.on_cancel = lambda: self.show_profile(name)

    def delete_profile(self, name):
        try:
            self.shop().delete_profile(name)
        except (KeyError, workshop.WorkshopError) as e:
            self.profile_error("Could not delete the profile", str(e))
            return
        self.show_profiles()

    def show_log(self):
        path = self.status.get("log_file", "")
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 1048576))
                text = f.read().decode("utf-8", "replace")
        except OSError as e:
            text = "Could not read %s: %s" % (path, e.strerror)
        view, scroller, box = self.text_view(text)
        back = self.button("← Back to the menu", self.show_menu)
        body = self.column(label("The last log", "page-title"), box,
                           scroll=False, expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(back), scroll=False), False, False, 0)
        self.page_scroller = scroller
        self.show(page, title="The last log")
        self.on_cancel = self.show_menu
        GLib.idle_add(lambda: (scroller.get_vadjustment().set_value(0), False)[1])

    def show_message(self, title, text, save_logs=True):
        card = self.text_card(text)
        extra = [self.button("Save logs", self.save_logs)] if save_logs else None
        self.page_with_back(title, [label(title, "page-title"), card], back_text="OK", extra=extra)

    def error_page(self, title, message, back=None, back_text="OK", extra=None):
        """A failure: what happened, the way back, and Save logs."""
        buttons = list(extra or []) + [self.button("Save logs", self.save_logs)]
        self.page_with_back(title, [label(title, "page-title error-title"), self.text_card(message)],
                            back_text=back_text, back=back, extra=buttons)

    def save_logs(self):
        self.start_task(["--save-logs"])  # the task's own page names the bundle

    # ---- local mods -------------------------------------------------------------------------

    def show_import(self, folder=None):
        self.refresh()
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
        self.page_with_back("Import a mod", content, back_text="← Back to installed mods",
                            back=self.show_installed)
        self.on_cancel = self.show_installed

    def import_mod(self, path):
        if self.download is not None or self.catalog_refreshing:
            self.show_message("Busy", "Wait for the current download or catalog refresh to finish.",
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
            self.error_page("The mod was not imported", str(error), back=self.show_installed,
                            back_text="Back to installed mods",
                            extra=[self.button("Choose another", self.show_import)])
            return False
        else:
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
        self.on_cancel = self.show_installed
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
        self.refresh()
        if not self.status.get("installed"):
            self.show_message("Catalogs", NOT_SET_UP)
            return
        if search is not None:
            self.catalog_search = search
            self.catalog_limit = 60
        store = self.catalog_cache()
        if self.catalog_loading:
            self.show_loading_page("Reading the catalog cache",
                                   "The catalogs are kept in the app's cache; this only happens "
                                   "once per start.")
            return
        if not store.loaded and store.sources():
            self.catalog_loading = True
            self.show_loading_page("Reading the catalog cache",
                                   "The catalogs are kept in the app's cache; this only happens "
                                   "once per start.")
            threading.Thread(target=self._load_catalog_worker, args=(store,), daemon=True).start()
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
        if self.download is None and not self.catalog_refreshing:
            pending = [mod.id for mod in catalog_store.auto_update_candidates(merged.mods, installed)
                       if mod.id.casefold() not in {entry.casefold()
                                                    for entry in self.auto_update_queue}
                       and mod.id.casefold() not in self.auto_update_failed]
            if pending:
                self.auto_update_queue.extend(pending)
                self.start_install(self.auto_update_queue.pop(0), automatic=True)
                return
        entry = Gtk.Entry()
        entry.set_text(self.catalog_search)
        entry.connect("activate", lambda *_: self.show_catalogs(search=entry.get_text()))
        search_button = self.button("Search", lambda: self.show_catalogs(search=entry.get_text()))
        filter_button = self.button("Filter", self.show_catalog_filters)
        sort_button = self.button("Sort: %s" % self.catalog_sort_label(), self.show_catalog_sort)
        subscriptions_button = self.button("Subscriptions", self.show_subscriptions)
        refresh_button = self.button("Refresh catalogs", self.refresh_catalogs)
        names = ", ".join(subscription.name or subscription.url
                          for subscription in subscriptions) or "no subscriptions"
        mods = catalog_store.filter_mods(
            merged.mods, category=self.catalog_category, language=self.catalog_language,
            installed=installed, install_filter=self.catalog_install_filter,
            update_filter=self.catalog_update_filter)
        mods = catalog_store.search(mods, self.catalog_search)
        mods = catalog_store.sort_mods(mods, self.catalog_sort, self.catalog_sort_desc)
        shown = mods[:self.catalog_limit]
        content = [label("Catalogs", "page-title"),
                   label("Subscribed: %s" % names, "muted"),
                   entry,
                   self.buttons(search_button, filter_button, sort_button),
                   self.buttons(subscriptions_button, refresh_button)]
        if note:
            content.append(self.text_card(note))
        summary = self.catalog_filter_summary()
        if summary:
            content.append(label(summary, "muted"))
        if not subscriptions:
            content.append(label("Subscribe to a catalog to browse and install mods.", "muted"))
        elif not mods:
            content.append(label("No matching mods in the catalogs.", "muted"))
        else:
            content.append(label("%d mod%s%s" % (
                len(mods), "" if len(mods) == 1 else "s",
                (" · showing %d" % len(shown)) if len(shown) < len(mods) else ""), "muted"))
            for mod in shown:
                record = installed.get(mod.id.strip().casefold())
                size = (ui_gtk.human_size(mod.latest.download_size)
                        if mod.latest.download_size else "size unknown")
                details = "%s · %s · %s" % (
                    mod.author or "unknown author", mod.category or "Unknown category", size)
                if record is not None:
                    details += " · installed v%s" % record.version
                    if record.version < mod.latest.version:
                        details += " · update v%s" % mod.latest.version
                content.append(self.row(mod.name or mod.id,
                                        lambda m=mod: self.show_catalog_mod(m.id),
                                        detail=details))
            if len(shown) < len(mods):
                content.append(self.button("Show more mods", self.show_more_catalogs))
        self.page_with_back("Catalogs", content)
        self.on_cancel = self.show_menu

    def show_more_catalogs(self):
        self.catalog_limit += 60
        self.show_catalogs()

    SORT_LABELS = {"name": "Name", "author": "Author", "release": "Release date",
                   "category": "Category", "size": "Size"}

    def catalog_sort_label(self):
        label = self.SORT_LABELS.get(self.catalog_sort, "Name")
        return "%s %s" % (label, "↓" if self.catalog_sort_desc else "↑")

    def catalog_filter_summary(self):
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
        if self.catalog_search:
            parts.append("search \"%s\"" % self.catalog_search)
        return ("Filtered: " + " · ".join(parts)) if parts else ""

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
        self.page_with_back("Filter catalogs", content, back_text="← Back to catalogs",
                            back=self.show_catalogs)
        self.on_cancel = self.show_catalogs

    def set_catalog_filter(self, name, value):
        attribute = {
            "category": "catalog_category",
            "language": "catalog_language",
            "install_filter": "catalog_install_filter",
            "update_filter": "catalog_update_filter",
        }[name]
        setattr(self, attribute, value)
        self.catalog_limit = 60
        self.show_catalogs()

    def clear_catalog_filters(self):
        self.catalog_category = ""
        self.catalog_language = ""
        self.catalog_install_filter = "all"
        self.catalog_update_filter = "all"
        self.catalog_limit = 60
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
        self.page_with_back("Sort catalogs", content, back_text="← Back to catalogs",
                            back=self.show_catalogs)
        self.on_cancel = self.show_catalogs

    def set_catalog_sort(self, key):
        self.catalog_sort = key
        self.catalog_limit = 60
        self.show_catalogs()

    def set_catalog_sort_direction(self, descending):
        self.catalog_sort_desc = descending
        self.catalog_limit = 60
        self.show_catalogs()

    def _load_catalog_worker(self, store):
        try:
            store.load()
        except Exception as e:
            GLib.idle_add(self._catalog_loaded, str(e))
        else:
            GLib.idle_add(self._catalog_loaded, None)

    def _catalog_loaded(self, error):
        self.catalog_loading = False
        if error:
            self.show_message("Could not read the catalog cache", error)
        else:
            self.show_catalogs()
        return False

    def _installed_record(self, mod_id):
        try:
            return self.shop().load_library().get(mod_id)
        except (KeyError, workshop.WorkshopError):
            return None

    @staticmethod
    def _catalog_size(mod):
        return ui_gtk.human_size(mod.latest.download_size) if mod.latest.download_size \
            else "Unknown"

    def _catalog_info(self, mod, installed):
        rows = [
            ("Name", mod.name or mod.id),
            ("Author", mod.author or "Unknown"),
            ("Release date", mod.latest.release_date or "Unknown"),
            ("Category", mod.category or "Unknown"),
            ("Version", str(mod.latest.version)),
            ("Size", self._catalog_size(mod)),
        ]
        if mod.game_languages:
            rows.append(("Game languages", ", ".join(mod.game_languages)))
        if mod.tags:
            rows.append(("Tags", ", ".join(mod.tags)))
        rows.append(("Status", "Installed v%s" % installed.version
                      if installed is not None else "Not installed"))
        if installed is not None:
            rows.append(("Updates", installed.update_type or "Notify"))
        return "\n".join("%s: %s" % (name, value) for name, value in rows)

    def show_catalog_mod(self, mod_id):
        store = self.catalog_cache()
        mod = store.mod(mod_id)
        if mod is None:
            self.show_catalogs()
            return
        installed = self._installed_record(mod.id)
        missing = self._missing_requirements(mod)
        content = [label(mod.name or mod.id, "page-title"),
                   self.section("Mod Info"),
                   self.text_card(self._catalog_info(mod, installed))]
        if mod.description:
            content += [self.section("Description"), self.text_card(mod.description)]
        if mod.latest.release_notes:
            content += [self.section("Release notes"),
                        self.text_card(mod.latest.release_notes)]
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
        content.append(self.section("Preview"))
        image = Gtk.Image()
        image.set_halign(Gtk.Align.START)
        if mod.latest.preview_image.lower().startswith(("http://", "https://")):
            content.append(image)
            self._load_preview(mod.latest.preview_image, image)
            content.append(self.button("View full screenshot",
                                       lambda: self.show_catalog_screenshot(mod.id)))
        else:
            content.append(label("No preview image.", "muted"))
        if installed is not None:
            content.append(self.button("Updates: %s" % (installed.update_type or "Notify"),
                                       lambda: self.show_update_type(mod.id)))
        if missing:
            content.append(self.text_card("\n".join(
                "This mod needs %s, which is not installed." % entry for entry in missing)))
        newer = installed is None or installed.version < mod.latest.version
        if newer:
            content.append(self.button(
                "Update to v%s" % mod.latest.version if installed else "Install",
                lambda: self.start_install(mod.id), primary=True))
        elif installed is not None:
            content.append(label("Installed v%s; there is no newer version in the catalog."
                                 % installed.version, "muted"))
            content.append(self.button("Open Installed mods", self.show_installed))
        self.page_with_back(mod.name or mod.id, content,
                            back_text="← Back to catalogs", back=self.show_catalogs)
        self.on_cancel = self.show_catalogs

    def show_update_type(self, mod_id):
        try:
            current = self.shop().update_type(mod_id)
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the update setting", str(e))
            return
        content = [label("Update setting", "page-title"),
                   label("Notify marks updates in the catalog, Install downloads them when "
                         "seen, and Ignore keeps the installed version.", "muted")]
        for value, text in (("Notify", "Notify me about updates"),
                            ("Install", "Install updates automatically"),
                            ("Ignore", "Ignore updates")):
            mark = "✓ " if value == current else ""
            content.append(self.row(mark + text,
                                    lambda value=value: self.set_update_type(mod_id, value)))
        self.page_with_back("Update setting", content, back_text="← Back to the mod",
                            back=lambda: self.show_catalog_mod(mod_id))
        self.on_cancel = lambda: self.show_catalog_mod(mod_id)

    def set_update_type(self, mod_id, value):
        try:
            self.shop().set_update_type(mod_id, value)
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not save the update setting", str(e))
            return
        self.show_catalog_mod(mod_id)

    def _missing_requirements(self, mod):
        try:
            library = self.shop().load_library()
        except (KeyError, workshop.WorkshopError):
            library = None
        missing = []
        for requirement in mod.requirements:
            if library is None or library.get(requirement.mod_id) is None:
                missing.append(requirement.description or requirement.mod_id)
        return missing

    def show_catalog_screenshot(self, mod_id):
        mod = self.catalog_cache().mod(mod_id)
        if mod is None:
            self.show_catalogs()
            return
        content = [label(mod.name or mod.id, "page-title"), self.section("Screenshot")]
        image = Gtk.Image()
        image.set_halign(Gtk.Align.CENTER)
        content.append(image)
        if mod.latest.preview_image.lower().startswith(("http://", "https://")):
            self._load_preview(mod.latest.preview_image, image, max_width=1000)
        else:
            content.append(label("No preview image.", "muted"))
        self.page_with_back("Screenshot", content, back_text="← Back to the mod",
                            back=lambda: self.show_catalog_mod(mod_id))
        self.on_cancel = lambda: self.show_catalog_mod(mod_id)

    def _load_preview(self, url, image, max_width=520):
        def worker():
            try:
                data = catalog_store.fetch_url(url, timeout=20)
            except Exception:
                return
            def apply():
                try:
                    loader = GdkPixbuf.PixbufLoader()
                    loader.write(data)
                    loader.close()
                    pixbuf = loader.get_pixbuf()
                except Exception:
                    return False
                if pixbuf is not None and image.get_mapped():
                    width = min(pixbuf.get_width(), max_width)
                    height = max(1, int(pixbuf.get_height() * width / pixbuf.get_width()))
                    image.set_from_pixbuf(pixbuf.scale_simple(
                        width, height, GdkPixbuf.InterpType.BILINEAR))
                return False
            GLib.idle_add(apply)
        threading.Thread(target=worker, daemon=True).start()

    # ---- downloads --------------------------------------------------------------------------

    def start_install(self, mod_id, automatic=False):
        if self.catalog_refreshing:
            self.show_message("Catalogs are refreshing",
                              "Wait for the catalog refresh to finish first.", save_logs=False)
            return
        if self.download is not None:
            self.show_message("A download is running",
                              "Wait for the current download to finish or cancel it first.",
                              save_logs=False)
            return
        store = self.catalog_cache()
        mod = store.mod(mod_id)
        if mod is None:
            self.show_catalogs()
            return
        installed = self._installed_record(mod.id)
        patch = None
        if (installed is not None and installed.version < mod.latest.version
                and (installed.location or "").lower().endswith(".iro")):
            patch = install.find_update_patch(mod, installed.version)
        if patch is not None:
            links = catalog.download_links([patch.link])
            expected = patch.download_size
            phase = "Downloading patch"
        else:
            links = catalog.download_links(mod.latest.links)
            expected = mod.latest.download_size
            phase = "Downloading"
        if not links:
            self.show_message("No download link",
                              "%s has no HTTP or Google Drive download link in the catalog."
                              % (mod.name or mod.id))
            return
        state = {"mod": mod, "cancel": threading.Event(), "done": 0,
                 "total": expected or 0, "phase": phase, "patch": patch,
                 "expected": expected or 0, "auto": automatic}
        self.download = state
        self.show_download_page()
        threading.Thread(target=self._download_worker, args=(mod, links, state),
                         daemon=True).start()

    def _download_worker(self, mod, links, state):
        try:
            shop = workshop.Workshop(self.status["compatdata"]).load()
            folder = shop.library_folder()
            if not folder:
                raise download.DownloadError("No mod library folder is set.")
            filename = install.downloaded_name(mod, mod.latest.version)
            if state.get("patch") is not None:
                filename = os.path.splitext(filename)[0] + ".irop"
            last = [0.0]

            def report(done, total):
                state["done"] = done
                if total:
                    state["total"] = total
                now = time.monotonic()
                if now - last[0] >= 0.1:
                    last[0] = now
                    GLib.idle_add(self._refresh_download_page)

            path = download.download_to_temp(
                folder, filename, links, expected_size=state.get("expected") or 0,
                progress=report, cancel=state["cancel"].is_set)
            state["phase"] = "Installing"
            GLib.idle_add(self._refresh_download_page)
            if state.get("patch") is not None:
                try:
                    result = install.Installer(shop).apply_patch_update(mod, path)
                    result.warnings.append("Updated with a patch.")
                except Exception as patch_error:
                    state["phase"] = "Patch failed; installing the full update"
                    state["total"] = mod.latest.download_size or 0
                    GLib.idle_add(self._refresh_download_page)
                    full = install.downloaded_name(mod, mod.latest.version)
                    full_links = catalog.download_links(mod.latest.links)
                    if not full_links:
                        raise download.DownloadError(
                            "The patch failed (%s) and the catalog has no full download."
                            % patch_error)
                    full_path = download.download_to_temp(
                        folder, full, full_links, expected_size=mod.latest.download_size,
                        progress=report, cancel=state["cancel"].is_set)
                    result = install.Installer(shop).install_download(mod, full_path)
                    result.warnings.append(
                        "The patch could not be applied, so the full version was installed.")
                finally:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass
            else:
                result = install.Installer(shop).install_download(mod, path)
        except Exception as e:
            GLib.idle_add(self._download_finished, None, str(e))
        else:
            GLib.idle_add(self._download_finished, result, None)

    def show_download_page(self):
        state = self.download
        if state is None:
            self.show_catalogs()
            return
        mod = state["mod"]
        bar = Gtk.ProgressBar()
        bar.set_show_text(True)
        status = label("Starting…", "muted")
        cancel = self.button("Cancel download", self.cancel_download)
        self.download_widgets = {"bar": bar, "status": status, "cancel": cancel}
        content = [label(mod.name or mod.id, "page-title"),
                   label("Version %s" % mod.latest.version, "muted"),
                   bar, status, cancel]
        self.page_with_back("Downloading", content, back_text="← Back to catalogs",
                            back=self.show_catalogs)
        self.on_cancel = self.show_catalogs
        self._refresh_download_page()

    def _refresh_download_page(self):
        state = self.download
        widgets = self.download_widgets
        if state is None or widgets is None:
            return False
        done, total = state["done"], state["total"]
        fraction = (done / total) if total else 0.0
        widgets["bar"].set_fraction(min(max(fraction, 0.0), 1.0))
        if total:
            widgets["bar"].set_text("%s / %s" % (ui_gtk.human_size(done),
                                                 ui_gtk.human_size(total)))
        else:
            widgets["bar"].set_text(ui_gtk.human_size(done))
        widgets["status"].set_text(state["phase"])
        return False

    def cancel_download(self):
        state = self.download
        if state is None:
            return
        state["cancel"].set()
        state["phase"] = "Cancelling…"
        if self.download_widgets is not None:
            self.download_widgets["status"].set_text(state["phase"])
            self.download_widgets["cancel"].set_sensitive(False)

    def _download_finished(self, result, error):
        state = self.download
        self.download = None
        self.download_widgets = None
        if state is None:
            return False
        if state.get("auto") and self.auto_update_queue and error is None:
            next_id = self.auto_update_queue.pop(0)
            self.start_install(next_id, automatic=True)
            return False
        if error:
            self.auto_update_queue = []
        self.auto_update_failed = set()
        mod = state["mod"]
        name = mod.name or mod.id
        content = [label(name, "page-title")]
        if error:
            self.error_page("%s was not installed" % name,
                            "%s\n\nThe library and profile are unchanged." % error,
                            back=self.show_catalogs, back_text="← Back to catalogs")
            return False
        else:
            lines = ["Installed v%s." % result.version]
            if result.updated:
                lines.append("The previous version was replaced.")
            if result.pending_delete:
                lines.append("Still in use, so these files will be deleted later: %s."
                             % ", ".join(result.pending_delete))
            content.append(self.text_card("\n".join(lines)))
            if result.warnings:
                content.append(self.text_card("\n".join(result.warnings)))
            content.append(self.buttons(
                self.button("Installed mods", self.show_installed, primary=True),
                self.button("Back to catalogs", self.show_catalogs)))
        self.show(self.column(*content), title="Download")
        self.on_cancel = self.show_catalogs
        return False

    # ---- subscriptions ----------------------------------------------------------------------

    def show_subscriptions(self, note=None):
        self.refresh()
        try:
            w = self.shop()
            subscriptions = w.settings.subscriptions
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the subscriptions", str(e))
            return
        content = [label("Catalog subscriptions", "page-title"),
                   label("Catalogs are fetched only when you refresh them; the last good copy "
                         "stays cached.", "muted")]
        if note:
            content.append(self.text_card(note))
        if not subscriptions:
            content.append(label("There are no subscriptions yet.", "muted"))
        for index, subscription in enumerate(subscriptions):
            detail = "last checked %s" % subscription.last_check if subscription.last_check \
                else "never checked"
            if subscription.failures:
                detail += " · %d failed check%s" % (
                    subscription.failures, "" if subscription.failures == 1 else "s")
            content.append(self.row(subscription.name or subscription.url,
                                    lambda i=index: self.show_subscription(i), detail=detail))
        content.append(self.buttons(
            self.button("Refresh all catalogs", self.refresh_catalogs, primary=True),
            self.button("Add a subscription", self.show_add_subscription)))
        self.page_with_back("Subscriptions", content, back_text="← Back to catalogs",
                            back=self.show_catalogs)
        self.on_cancel = self.show_catalogs

    def show_subscription(self, index):
        try:
            subscriptions = self.shop().settings.subscriptions
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read the subscription", str(e))
            return
        if index < 0 or index >= len(subscriptions):
            self.show_subscriptions()
            return
        subscription = subscriptions[index]
        lines = [subscription.url]
        if subscription.last_check:
            lines.append("Last successful check: %s" % subscription.last_check)
        else:
            lines.append("Never checked successfully.")
        if subscription.failures:
            lines.append("Failed checks in a row: %d" % subscription.failures)
        content = [label(subscription.name or "Catalog", "page-title"),
                   label("\n".join(lines))]
        content.append(self.buttons(
            self.button("Refresh now", self.refresh_catalogs, primary=True),
            self.button("Remove", lambda: self.confirm_remove_subscription(index))))
        self.page_with_back(subscription.name or "Catalog", content,
                            back_text="← Back to subscriptions", back=self.show_subscriptions)
        self.on_cancel = self.show_subscriptions

    def confirm_remove_subscription(self, index):
        try:
            subscription = self.shop().settings.subscriptions[index]
        except (KeyError, IndexError, workshop.WorkshopError):
            self.show_subscriptions()
            return
        remove = self.button("Remove subscription",
                             lambda: self.remove_subscription(index), primary=True)
        cancel = self.button("Cancel", lambda: self.show_subscription(index))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Remove this subscription?", "page-title"),
            self.text_card("%s\n\nThe cached catalog and the installed mods stay; only the "
                           "subscription list changes." % (subscription.name or subscription.url))),
            True, True, 0)
        page.pack_start(self.column(self.buttons(remove, cancel), scroll=False), False, False, 0)
        self.show(page, title="Remove subscription", focus=cancel)
        self.on_cancel = lambda: self.show_subscription(index)

    def remove_subscription(self, index):
        try:
            w = self.shop()
            subscription = w.settings.subscriptions[index]
            w.settings.remove_subscription(subscription.url)
            w.settings.save()
        except (KeyError, IndexError, workshop.WorkshopError) as e:
            self.show_message("Could not remove the subscription", str(e))
            return
        self.catalog_cache_store = None
        self.show_subscriptions(note="Removed %s." % (subscription.name or subscription.url))

    def show_add_subscription(self):
        name = Gtk.Entry()
        name.set_text("")
        url = Gtk.Entry()
        url.set_placeholder_text("iros://Url/https$example.com/catalog.xml or https://…")
        create = self.button("Add subscription", lambda: self.add_subscription(name.get_text(),
                                                                              url.get_text()),
                             primary=True)
        cancel = self.button("Cancel", self.show_subscriptions)
        url.connect("activate", lambda *_: self.add_subscription(name.get_text(), url.get_text()))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(
            label("Add a subscription", "page-title"),
            label("The name is only for this list; the URL is the catalog's address, as "
                  "its authors publish it. A plain https link is accepted too.", "muted"),
            label("Name"), name, label("Catalog URL"), url), True, True, 0)
        page.pack_start(self.column(self.buttons(create, cancel), scroll=False), False, False, 0)
        self.show(page, title="Add subscription", focus=name)
        self.on_cancel = self.show_subscriptions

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
        self.show_subscriptions(note="Added the subscription. Refresh the catalogs to fetch it.")

    def refresh_catalogs(self):
        if self.catalog_refreshing:
            return
        if self.download is not None:
            self.show_message("A download is running",
                              "Wait for the current download to finish or cancel it first.",
                              save_logs=False)
            return
        self.refresh()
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
        self.catalog_refreshing = True
        self.show_loading_page("Refreshing catalogs",
                               "Each subscription is fetched once. The big catalogs can take a "
                               "minute; the last good copy is kept when a fetch fails.")
        threading.Thread(target=self._refresh_worker, daemon=True).start()

    def _refresh_worker(self):
        try:
            w = workshop.Workshop(self.status["compatdata"]).load()
            store = catalog_store.CatalogStore()
            result = store.refresh(w.settings.subscriptions)
            w.settings.set_subscriptions(result.subscriptions)
            w.settings.save()
        except Exception as e:
            GLib.idle_add(self._refresh_finished, None, None, str(e))
        else:
            GLib.idle_add(self._refresh_finished, store, result, None)

    def _refresh_finished(self, store, result, error):
        self.catalog_refreshing = False
        if error:
            self.show_message("Could not refresh the catalogs", error)
            return False
        self.catalog_cache_store = store
        if store is not None:
            lines = ["Updated %d catalog%s." % (len(result.fetched),
                                                "" if len(result.fetched) == 1 else "s")]
            if result.failed:
                lines.append("Could not fetch:")
                lines += ["· %s: %s" % (name, message) for name, message in result.failed]
            self.show_catalogs(note="\n".join(lines))
        return False

    # ---- launch -----------------------------------------------------------------------------

    def play(self, vanilla=False):
        """Start FF7. Its window covers the app; the menu returns when the game exits."""
        if self.task is not None:
            return
        self.startup_note = None
        self.start_task(["--play"] + (["--vanilla"] if vanilla else []), on_success=self.after_play)

    def after_play(self):
        self.refresh()
        self.show_menu()


def main():
    App()
    Gtk.main()


if __name__ == "__main__":
    main()
