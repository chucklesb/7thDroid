"""The mod download queue: items with a state, persistence, and the thread that works through them.

No GTK here. `Queue` is the model (every change is under one lock and written to
`<library>/temp/queue.json`); `Runner` is the single worker thread that downloads and installs the
queued items one at a time. The app routes `on_change` and `on_progress` to its own thread.

States: queued, downloading, installing, paused, failed, cancelled, done. A running download is
paused or cancelled by asking: the request is stored, the download notices it between chunks and the
runner then moves the item to its new state.

Done and cancelled items are listed until the app closes; the next start drops them. Of the cancelled
ones only the mod and version are remembered, so an automatic update the player stopped stays stopped.
"""

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass

from . import catalog, download, install

QUEUED, DOWNLOADING, INSTALLING = "queued", "downloading", "installing"
PAUSED, FAILED, CANCELLED, DONE = "paused", "failed", "cancelled", "done"
STATES = (QUEUED, DOWNLOADING, INSTALLING, PAUSED, FAILED, CANCELLED, DONE)
ACTIVE = (QUEUED, DOWNLOADING, INSTALLING)
MOVABLE = (QUEUED, PAUSED)
FINISHED = (DONE, CANCELLED)
FILE_VERSION = 1
PROGRESS_INTERVAL = 0.1
SPEED_WINDOW = 5.0  # seconds the shown speed is an average of
SPEED_INTERVAL = 1.0  # how often it changes, so it can be read


class QueueError(Exception):
    pass


@dataclass
class Item:
    id: str
    mod_id: str
    name: str
    version: str
    kind: str  # "full" or "patch"
    filename: str  # the partial file's name in <library>/temp
    state: str = QUEUED
    done: int = 0
    total: int = 0
    error: str = ""
    note: str = ""
    added: float = 0.0

    def stored(self):
        data = dict(self.__dict__)
        del data["done"], data["total"]
        return data


def describe(mod, installed):
    """(kind, filename) for installing MOD: a patch when the installed .iro has one to the latest
    version, else the full download. INSTALLED is the library record or None."""
    version = mod.latest.version
    if (installed is not None and installed.version < version
            and (installed.location or "").lower().endswith(".iro")
            and install.find_update_patch(mod, installed.version) is not None):
        return "patch", os.path.splitext(install.downloaded_name(mod, version))[0] + ".irop"
    return "full", install.downloaded_name(mod, version)


