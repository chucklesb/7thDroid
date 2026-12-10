"""Tests for the ISO 9660/CUE/BIN reader and importing movies from disc images."""

import os
import struct
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import disc, movies  # noqa: E402

SECTOR = 2048


def _record(name, lba, size, is_dir):
    length = 33 + len(name)
    if length % 2:
        length += 1
    record = bytearray(length)
    record[0] = length
    record[2:6] = lba.to_bytes(4, "little")
    record[6:10] = lba.to_bytes(4, "big")
    record[10:14] = size.to_bytes(4, "little")
    record[14:18] = size.to_bytes(4, "big")
    record[25] = 2 if is_dir else 0
    record[28:30] = (1).to_bytes(2, "little")
    record[30:32] = (1).to_bytes(2, "big")
    record[32] = len(name)
    record[33:33 + len(name)] = name
    return bytes(record)


def _volume(kind, label, root, joliet=False, escape=b""):
    sector = bytearray(SECTOR)
    sector[0] = kind
    sector[1:6] = b"CD001"
    sector[6] = 1
    sector[40:72] = label.encode("ascii").ljust(32, b" ")
    sector[80:84] = (24).to_bytes(4, "little")
    sector[84:88] = (24).to_bytes(4, "big")
    sector[88:88 + len(escape)] = escape
    sector[128:130] = SECTOR.to_bytes(2, "little")
    sector[130:132] = SECTOR.to_bytes(2, "big")
    sector[156:156 + len(root)] = root
    return bytes(sector)


def make_iso(path, label="FF7DISC1", data=b"RIFF-movie"):
    """A tiny MODE1/2048 ISO with ff7/movies/bike.avi."""
    size = len(data)
    root = _record(b"\x00", 20, SECTOR, True)
    pvd = _volume(1, label, root)
    svd_root = _record(b"\x00", 20, SECTOR, True)
    svd = _volume(2, label, svd_root, escape=b"%/@")
    terminator = bytearray(SECTOR)
    terminator[0] = 255
    terminator[1:6] = b"CD001"
    terminator[6] = 1
    sectors = [bytes(SECTOR)] * 16 + [pvd, svd, bytes(terminator), bytes(SECTOR)]
    root_entries = b"".join([
        _record(b"\x00", 20, SECTOR, True),
        _record(b"\x01", 20, SECTOR, True),
        _record(b"FF7", 21, SECTOR, True),
    ])
    ff7_entries = b"".join([
        _record(b"\x00", 21, SECTOR, True),
        _record(b"\x01", 20, SECTOR, True),
        _record(b"MOVIES", 22, SECTOR, True),
    ])
    movie_entries = b"".join([
        _record(b"\x00", 22, SECTOR, True),
        _record(b"\x01", 21, SECTOR, True),
        _record(b"BIKE.AVI;1", 23, size, False),
    ])
    sectors += [root_entries.ljust(SECTOR, b"\x00"),
                ff7_entries.ljust(SECTOR, b"\x00"),
                movie_entries.ljust(SECTOR, b"\x00"),
                data.ljust(SECTOR, b"\x00")]
    # Use Joliet names in the supplementary directory, as the PC discs do.
    svd_root_entries = b"".join([
        _record(b"\x00", 20, SECTOR, True),
        _record(b"\x01", 20, SECTOR, True),
        _record("ff7".encode("utf-16-be"), 21, SECTOR, True),
    ])
    svd_ff7_entries = b"".join([
        _record(b"\x00", 21, SECTOR, True),
        _record(b"\x01", 20, SECTOR, True),
        _record("movies".encode("utf-16-be"), 22, SECTOR, True),
    ])
    svd_movie_entries = b"".join([
        _record(b"\x00", 22, SECTOR, True),
        _record(b"\x01", 21, SECTOR, True),
        _record("bike.avi".encode("utf-16-be"), 23, size, False),
    ])
    # The descriptors point at the same LBAs; the Joliet names live in the same sectors.
    # A real disc has separate trees, so build the sectors from the Joliet records here and
    # keep the primary names in unused padding only when they fit.
    sectors[20] = root_entries.ljust(SECTOR, b"\x00")
    sectors[21] = ff7_entries.ljust(SECTOR, b"\x00")
    sectors[22] = movie_entries.ljust(SECTOR, b"\x00")
    # Our reader uses the Joliet descriptor and therefore these records.
    sectors[20] = svd_root_entries.ljust(SECTOR, b"\x00")
    sectors[21] = svd_ff7_entries.ljust(SECTOR, b"\x00")
    sectors[22] = svd_movie_entries.ljust(SECTOR, b"\x00")
    with open(path, "wb") as f:
        f.write(b"".join(sectors))
    return path


