#!/usr/bin/env python3
"""Export material-bound NSBMD model textures from an extracted ROM.

The existing model parser covers the first model in each file. It exports
material textures with palette banks 0-8; the live renderer dump is still
needed for dynamically generated textures and assets seen during play.
"""
import argparse
import csv
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

import lb_comp
import lb_sprites


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data +
            struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))


def save_png(path, width, height, rgba):
    rows = b"".join(b"\0" + rgba[y * width * 4:(y + 1) * width * 4]
                    for y in range(height))
    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as f:
            f.write(png)
        return True
    except FileExistsError:
        return False


def decode(stream):
    if len(stream) < 8 or stream[:4] != b"LBTX":
        raise ValueError("invalid model helper output")
    count, = struct.unpack_from("<I", stream, 4)
    if count > 1024:
        raise ValueError("too many model textures")
    pos = 8
    for _ in range(count):
        if pos + 8 > len(stream):
            raise ValueError("truncated texture header")
        w, h = struct.unpack_from("<II", stream, pos)
        pos += 8
        n = w * h * 4
        if not w or not h or w > 1024 or h > 1024 or pos + n > len(stream):
            raise ValueError("invalid texture dimensions")
        yield w, h, stream[pos:pos+n]
        pos += n
    if pos != len(stream):
        raise ValueError("unexpected model helper data")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", default="out/eur", help="ROM extraction directory containing nitrofs/")
    parser.add_argument("--dest", default="texture-dumps/models", help="output directory")
    parser.add_argument("--helper", default="port/runner/build-linux/lb_model_textures",
                        help="path to the lb_model_textures helper built by port/runner/build.sh")
    args = parser.parse_args()
    root, dest, helper = Path(args.extract) / "nitrofs", Path(args.dest), Path(args.helper).resolve()
    if not root.is_dir():
        parser.error(f"{root} not found; extract your ROM with tools/nds_extract.py first")
    if not helper.is_file():
        parser.error(f"model helper not found: {helper}; build it or pass --helper")
    rows, written, existing, failed = [], 0, 0, 0
    with tempfile.TemporaryDirectory(prefix="lb-model-textures-") as temp:
        raw = Path(temp) / "model.nsbmd"
        for source in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".nsbmd"):
            rel = source.relative_to(root)
            try:
                raw.write_bytes(lb_sprites.load(str(source)))
                for bank in range(9):
                    result = subprocess.run([str(helper), str(raw), str(bank)], capture_output=True, check=True)
                    for i, (w, h, rgba) in enumerate(decode(result.stdout)):
                        output = dest / str(rel) / f"bank{bank}-material{i:02d}.png"
                        if save_png(output, w, h, rgba): written += 1
                        else: existing += 1
                        rows.append((str(rel), bank, i, w, h, str(output.relative_to(dest)), ""))
            except (OSError, ValueError, struct.error, lb_comp.CompError, subprocess.CalledProcessError) as exc:
                failed += 1
                rows.append((str(rel), "", "", "", "", "", str(exc)))
                print(f"FAILED: {rel}: {exc}")
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "index.tsv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(("source", "bank", "material", "width", "height", "png", "error"))
        writer.writerows(rows)
    print(f"Model export: {written} new PNGs, {existing} already present, {failed} failures; {dest / 'index.tsv'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