class Queue:
    def __init__(self, library_folder=None, on_change=None, on_progress=None):
        self.folder = library_folder or None
        self.on_change = on_change
        self.on_progress = on_progress
        self.load_note = ""
        self.quitting = False
        self._lock = threading.RLock()
        self._items = []
        self._declined = {}  # mod id -> the version whose download was cancelled in an earlier run
        self._speeds = {}  # item id -> {"samples": [(time, bytes)], "at": time, "value": bytes a second}
        self._requests = {}  # item id -> "pause" or "cancel", for the running download
        if self.folder:
            self._load()

    # ---- files ------------------------------------------------------------------------------

    @property
    def available(self):
        return bool(self.folder)

    def _temp(self):
        return os.path.join(self.folder, "temp")

    def _path(self):
        return os.path.join(self._temp(), "queue.json")

    def partial_path(self, item):
        return os.path.join(self._temp(), item.filename)

    def _partial_size(self, item):
        try:
            return os.path.getsize(self.partial_path(item))
        except OSError:
            return 0

    def _delete_partial(self, item):
        if not self.folder or not item.filename:
            return
        try:
            os.unlink(self.partial_path(item))
        except OSError:
            pass

    def _save(self):
        if not self.folder:
            return
        data = {"version": FILE_VERSION, "items": [item.stored() for item in self._items],
                "declined": self._declined}
        temporary = self._path() + ".tmp"
        try:
            os.makedirs(self._temp(), exist_ok=True)
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            os.replace(temporary, self._path())
        except OSError:
            pass  # the queue still works this run; the next change tries again

    def _load(self):
        path = self._path()
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self._set_aside(path, "The saved download queue could not be read and was set aside.")
            return
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            self._set_aside(path, "The saved download queue could not be read and was set aside.")
            return
        if data.get("version") != FILE_VERSION:
            self._set_aside(path, "The saved download queue is from another version of 7thDroid and "
                                  "was set aside.")
            return
        declined = data.get("declined")
        if isinstance(declined, dict):
            self._declined = {str(mod_id): str(version) for mod_id, version in declined.items()}
        dropped = False
        for entry in data["items"]:
            try:
                item = Item(id=str(entry["id"]), mod_id=str(entry["mod_id"]),
                            name=str(entry.get("name") or entry["mod_id"]),
                            version=str(entry.get("version") or ""),
                            kind="patch" if entry.get("kind") == "patch" else "full",
                            filename=os.path.basename(str(entry.get("filename") or "")),
                            state=entry.get("state") if entry.get("state") in STATES else FAILED,
                            error=str(entry.get("error") or ""), note=str(entry.get("note") or ""),
                            added=float(entry.get("added") or 0))
            except (KeyError, TypeError, ValueError):
                continue
            if item.state in FINISHED:
                dropped = True
                if item.state == CANCELLED:
                    self._declined[item.mod_id.casefold()] = item.version
                continue
            if item.state == DOWNLOADING:
                item.state = PAUSED  # the app was stopped; the partial file stays and resumes
            elif item.state == INSTALLING:
                item.state = QUEUED  # run again: the download finds its file, or fetches it anew
            item.done = self._partial_size(item)
            self._items.append(item)
        if dropped:
            self._save()

    def _set_aside(self, path, note):
        self.load_note = note
        try:
            os.replace(path, path + ".bad")
        except OSError:
            pass

    # ---- reading ----------------------------------------------------------------------------

    def items(self):
        with self._lock:
            return [Item(**item.__dict__) for item in self._items]

    def get(self, item_id):
        with self._lock:
            item = self._find(item_id)
            return Item(**item.__dict__) if item is not None else None

    def for_mod(self, mod_id):
        """The newest item for MOD_ID, or None."""
        key = str(mod_id or "").casefold()
        with self._lock:
            for item in reversed(self._items):
                if item.mod_id.casefold() == key:
                    return Item(**item.__dict__)
        return None

    def declined(self, mod_id, version):
        """Whether the download of this VERSION was cancelled in an earlier run."""
        with self._lock:
            return self._declined.get(str(mod_id or "").casefold()) == str(version)

    def requested(self, item_id):
        """"pause" or "cancel" while that has been asked of a running item, else None."""
        with self._lock:
            return self._requests.get(item_id)

    def active(self):
        with self._lock:
            return any(item.state in ACTIVE for item in self._items)

    def installing(self):
        with self._lock:
            return any(item.state == INSTALLING for item in self._items)

    def counts(self):
        with self._lock:
            counts = {state: 0 for state in STATES}
            for item in self._items:
                counts[item.state] += 1
        counts["active"] = sum(counts[state] for state in ACTIVE)
        return counts

    def _find(self, item_id):
        for item in self._items:
            if item.id == item_id:
                return item
        return None

    # ---- changes ----------------------------------------------------------------------------

    def _commit(self):
        """Write the queue and tell the app; called after a change, without the lock held."""
        with self._lock:
            self._save()
        if self.on_change is not None:
            self.on_change()

    def add(self, mod_id, name, version, kind, filename):
        """Queue a download. Returns (item, added): the existing item and False when the mod is
        already queued, running or paused."""
        if not self.folder:
            raise QueueError("No mod library folder is set.")
        key = str(mod_id).casefold()
        with self._lock:
            for item in self._items:
                if item.mod_id.casefold() == key and item.state in ACTIVE + (PAUSED,):
                    return Item(**item.__dict__), False
            for item in [i for i in self._items if i.mod_id.casefold() == key]:
                self._items.remove(item)  # a finished one is replaced by this
            self._declined.pop(key, None)
            item = Item(id=uuid.uuid4().hex, mod_id=mod_id, name=name or mod_id, version=str(version),
                        kind=kind, filename=filename, added=time.time())
            item.done = self._partial_size(item)
            self._items.append(item)
            copy = Item(**item.__dict__)
        self._commit()
        return copy, True

    def pause(self, item_id):
        """Pause a queued item, or ask the running download to stop and keep its file."""
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return False
            if item.state == QUEUED:
                item.state = PAUSED
            elif item.state == DOWNLOADING:
                self._requests.setdefault(item_id, "pause")  # a cancel already asked for stays
            else:
                return False
        self._commit()
        return True

    def pause_all(self):
        """Pause every queued and running item (Play asks for this)."""
        with self._lock:
            for item in self._items:
                if item.state == QUEUED:
                    item.state = PAUSED
                elif item.state == DOWNLOADING:
                    self._requests.setdefault(item.id, "pause")
        self._commit()

    def resume(self, item_id):
        return self._move_to(item_id, (PAUSED,), QUEUED)

    def retry(self, item_id):
        """Queue a failed item again (it resumes from its file) or a cancelled one (starts over)."""
        return self._move_to(item_id, (FAILED, CANCELLED), QUEUED, clear_error=True)

    def _move_to(self, item_id, allowed, state, clear_error=False):
        with self._lock:
            item = self._find(item_id)
            if item is None or item.state not in allowed:
                return False
            item.state = state
            if clear_error:
                item.error = ""
            item.done = self._partial_size(item)
        self._commit()
        return True

    def cancel(self, item_id):
        """Cancel a queued, paused or downloading item; an installing one cannot be stopped."""
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return False
            if item.state in (QUEUED, PAUSED):
                item.state = CANCELLED
                item.done = 0
                self._delete_partial(item)
            elif item.state == DOWNLOADING:
                self._requests[item_id] = "cancel"  # cancel wins over a pause that was asked
            else:
                return False
        self._commit()
        return True

    def remove(self, item_id):
        """Drop a failed, cancelled or done item from the list, and the file a failed one left."""
        with self._lock:
            item = self._find(item_id)
            if item is None or item.state not in (FAILED, CANCELLED, DONE):
                return False
            self._items.remove(item)
            if item.state == FAILED:
                self._delete_partial(item)
        self._commit()
        return True

    def clear_finished(self, failed=False):
        """Remove the done and cancelled items (and the failed ones when asked)."""
        gone = FINISHED + ((FAILED,) if failed else ())
        with self._lock:
            for item in [i for i in self._items if i.state in gone]:
                self._items.remove(item)
                if item.state == FAILED:
                    self._delete_partial(item)
        self._commit()

    def move(self, item_id, direction):
        """Swap a queued or paused item with its neighbour among the movable ones (direction -1 is
        up, 1 is down). Returns the new list position, or None at an end or when it cannot move."""
        with self._lock:
            item = self._find(item_id)
            if item is None or item.state not in MOVABLE:
                return None
            slots = [i for i, other in enumerate(self._items) if other.state in MOVABLE]
            here = slots.index(self._items.index(item))
            there = here + (-1 if direction < 0 else 1)
            if not 0 <= there < len(slots):
                return None
            a, b = slots[here], slots[there]
            self._items[a], self._items[b] = self._items[b], self._items[a]
        self._commit()
        return b

    # ---- the runner's side ------------------------------------------------------------------

    def claim_next(self):
        """Mark the first queued item as downloading, unless one is already running."""
        with self._lock:
            if self.quitting or any(item.state in (DOWNLOADING, INSTALLING) for item in self._items):
                return None
            for item in self._items:
                if item.state == QUEUED:
                    item.state = DOWNLOADING
                    item.error = ""
                    item.done = self._partial_size(item)
                    self._requests.pop(item.id, None)
                    copy = Item(**item.__dict__)
                    break
            else:
                return None
        self._commit()
        return copy

    def _measure(self, item_id, done):
        """Note how far a download is, for its speed. Called with the lock held."""
        now = time.monotonic()
        speed = self._speeds.get(item_id)
        if speed is None or done < speed["samples"][-1][1]:  # new, or it started over
            self._speeds[item_id] = {"samples": [(now, done)], "at": now, "value": 0}
            return
        samples = speed["samples"]
        samples.append((now, done))
        while len(samples) > 2 and now - samples[1][0] >= SPEED_WINDOW:
            del samples[0]
        if now - speed["at"] >= SPEED_INTERVAL:
            speed["at"] = now
            speed["value"] = int((done - samples[0][1]) / (now - samples[0][0]))

    def speed(self, item_id):
        """A running download's bytes a second over the last moments; 0 while it is not known."""
        with self._lock:
            return self._speeds.get(item_id, {"value": 0})["value"]

    def progress(self, item_id, done, total):
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return
            item.done = done
            if total:
                item.total = total
            self._measure(item_id, done)
        if self.on_progress is not None:
            self.on_progress(item_id)

    def update(self, item_id, **fields):
        """Change an item's kind, filename or note while it runs."""
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return
            for name, value in fields.items():
                setattr(item, name, value)
        self._commit()

    def begin_install(self, item_id):
        self._set_state(item_id, INSTALLING)

    def restart_download(self, item_id):
        """Back to downloading (a patch failed and the full file is fetched instead)."""
        with self._lock:
            item = self._find(item_id)
            if item is not None:
                item.done, item.total = 0, 0
        self._set_state(item_id, DOWNLOADING)

    def finish(self, item_id, note=""):
        with self._lock:
            item = self._find(item_id)
            if item is not None:
                item.error = ""
                if note:
                    item.note = note
                if item.total:
                    item.done = item.total
        self._set_state(item_id, DONE)

    def fail(self, item_id, error):
        with self._lock:
            item = self._find(item_id)
            if item is not None:
                item.error = error
        self._set_state(item_id, FAILED)

    def finish_stopped(self, item_id, cancelled):
        """The running download stopped as asked."""
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return
            if cancelled:
                item.done = 0
                self._delete_partial(item)
                state = CANCELLED
            elif self.quitting:
                state = QUEUED  # leaving the app: it carries on next time
                item.done = self._partial_size(item)
            else:
                state = PAUSED
                item.done = self._partial_size(item)
        self._set_state(item_id, state)

    def _set_state(self, item_id, state):
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return
            item.state = state
            self._requests.pop(item_id, None)
            self._speeds.pop(item_id, None)
        self._commit()

    def delete_file(self, item_id):
        """Delete the item's downloaded file (a finished or failed install no longer needs it)."""
        with self._lock:
            item = self._find(item_id)
            if item is not None:
                self._delete_partial(item)


