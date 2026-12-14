-- ДЗ 3, раздел 3.1: байты файла переезжают в объектное хранилище.
-- В строке остаются метаданные и ключ объекта; data обнуляется после переноса.
SET search_path TO :"schema";
ALTER TABLE book_files ADD COLUMN IF NOT EXISTS object_key text;
ALTER TABLE book_files ALTER COLUMN data DROP NOT NULL;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'book_files_has_body'
                   AND conrelid = 'book_files'::regclass) THEN
        ALTER TABLE book_files ADD CONSTRAINT book_files_has_body
            CHECK (data IS NOT NULL OR object_key IS NOT NULL);
    END IF;
END $$;
