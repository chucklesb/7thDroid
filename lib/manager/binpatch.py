"""A small binary diff for turning a game's original executable into its patched one.

7thDroid ships these diffs instead of Square Enix's patched files: a diff holds only what changed
between two builds, and applying it needs the user's own original file. A patch records the SHA-1 of
the file it applies to and of the file it makes, and `apply` refuses on either mismatch.

Format (little-endian):

    magic "7DBINDF1"
    u32 old size, 20 bytes old SHA-1, u32 new size, 20 bytes new SHA-1
    three blocks (control, delta, literals), each a u32 length and an LZMA stream

The control block is a list of `(literal length, old offset, add length)` records. Each one says:
write that many literal bytes, then take `add length` bytes from the old file at `old offset` and XOR
them with the next bytes of the delta block. Unchanged bytes XOR to zero, and code that moved with
small changes (call targets) is mostly zeros, so the delta compresses well.

    python3 lib/manager/binpatch.py make OLD NEW PATCH
    python3 lib/manager/binpatch.py apply OLD PATCH OUT
"""

import argparse
import hashlib
import lzma
import struct
import sys

MAGIC = b"7DBINDF1"
HEADER = struct.Struct("<8sI20sI20s")
RECORD = struct.Struct("<III")
WINDOW = 32           # bytes that must match exactly to start a copy
INDEX_STEP = 4        # old-file positions indexed; a match of WINDOW + 3 bytes is always found
GIVE_UP = 96          # stop extending a copy after this many bytes without improvement


class PatchError(Exception):
    pass


def _sha1(data):
    return hashlib.sha1(data).digest()


def _pack_block(data):
    packed = lzma.compress(bytes(data), format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME)
    return struct.pack("<I", len(packed)) + packed


def make(old, new):
    """The patch that turns OLD into NEW (both bytes)."""
    index = {}
    for position in range(0, len(old) - WINDOW + 1, INDEX_STEP):
        index.setdefault(old[position:position + WINDOW], []).append(position)
    control = bytearray()
    delta = bytearray()
    literals = bytearray()
    position = 0
    shift = 0
    size = len(new)
    while position < size:
        anchor = None
        scan = position
        while scan + WINDOW <= size:
            found = index.get(new[scan:scan + WINDOW])
            if found:
                # the candidate nearest to where the previous copy came from
                anchor = (scan, min(found, key=lambda item: abs(scan - item - shift)))
                break
            scan += 1
        if anchor is None:
            break
        new_at, old_at = anchor
        while new_at > position and old_at > 0 and new[new_at - 1] == old[old_at - 1]:
            new_at -= 1
            old_at -= 1
        matches = best_score = best_length = length = 0
        limit = min(size - new_at, len(old) - old_at)
        while length < limit:
            if new[new_at + length] == old[old_at + length]:
                matches += 1
            length += 1
            score = 2 * matches - length
            if score > best_score:
                best_score = score
                best_length = length
            elif length - best_length > GIVE_UP:
                break
        literal = new[position:new_at]
        literals += literal
        chunk_old = old[old_at:old_at + best_length]
        chunk_new = new[new_at:new_at + best_length]
        mixed = int.from_bytes(chunk_old, "little") ^ int.from_bytes(chunk_new, "little")
        delta += mixed.to_bytes(best_length, "little")
        control += RECORD.pack(len(literal), old_at, best_length)
        position = new_at + best_length
        shift = new_at - old_at
    literals += new[position:]  # whatever follows the last record is all literal
    header = HEADER.pack(MAGIC, len(old), _sha1(old), len(new), _sha1(new))
    return header + _pack_block(control) + _pack_block(delta) + _pack_block(literals)


def _unpack_block(data, offset):
    if offset + 4 > len(data):
        raise PatchError("the patch is cut short")
    (length,) = struct.unpack_from("<I", data, offset)
    offset += 4
    if offset + length > len(data):
        raise PatchError("the patch is cut short")
    try:
        return lzma.decompress(data[offset:offset + length]), offset + length
    except lzma.LZMAError as e:
        raise PatchError("the patch is damaged: %s" % e) from e


def expected_hashes(patch):
    """(old SHA-1, new SHA-1) as hex, from the patch's header."""
    if len(patch) < HEADER.size:
        raise PatchError("not a patch file")
    magic, _, old_sha, _, new_sha = HEADER.unpack_from(patch, 0)
    if magic != MAGIC:
        raise PatchError("not a patch file")
    return old_sha.hex(), new_sha.hex()


def apply(old, patch):
    """The patched file. Raises PatchError unless OLD is the file the patch was made from, and
    unless the result is the file it was made to give."""
    old_sha, new_sha = expected_hashes(patch)
    _, old_size, _, new_size, _ = HEADER.unpack_from(patch, 0)
    if len(old) != old_size or _sha1(old).hex() != old_sha:
        raise PatchError("this is not the original file the patch was made for")
    control, offset = _unpack_block(patch, HEADER.size)
    delta, offset = _unpack_block(patch, offset)
    literals, offset = _unpack_block(patch, offset)
    out = bytearray()
    delta_at = literal_at = 0
    if len(control) % RECORD.size:
        raise PatchError("the patch is damaged")
    for literal_length, old_at, add_length in RECORD.iter_unpack(control):
        out += literals[literal_at:literal_at + literal_length]
        literal_at += literal_length
        if add_length:
            chunk_old = old[old_at:old_at + add_length]
            chunk_delta = delta[delta_at:delta_at + add_length]
            if len(chunk_old) != add_length or len(chunk_delta) != add_length:
                raise PatchError("the patch is damaged")
            delta_at += add_length
            mixed = int.from_bytes(chunk_old, "little") ^ int.from_bytes(chunk_delta, "little")
            out += mixed.to_bytes(add_length, "little")
    out += literals[literal_at:]
    if len(out) != new_size or _sha1(out).hex() != new_sha:
        raise PatchError("the patched file does not match what the patch should make")
    return bytes(out)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="binpatch.py")
    sub = parser.add_subparsers(dest="command", required=True)
    make_parser = sub.add_parser("make")
    make_parser.add_argument("old")
    make_parser.add_argument("new")
    make_parser.add_argument("patch")
    apply_parser = sub.add_parser("apply")
    apply_parser.add_argument("old")
    apply_parser.add_argument("patch")
    apply_parser.add_argument("out")
    args = parser.parse_args(argv)
    try:
        if args.command == "make":
            with open(args.old, "rb") as f:
                old = f.read()
            with open(args.new, "rb") as f:
                new = f.read()
            patch = make(old, new)
            # a patch is only worth keeping if it reproduces the file
            if apply(old, patch) != new:
                raise PatchError("the patch does not reproduce the new file")
            with open(args.patch, "wb") as f:
                f.write(patch)
            print("%s: %d bytes" % (args.patch, len(patch)))
        else:
            with open(args.old, "rb") as f:
                old = f.read()
            with open(args.patch, "rb") as f:
                patch = f.read()
            with open(args.out, "wb") as f:
                f.write(apply(old, patch))
    except (OSError, PatchError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
