#!/usr/bin/env python3
"""Generate the inputs of the loader's host tests into a folder.

    python3 gen_fixtures.py OUTDIR

The archives are written here, in Python, so the C++ reader is checked against an independent
writer; the profile comes from 7thDroid's own profile writer so the C++ parser is checked against
the real thing. Everything is deterministic.
"""

import hashlib
import lzma
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "lib"))
sys.path.insert(0, os.path.join(REPO, "tests"))

N, F, THRESHOLD = 4096, 18, 2


def lzs_encode(data):
    """A greedy encoder for the LZSS variant of AppWrapper/Lzs.cs (matches 3..18 bytes)."""
    ring = bytearray(N)
    r = N - F
    out = bytearray()
    i = 0
    flags = 0
    mask = 1
    group = bytearray()
    first = True

    def flush():
        nonlocal flags, mask, group
        out.append(flags)
        out.extend(group)
        flags = 0
        mask = 1
        group = bytearray()

    while i < len(data):
        best_len, best_pos = 0, 0
        if len(data) - i >= 3:
            limit = min(F, len(data) - i)
            for p in range(N):
                if (p - r) % N < limit or (r - p) % N < limit:
                    continue
                k = 0
                while k < limit and ring[(p + k) % N] == data[i + k]:
                    k += 1
                if k > best_len:
                    best_len, best_pos = k, p
                    if k == limit:
                        break
        if best_len >= 3:
            group.append(best_pos & 0xFF)
            group.append(((best_pos >> 4) & 0xF0) | (best_len - 3))
            for k in range(best_len):
                ring[r] = data[i + k]
                r = (r + 1) % N
            i += best_len
        else:
            flags |= mask
            group.append(data[i])
            ring[r] = data[i]
            r = (r + 1) % N
            i += 1
        mask <<= 1
        if mask == 0x100:
            flush()
    if mask != 1:
        flush()
    return bytes(out)


def lzma_pack(data, dict_size=1 << 16, tight=False):
    """tight: drop the trailing bytes the decoder never needs, as 7th Heaven's packer leaves
    none; then the decoder has read all of the input before it writes the last symbol."""
    filters = [{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": 3, "lp": 0, "pb": 2,
                "preset": 5}]
    body = lzma.compress(data, format=lzma.FORMAT_RAW, filters=filters)
    if tight:
        def decodes(length):
            decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
            return decoder.decompress(body[:length], max_length=len(data)) == data
        while body and decodes(len(body) - 1):
            body = body[:-1]
    props = bytes([(2 * 5 + 0) * 9 + 3]) + struct.pack("<I", dict_size)
    return struct.pack("<II", len(data), len(props)) + props + body


def build_iro(entries, version=0x10002, flags=0, forward=False, bad_flags=False):
    """entries: [(name, kind, data)] with kind 'stored', 'lzs', 'lzma' or 'lzma-tight'."""
    body = bytearray()
    records = []
    position = 16
    for name, kind, data in entries:
        if kind == "lzs" and len(data) > 20000:
            kind = "stored"  # the test encoder is slow; keep LZS entries small
        if kind in ("lzma", "lzma-tight"):
            packed, bits = lzma_pack(data, tight=kind == "lzma-tight"), 2
        elif kind == "lzs":
            packed, bits = lzs_encode(data), 1
        else:
            packed, bits = data, 0
        if bad_flags and name == entries[-1][0]:
            bits |= 0x10000
        records.append((name, bits, position + len(body), len(packed)))
        body += packed
    directory = bytearray(struct.pack("<i", len(records)))
    for name, bits, offset, length in records:
        encoded = name.encode("utf-16-le")
        if version >= 0x10001:
            directory += struct.pack("<HH", 4 + len(encoded) + 4 + 8 + 4, len(encoded))
            directory += encoded + struct.pack("<iqi", bits, offset, length)
        else:
            directory += struct.pack("<HH", 4 + len(encoded) + 4 + 4 + 4, len(encoded))
            directory += encoded + struct.pack("<iii", bits, offset, length)
    dir_at = 16 + len(body)
    out = bytearray(struct.pack("<iiii", 0x534F5249, version, flags, dir_at))
    if forward:
        # the header points at a forwarder, which points at the real directory
        forward_at = dir_at
        real_at = dir_at + 12
        out = bytearray(struct.pack("<iiii", 0x534F5249, version, flags, forward_at))
        out += body + struct.pack("<iq", -1, real_at) + directory
    else:
        out += body + directory
    return bytes(out)


