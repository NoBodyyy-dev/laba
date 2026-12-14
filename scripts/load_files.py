"""Тестовый набор обложек и сканов для каталога (ДЗ 3, раздел 3.1).

В ДЗ 2 файлов у книг не было, поэтому набор генерируется: обложка — PNG
600×900, скан — одностраничный PDF с растром 150 dpi. Содержимое зависит
только от номера книги, повторный запуск даёт те же байты и контрольные суммы.

    python -m scripts.load_files            # обложки и сканы в таблицу book_files
"""
import hashlib
import random
import struct
import zlib

import psycopg

from app import config

COVER_EVERY = 33        # обложка у каждой 33-й книги: 303 файла на 10 000 книг
SCAN_EVERY = 125        # скан у каждой 125-й: 80 файлов
PALETTE = [(36, 50, 74), (122, 38, 46), (40, 92, 70), (150, 110, 40), (70, 60, 120), (30, 90, 120)]


def _png(w, h, rows):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def cover(book_id: int) -> bytes:
    """Обложка: фон цвета серии, светлая плашка под название, фактура бумаги."""
    rnd = random.Random(book_id)
    w, h = 600, 900
    bg = PALETTE[book_id % len(PALETTE)]
    rows = []
    for y in range(h):
        if 120 <= y < 330:                                   # плашка названия
            row = bytes((235, 228, 210)) * 60 + bytes((250, 246, 236)) * 480 + bytes((235, 228, 210)) * 60
        elif y % 90 < 6:                                     # тиснение
            row = bytes(min(255, c + 60) for c in bg) * w
        else:                                                # фактура: шум вокруг цвета серии
            noise = rnd.randbytes(w)
            row = bytearray(bytes(bg) * w)
            for x in range(0, w, 2):
                d = noise[x] % 23
                row[3 * x] = min(255, row[3 * x] + d)
                row[3 * x + 1] = min(255, row[3 * x + 1] + d)
            row = bytes(row)
        rows.append(row)
    return _png(w, h, rows)


def scan(book_id: int) -> bytes:
    """Скан страницы: PDF с серым растром A4 150 dpi (строки «текста» и шум сканера)."""
    rnd = random.Random(10_000 + book_id)
    w, h = 1240, 1754
    rows = []
    for y in range(h):
        line = (y // 28) % 2 == 0 and 160 < y < h - 160
        base = bytearray(rnd.randbytes(w))
        for x in range(w):
            v = 238 + base[x] % 17
            if line and 140 < x < w - 140 and (x // 9) % 7 != 0:
                v = 40 + base[x] % 50
            base[x] = v
        rows.append(bytes(base))
    img = zlib.compress(b"".join(rows), 6)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im0 4 0 R >> >>"
        b" /Contents 5 0 R >>",
        b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8"
        b" /Filter /FlateDecode /Length %d >>\nstream\n" % (w, h, len(img)) + img + b"\nendstream",
    ]
    content = b"q 595 0 0 842 0 0 cm /Im0 Do Q"
    objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def files(n_books=10_000):
    for b in range(COVER_EVERY, n_books + 1, COVER_EVERY):
        yield b, "cover", f"cover-{b}.png", "image/png", cover(b)
    for b in range(SCAN_EVERY, n_books + 1, SCAN_EVERY):
        yield b, "scan", f"scan-{b}.pdf", "application/pdf", scan(b)


def main():
    n = total = 0
    with psycopg.connect(config.DATABASE_URL, options=f"-c search_path={config.SCHEMA}") as conn:
        conn.execute("TRUNCATE book_files RESTART IDENTITY")
        for book_id, kind, name, ctype, data in files():
            conn.execute(
                "INSERT INTO book_files (book_id, kind, filename, content_type, size_bytes, sha256, data)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (book_id, kind, name, ctype, len(data), hashlib.sha256(data).hexdigest(), data),
            )
            n += 1
            total += len(data)
        conn.commit()
    print(f"book_files: {n} файлов, {total} байт")


if __name__ == "__main__":
    main()
