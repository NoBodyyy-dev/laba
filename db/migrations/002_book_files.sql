-- ДЗ 3, раздел 3.1: обложки и сканы книг. В ДЗ 2 файлов не было, поэтому
-- сначала они хранятся в самой базе (bytea), как в исходной версии варианта.
-- Внешнего ключа на books нет: scripts.seed пересоздаёт книги через
-- TRUNCATE ... CASCADE, а файлы должны пережить пересоздание (номера книг те же).
SET search_path TO :"schema";
CREATE TABLE IF NOT EXISTS book_files (
    id           serial PRIMARY KEY,
    book_id      int    NOT NULL,
    kind         text   NOT NULL CHECK (kind IN ('cover', 'scan')),
    filename     text   NOT NULL,
    content_type text   NOT NULL,
    size_bytes   bigint NOT NULL,
    sha256       text   NOT NULL,
    data         bytea  NOT NULL,
    uploaded_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS book_files_book_id ON book_files (book_id);
