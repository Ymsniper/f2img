#!/usr/bin/env python3
"""f2img: pack any files/folders into PNG images, and unpack them back.

  f2img.py FILE_OR_DIR...      -> encode: tar -> zstd -> gpg -> PNGs
  f2img.py IMAGES_DIR          -> decode (auto-detected): PNGs -> gpg -> zstd -> tar

Every image carries its own header (set id, index, phases, payload sha256), so
filenames and order don't matter and a damaged image is caught before anything is written.
"""
import argparse
import hashlib
import os
import struct
import subprocess
import sys
from pathlib import Path

from PIL import Image

MAGIC = b"F2IMG\x00v1"
HDR = struct.Struct(">8s8sIBI32s")  # magic, set id, index, flags, payload len, payload sha256
LAST, ZSTD, GPG = 1, 2, 4


def pipeline(cmds, stdin=None, stdout=subprocess.PIPE):
    procs = []
    for i, cmd in enumerate(cmds):
        p = subprocess.Popen(cmd, stdin=procs[-1].stdout if procs else stdin,
                             stdout=stdout if i == len(cmds) - 1 else subprocess.PIPE)
        if procs:
            procs[-1].stdout.close()  # so SIGPIPE reaches upstream if a stage dies
        procs.append(p)
    return procs


def finish(procs):
    bad = [p.args[0] for p in procs if p.wait() != 0]
    if bad:
        sys.exit(f"\nerror: {', '.join(bad)} failed, output is incomplete")


def fresh_dir(path):
    if path.exists() and any(path.iterdir()):
        sys.exit(f"error: {path} already exists and is not empty")
    path.mkdir(parents=True, exist_ok=True)


def read_image(path):
    """Return (set_id, index, flags, payload) for one of our images, None for anything else.
    Exits if the image is ours but its payload fails the checksum."""
    try:
        raw = Image.open(path).convert("RGB").tobytes()
    except Exception:
        return None
    if len(raw) < HDR.size or not raw.startswith(MAGIC):
        return None
    _, sid, idx, flags, length, digest = HDR.unpack_from(raw)
    data = raw[HDR.size:HDR.size + length]
    if len(data) != length or hashlib.sha256(data).digest() != digest:
        sys.exit(f"\nerror: {path.name} (index {idx}) is corrupted, its pixels were changed")
    return sid, idx, flags, data


def encode(inputs, out, size, compress, encrypt):
    for p in inputs:
        if p.is_dir() and out.resolve().is_relative_to(p.resolve()):
            sys.exit(f"error: output {out} is inside input {p}, pick another --out")
    fresh_dir(out)
    tar = ["tar", "-cf", "-"]
    for p in inputs:
        p = p.resolve()
        tar += ["-C", str(p.parent), p.name]  # -C keeps absolute paths out of the archive
    cmds = [tar]
    if compress:
        cmds.append(["zstd", "-q", "-T0", "-c"])
    if encrypt:
        cmds.append(["gpg", "-q", "-c", "--cipher-algo", "AES256", "--compress-algo", "none"])
    procs = pipeline(cmds)
    stream = procs[-1].stdout

    set_id, row = os.urandom(8), size * 3
    cap = size * size * 3 - HDR.size
    phases = (ZSTD if compress else 0) | (GPG if encrypt else 0)
    i, cur = 0, stream.read(cap)
    while cur:
        nxt = stream.read(cap)  # look ahead to know if cur is the last chunk
        flags = phases | (0 if nxt else LAST)
        buf = HDR.pack(MAGIC, set_id, i, flags, len(cur), hashlib.sha256(cur).digest()) + cur
        rows = -(-len(buf) // row)  # last image is only as tall as it needs to be
        buf += bytes(rows * row - len(buf))
        Image.frombytes("RGB", (size, rows), buf).save(out / f"{i:05d}.png", compress_level=0)
        i, cur = i + 1, nxt
        print(f"\r{i} images", end="", file=sys.stderr, flush=True)
    finish(procs)
    print(f"\ndone: {i} images in {out}", file=sys.stderr)


def decode(folder, out):
    # read all headers up front so renamed or shuffled files still decode in order
    found = {}
    for p in sorted(folder.iterdir()):
        img = read_image(p) if p.is_file() else None
        if img:
            found.setdefault((img[0], img[1]), (p, img[2]))
            print(f"\rchecked {len(found)} images", end="", file=sys.stderr, flush=True)
    sets = {sid for sid, _ in found}
    if len(sets) != 1:
        sys.exit(f"\nerror: found {len(sets)} image sets in {folder}, expected exactly 1")
    sid, n = sets.pop(), len(found)
    indices = {i for _, i in found}
    last = found.get((sid, n - 1))
    if indices != set(range(n)) or not (last and last[1] & LAST):
        sys.exit(f"\nerror: images missing, first missing index: {min(set(range(n + 1)) - indices)}")
    flags = found[(sid, 0)][1]

    fresh_dir(out)
    cmds = []
    if flags & GPG:
        cmds.append(["gpg", "-q", "-d"])
    if flags & ZSTD:
        cmds.append(["zstd", "-q", "-d", "-c"])
    cmds.append(["tar", "-xf", "-", "-C", str(out)])
    procs = pipeline(cmds, stdin=subprocess.PIPE, stdout=None)
    sink = procs[0].stdin
    try:
        for i in range(n):
            sink.write(read_image(found[(sid, i)][0])[3])
            print(f"\rdecoded {i + 1}/{n} images", end="", file=sys.stderr, flush=True)
        sink.close()
    except BrokenPipeError:
        pass  # a stage died (e.g. wrong passphrase); finish() names it
    finish(procs)
    print(f"\ndone: restored into {out}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path, help="files/folders to encode, or one images folder to decode")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("-e", "--encode", action="store_true", help="force encode (e.g. to pack a folder of your own PNGs)")
    mode.add_argument("-d", "--decode", action="store_true", help="force decode")
    ap.add_argument("-o", "--out", type=Path, help="output folder (default: <name>.images or <name>.restored)")
    ap.add_argument("--no-compress", action="store_true", help="skip the zstd phase")
    ap.add_argument("--no-encrypt", action="store_true", help="skip the gpg phase")
    ap.add_argument("--size", type=int, default=1824, help="image width/height in px (default 1824, ~10 MB per image)")
    a = ap.parse_args()

    for p in a.paths:
        if not p.exists():
            sys.exit(f"error: {p} does not exist")
    if a.size * a.size * 3 <= HDR.size:
        sys.exit("error: --size too small")

    first = a.paths[0]
    if not (a.encode or a.decode):
        pngs = sorted(p for p in first.iterdir() if p.suffix.lower() == ".png") if first.is_dir() else []
        a.decode = len(a.paths) == 1 and bool(pngs) and read_image(pngs[0]) is not None
    name = first.resolve().name
    if a.decode:
        if len(a.paths) != 1 or not first.is_dir():
            sys.exit("error: decode takes exactly one images folder")
        decode(first, a.out or Path(f"{name}.restored"))
    else:
        encode(a.paths, a.out or Path(f"{name}.images"), a.size, not a.no_compress, not a.no_encrypt)


if __name__ == "__main__":
    main()
