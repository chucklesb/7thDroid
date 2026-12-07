#!/usr/bin/env python3
"""7thDroid's app: the menu and manager pages, and the parent of its bash tasks.

The app owns the window. A task runs as `bash 7thdroid.sh <task>` and attaches to this window
through the same FIFO protocol lib/ui.sh uses, so install/backup questions and progress appear
here. A task that fails or is cancelled ends; the menu comes back.

Run it from 7thdroid.sh with SEVENTHDROID_GUI_APP=1, or directly: python3 lib/app.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import ui_gtk  # noqa: E402
from manager import paths, workshop  # noqa: E402
from ui_gtk import label, styled  # noqa: E402

APP_NAME = "7thDroid"


class Action:
    def __init__(self, tab, text, callback, detail=None):
        self.tab = tab
        self.text = text
        self.callback = callback
        self.detail = detail


class App(ui_gtk.Window):
    def __init__(self):
        self.root = os.path.dirname(HERE)
        self.script = os.path.join(self.root, "7thdroid.sh")
        self.status = {}
        self.task = None
        self.task_done = None
        self.menu_tab = 0
        self.fifo_dir = tempfile.mkdtemp(prefix="7thdroid-app-")
        request = os.path.join(self.fifo_dir, "req")
        reply = os.path.join(self.fifo_dir, "resp")
        os.mkfifo(request, 0o600)
        os.mkfifo(reply, 0o600)
        super().__init__((request, reply), owner=0, read_write=True, ready=False)
        self.win.set_title(APP_NAME)
        self.refresh()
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
        self.show(self.waiting_page(), closable=False, title=APP_NAME)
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

    # ---- menu -------------------------------------------------------------------------------

    def note_text(self):
        if self.status.get("status_error"):
            return "Could not read 7th Heaven's install state: %s" % self.status["status_error"]
        if not self.status.get("installed"):
            return "7th Heaven is not installed yet."
        tag = self.status.get("seventh_tag") or ""
        release = self.status.get("ff7_release") or "FINAL FANTASY VII"
        return "7th Heaven %sis installed for FINAL FANTASY VII, %s." % (
            (tag + " ") if tag else "", release)

    def actions(self):
        s = self.status
        if not s.get("installed"):
            return [
                Action("Install", "Install 7th Heaven", lambda: self.start_task(["--install"])),
                Action("Logs", "Save logs", lambda: self.start_task(["--save-logs"])),
                Action("Play", "Quit", self.quit),
            ]
        found = [
            Action("Play", "Play FINAL FANTASY VII", self.play),
            Action("Play", "Installed mods", self.show_installed,
                   detail=self.profile_detail()),
            Action("Play", "Profiles", self.show_profiles, detail=self.profiles_detail()),
            Action("Play", "Open 7th Heaven", lambda: self.launch(False)),
            Action("Play", "Quit", self.quit),
            Action("Manage", "Update or repair 7th Heaven",
                   lambda: self.start_task(["--install", "--update"])),
            Action("Manage", "Back up 7th Heaven", lambda: self.start_task(["--backup"])),
            Action("Manage", "Restore a backup", lambda: self.start_task(["--restore"])),
            Action("Manage", "Uninstall 7th Heaven", lambda: self.start_task(["--uninstall"])),
            Action("Logs", "Show the last log", self.show_log),
            Action("Logs", "Save logs", lambda: self.start_task(["--save-logs"])),
        ]
        if s.get("source_kind") == "steam" and s.get("ffnx_installed"):
            found.insert(1, Action("Play", "Play FINAL FANTASY VII with Steam", self.play_steam))
            found.insert(5, Action("Play", "Open 7th Heaven with Steam",
                                   lambda: self.launch(True)))
        return found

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

    def grouped_actions(self):
        tabs = []
        for action in self.actions():
            for name, entries in tabs:
                if name == action.tab:
                    entries.append(action)
                    break
            else:
                tabs.append((action.tab, [action]))
        return tabs

    def show_menu(self, index=0):
        self.menu_tab = index
        tabs = self.grouped_actions()
        names = [name for name, _ in tabs]
        if not names:
            self.show_message("7thDroid", "Nothing to do.")
            return
        index = max(0, min(index, len(names) - 1))
        note = None
        if index == 0:
            note = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "note")
            note.pack_start(label(self.note_text()), False, False, 0)
            if self.status.get("installed") and self.status.get("source_kind") == "steam" \
                    and not self.status.get("ffnx_installed"):
                note.pack_start(label("Launch 7th Heaven and play FF7 once first: 7th Heaven sets up "
                                      "its game driver then, and Launch with Steam appears after that.",
                                      "muted"), False, False, 0)
        rows = [self.row(action.text, action.callback, detail=action.detail)
                for action in tabs[index][1]]
        page = self.column(note, *rows)
        self.show(page, tabs=names, tab_index=index, on_tab=self.show_menu,
                  title=APP_NAME, focus=rows[0] if rows else None)
        self.on_cancel = self.quit

    # ---- installed mods ---------------------------------------------------------------------

    def back_button(self):
        return self.button("← Back to the menu", self.show_menu)

    def page_with_back(self, title, content, back_text=None, back=None):
        on_back = back or self.show_menu
        widget = self.button(back_text or "← Back to the menu", on_back)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(*content), True, True, 0)
        page.pack_start(self.column(self.buttons(widget), scroll=False), False, False, 0)
        self.show(page, title=title, closable=False)
        self.on_cancel = on_back
        return page

    def show_installed(self):
        self.refresh()
        if not self.status.get("installed"):
            self.show_message("Installed mods", "7th Heaven is not installed yet.")
            return
        try:
            w = workshop.Workshop(self.status["compatdata"]).load()
            view = w.installed_view()
        except (KeyError, workshop.WorkshopError) as e:
            self.show_message("Could not read 7th Heaven's mods", str(e))
            return
        content = []
        heading = label("%s · %d installed" % (view.profile_name,
                                                len([m for m in view.mods if m.found])),
                        "page-title")
        content.append(heading)
        if view.missing:
            content.append(label("%d mod%s in the profile could not be found." % (
                len(view.missing), "" if len(view.missing) == 1 else "s"), "muted"))
        if not view.mods:
            content.append(label("No mods are installed in this profile yet.", "muted"))
        for group, title in (([m for m in view.mods if m.active], "Active"),
                             ([m for m in view.mods if not m.active], "Not active")):
            if group:
                content.append(label(title, "muted"))
                for mod in group:
                    content.append(self.mod_row(mod))
        if not os.path.isfile(self.status.get("launcher", "")):
            content.append(label("7th Heaven's launcher is missing; run Update or repair.",
                                 "muted"))
        self.page_with_back("Installed mods", content)

    def mod_row(self, mod):
        if not mod.found:
            detail = "missing: %s" % mod.missing_reason
        elif mod.active:
            detail = "v%s · active, %d" % (mod.version, mod.order)
        else:
            detail = "v%s · disabled" % mod.version
        return self.row(mod.name, lambda m=mod: self.show_mod(m), detail=detail)

    def show_mod(self, mod):
        lines = [mod.name, "Version %s" % mod.version]
        if mod.author:
            lines.append("by %s" % mod.author)
        if mod.category:
            lines.append(mod.category)
        if mod.active:
            lines.append("Active, position %d" % mod.order)
        else:
            lines.append("Not active")
        if not mod.found:
            lines.append("Missing: %s" % mod.missing_reason)
        if mod.location:
            lines.append("Files: %s" % ui_gtk.friendly_path(mod.location))
        if mod.description:
            lines += ["", mod.description]
        self.page_with_back(mod.name, [label("\n".join(lines))])

    # ---- profiles ---------------------------------------------------------------------------

    def shop(self):
        return workshop.Workshop(self.status["compatdata"]).load()

    def show_profiles(self):
        self.refresh()
        if not self.status.get("installed"):
            self.show_message("Profiles", "7th Heaven is not installed yet.")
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
        self.page_with_back(title, [label(title, "page-title"), self.text_card(message)],
                            back_text="OK", back=self.show_profiles)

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
        self.show(page, title="New profile", closable=False, focus=entry)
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
        self.show(page, title="Delete profile", closable=False, focus=cancel)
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
        view = styled(Gtk.TextView(), "log")
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(text)
        scroller = Gtk.ScrolledWindow()
        scroller.set_kinetic_scrolling(True)
        scroller.add(view)
        scroller.set_vexpand(True)
        back = self.button("← Back to the menu", self.show_menu)
        body = self.column(styled(scroller, "card"), scroll=False, expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(back), scroll=False), False, False, 0)
        self.page_scroller = scroller
        self.show(page, title="The last log", closable=False)
        self.on_cancel = self.show_menu
        GLib.idle_add(lambda: (scroller.get_vadjustment().set_value(
            scroller.get_vadjustment().get_upper()), False)[1])

    def show_message(self, title, text):
        card = self.text_card(text)
        self.page_with_back(title, [label(title, "page-title"), card], back_text="OK")

    # ---- launch -----------------------------------------------------------------------------

    def play(self):
        """Start FF7 through AppWrapper. The game window covers the app; the menu returns when it exits."""
        if self.task is not None:
            return
        self.start_task(["--play"], on_success=self.after_play)

    def play_steam(self):
        """Ask Steam to run the play entry: Steam owns the game, so the app stays open."""
        if self.task is not None:
            return
        self.start_task(["--play-via-steam"], on_success=lambda: self.show_message(
            "Started with Steam",
            "FINAL FANTASY VII is starting through Steam, with its overlay and achievements.\n\n"
            "Steam brings the game up; 7thDroid stays here for mods and logs."))

    def after_play(self):
        self.refresh()
        self.show_menu(0)

    def launch(self, steam=False):
        if self.task is not None:
            return
        args = ["--launch-steam"] if steam else ["--launch"]
        self.start_task(args, on_success=(lambda: self.quit()) if steam else self.exec_launcher)

    def exec_launcher(self):
        launcher = self.status.get("launcher", "")
        if not launcher or not os.path.isfile(launcher):
            self.show_message("Could not start 7th Heaven",
                              "The launcher is missing: %s" % launcher)
            return
        self.win.destroy()
        shutil.rmtree(self.fifo_dir, ignore_errors=True)
        os.chdir(os.path.dirname(launcher))
        os.execv("/bin/bash", ["bash", launcher])


def main():
    App()
    Gtk.main()


if __name__ == "__main__":
    main()
