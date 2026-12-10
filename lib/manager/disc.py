"""Read files from a FINAL FANTASY VII CD image without mounting it.

The 1998 PC discs are ISO 9660 images, usually raw MODE1/2352 or MODE2/2352 sectors wrapped in
CUE/BIN, cdrdao TOC/BIN or Alcohol MDS/MDF. The movie importer only needs `ff7/movies`, so this
reader resolves case-insensitive ISO paths and extracts file data; it is not a general-purpose
disc ripper.
"""

import os
import re
import struct


class DiscError(Exception):
    pass


IMAGE_SUFFIXES = (".cue", ".toc", ".mds", ".bin", ".mdf", ".iso")
SHEET_SUFFIXES = (".cue", ".toc", ".mds")

_SECTOR_MODES = {
    "MODE1/2048": (2048, 0),
    "MODE1": (2048, 0),
    "MODE1/2352": (2352, 16),
    "MODE1_RAW": (2352, 16),
    "MODE2": (2352, 24),
    "MODE2/2352": (2352, 24),
    "MODE2_RAW": (2352, 24),
}


def is_image(path):
    return os.fspath(path).lower().endswith(IMAGE_SUFFIXES)


def is_sheet(path):
    return os.fspath(path).lower().endswith(SHEET_SUFFIXES)


def data_path(path):
    """The data file a sheet resolves to, or PATH itself; useful for deduplication."""
    source, _mode, _start = _resolve(os.fspath(path))
    return os.path.realpath(source)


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


def _read_sheet(path, kind):
    try:
        with open(path, "r", encoding="latin-1") as f:
            return f.read()
    except OSError as e:
        raise DiscError("Could not read the %s sheet: %s" % (kind, e)) from e


def _sheet_image(folder, name, kind):
    source = _find_ci(folder, name)
    if source is None:
        raise DiscError("The %s sheet's image is missing: %s" % (kind, name))
    return source


def _cue_index(line):
    match = re.match(r"\s*INDEX\s+01\s+(\d+):(\d+):(\d+)", line, re.I)
    if not match:
        return None
    frames = int(match.group(1)) * 60 * 75 + int(match.group(2)) * 75 + int(match.group(3))
    return frames * 2352


def _cue_source(path):
    """The data image, mode and start offset named by a CUE sheet's first data track."""
    text = _read_sheet(path, "CUE")
    folder = os.path.dirname(os.path.abspath(path))
    current = None
    found = None
    found_start = 0
    in_found = False
    for line in text.splitlines():
        match = re.match(r'\s*FILE\s+(?:"([^"]+)"|(\S+))\s+(\S+)', line, re.I)
        if match:
            current = match.group(1) or match.group(2)
            continue
        match = re.match(r"\s*TRACK\s+\d+\s+(\S+)", line, re.I)
        if match:
            candidate = match.group(1).upper()
            in_found = found is None and current is not None and candidate in _SECTOR_MODES
            if in_found:
                found = (current, candidate)
                found_start = 0
            continue
        index = _cue_index(line)
        if index is not None and in_found:
            found_start = index
    if found is None:
        raise DiscError("The CUE sheet does not name a data track.")
    return _sheet_image(folder, found[0], "CUE"), found[1], found_start


def _toc_source(path):
    """The data image, mode and start offset named by a cdrdao TOC's first data track."""
    text = _read_sheet(path, "TOC")
    folder = os.path.dirname(os.path.abspath(path))
    mode = None
    image = None
    start = 0
    for line in text.splitlines():
        line = line.split("//", 1)[0].strip()
        match = re.match(r"TRACK\s+(\S+)", line, re.I)
        if match:
            candidate = match.group(1).upper()
            if candidate in _SECTOR_MODES:
                mode = candidate
                image = None
                start = 0
            else:
                mode = None
            continue
        if mode is None:
            continue
        match = re.match(r'(?:DATAFILE|FILE)\s+"([^"]+)"\s*(.*)$', line, re.I)
        if not match:
            match = re.match(r'(?:DATAFILE|FILE)\s+(\S+)\s*(.*)$', line, re.I)
        if not match:
            continue
        image = match.group(1)
        tokens = match.group(2).split()
        if tokens and tokens[0].startswith("#"):
            try:
                start = int(tokens[0][1:])
            except ValueError:
                start = 0
        else:
            start = 0
        return _sheet_image(folder, image, "TOC"), mode, start
    raise DiscError("The TOC sheet does not name a data track.")