def _tree_record(name, lba, size, is_dir):
    length = 33 + len(name)
    if length % 2:
        length += 1
    record = bytearray(length)
    record[0] = length
    record[2:6] = lba.to_bytes(4, "little")
    record[6:10] = lba.to_bytes(4, "big")
    record[10:14] = size.to_bytes(4, "little")
    record[14:18] = size.to_bytes(4, "big")
    record[18:25] = bytes([126, 1, 1, 0, 0, 0, 0])
    record[25] = 2 if is_dir else 0
    record[28:30] = (1).to_bytes(2, "little")
    record[30:32] = (1).to_bytes(2, "big")
    record[32] = len(name)
    record[33:33 + len(name)] = name
    return bytes(record)


def make_iso_tree(path, label, files):
    """A tiny MODE1/2048 ISO whose Joliet tree holds FILES (relative path -> bytes).

    Enough for the disc reader: one Joliet directory tree, files of any size, names as given.
    Directories must fit in one sector, which the tests' fixtures do.
    """
    root = {}
    for relative, data in files.items():
        parts = [part for part in relative.replace("\\", "/").split("/") if part]
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = data

    directories = []

    def collect(node, prefix):
        directories.append((prefix, node))
        for name, child in sorted(node.items()):
            if isinstance(child, dict):
                collect(child, (prefix + "/" + name).lstrip("/"))

    collect(root, "")

    lba = 20
    directory_lba = {}
    for prefix, _node in directories:
        directory_lba[prefix] = lba
        lba += 1
    file_lba = {}
    for prefix, node in directories:
        for name, child in sorted(node.items()):
            if not isinstance(child, dict):
                file_lba[(prefix, name)] = lba
                lba += max(1, (len(child) + SECTOR - 1) // SECTOR)

    def records(prefix, node):
        parent = prefix.rsplit("/", 1)[0] if "/" in prefix else ""
        out = [
            _tree_record(b"\x00", directory_lba[prefix], SECTOR, True),
            _tree_record(b"\x01", directory_lba[parent], SECTOR, True),
        ]
        for name, child in sorted(node.items()):
            encoded = name.encode("utf-16-be")
            if isinstance(child, dict):
                full = (prefix + "/" + name).lstrip("/")
                out.append(_tree_record(encoded, directory_lba[full], SECTOR, True))
            else:
                out.append(_tree_record(encoded, file_lba[(prefix, name)], len(child), False))
        return b"".join(out)

    def root_record(name):
        return _tree_record(name, directory_lba[""], SECTOR, True)

    pvd = bytearray(_volume(1, label, root_record(b"\x00")))
    svd = bytearray(_volume(2, label, root_record(b"\x00"), joliet=True, escape=b"%/@"))
    terminator = bytearray(SECTOR)
    terminator[0] = 255
    terminator[1:6] = b"CD001"
    terminator[6] = 1
    sectors = [bytes(SECTOR)] * 16 + [bytes(pvd), bytes(svd), bytes(terminator), bytes(SECTOR)]
    for prefix, node in directories:
        entries = records(prefix, node)
        if len(entries) > SECTOR:
            raise ValueError("too many entries in %r for this fixture builder" % prefix)
        sectors.append(entries.ljust(SECTOR, b"\x00"))
    for prefix, node in directories:
        for name, child in sorted(node.items()):
            if not isinstance(child, dict):
                sectors.append(child.ljust(max(1, (len(child) + SECTOR - 1) // SECTOR) * SECTOR,
                                           b"\x00"))
    with open(path, "wb") as f:
        f.write(b"".join(sectors))
    return path


def _raw_from_iso(path, data_offset=16):
    with open(path, "rb") as f:
        iso = f.read()
    raw = bytearray()
    for offset in range(0, len(iso), SECTOR):
        chunk = iso[offset:offset + SECTOR]
        raw += b"\x00" * data_offset
        raw += chunk
        raw += b"\x00" * (2352 - data_offset - len(chunk))
    return bytes(raw)


def make_bin_and_cue(folder, label="FF7DISC1", data=b"RIFF-movie", stem="disc"):
    os.makedirs(folder, exist_ok=True)
    iso = make_iso(os.path.join(folder, "source.iso"), label=label, data=data)
    raw = _raw_from_iso(iso)
    os.unlink(iso)
    bin_path = os.path.join(folder, stem + ".bin")
    with open(bin_path, "wb") as f:
        f.write(raw)
    cue_path = os.path.join(folder, stem + ".cue")
    with open(cue_path, "w", encoding="ascii") as f:
        f.write('FILE "%s" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n'
                % os.path.basename(bin_path))
    return cue_path, bin_path


def make_toc(folder, label="FF7DISC1", data=b"RIFF-movie", mode="MODE1/2352",
             stem="disc", audio_tracks=0, extra_data=False, leading_audio=0):
    """A cdrdao TOC and its raw BIN, with optional audio and a later data track."""
    os.makedirs(folder, exist_ok=True)
    iso = make_iso(os.path.join(folder, "source.iso"), label=label, data=data)
    first = _raw_from_iso(iso, data_offset=24 if mode == "MODE2/2352" else 16)
    os.unlink(iso)
    image = bytearray(b"\x00" * 2352 * leading_audio)
    start = len(image)
    image += first
    tracks = []
    if leading_audio:
        tracks.append(("AUDIO", 0, len(image) - start, "AUDIO"))
        tracks.append((mode, start, len(first), "DATA"))
    else:
        tracks.append((mode, 0, len(first), "DATA"))
        start = 0
    for _ in range(audio_tracks):
        offset = len(image)
        image += b"\x00" * 2352 * 3
        tracks.append(("AUDIO", offset, 2352 * 3, "AUDIO"))
    if extra_data:
        offset = len(image)
        image += first
        tracks.append((mode, offset, len(first), "DATA"))
    bin_path = os.path.join(folder, stem + ".toc.bin")
    with open(bin_path, "wb") as f:
        f.write(image)
    toc_path = os.path.join(folder, stem + ".toc")
    lines = ["CD_ROM", ""]
    for number, (kind, offset, _length, _role) in enumerate(tracks, 1):
        raw_kind = "MODE2_RAW" if kind == "MODE2/2352" else "MODE1_RAW"
        lines += ["// Track %d" % number,
                  "TRACK " + (raw_kind if kind != "AUDIO" else "AUDIO")]
        if kind == "AUDIO":
            lines += ["NO COPY", "NO PRE_EMPHASIS", "TWO_CHANNEL_AUDIO"]
        else:
            lines += ["NO COPY"]
        if offset:
            lines.append('DATAFILE "%s" #%d' % (os.path.basename(bin_path), offset))
        else:
            lines.append('DATAFILE "%s"' % os.path.basename(bin_path))
        lines.append("")
    with open(toc_path, "w", encoding="ascii") as f:
        f.write("\n".join(lines))
    return toc_path, bin_path


def make_mds(folder, label="FF7DISC1", data=b"RIFF-movie", mode="MODE1/2352",
             stem="disc", leading_audio=0, audio_tracks=0):
    """An Alcohol MDS/MDF pair, enough to exercise the track table."""
    os.makedirs(folder, exist_ok=True)
    iso = make_iso(os.path.join(folder, "source.iso"), label=label, data=data)
    first = _raw_from_iso(iso, data_offset=24 if mode == "MODE2/2352" else 16)
    os.unlink(iso)
    image = bytearray(b"\x00" * 2352 * leading_audio)
    start = len(image)
    image += first
    tracks = []
    if leading_audio:
        tracks.append((0xA9, 0, start, "AUDIO"))
        tracks.append((0xEC if mode == "MODE2/2352" else 0xAA, start, len(first), "DATA"))
    else:
        tracks.append((0xEC if mode == "MODE2/2352" else 0xAA, 0, len(first), "DATA"))
    for _ in range(audio_tracks):
        offset = len(image)
        image += b"\x00" * 2352 * 3
        tracks.append((0xA9, offset, 2352 * 3, "AUDIO"))
    mdf_path = os.path.join(folder, stem + ".mdf")
    with open(mdf_path, "wb") as f:
        f.write(image)
    total = len(image) // 2352
    mds = bytearray(0x160 + 0x50 * len(tracks))
    mds[0:16] = b"MEDIA DESCRIPTOR"
    mds[0x10:0x12] = b"\x01\x03"
    mds[0x50:0x54] = (0x58).to_bytes(4, "little")
    session = 0x58
    mds[session + 4:session + 8] = total.to_bytes(4, "little")
    mds[session + 0x0c:session + 0x0e] = (1).to_bytes(2, "little")
    mds[session + 0x0e:session + 0x10] = len(tracks).to_bytes(2, "little")
    for index, (kind, offset, _length, _role) in enumerate(tracks):
        block = 0x160 + index * 0x50
        mds[block] = kind
        mds[block + 2:block + 4] = (0x14).to_bytes(2, "little")
        mds[block + 4:block + 8] = (index + 1).to_bytes(4, "little")
        mds[block + 0x28:block + 0x2c] = offset.to_bytes(4, "little")
    mds_path = os.path.join(folder, stem + ".mds")
    with open(mds_path, "wb") as f:
        f.write(mds)
    return mds_path, mdf_path


class DiscImageTest(unittest.TestCase):
    def test_reads_iso_and_joliet_names(self):
        with tempfile.TemporaryDirectory() as d:
            path = make_iso(os.path.join(d, "disc.iso"), data=b"hello movie")
            with disc.DiscImage(path) as image:
                self.assertEqual(image.volume_label, "FF7DISC1")
                self.assertEqual(image.sector_size, 2048)
                self.assertTrue(image.joliet)
                self.assertEqual([entry["name"] for entry in image.list_dir("ff7")],
                                 ["", "", "movies"])
                self.assertEqual(image.read_file("FF7/MOVIES/BIKE.AVI"), b"hello movie")

    def test_reads_cue_and_raw_2352_bin(self):
        with tempfile.TemporaryDirectory() as d:
            cue, _bin = make_bin_and_cue(os.path.join(d, "disc"), data=b"raw movie")
            with disc.DiscImage(cue) as image:
                self.assertEqual(image.volume_label, "FF7DISC1")
                self.assertEqual(image.sector_size, 2352)
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"raw movie")
            with disc.DiscImage(_bin) as image:
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"raw movie")

    def test_reads_toc_with_audio_and_a_later_data_track(self):
        with tempfile.TemporaryDirectory() as d:
            toc, _bin = make_toc(os.path.join(d, "disc"), data=b"toc movie",
                                 audio_tracks=2, extra_data=True)
            with disc.DiscImage(toc) as image:
                self.assertEqual(image.volume_label, "FF7DISC1")
                self.assertEqual(image.sector_size, 2352)
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"toc movie")

    def test_reads_toc_whose_data_track_follows_audio(self):
        with tempfile.TemporaryDirectory() as d:
            toc, _bin = make_toc(os.path.join(d, "disc"), data=b"later movie",
                                 leading_audio=3)
            with disc.DiscImage(toc) as image:
                self.assertEqual(image.volume_label, "FF7DISC1")
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"later movie")

    def test_reads_mds_mdf_mode1_and_mode2(self):
        with tempfile.TemporaryDirectory() as d:
            mds, _mdf = make_mds(os.path.join(d, "disc"), data=b"mds movie")
            with disc.DiscImage(mds) as image:
                self.assertEqual(image.volume_label, "FF7DISC1")
                self.assertEqual((image.sector_size, image.data_offset), (2352, 16))
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"mds movie")
            mds2, _mdf2 = make_mds(os.path.join(d, "disc2"), data=b"mode 2 movie",
                                   mode="MODE2/2352", stem="other")
            with disc.DiscImage(mds2) as image:
                self.assertEqual((image.sector_size, image.data_offset), (2352, 24))
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"mode 2 movie")
            with disc.DiscImage(_mdf) as image:
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"mds movie")
            with disc.DiscImage(_mdf2) as image:
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"mode 2 movie")

    def test_reads_mds_mdf_whose_data_track_follows_audio(self):
        with tempfile.TemporaryDirectory() as d:
            mds, _mdf = make_mds(os.path.join(d, "disc"), data=b"later mds",
                                 leading_audio=2)
            with disc.DiscImage(mds) as image:
                self.assertEqual(image.read_file("ff7/movies/bike.avi"), b"later mds")

    def test_short_or_bad_image_has_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.bin")
            with open(path, "wb") as f:
                f.write(b"\x00" * 4096)
            with self.assertRaises(disc.DiscError):
                disc.DiscImage(path)


