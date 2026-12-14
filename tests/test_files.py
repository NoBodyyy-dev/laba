"""Файлы книг (ДЗ 3): что загрузили, то и скачали; без входа — 401."""
import hashlib

from scripts.load_files import cover, scan


def upload(client, book_id, kind, name, ctype, data):
    return client.post(f"/api/books/{book_id}/files", data={"kind": kind},
                       files={"file": (name, data, ctype)})


def test_uploaded_scan_downloads_byte_for_byte(auth_client):
    data = scan(7)
    r = upload(auth_client, 7, "scan", "scan-7.pdf", "application/pdf", data)
    assert r.status_code == 201
    meta = r.json()
    assert meta["size"] == len(data)
    assert meta["sha256"] == hashlib.sha256(data).hexdigest()
    got = auth_client.get(meta["url"])
    assert got.status_code == 200
    assert got.headers["content-type"] == "application/pdf"
    assert hashlib.sha256(got.content).hexdigest() == meta["sha256"]


def test_book_card_lists_cover_and_files(auth_client):
    upload(auth_client, 9, "cover", "cover-9.png", "image/png", cover(9))
    card = auth_client.get("/api/books/9").json()
    assert card["cover"]["filename"] == "cover-9.png"
    assert any(f["kind"] == "cover" for f in card["files"])
    assert {"id", "title", "author", "year", "isbn", "copies", "cover", "files"} <= set(card)


def test_files_require_authorization(auth_client):
    meta = upload(auth_client, 11, "scan", "s.pdf", "application/pdf", b"%PDF-1.4 tiny").json()
    auth_client.cookies.clear()
    try:
        assert auth_client.get(meta["url"]).status_code == 401
        assert upload(auth_client, 11, "scan", "s.pdf", "application/pdf", b"x").status_code == 401
    finally:
        auth_client.post("/api/login", json={"username": "librarian", "password": "librarian"})


def test_unknown_file_and_book(auth_client):
    assert auth_client.get("/api/books/1/files/999999").status_code == 404
    assert auth_client.get("/api/books/999999").status_code == 404
    assert upload(auth_client, 999999, "scan", "s.pdf", "application/pdf", b"x").status_code == 404


def test_bad_kind_and_empty_file(auth_client):
    assert upload(auth_client, 3, "photo", "p.png", "image/png", b"x").status_code == 422
    assert upload(auth_client, 3, "scan", "e.pdf", "application/pdf", b"").status_code == 409