def _mds_mdf(path):
    """The MDF file a MDS sheet describes."""
    folder = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    source = _find_ci(folder, stem + ".mdf")
    if source is not None:
        return source
    try:
        with open(path, "rb") as f:
            text = f.read()
    except OSError as e:
        raise DiscError("Could not read the MDS sheet: %s" % e) from e
    found = re.findall(rb"([^\\/:*?\"<>|\x00-\x1f]+\.mdf)", text, re.I)
    if found:
        source = _find_ci(folder, found[-1].decode("latin-1", "replace"))
        if source is not None:
            return source
    try:
        candidates = [name for name in os.listdir(folder) if name.lower().endswith(".mdf")]
    except OSError as e:
        raise DiscError("Could not look for the MDS sheet's MDF image: %s" % e) from e
    if len(candidates) == 1:
        return os.path.join(folder, candidates[0])
    raise DiscError("The MDS sheet's MDF image is missing.")


def _mds_source(path):
    """The data image, mode and start offset from an Alcohol MDS track table."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise DiscError("Could not read the MDS sheet: %s" % e) from e
    if not data.startswith(b"MEDIA DESCRIPTOR"):
        raise DiscError("The MDS sheet has no media descriptor.")
    source = _mds_mdf(path)
    try:
        size = os.path.getsize(source)
    except OSError as e:
        raise DiscError("Could not open the disc image: %s" % e) from e
    session = struct.unpack_from("<I", data, 0x50)[0] if len(data) >= 0x54 else 0x58
    total_sectors = 0
    if len(data) >= session + 8:
        total_sectors = struct.unpack_from("<I", data, session + 4)[0]
    sector_size = 2352
    if total_sectors and size % total_sectors == 0:
        candidate = size // total_sectors
        if candidate in (2048, 2352):
            sector_size = candidate
    # Alcohol puts 0x50-byte track blocks after the header/session area. Find the lowest
    # numbered data track; its start field is a byte offset into the MDF.
    candidates = []
    for offset in range(session + 0x10, max(session + 0x10, len(data) - 0x30)):
        kind = data[offset]
        if kind not in (0xAA, 0xEC):
            continue
        track = struct.unpack_from("<I", data, offset + 4)[0]
        start = struct.unpack_from("<I", data, offset + 0x28)[0]
        if not 1 <= track <= 99 or start >= size:
            continue
        if sector_size and start % sector_size:
            continue
        mode = "MODE1/2352" if kind == 0xAA else "MODE2/2352"
        if sector_size == 2048:
            mode = "MODE1/2048"
        candidates.append((track, offset, mode, start))
    if not candidates:
        return source, None, 0
    _track, _offset, mode, start = min(candidates)
    return source, mode, start


def _resolve(path):
    """(data file, sector mode or None, byte start) for an image or sheet."""
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".cue":
        return _cue_source(path)
    if suffix == ".toc":
        return _toc_source(path)
    if suffix == ".mds":
        return _mds_source(path)
    return path, None, 0


class DiscImage:
    """An ISO 9660 disc image, optionally wrapped in raw CD sectors."""

    def __init__(self, path):
        self.path = os.path.abspath(os.fspath(path))
        source, mode, start = _resolve(self.path)
        self.image_path = source
        self.start = start
        try:
            self.size = os.path.getsize(source)
            self.file = open(source, "rb")
        except OSError as e:
            raise DiscError("Could not open the disc image: %s" % e) from e
        try:
            self.sector_size, self.data_offset = self._detect(mode, start)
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

    def _has_descriptor(self, start, sector_size, data_offset):
        position = start + 16 * sector_size + data_offset
        if position + 6 > self.size:
            return False
        self.file.seek(position)
        return self.file.read(6) == b"\x01CD001"

    def _detect(self, mode, start):
        if mode in _SECTOR_MODES:
            sector_size, data_offset = _SECTOR_MODES[mode]
            if self._has_descriptor(start, sector_size, data_offset):
                return sector_size, data_offset
        for sector_size, data_offset in ((2352, 16), (2352, 24), (2048, 0)):
            if self._has_descriptor(start, sector_size, data_offset):
                return sector_size, data_offset
        raise DiscError("The image is not an ISO 9660 disc.")

    def read_sector(self, lba):
        available = self.size - self.start
        if lba < 0 or (lba + 1) * self.sector_size > available:
            raise DiscError("The image is shorter than its directory says.")
        self.file.seek(self.start + lba * self.sector_size)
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
