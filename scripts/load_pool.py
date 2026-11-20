"""Набор идентификаторов для нагрузочного теста: load/pool.json.

Выдача проходит только для свободного экземпляра и читателя без просрочек,
поэтому тест берёт их из базы, а не наугад: иначе почти каждая выдача
отклонялась бы правилом и операция записи не испытывалась бы вовсе.
Запускается после каждого наполнения базы.

    python -m scripts.load_pool > load/pool.json
"""
import json
import random

import psycopg

from app import config


def main():
    rnd = random.Random(int(__import__("os").environ.get("SEED", "1")))
    with psycopg.connect(config.DATABASE_URL, options=f"-c search_path={config.SCHEMA}") as conn:
        max_loan = conn.execute("SELECT max(id) FROM loans").fetchone()[0]
        copies = [r[0] for r in conn.execute(
            "SELECT c.id FROM copies c WHERE NOT EXISTS (SELECT 1 FROM loans l WHERE l.copy_id = c.id"
            " AND l.returned_at IS NULL)")]
        readers = [r[0] for r in conn.execute(
            "SELECT r.id FROM readers r WHERE NOT EXISTS (SELECT 1 FROM loans l WHERE l.reader_id = r.id"
            " AND l.returned_at IS NULL AND l.due_at < current_date)")]
        active = [r[0] for r in conn.execute("SELECT id FROM loans WHERE returned_at IS NULL")]
        n_readers = conn.execute("SELECT count(*) FROM readers").fetchone()[0]
        n_books = conn.execute("SELECT count(*) FROM books").fetchone()[0]
    pool = {
        "max_loan": max_loan,
        "readers": n_readers,
        "book_pages": max(1, n_books // 20),
        # востребованная часть фонда: за неё и конкурируют одновременные выдачи
        "free_copies": sorted(rnd.sample(copies, min(300, len(copies)))),
        "ok_readers": sorted(rnd.sample(readers, min(300, len(readers)))),
        "active_loans": sorted(rnd.sample(active, min(2000, len(active)))),
    }
    print(json.dumps(pool))


if __name__ == "__main__":
    main()
