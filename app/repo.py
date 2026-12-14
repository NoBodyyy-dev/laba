"""Доступ к данным: по функции на сущность и на типовую выборку."""
from datetime import date

from .db import execute, query, query_one


def get_user_by_name(username: str):
    return query_one("SELECT * FROM app_users WHERE username = %s", (username,))


def get_reader(reader_id: int):
    return query_one("SELECT * FROM readers WHERE id = %s", (reader_id,))


def get_book(book_id: int):
    return query_one("SELECT * FROM books WHERE id = %s", (book_id,))


def get_copy(copy_id: int):
    return query_one("SELECT * FROM copies WHERE id = %s", (copy_id,))


def lock_copy(copy_id: int):
    """Блокирует строку экземпляра до конца транзакции: вторая выдача того же
    экземпляра ждёт, пока первая не запишется, и видит его уже занятым."""
    return query_one("SELECT id FROM copies WHERE id = %s FOR UPDATE", (copy_id,))


def lock_loan(loan_id: int):
    return query_one("SELECT * FROM loans WHERE id = %s FOR UPDATE", (loan_id,))


def get_loan(loan_id: int):
    return query_one("SELECT * FROM loans WHERE id = %s", (loan_id,))


def _loan_filter(status: str | None, reader_id: int | None, today: date):
    where, params = [], []
    if status == "active":
        where.append("returned_at IS NULL")
    elif status == "overdue":
        where.append("returned_at IS NULL AND due_at < %s")
        params.append(today)
    elif status == "returned":
        where.append("returned_at IS NOT NULL")
    if reader_id is not None:
        where.append("reader_id = %s")
        params.append(reader_id)
    sql = (" WHERE " + " AND ".join(where)) if where else ""
    return sql, params


def count_loans(status, reader_id, today) -> int:
    where, params = _loan_filter(status, reader_id, today)
    return query_one("SELECT count(*) AS n FROM loans" + where, params)["n"]


def list_loans(status, reader_id, today, limit: int, offset: int):
    where, params = _loan_filter(status, reader_id, today)
    return query(
        "SELECT * FROM loans" + where + " ORDER BY issued_at DESC, id DESC LIMIT %s OFFSET %s",
        params + [limit, offset],
    )


def loans_of_reader(reader_id: int):
    return query("SELECT * FROM loans WHERE reader_id = %s ORDER BY issued_at DESC", (reader_id,))


def loans_of_copy(copy_id: int):
    return query("SELECT * FROM loans WHERE copy_id = %s ORDER BY issued_at DESC", (copy_id,))


def copy_is_busy(copy_id: int) -> bool:
    return query_one(
        "SELECT 1 AS x FROM loans WHERE copy_id = %s AND returned_at IS NULL LIMIT 1", (copy_id,)
    ) is not None


def reader_overdue_count(reader_id: int, today: date) -> int:
    return query_one(
        "SELECT count(*) AS n FROM loans WHERE reader_id = %s AND returned_at IS NULL AND due_at < %s",
        (reader_id, today),
    )["n"]


def insert_loan(reader_id, copy_id, issued_at, due_at, user_id):
    return execute(
        "INSERT INTO loans (reader_id, copy_id, issued_at, due_at, issued_by)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (reader_id, copy_id, issued_at, due_at, user_id),
    )["id"]


def set_returned(loan_id: int, returned_at: date):
    execute("UPDATE loans SET returned_at = %s WHERE id = %s", (returned_at, loan_id))


def search_books(q: str | None, limit: int, offset: int):
    if q:
        pat = f"%{q}%"
        return query(
            "SELECT * FROM books WHERE title ILIKE %s OR author ILIKE %s ORDER BY title, id LIMIT %s OFFSET %s",
            (pat, pat, limit, offset),
        )
    return query("SELECT * FROM books ORDER BY title, id LIMIT %s OFFSET %s", (limit, offset))


def count_books(q: str | None) -> int:
    if q:
        pat = f"%{q}%"
        return query_one(
            "SELECT count(*) AS n FROM books WHERE title ILIKE %s OR author ILIKE %s", (pat, pat)
        )["n"]
    return query_one("SELECT count(*) AS n FROM books")["n"]


def books_page(q: str | None, limit: int, offset: int):
    """Страница книг вместе с числом экземпляров и свободных — одним запросом.

    Раньше страница собиралась так: список книг, затем по запросу на экземпляры
    каждой книги и по запросу на занятость каждого экземпляра (83 запроса на
    20 книг). Здесь страница книг выбирается во внутреннем запросе, а
    экземпляры и открытые выдачи подтягиваются соединением. Книга без
    экземпляров остаётся в ответе с нулями (LEFT JOIN).
    """
    where, params = "", []
    if q:
        where = " WHERE title ILIKE %s OR author ILIKE %s"
        params = [f"%{q}%", f"%{q}%"]
    return query(
        "SELECT b.id, b.title, b.author, b.year,"
        " count(c.id) AS copies,"
        " count(c.id) FILTER (WHERE NOT EXISTS ("
        "   SELECT 1 FROM loans l WHERE l.copy_id = c.id AND l.returned_at IS NULL)) AS free"
        " FROM (SELECT * FROM books" + where + " ORDER BY title, id LIMIT %s OFFSET %s) b"
        " LEFT JOIN copies c ON c.book_id = b.id"
        " GROUP BY b.id, b.title, b.author, b.year"
        " ORDER BY b.title, b.id",
        params + [limit, offset],
    )


def copies_of_book(book_id: int):
    return query("SELECT * FROM copies WHERE book_id = %s ORDER BY id", (book_id,))


def all_loans_dates():
    return query("SELECT id, due_at, returned_at FROM loans")


def top_books(limit: int = 10):
    return query(
        "SELECT b.id, b.title, b.author, count(*) AS loans"
        " FROM loans l JOIN copies c ON c.id = l.copy_id JOIN books b ON b.id = c.book_id"
        " GROUP BY b.id, b.title, b.author ORDER BY loans DESC, b.id LIMIT %s",
        (limit,),
    )


def count_copies() -> int:
    return query_one("SELECT count(*) AS n FROM copies")["n"]


# ---------- файлы книг (ДЗ 3, раздел 3.1) ----------

FILE_META = "id, book_id, kind, filename, content_type, size_bytes, sha256, object_key, uploaded_at"


def files_of_book(book_id: int):
    return query(f"SELECT {FILE_META} FROM book_files WHERE book_id = %s ORDER BY kind, id", (book_id,))


def get_file(book_id: int, file_id: int):
    """Метаданные файла; байты — только у ещё не перенесённых (data IS NOT NULL)."""
    return query_one(f"SELECT {FILE_META}, data FROM book_files WHERE id = %s AND book_id = %s",
                     (file_id, book_id))


def insert_file(book_id, kind, filename, content_type, size: int, sha256: str, object_key: str):
    """Строка файла без байтов: сами байты уже лежат в хранилище по object_key."""
    return execute(
        "INSERT INTO book_files (book_id, kind, filename, content_type, size_bytes, sha256, object_key)"
        f" VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {FILE_META}",
        (book_id, kind, filename, content_type, size, sha256, object_key),
    )
