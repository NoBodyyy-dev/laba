"""Перенос байтов файлов книг из PostgreSQL в объектное хранилище.

Для каждой строки book_files, у которой ещё нет object_key: объект кладётся
в бакет, его размер сверяется с size_bytes, затем в той же строке
записывается ключ и обнуляется data. Повторный запуск продолжит с места
остановки: перенесённые строки уже имеют ключ.

    python -m scripts.move_files
"""
import time

import psycopg

from app import config, storage


def main():
    storage.ensure_bucket()
    moved = total = 0
    t0 = time.perf_counter()
    with psycopg.connect(config.DATABASE_URL, options=f"-c search_path={config.SCHEMA}") as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM book_files WHERE object_key IS NULL ORDER BY id")]
        for file_id in ids:
            book_id, kind, ctype, size, sha, data = conn.execute(
                "SELECT book_id, kind, content_type, size_bytes, sha256, data FROM book_files WHERE id = %s",
                (file_id,)).fetchone()
            key = storage.key_for(book_id, kind, sha, ctype)
            storage.put(key, bytes(data), ctype, sha)
            if storage.size_of(key) != size:
                raise SystemExit(f"файл {file_id}: размер объекта не совпал")
            conn.execute("UPDATE book_files SET object_key = %s, data = NULL WHERE id = %s", (key, file_id))
            conn.commit()
            moved += 1
            total += size
    print(f"перенесено файлов: {moved}, байт: {total}, за {time.perf_counter() - t0:.1f} с")
    print(f"бакет {storage.BUCKET}, ключи вида {config.SCHEMA}/books/<книга>/<вид>-<sha256[:16]>.<расширение>")


if __name__ == "__main__":
    main()
