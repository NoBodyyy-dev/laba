"""Где лежат файлы книг: объём двоичных данных в базе и объектов в хранилище.

    python -m scripts.files_report
"""
import psycopg

from app import config, storage


def main():
    with psycopg.connect(config.DATABASE_URL, options=f"-c search_path={config.SCHEMA}") as conn:
        n, in_db, keyed, logical, rel = conn.execute(
            "SELECT count(*), count(data), count(object_key), coalesce(sum(octet_length(data)), 0),"
            " pg_total_relation_size('book_files') FROM book_files").fetchone()
    print(f"book_files: строк {n}, с байтами в базе {in_db}, с ключом объекта {keyed}")
    print(f"двоичных данных в базе (sum(octet_length(data))): {logical} байт")
    print(f"таблица book_files на диске (pg_total_relation_size): {rel} байт")
    try:
        objs, size = storage.usage(config.SCHEMA + "/")
        print(f"хранилище: бакет {storage.BUCKET}, объектов {objs}, {size} байт")
    except Exception as e:                                  # до появления хранилища
        print(f"хранилище: недоступно ({type(e).__name__})")


if __name__ == "__main__":
    main()
