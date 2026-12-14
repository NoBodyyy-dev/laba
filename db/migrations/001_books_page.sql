-- ДЗ 3, раздел 2: список и поиск книг одним запросом.
-- Свободен ли экземпляр, решает открытая выдача (returned_at IS NULL).
-- Открытых выдач около 9 тысяч из 75: частичный индекс по ним меньше полного
-- и сразу отвечает на вопрос «есть ли открытая выдача у экземпляра».
SET search_path TO :"schema";
CREATE INDEX IF NOT EXISTS loans_open_by_copy ON loans (copy_id) WHERE returned_at IS NULL;
-- экземпляры книги: без индекса каждая книга страницы читала все 30 тысяч строк copies
CREATE INDEX IF NOT EXISTS copies_book_id ON copies (book_id);
ANALYZE loans;
ANALYZE copies;