def sample_files():
    rng = random.Random(7)
    text = (b"FINAL FANTASY VII mod texture data. " * 200)
    noise = bytes(rng.randrange(256) for _ in range(3000))
    mixed = b"".join((b"abcabcabc" * 5 + bytes([rng.randrange(256)] * 3)) for _ in range(300))
    big = b"".join(struct.pack("<I", (i * 2654435761) & 0xFFFFFFFF) + b"0123456789abcdef" * 4
                   for i in range(5000))  # 340 KB: more than the test dictionary
    return {
        "readme.txt": b"hello\n",
        "empty.bin": b"",
        "text.tex": text,
        "noise.bin": noise,
        "mixed.dat": mixed,
        "big.lgp": big,
        "Sub\\Dir\\Name.DDS": b"DDS " + noise[:500],
        "ünï\\ç.png": b"png" + text[:300],
    }


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def main(out):
    files = sample_files()
    expected = os.path.join(out, "iro", "expected")
    manifest = []

    def add_archive(file_name, kinds, **options):
        entries = []
        for index, (name, data) in enumerate(files.items()):
            entries.append((name, kinds[index % len(kinds)], data))
        write(os.path.join(out, "iro", file_name), build_iro(entries, **options))
        for name, kind, data in entries:
            key = hashlib.sha256((file_name + name).encode()).hexdigest()[:16]
            write(os.path.join(expected, key), data)
            manifest.append("%s\t%s\t%s\t%s" % (file_name, name, key, kind))

    add_archive("stored.iro", ["stored"])
    add_archive("lzma.iro", ["lzma"])
    add_archive("lzs.iro", ["lzs"])
    add_archive("mixed.iro", ["stored", "lzma", "lzs"])
    add_archive("v1.iro", ["stored", "lzma"], version=0x10000)
    add_archive("v1b.iro", ["stored", "lzma"], version=0x10001)
    add_archive("forward.iro", ["stored", "lzma"], forward=True)
    write(os.path.join(out, "iro", "manifest.txt"), ("\n".join(manifest) + "\n").encode())

    # Damaged archives
    good = build_iro([("a.txt", "stored", b"abc"), ("b.txt", "stored", b"def")])
    write(os.path.join(out, "iro", "bad-signature.iro"), b"XXXX" + good[4:])
    write(os.path.join(out, "iro", "bad-version.iro"),
          good[:4] + struct.pack("<i", 0x10003) + good[8:])
    write(os.path.join(out, "iro", "truncated.iro"), good[:len(good) - 10])
    write(os.path.join(out, "iro", "short.iro"), good[:10])
    write(os.path.join(out, "iro", "rude-flags.iro"),
          build_iro([("a.txt", "stored", b"abc"), ("b.txt", "stored", b"def")], bad_flags=True))
    # an LZMA entry whose stream is cut short, and one that points beyond the file
    cut = bytearray(build_iro([("x.bin", "lzma", files["big.lgp"])]))
    cut_dir = struct.unpack_from("<i", cut, 12)[0]
    # shrink the stored length by half so the stream ends early
    name_len = len("x.bin") * 2
    length_at = cut_dir + 4 + 4 + name_len + 4 + 8
    struct.pack_into("<i", cut, length_at, struct.unpack_from("<i", cut, length_at)[0] // 2)
    write(os.path.join(out, "iro", "short-lzma.iro"), bytes(cut))
    # An LZMA entry one window and 148 bytes long (a 1024x1024 BC7 DDS is 1 MiB + 148 with a
    # 1 MiB dictionary), whose last match starts before the window's end. The decoder holds
    # the rest of that match after all the input is read, and writes it after the window wraps.
    rng = random.Random(7)
    window = 1 << 16
    noise = bytes(rng.randrange(256) for _ in range(window))
    ring_end = noise[:window - 52] + noise[1000:1000 + 52 + 148]
    write(os.path.join(out, "iro", "ring-end.iro"),
          build_iro([("ring-end.bin", "lzma-tight", ring_end)]))
    write(os.path.join(out, "iro", "ring-end.bin"), ring_end)
    beyond = bytearray(build_iro([("y.bin", "stored", b"0123456789")]))
    beyond_dir = struct.unpack_from("<i", beyond, 12)[0]
    struct.pack_into("<i", beyond, beyond_dir + 4 + 4 + len("y.bin") * 2 + 4 + 8, 5000)
    write(os.path.join(out, "iro", "beyond.iro"), bytes(beyond))

    # The real profile writer, for the parser
    from runtime_fixtures import golden_profile  # noqa: E402
    from manager import loader_profile  # noqa: E402
    write(os.path.join(out, "golden.profile"), loader_profile.dumps(golden_profile()).encode())


if __name__ == "__main__":
    main(sys.argv[1])
