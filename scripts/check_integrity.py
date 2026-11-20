"""Проверка целостности после испытания: один экземпляр — не больше одной открытой выдачи.

    python -m scripts.check_integrity
"""
import psycopg

from app import config


def main():
    with psycopg.connect(config.DATABASE_URL, options=f"-c search_path={config.SCHEMA}") as conn:
        rows = conn.execute(
            "SELECT copy_id, count(*) FROM loans WHERE returned_at IS NULL"
            " GROUP BY copy_id HAVING count(*) > 1 ORDER BY copy_id").fetchall()
        new = conn.execute("SELECT count(*) FROM loans WHERE issued_at = current_date").fetchone()[0]
    print(f"new_loans={new} copies_issued_twice={len(rows)}")
    for copy_id, n in rows[:20]:
        print(f"  copy {copy_id}: {n} open loans")


if __name__ == "__main__":
    main()
