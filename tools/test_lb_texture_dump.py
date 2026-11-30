import struct
import tempfile
import unittest
from pathlib import Path
import zlib

import lb_dump_2d_textures as sheets
import lb_dump_model_textures as models


def png_chunks(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    result, offset = {}, 8
    while offset < len(data):
        size, = struct.unpack_from(">I", data, offset)
        kind = data[offset + 4:offset + 8]
        body = data[offset + 8:offset + 8 + size]
        crc, = struct.unpack_from(">I", data, offset + 8 + size)
        assert crc == zlib.crc32(kind + body) & 0xffffffff
        result[kind] = body
        offset += 12 + size
    return result


class TextureDumpTest(unittest.TestCase):
    def test_indexed_pixels_and_existing_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sheet.png"
            self.assertTrue(sheets.write_indexed(path, 2, 2, bytes([0, 1, 1, 0]),
                                                 [(10, 20, 30), (40, 50, 60)]))
            before = path.read_bytes()
            chunks = png_chunks(before)
            self.assertEqual(chunks[b"PLTE"][:6], bytes([10, 20, 30, 40, 50, 60]))
            self.assertEqual(zlib.decompress(chunks[b"IDAT"]), bytes([0, 0, 1, 0, 1, 0]))
            self.assertFalse(sheets.write_indexed(path, 1, 1, b"\0", [(0, 0, 0)]))
            self.assertEqual(path.read_bytes(), before)

    def test_model_stream_and_rgba(self):
        stream = b"LBTX" + struct.pack("<III", 1, 2, 1) + bytes([1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(list(models.decode(stream)), [(2, 1, stream[-8:])])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "model.png"
            self.assertTrue(models.save_png(path, 2, 1, stream[-8:]))
            self.assertEqual(zlib.decompress(png_chunks(path.read_bytes())[b"IDAT"]), b"\0" + stream[-8:])
        with self.assertRaises(ValueError):
            list(models.decode(stream[:-1]))

    def test_sprite_preview_alpha_and_preservation(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "preview.png"
            rgba = bytes([0, 0, 0, 0, 255, 30, 40, 255])
            self.assertTrue(sheets.write_rgba(path, 2, 1, rgba))
            before = path.read_bytes()
            self.assertEqual(zlib.decompress(png_chunks(before)[b"IDAT"]), b"\0" + rgba)
            self.assertFalse(sheets.write_rgba(path, 2, 1, bytes(8)))
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
