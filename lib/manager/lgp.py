"""Read and write Square's LGP archives, as used by FINAL FANTASY VII.

The format is the one AppWrapper's LGP.cs writes: a 16-byte header, a 27-byte TOC entry
per file, a 30x30 hash table, optional path lists, then data blocks of a 20-byte upper-case
name, a 32-bit size and the payload. Only the archive structure is handled here; the files
inside keep their own format.
"""

import os
import struct


class LGPError(Exception):
    pass


HASH_VALUES = 30
MAGIC = b"SQUARESOFT"


class Entry:
    def __init__(self, name, data):
        name = str(name).replace("/", "\\").strip("\\")
        self.name = name
        self.data = bytes(data)
        self.path = ""
        self.toc_name = name
        if "\\" in name:
            self.path, self.toc_name = name.rsplit("\\", 1)

    @property
    def hash(self):
        return _hash(self.toc_name)


def _letter(char):
    if "a" <= char <= "z":
        return ord(char) - ord("a")
    if "0" <= char <= "9":
        return ord(char) - ord("0")
    if char == "_":
        return ord("k") - ord("a")
    if char == "-":
        return ord("l") - ord("a")
    raise LGPError("Invalid LGP file-name character: %r" % char)


def _hash(name):
    if not name:
        raise LGPError("An LGP entry has an empty name.")
    value = _letter(name[0].casefold()) * HASH_VALUES
    if len(name) > 1 and name[1] != ".":
        value += 1 + _letter(name[1].casefold())
    return value & 0xFFFF


def read(path):
    """Every entry in an LGP, with its path when the archive stores one."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise LGPError("Could not read the LGP: %s" % e) from e
    if len(data) < 16 or data[2:12] != MAGIC:
        raise LGPError("Not a Square LGP archive: %s" % path)
    count = struct.unpack_from("<I", data, 12)[0]
    toc_end = 16 + count * 27
    if toc_end > len(data):
        raise LGPError("The LGP directory is shorter than its file count.")
    table = []
    for index in range(count):
        at = 16 + index * 27
        name = data[at:at + 20].split(b"\0", 1)[0].decode("ascii", "replace")
        offset, entry_type, path_index = struct.unpack_from("<IBH", data, at + 20)
        table.append((name, offset, entry_type, path_index))
    entry_paths = {}
    at = toc_end + HASH_VALUES * HASH_VALUES * 4
    if at + 2 <= len(data):
        path_lists = struct.unpack_from("<H", data, at)[0]
        at += 2
        for _list_index in range(1, path_lists + 1):
            if at + 2 > len(data):
                raise LGPError("The LGP path table is truncated.")
            entries = struct.unpack_from("<H", data, at)[0]
            at += 2
            for _ in range(entries):
                if at + 130 > len(data):
                    raise LGPError("The LGP path table is truncated.")
                path = data[at:at + 128].split(b"\0", 1)[0].decode("ascii", "replace")
                toc_index = struct.unpack_from("<H", data, at + 128)[0]
                at += 130
                if toc_index < len(table):
                    entry_paths[toc_index] = path
    entries = []
    for index, (name, offset, _entry_type, path_index) in enumerate(table):
        if offset + 24 > len(data):
            raise LGPError("The LGP entry %s points outside the archive." % name)
        size = struct.unpack_from("<I", data, offset + 20)[0]
        if offset + 24 + size > len(data):
            raise LGPError("The LGP entry %s is larger than the archive." % name)
        payload = data[offset + 24:offset + 24 + size]
        path = entry_paths.get(index, "")
        full = (path + "\\" if path else "") + name
        entries.append(Entry(full, payload))
    return entries


def _write(path, entries):
    entries = [entry if isinstance(entry, Entry) else Entry(*entry) for entry in entries]
    if not entries:
        raise LGPError("An LGP needs at least one file.")
    entries.sort(key=lambda entry: (entry.hash, entry.name.casefold()))
    # Group entries by TOC name; more than one distinct path needs a path table.
    groups = {}
    for index, entry in enumerate(entries):
        groups.setdefault(entry.toc_name.casefold(), []).append(index)
    path_lists = []
    path_index = {}
    for name, indexes in sorted(groups.items(), key=lambda item: item[0]):
        if len({entries[index].path for index in indexes}) > 1:
            path_lists.append(indexes)
            for index in indexes:
                path_index[index] = len(path_lists)
    hash_table = bytearray(HASH_VALUES * HASH_VALUES * 4)
    hash_groups = {}
    for index, entry in enumerate(entries):
        hash_groups.setdefault(entry.hash, []).append(index)
    for value, indexes in hash_groups.items():
        struct.pack_into("<HH", hash_table, value * 4, indexes[0] + 1, len(indexes))
    header_size = 16 + 27 * len(entries) + len(hash_table) + 2
    for indexes in path_lists:
        header_size += 2 + 130 * len(indexes)
    data_offset = header_size
    offsets = []
    for entry in entries:
        offsets.append(data_offset)
        data_offset += 24 + len(entry.data)
    header = bytearray(header_size)
    header[2:12] = MAGIC
    struct.pack_into("<I", header, 12, len(entries))
    at = 16
    for index, entry in enumerate(entries):
        name = entry.toc_name.encode("ascii", "replace")
        if len(name) > 20:
            raise LGPError("LGP TOC name is too long: %s" % entry.toc_name)
        if len(entry.path.encode("ascii", "replace")) > 128:
            raise LGPError("LGP path is too long: %s" % entry.path)
        header[at:at + len(name)] = name
        at += 20
        struct.pack_into("<I", header, at, offsets[index])
        at += 4
        header[at] = 14
        at += 1
        struct.pack_into("<H", header, at, path_index.get(index, 0))
        at += 2
    header[at:at + len(hash_table)] = hash_table
    at += len(hash_table)
    struct.pack_into("<H", header, at, len(path_lists))
    at += 2
    for indexes in path_lists:
        struct.pack_into("<H", header, at, len(indexes))
        at += 2
        for index in indexes:
            encoded = entries[index].path.encode("ascii", "replace")[:128]
            header[at:at + len(encoded)] = encoded
            at += 128
            struct.pack_into("<H", header, at, index)
            at += 2
    temporary = os.fspath(path) + ".7thdroid-lgp"
    try:
        with open(temporary, "wb") as f:
            f.write(header)
            for entry in entries:
                name = entry.toc_name.upper().encode("ascii", "replace")[:20]
                f.write(name.ljust(20, b"\0"))
                f.write(struct.pack("<I", len(entry.data)))
                f.write(entry.data)
        os.replace(temporary, path)
    except OSError as e:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise LGPError("Could not write the LGP: %s" % e) from e


def write(path, entries):
    """Write entries (Entry or (name, data)) into PATH."""
    _write(path, entries)


def extract(path, folder):
    """Write every entry below FOLDER, creating its stored paths."""
    count = 0
    for entry in read(path):
        relative = entry.name.replace("\\", os.sep)
        target = os.path.join(folder, relative)
        os.makedirs(os.path.dirname(target) or folder, exist_ok=True)
        with open(target, "wb") as f:
            f.write(entry.data)
        count += 1
    return count


def entries_from_folder(folder):
    entries = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            full = os.path.join(root, name)
            relative = os.path.relpath(full, folder).replace(os.sep, "\\")
            with open(full, "rb") as f:
                entries.append(Entry(relative, f.read()))
    return entries
