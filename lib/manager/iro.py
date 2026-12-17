"""7th Heaven's `.iro` archives: a directory of files, uncompressed, LZS or LZMA.

The format is in AppWrapper/IrosArc.cs. A plain `.iro` download is installed by moving it into
the mod library untouched, so the manager reads it in place: `mod.xml`, the preview, and for the
runtime profile the list of paths a mod overrides.
"""

import lzma
import os
import shutil
import struct
from dataclasses import dataclass


class IroError(Exception):
    pass


SIG = 0x534F5249
MAX_VERSION = 0x10002
PATCH_DELETED = "%IrosPatch:Deleted"
N = 4096
F = 18
THRESHOLD = 2


@dataclass
class Entry:
    name: str
    flags: int
    offset: int
    length: int

    @property
    def compression(self):
        return self.flags & 0xF


def _lzs(data):
    """Decode 7th Heaven's LZSS variant (AppWrapper/Lzs.cs Decode)."""
    buffer = bytearray(N + F)
    out = bytearray()
    r = N - F
    flags = 0
    i = 0
    while True:
        flags >>= 1
        if flags & 0x100 == 0:
            if i >= len(data):
                break
            flags = data[i] | 0xFF00
            i += 1
        if flags & 1:
            if i >= len(data):
                break
            c = data[i]
            i += 1
            out.append(c)
            buffer[r] = c
            r = (r + 1) & (N - 1)
        else:
            if i + 1 >= len(data):
                break
            low = data[i]
            high = data[i + 1]
            i += 2
            pos = low | ((high & 0xF0) << 4)
            count = (high & 0x0F) + THRESHOLD + 1
            for k in range(count):
                c = buffer[(pos + k) & (N - 1)]
                out.append(c)
                buffer[r] = c
                r = (r + 1) & (N - 1)
    return bytes(out)


def _lzma(data):
    if len(data) < 8:
        raise IroError("LZMA entry is too short")
    size, props_size = struct.unpack_from("<ii", data)
    if props_size <= 0 or len(data) < 8 + props_size:
        raise IroError("LZMA entry has no properties")
    props = data[8:8 + props_size]
    packed = data[8 + props_size:]
    # A raw stream, not the .lzma container: 7th Heaven's packer writes no end marker and leaves off
    # the encoder's last bytes, which the container decoder refuses. The decoder stops at the declared
    # size; output that falls short means the stream really was cut.
    try:
        filters = [lzma._decode_filter_properties(lzma.FILTER_LZMA1, props)]
        out = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(packed, max_length=size)
    except (lzma.LZMAError, ValueError) as e:
        raise IroError("LZMA entry does not decompress: %s" % e) from e
    if len(out) != size:
        raise IroError("LZMA entry ends early")
    return out