class Runner:
    """One thread that works through the queue: download, then install, an item at a time.

    RESOLVE(mod_id) gives the catalog mod or None. SHOP() gives a loaded Workshop.
    INSTALLER and DOWNLOADER are the classes/functions to use (tests pass fakes)."""

    def __init__(self, queue, resolve, shop, installer=install.Installer,
                 downloader=download.download_to_temp):
        self.queue = queue
        self.resolve = resolve
        self.shop = shop
        self.installer = installer
        self.downloader = downloader
        self._lock = threading.Lock()
        self._thread = None

    def kick(self):
        """Start working if there is anything queued and the thread is not running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def idle(self):
        with self._lock:
            return self._thread is None or not self._thread.is_alive()

    def stop_for_quit(self, timeout=5.0):
        """Pause the running download (it carries on next time) and wait for the thread."""
        self.queue.quitting = True
        for item in self.queue.items():
            if item.state == DOWNLOADING:
                self.queue.pause(item.id)
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _run(self):
        while True:
            with self._lock:
                item = self.queue.claim_next()
                if item is None:
                    self._thread = None
                    return
            try:
                self._process(item)
            except Exception as e:  # one item's trouble must not end the queue
                self.queue.fail(item.id, str(e) or e.__class__.__name__)

    def _stop(self, item_id):
        return lambda: self.queue.requested(item_id)

    def _download(self, item, folder, filename, links, expected):
        last = [0.0]

        def report(done, total):
            now = time.monotonic()
            if now - last[0] >= PROGRESS_INTERVAL or (total and done >= total):
                last[0] = now
                self.queue.progress(item.id, done, total)

        return self.downloader(folder, filename, links, expected_size=expected or 0,
                               progress=report, stop=self._stop(item.id))

    def _process(self, item):
        queue = self.queue
        mod = self.resolve(item.mod_id)
        if mod is None:
            queue.fail(item.id, "%s is no longer in the catalogs." % item.name)
            return
        try:
            shop = self.shop()
            folder = shop.library_folder()
            if not folder:
                raise download.DownloadError("No mod library folder is set.")
            patch = None
            if item.kind == "patch":
                record = shop.load_library().get(mod.id)
                if record is not None and (record.location or "").lower().endswith(".iro"):
                    patch = install.find_update_patch(mod, record.version)
            if patch is not None:
                links = catalog.download_links([patch.link])
                expected, filename = patch.size_bytes, item.filename
            else:
                links = catalog.download_links(mod.latest.links)
                expected = mod.latest.size_bytes
                filename = install.downloaded_name(mod, mod.latest.version)
                if item.kind != "full" or filename != item.filename:
                    queue.update(item.id, kind="full", filename=filename)
            if not links:
                raise download.DownloadError(
                    "%s has no HTTP or Google Drive download link in the catalog." % item.name)
            path = self._download(item, folder, filename, links, expected)
            self._honour_request(item, path)
            queue.begin_install(item.id)
            result = self._install(item, mod, shop, folder, path, patch)
        except download.Paused:
            queue.finish_stopped(item.id, cancelled=False)
        except download.Cancelled:
            queue.finish_stopped(item.id, cancelled=True)
        except install.DuplicateModError as e:
            queue.delete_file(item.id)
            queue.finish(item.id, note=str(e))
        except Exception as e:
            queue.fail(item.id, str(e) or e.__class__.__name__)
        else:
            notes = list(result.warnings)
            if getattr(result, "pending_delete", None):
                notes.append("Old files still in use will be deleted later: %s."
                             % ", ".join(result.pending_delete))
            queue.finish(item.id, note="\n".join(notes))

    def _install(self, item, mod, shop, folder, path, patch):
        """Install the downloaded file; a patch that cannot be applied falls back to the full file."""
        installer = self.installer(shop)
        if patch is None:
            try:
                return installer.install_download(mod, path)
            except install.DuplicateModError:
                raise
            except Exception:
                self._discard(path)  # a whole file that did not install would only fail again
                raise
        try:
            result = installer.apply_patch_update(mod, path)
            result.warnings.append("Updated with a patch.")
            return result
        except Exception as patch_error:
            full_links = catalog.download_links(mod.latest.links)
            if not full_links:
                raise download.DownloadError(
                    "The patch failed (%s) and the catalog has no full download." % patch_error)
            filename = install.downloaded_name(mod, mod.latest.version)
            self.queue.update(item.id, kind="full", filename=filename)
            self.queue.restart_download(item.id)
            full = self._download(item, folder, filename, full_links, mod.latest.size_bytes)
            self._honour_request(item, full)
            self.queue.begin_install(item.id)
            try:
                result = installer.install_download(mod, full)
            except install.DuplicateModError:
                raise
            except Exception:
                self._discard(full)
                raise
            result.warnings.append("The patch could not be applied, so the full version was installed.")
            return result
        finally:
            self._discard(path)

    def _honour_request(self, item, path):
        """A pause or cancel that arrived as the download finished still applies: the install is
        the step that cannot be interrupted, so it is checked before it begins."""
        request = self.queue.requested(item.id)
        if request == "cancel":
            self._discard(path)
            raise download.Cancelled("The download was cancelled.")
        if request == "pause":
            raise download.Paused("The download was paused.")

    @staticmethod
    def _discard(path):
        try:
            os.unlink(path)
        except OSError:
            pass
