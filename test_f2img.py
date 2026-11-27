#!/usr/bin/env python3
"""Round-trip self-check for f2img.py. Run: python3 test_f2img.py"""
import filecmp
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

SCRIPT = Path(__file__).resolve().parent / "f2img.py"
tmp = Path(tempfile.mkdtemp())
GPG = shutil.which("gpg")

# fake gpg on PATH that takes the passphrase from env instead of prompting
bindir = tmp / "bin"
bindir.mkdir()
(bindir / "gpg").write_text(f'#!/bin/sh\nexec {GPG} --batch --pinentry-mode loopback --no-symkey-cache '
                            f'--passphrase "$PASS" "$@"\n')
(bindir / "gpg").chmod(0o755)
(tmp / "gnupg").mkdir(mode=0o700)
ENV = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "GNUPGHOME": str(tmp / "gnupg"), "PASS": "right"}


def run(*args, ok=True, **env):
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=tmp,
                       env={**ENV, **env}, capture_output=True, text=True)
    assert (r.returncode == 0) == ok, f"{args}: rc={r.returncode}\n{r.stderr}"
    return r.stderr


def same_tree(a, b):
    c = filecmp.dircmp(a, b)
    assert not (c.left_only or c.right_only or c.diff_files or c.funny_files), c.report()
    for sub in c.common_dirs:
        same_tree(a / sub, b / sub)


# input: one loose file + a nested folder, mixed compressible / random data
(tmp / "data" / "sub").mkdir(parents=True)
(tmp / "data" / "notes.txt").write_text("hello\n" * 5000)
(tmp / "data" / "sub" / "blob.bin").write_bytes(os.urandom(300_000))
(tmp / "loose.bin").write_bytes(os.urandom(50_000))

for flags in ([], ["--no-encrypt"], ["--no-compress", "--no-encrypt"]):
    tag = "-".join(flags) or "all"
    imgs, out = tmp / f"img{tag}", tmp / f"out{tag}"
    run("data", "loose.bin", "--size", "128", "-o", imgs, *flags)
    files = list(imgs.iterdir())
    assert len(files) > 3, "expected several images"
    for f in files:  # random names, so decode has to go by the headers
        f.rename(imgs / f"x{random.random()}.png")
    run(imgs, "-o", out)  # auto-detected as decode
    same_tree(tmp / "data", out / "data")
    assert filecmp.cmp(tmp / "loose.bin", out / "loose.bin", shallow=False)

imgs = tmp / "imgall"
run(imgs, "-o", tmp / "wrongpass", ok=False, PASS="wrong")

victim = sorted(imgs.iterdir())[0]
victim.rename(tmp / "held")
assert "missing" in run(imgs, "-o", tmp / "o1", ok=False)
(tmp / "held").rename(victim)

im = Image.open(victim).convert("RGB")
x, y = im.width - 1, 1  # a payload pixel, past the header
im.putpixel((x, y), tuple(255 - v for v in im.getpixel((x, y))))
im.save(victim)
assert "corrupted" in run(imgs, "-o", tmp / "o2", ok=False)
assert not (tmp / "o2").exists(), "corruption must be caught before any output is written"

shutil.rmtree(tmp)
print("all f2img checks passed")