class IroArchive:
    def __init__(self, path):
        self.path = os.fspath(path)
        self._file = open(self.path, "rb")
        try:
            self._read_directory()
        except Exception:
            self._file.close()
            raise

    def close(self):
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _read_directory(self):
        self._file.seek(0, os.SEEK_END)
        size = self._file.tell()
        self._file.seek(0)
        header = self._file.read(16)
        if len(header) != 16:
            raise IroError("not an .iro file: too short")
        signature, version, flags, directory = struct.unpack("<iiii", header)
        if signature != SIG:
            raise IroError("not an .iro file: bad signature")
        self.version = version
        self.flags = flags
        if not (0x10000 <= version <= 0x10002):
            raise IroError("unsupported .iro version 0x%x" % version)
        if directory < 16 or directory + 4 > size:
            raise IroError("not an .iro file: bad directory offset")
        self._file.seek(directory)
        count = struct.unpack("<i", self._file.read(4))[0]
        for _ in range(8):
            if count != -1:
                break
            # a forwarder: the real directory's offset follows
            forward = self._file.read(8)
            if len(forward) != 8:
                raise IroError("not an .iro file: bad directory forwarder")
            self._file.seek(struct.unpack("<q", forward)[0])
            count = struct.unpack("<i", self._file.read(4))[0]
        if count < 0 or count > 1_000_000:
            raise IroError("not an .iro file: bad entry count")
        self._entries = {}
        for _ in range(count):
            start = self._file.tell()
            head = self._file.read(4)
            if len(head) != 4:
                raise IroError("directory is truncated")
            entry_len, name_len = struct.unpack("<HH", head)
            name = self._file.read(name_len)
            if len(name) != name_len:
                raise IroError("directory is truncated")
            flags = struct.unpack("<i", self._file.read(4))[0]
            if version < 0x10001:
                offset = struct.unpack("<i", self._file.read(4))[0]
            else:
                offset = struct.unpack("<q", self._file.read(8))[0]
            length = struct.unpack("<i", self._file.read(4))[0]
            if entry_len < 12 + name_len + (8 if version >= 0x10001 else 4):
                raise IroError("directory entry has a bad length")
            entry = Entry(name.decode("utf-16-le", "replace"), flags, offset, length)
            self._entries[entry.name.lower()] = entry
            self._file.seek(start + entry_len)

    def names(self):
        return [entry.name for entry in self._entries.values()]

    def has(self, name):
        return name.lower() in self._entries

    def entry(self, name):
        return self._entries.get(name.lower())

    def read(self, name):
        entry = self.entry(name)
        if entry is None:
            raise KeyError(name)
        self._file.seek(entry.offset)
        data = self._file.read(entry.length)
        if len(data) != entry.length:
            raise IroError("%s is truncated" % entry.name)
        if entry.compression == 0:
            return data
        if entry.compression == 1:
            return _lzs(data)
        if entry.compression == 2:
            return _lzma(data)
        raise IroError("%s uses unknown compression %d" % (entry.name, entry.compression))

    def extract(self, destination):
        root = os.path.abspath(os.fspath(destination))
        count = 0
        for entry in self._entries.values():
            relative = entry.name.replace("\\", "/").lstrip("/")
            target = os.path.abspath(os.path.join(root, relative))
            if os.path.commonpath([root, target]) != root:
                raise IroError("%s escapes the destination" % entry.name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(self.read(entry.name))
            count += 1
        return count

    def valid(self):
        size = os.path.getsize(self.path)
        return all(entry.offset >= 0 and entry.length >= 0 and entry.offset + entry.length <= size
                   for entry in self._entries.values())


def apply_patch(base_path, patch_path, progress=None):
    """Apply an `.irop` patch to an `.iro` archive, replacing the original atomically.

    A patch is an `.iro` whose files replace or add entries; `%IrosPatch:Deleted` is a UTF-16
    list of files to remove. Unchanged bytes stay where they are, like AppWrapper's ApplyPatch.
    """
    base_path = os.fspath(base_path)
    patch_path = os.fspath(patch_path)
    temporary = base_path + ".7thdroid-patch"
    with IroArchive(base_path) as base, IroArchive(patch_path) as patch:
        entries = list(base._entries.values())
        lookup = {entry.name.casefold(): entry for entry in entries}
        deleted = []
        if patch.has(PATCH_DELETED):
            try:
                text = patch.read(PATCH_DELETED).decode("utf-16-le", "replace")
            except IroError as e:
                raise IroError("the patch's deleted-file list is unreadable: %s" % e) from e
            deleted = [line.strip() for line in text.split("\n") if line.strip()]
        for name in deleted:
            entry = lookup.pop(name.casefold(), None)
            if entry is not None:
                entries.remove(entry)
        changed = [name for name in patch.names() if not name.startswith("%")]
        shutil.copyfile(base_path, temporary)
        try:
            with open(temporary, "r+b") as target:
                target.seek(0, os.SEEK_END)
                end = target.tell()
                for index, name in enumerate(changed):
                    data = patch.read(name)
                    existing = lookup.get(name.casefold())
                    if existing is not None and len(data) <= existing.length:
                        target.seek(existing.offset)
                        target.write(data)
                        existing.flags = 0
                        existing.length = len(data)
                    else:
                        target.seek(end)
                        target.write(data)
                        if existing is not None:
                            existing.offset = end
                            existing.flags = 0
                            existing.length = len(data)
                        else:
                            entry = Entry(name, 0, end, len(data))
                            entries.append(entry)
                            lookup[name.casefold()] = entry
                        end += len(data)
                    if progress:
                        progress((index + 1) / max(1, len(changed)),
                                 "Applied %s" % name)
                target.seek(end)
                target.write(struct.pack("<i", len(entries)))
                for entry in entries:
                    encoded = entry.name.encode("utf-16-le")
                    target.write(struct.pack("<HH", 20 + len(encoded), len(encoded)))
                    target.write(encoded)
                    target.write(struct.pack("<i", entry.flags))
                    target.write(struct.pack("<q", entry.offset))
                    target.write(struct.pack("<i", entry.length))
                target.seek(0)
                target.write(struct.pack("<iiii", SIG, MAX_VERSION, base.flags, end))
            os.replace(temporary, base_path)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    if progress:
        progress(1.0, "Wrote the patched archive")
    return base_path
