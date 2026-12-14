"""Применяет файлы db/migrations/*.sql по порядку (каждый можно применять повторно).

    python -m scripts.migrate
"""
from pathlib import Path

import psycopg

from app import config

DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"


def migrate():
    done = []
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        for f in sorted(DIR.glob("*.sql")):
            sql = f.read_text().replace(':"schema"', f'"{config.SCHEMA}"')
            conn.execute(sql)
            done.append(f.name)
    return done


if __name__ == "__main__":
    for name in migrate():
        print("applied", name)