class MovieImageImportTest(unittest.TestCase):
    def test_imports_movies_from_a_cue(self):
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "game")
            os.makedirs(os.path.join(game, "data", "movies"))
            cue, _bin = make_bin_and_cue(os.path.join(d, "disc"), data=b"disc movie")
            copied, missing = movies.import_movies(cue, game)
            self.assertEqual(copied, ["bike.avi"])
            self.assertNotIn("bike.avi", missing)
            with open(os.path.join(game, "data", "movies", "bike.avi"), "rb") as f:
                self.assertEqual(f.read(), b"disc movie")

    def test_a_folder_of_images_skips_the_cue_referenced_bin(self):
        with tempfile.TemporaryDirectory() as d:
            source = os.path.join(d, "images")
            cue, _bin = make_bin_and_cue(source, data=b"disc movie")
            self.assertEqual(movies.image_files(source), [cue])
            game = os.path.join(d, "game")
            os.makedirs(os.path.join(game, "data", "movies"))
            copied, _missing = movies.import_movies(source, game)
            self.assertEqual(copied, ["bike.avi"])

    def test_a_folder_prefers_toc_and_mds_sheets_over_their_data_files(self):
        with tempfile.TemporaryDirectory() as d:
            source = os.path.join(d, "images")
            toc, _bin = make_toc(source, data=b"toc movie", stem="one")
            mds, _mdf = make_mds(source, data=b"mds movie", stem="two")
            self.assertEqual(movies.image_files(source), [toc, mds])
            game = os.path.join(d, "game")
            os.makedirs(os.path.join(game, "data", "movies"))
            copied, _missing = movies.import_movies(toc, game)
            self.assertEqual(copied, ["bike.avi"])

    def test_non_ff7_disc_is_refused_when_picked_directly(self):
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "game")
            os.makedirs(os.path.join(game, "data", "movies"))
            path = make_iso(os.path.join(d, "other.iso"), label="OTHERDISC")
            with self.assertRaises(movies.MovieError):
                movies.import_movies(path, game)


if __name__ == "__main__":
    unittest.main()
