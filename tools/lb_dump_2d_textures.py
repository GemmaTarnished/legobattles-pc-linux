#!/usr/bin/env python3
"""Export extracted Nitro 2D character graphics and palettes as PNGs.

The PNGs retain the original palette indices. Where a same-named NCLR exists,
its first palette bank is used for the preview; otherwise a grayscale palette
is used. Palette association and transparency can vary at runtime, so these
are source sheets, not claims about the exact image displayed by the game.
"""
import argparse
import csv
from pathlib import Path
import struct
import zlib

import lb_comp
import lb_nitro
import lb_sprites


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data +
            struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))


def write_indexed(path, width, height, pixels, palette):
    colors = list(palette[:256])
    colors.extend([(0, 0, 0)] * (256 - len(colors)))
    rows = b"".join(b"\0" + bytes(pixels[y * width:(y + 1) * width])
                    for y in range(height))
    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)) +
           chunk(b"PLTE", bytes(c for color in colors for c in color)) +
           chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as f:
            f.write(png)
        return True
    except FileExistsError:
        return False


def write_rgba(path, width, height, rgba):
    rows = b"".join(b"\0" + bytes(rgba[y * width * 4:(y + 1) * width * 4])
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", default="out/eur", help="ROM extraction directory containing nitrofs/")
    parser.add_argument("--dest", default="texture-dumps/2d", help="output directory")
    parser.add_argument("--sprite-previews", action="store_true",
                        help="also create color previews using Sprites/KingFaction.NCLR bank 0")
    args = parser.parse_args()
    root = Path(args.extract) / "nitrofs"
    dest = Path(args.dest)
    if not root.is_dir():
        parser.error(f"{root} not found; extract your ROM with tools/nds_extract.py first")
    files = sorted(p for p in root.rglob("*") if p.is_file())
    pals = {str(p.with_suffix("")).casefold(): p for p in files if p.suffix.lower() == ".nclr"}
    preview_bank = None
    if args.sprite_previews:
        shared = pals.get(str(root / "Sprites" / "KingFaction").casefold())
        if not shared:
            parser.error("Sprites/KingFaction.NCLR not found in the extracted ROM")
        banks = lb_sprites.read_palettes(str(shared))
        if not banks or len(banks[0]) < 16:
            parser.error("Sprites/KingFaction.NCLR has no complete 16-color bank")
        preview_bank = banks[0]
    rows, written, existing, failed = [], 0, 0, 0
    for source in files:
        ext = source.suffix.lower()
        if ext not in (".ncgr", ".ncbr", ".nclr", ".nftr"):
            continue
        rel = source.relative_to(root)
        output = dest / (str(rel) + ".png")
        try:
            if ext == ".nftr":
                data = lb_sprites.load(str(source))
                _, _, sections, _ = lb_nitro.parse(data)
                info = lb_nitro.nftr(data, sections)
                cw, ch, bpp, cell, n = (info[k] for k in
                    ("cell_w", "cell_h", "bpp", "cell_bytes", "glyphs"))
                if not info["cell_size_ok"] or not info["cells_fit"] or bpp not in (1, 2, 4, 8):
                    raise ValueError("unsupported or truncated font glyph data")
                glyph = next(o for magic, o, _ in sections if magic == "PLGC") + 16
                cols = min(32, n)
                w, h = cols * cw, ((n + cols - 1) // cols) * ch
                pixels = bytearray(w * h)
                for g in range(n):
                    raw = data[glyph + g * cell:glyph + (g + 1) * cell]
                    for i in range(cw * ch):
                        bit = i * bpp
                        v = (raw[bit // 8] >> (8 - bpp - bit % 8)) & ((1 << bpp) - 1)
                        x, y = (g % cols) * cw + i % cw, (g // cols) * ch + i // cw
                        pixels[y * w + x] = v
                count = 1 << bpp
                palette = [(i * 255 // (count - 1),) * 3 for i in range(count)]
                if write_indexed(output, w, h, pixels, palette): written += 1
                else: existing += 1
                rows.append((str(rel), str(output.relative_to(dest)), f"font {bpp}bpp", "", ""))
            elif ext == ".nclr":
                banks = lb_sprites.read_palettes(str(source))
                colors = [c for bank in banks for c in bank]
                if not colors:
                    raise ValueError("no palette colors")
                # Each indexed PNG has at most 256 entries. Split large banks
                # into pages instead of silently dropping any colors.
                for start in range(0, len(colors), 256):
                    page = colors[start:start + 256]
                    h = (len(page) + 15) // 16
                    px = bytes(range(len(page))) + bytes(16 * h - len(page))
                    page_out = output if len(colors) <= 256 else output.with_name(output.name + f".p{start // 256}.png")
                    if write_indexed(page_out, 16, h, px, page): written += 1
                    else: existing += 1
                rows.append((str(rel), str(output.relative_to(dest)), "palette", "", ""))
            else:
                graphic = lb_sprites.read_graphic(str(source))
                if not graphic:
                    raise ValueError("no character graphics section")
                w, h, pixels, bpp, linear = graphic
                palette_path = pals.get(str(source.with_suffix("")).casefold())
                palette = []
                if palette_path:
                    banks = lb_sprites.read_palettes(str(palette_path))
                    if banks:
                        palette = banks[0]
                if not palette:
                    count = 16 if bpp == 4 else 256
                    palette = [(i * 255 // (count - 1),) * 3 for i in range(count)]
                if write_indexed(output, w, h, pixels, palette): written += 1
                else: existing += 1
                # Unit sprites share this palette, with team colors changed
                # by the game at runtime. Keep previews separate: other NCBR
                # graphics in this folder may use a different palette.
                if (preview_bank is not None and rel.parent.as_posix().casefold() == "sprites"
                        and ext == ".ncbr" and bpp == 4):
                    preview = dest / "sprite-previews" / (source.name + ".png")
                    rgba = lb_sprites.colourise(w, h, pixels, preview_bank)
                    if write_rgba(preview, w, h, rgba): written += 1
                    else: existing += 1
                rows.append((str(rel), str(output.relative_to(dest)), f"{bpp}bpp {'linear' if linear else 'tiled'}",
                             str(palette_path.relative_to(root)) if palette_path else "", ""))
        except (OSError, ValueError, IndexError, StopIteration, struct.error, lb_comp.CompError) as exc:
            failed += 1
            rows.append((str(rel), "", "error", "", str(exc)))
            print(f"FAILED: {rel}: {exc}")
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "index.tsv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(("source", "png", "format", "preview_palette", "error"))
        writer.writerows(rows)
    print(f"2D export: {written} new PNGs, {existing} already present, {failed} failures; {dest / 'index.tsv'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
