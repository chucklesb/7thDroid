"""Read files from a FINAL FANTASY VII CD image without mounting it.

The 1998 PC discs are single-track MODE1/2352 BIN/CUE images with an ISO 9660 + Joliet file
system. The movie importer only needs `ff7/movies`, so this reader resolves case-insensitive
ISO paths and extracts file data; it is not a general-purpose disc ripper.
"""

import os
import re
import struct


class DiscError(Exception):
    pass


_SECTOR_MODES = {
    "MODE1/2048": (2048, 0),
    "MODE1/2352": (2352, 16),
    "MODE2/2352": (2352, 24),
}


def _find_ci(folder, name):
    direct = os.path.join(folder, name)
    if os.path.isfile(direct):
        return direct
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    wanted = name.casefold()
    for entry in entries:
        if entry.casefold() == wanted:
            full = os.path.join(folder, entry)
            if os.path.isfile(full):
                return full
    return None


def _cue_source(path):
    """The BIN and mode named by a CUE sheet's first track."""
    try:
        with open(path, "r", encoding="latin-1") as f:
            text = f.read()
    except OSError as e:
        raise DiscError("Could not read the CUE sheet: %s" % e) from e
    file_match = re.search(r'FILE\s+"([^"]+)"\s+BINARY', text, re.I)
    if not file_match:
        file_match = re.search(r"FILE\s+(\S+)\s+BINARY", text, re.I)
    track_match = re.search(r"TRACK\s+\d+\s+(MODE\d/\d+)", text, re.I)
    if not file_match:
        raise DiscError("The CUE sheet does not name a BINARY image.")
    folder = os.path.dirname(os.path.abspath(path))
    source = _find_ci(folder, file_match.group(1))
    if source is None:
        raise DiscError("The CUE sheet's image is missing: %s" % file_match.group(1))
    mode = track_match.group(1).upper() if track_match else None
    return source, mode


class DiscImage:
    """An ISO 9660 disc image, optionally wrapped in raw CD sectors."""

    def __init__(self, path):
        self.path = os.path.abspath(os.fspath(path))
        source = self.path
        mode = None
        if self.path.lower().endswith(".cue"):
            source, mode = _cue_source(self.path)
        self.image_path = source
        try:
            self.size = os.path.getsize(source)
            self.file = open(source, "rb")
        except OSError as e:
            raise DiscError("Could not open the disc image: %s" % e) from e
        try:
            self.sector_size, self.data_offset = self._detect(mode)
            self.volume_label = self._read_volume_label()
            self.root = self._root_record()
        except Exception:
            self.file.close()
            raise

    def close(self):
        self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _detect(self, mode):
        if mode in _SECTOR_MODES:
            return _SECTOR_MODES[mode]
        checks = []
        if self.size % 2352 == 0:
            checks.append((2352, 16))
        if self.size % 2048 == 0:
            checks.append((2048, 0))
        for sector_size, data_offset in checks:
            self.file.seek(16 * sector_size + data_offset)
            if self.file.read(6) == b"\x01CD001":
                return sector_size, data_offset
        raise DiscError("The image is not an ISO 9660 MODE1 disc.")

    def read_sector(self, lba):
        if lba < 0 or (lba + 1) * self.sector_size > self.size:
            raise DiscError("The image is shorter than its directory says.")
        self.file.seek(lba * self.sector_size)
        return self.file.read(self.sector_size)[self.data_offset:self.data_offset + 2048]

    def _record(self, lba, size, joliet):
        data = b""
        remaining = size
        while remaining > 0:
            data += self.read_sector(lba)
            lba += 1
            remaining -= 2048
        entries = []
        position = 0
        while position < len(data):
            length = data[position]
            if length == 0:
                position = ((position // 2048) + 1) * 2048
                continue
            record = data[position:position + length]
            if len(record) < 34:
                break
            name_len = record[32]
            raw = record[33:33 + name_len]
            if raw in (b"\x00", b"\x01"):
                name = ""
            elif joliet:
                name = raw.decode("utf-16-be", "replace")
            else:
                name = raw.decode("ascii", "replace")
            name = name.split(";", 1)[0].rstrip(".")
            entries.append({
                "name": name,
                "flags": record[25],
                "lba": struct.unpack("<I", record[2:6])[0],
                "size": struct.unpack("<I", record[10:14])[0],
            })
            position += length
        return entries

    def _read_descriptors(self):
        primary = None
        supplementary = None
        for lba in range(16, 48):
            sector = self.read_sector(lba)
            kind = sector[0]
            if sector[1:6] != b"CD001":
                break
            if kind == 1 and primary is None:
                primary = sector
            elif kind == 2 and sector[88:91] in (b"%/@", b"%/C", b"%/E"):
                supplementary = sector
            elif kind == 255:
                break
        if primary is None:
            raise DiscError("The image has no ISO 9660 primary volume descriptor.")
        return primary, supplementary

    def _read_volume_label(self):
        primary, supplementary = self._read_descriptors()
        self._primary = primary
        self._supplementary = supplementary
        self.joliet = supplementary is not None
        return primary[40:72].decode("ascii", "replace").strip()

    def _root_record(self):
        descriptor = self._supplementary or self._primary
        record = descriptor[156:190]
        return {
            "lba": struct.unpack("<I", record[2:6])[0],
            "size": struct.unpack("<I", record[10:14])[0],
        }

    def list_dir(self, path=""):
        entries = self._record(self.root["lba"], self.root["size"], self.joliet)
        current = ""
        for part in [part for part in path.replace("\\", "/").split("/") if part]:
            found = None
            for entry in entries:
                if entry["flags"] & 0x02 and entry["name"].casefold() == part.casefold():
                    found = entry
                    break
            if found is None:
                raise DiscError("The disc has no folder %s." % part)
            current = found
            entries = self._record(found["lba"], found["size"], self.joliet)
        return entries

    def find_file(self, path):
        parts = [part for part in path.replace("\\", "/").split("/") if part]
        if not parts:
            return None
        entries = self.list_dir("/".join(parts[:-1]))
        for entry in entries:
            if not entry["flags"] & 0x02 and entry["name"].casefold() == parts[-1].casefold():
                return entry
        return None

    def read_file(self, path):
        entry = self.find_file(path) if isinstance(path, str) else path
        if entry is None:
            raise DiscError("The disc has no file %s." % path)
        return self._read_data(entry["lba"], entry["size"])

    def _read_data(self, lba, size):
        data = bytearray()
        remaining = size
        while remaining > 0:
            chunk = self.read_sector(lba)
            take = min(remaining, len(chunk))
            data += chunk[:take]
            lba += 1
            remaining -= take
        return bytes(data)

    def extract(self, path, target):
        entry = self.find_file(path) if isinstance(path, str) else path
        if entry is None:
            raise DiscError("The disc has no file %s." % path)
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        remaining = entry["size"]
        lba = entry["lba"]
        try:
            with open(target, "wb") as out:
                while remaining > 0:
                    chunk = self.read_sector(lba)
                    take = min(remaining, len(chunk))
                    out.write(chunk[:take])
                    lba += 1
                    remaining -= take
        except OSError as e:
            raise DiscError("Could not write %s: %s" % (target, e)) from e
        return entry["size"]
