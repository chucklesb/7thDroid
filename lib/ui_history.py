"""The pages the window has visited, so Back returns to the one the user came from. No GTK.

Only pages that can be built again are entries. Questions, messages and loading pages are not:
they lie on top of the entry they were opened from.
"""


class Entry:
    def __init__(self, key, reopen, alive=None):
        self.key = key
        self.reopen = reopen  # shows the page again
        self.alive = alive or (lambda: True)  # false once what the page shows is gone


class History:
    def __init__(self):
        self.entries = []

    @property
    def depth(self):
        return len(self.entries)

    def top(self):
        return self.entries[-1] if self.entries else None

    def depth_of(self, key):
        """How deep the page KEY is, or will be once it is visited."""
        for index, entry in enumerate(self.entries):
            if entry.key == key:
                return index + 1
        return len(self.entries) + 1

    def visit(self, key, reopen, alive=None):
        """The page KEY is on screen now. A key is kept once: visiting it again unwinds to it."""
        del self.entries[self.depth_of(key) - 1:]
        self.entries.append(Entry(key, reopen, alive))

    def reset(self):
        self.entries = []

    def drop(self, predicate):
        """Forget the entries whose key PREDICATE accepts."""
        self.entries = [entry for entry in self.entries if not predicate(entry.key)]

    def back(self, on_entry):
        """The entry to reopen for Back, or None when nothing is left.

        ON_ENTRY: the page on screen is the top entry, which is left behind. A page that is not an
        entry lies on the top entry, which is then the target itself. Entries that are no longer
        alive are removed on the way.
        """
        if on_entry and self.entries:
            self.entries.pop()
        while self.entries and not self.entries[-1].alive():
            self.entries.pop()
        return self.top()
