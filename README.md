# Сервис выдачи книг в библиотеке

Выдаёт экземпляры книг читателям, принимает возвраты, считает просрочку и штраф, показывает сводку по фонду. Учебный сервис курсовой работы по дисциплине «Оптимизация клиент-серверных приложений», вариант 1. Автор: Богданов Д. С., префикс `dmitry_bogdanov`.

## Требования

- Python 3.11 (проверено на 3.11.14);
- PostgreSQL 16 (поднимается в Docker, образ `postgres:16-alpine`);
- Docker 28 с Docker Compose v2.

## Установка и запуск

    git clone https://github.com/NoBodyyy-dev/laba.git
    cd laba
    cp .env.example .env              # заполнить переменные (см. ниже)
    python3.11 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    set -a; . ./.env; set +a
    docker compose up -d
    .venv/bin/python -m scripts.init_db
    .venv/bin/python -m scripts.seed small
    .venv/bin/uvicorn app.main:app --port $APP_PORT

Рабочее наполнение (около 75 тысяч выдач) вместо малого:

    .venv/bin/python -m scripts.seed work

Наполнение воспроизводимо: зерно генератора и дата отсчёта фиксированы, повторный запуск очищает таблицы и даёт те же записи.

## Переменные окружения

| Переменная   | Назначение                                     | Пример |
|--------------|------------------------------------------------|--------|
| PREFIX       | префикс: имя базы, схемы и проекта Compose     | dmitry_bogdanov |
| DB_PORT      | порт PostgreSQL на машине                      | 5441 |
| DB_PASSWORD  | пароль пользователя library                    | changeme |
| DATABASE_URL | подключение к базе данных                      | postgresql://library:changeme@localhost:5441/dmitry_bogdanov |
| APP_PORT     | порт сервиса                                   | 18081 |
| SECRET_KEY   | ключ подписи сессионной куки                   | changeme |
| SEED         | зерно генератора наполнения                    | 1 |

## Проверка работоспособности

Интерфейс открывается по адресу http://localhost:18081, учётная запись для проверки — `demo` / `demo`; все замеры снимаются под `librarian` / `librarian`. После входа открывается список выдач с фильтром по статусу и постраничным выводом; из него — карточка выдачи и карточка читателя; сверху — «Выдать» и «Сводка».

## Тесты

    .venv/bin/python -m pytest

Тесты операций сами создают схему `dmitry_bogdanov_test` и наполняют её малым объёмом; рабочая схема не затрагивается.

## Замеры

    .venv/bin/python -m scripts.measure --base http://localhost:18081 --label work --repeats 30 --warmup 5

Печатает по каждой операции p50, p95, максимум, время в базе и число запросов к базе; результат сохраняется в `results/<label>.json`. Каждый ответ сервиса несёт заголовки `X-Response-Time-Ms`, `X-DB-Time-Ms`, `X-DB-Queries`.

## Нагрузочный тест (ДЗ 2)

Тест на k6 — каталог [`load/`](load/):

| Файл | Что делает |
|------|------------|
| `load/library.js` | два сценария: `mixed` — операции по весам профиля нагрузки, `heavy` — только список книг (самая тяжёлая операция по замерам ДЗ 1); открытая модель (`constant-arrival-rate`), частота `RATE` и длительность `DURATION` — параметры запуска; порог p95 < 500 мс и доля ошибок < 1 % записан в `thresholds`; отказы 409 по правилам варианта — ожидаемые ответы |
| `load/run_steps.py` | ступенчатое испытание: перед ступенью наполняет базу заново и ждёт простоя процессора, во время ступени раз в секунду снимает `docker stats` и `pg_stat_activity`, при необходимости — профиль py-spy |
| `load/race_issue.js` | проверка одновременного доступа: три выдачи одного экземпляра в одном пакете |

Требуется k6 (проверено на 2.3.0). Сервис для испытания запускается в контейнере — так его можно профилировать py-spy без прав root:

    docker compose up -d --build                      # db + app (порт APP_PORT)
    docker compose exec app python -m scripts.seed work
    docker compose exec -T app python -m scripts.load_pool > load/pool.json

Одна ступень вручную:

    k6 run -e SCENARIO=mixed -e RATE=16 -e DURATION=30s load/library.js
    k6 run -e SCENARIO=heavy -e RATE=8 load/library.js

Серия ступеней с рядом ресурсов (результаты — `results/load/<label>/`):

    python3 load/run_steps.py --scenario mixed --rates 2,4,8,16,32,64 --label mixed
    python3 load/run_steps.py --scenario heavy --rates 2,4,8,16,32 --label heavy --profile-at 32

Проверка одновременной выдачи и целостности:

    k6 run load/race_issue.js
    docker compose exec app python -m scripts.check_integrity

Опыт с настройкой: число процессов uvicorn и размер пула задаются переменными `WORKERS` (по умолчанию 1) и `POOL_MAX` (по умолчанию 10), например `WORKERS=4 docker compose up -d app`.

## Программный интерфейс

Все операции, кроме входа, требуют сессионной куки `session` (выдаётся `POST /api/login`); без неё — 401.

| Метод и путь                  | Параметры                                         | Ответ | Ошибки |
|-------------------------------|---------------------------------------------------|-------|--------|
| POST /api/login               | username, password (JSON)                         | 200, {"username", "full_name"} и кука session | 401, 422 |
| POST /api/logout              | —                                                 | 200, {"ok": true} | — |
| GET /api/loans                | page ≥ 1, size 1–100, status (active, overdue, returned), reader_id | 200, {"items": [выдача], "total", "page", "size"} | 401, 422 |
| GET /api/loans/{id}           | id выдачи                                         | 200, выдача + copy_history | 401, 404 |
| POST /api/loans               | reader_id, copy_id (JSON)                         | 201, созданная выдача | 401, 404, 409 (copy_busy, reader_has_overdue), 422 |
| POST /api/loans/{id}/return   | id выдачи                                         | 200, закрытая выдача | 401, 404, 409 (already_returned) |
| GET /api/readers/{id}         | id читателя                                       | 200, читатель + loans, on_hands, overdue, fine_total | 401, 404 |
| GET /api/books                | q (название или автор), page, size                | 200, {"items": [книга + copies, free], "total"} | 401, 422 |
| GET /api/summary              | —                                                 | 200, {"loans_total", "copies_total", "on_hands", "overdue", "overdue_share", "fines_total", "top_books"} | 401 |

Выдача: `{"id", "reader": {id, full_name, card_no}, "copy": {id, inv_no}, "book": {id, title, author}, "issued_at", "due_at", "returned_at", "status", "overdue_days", "fine"}`. Срок выдачи 14 дней, штраф 10 ₽ за день просрочки.

## ДЗ 3: список книг одним запросом, файлы книг в объектном хранилище

Изменения схемы лежат в `db/migrations/` и накатываются командой `docker compose exec app python -m scripts.migrate` (повторный запуск безопасен):

| Файл | Что делает |
|------|------------|
| `001_books_page.sql` | частичный индекс `loans_open_by_copy` по открытым выдачам и индекс `copies_book_id` |
| `002_book_files.sql` | таблица `book_files` для обложек и сканов (сначала байты в `data bytea`) |
| `003_object_key.sql` | столбец `object_key`, после переноса `data` пустой |

Список и поиск книг (`GET /api/books`) теперь делают три обращения к базе вместо 83: страница книг, число экземпляров и свободных считаются одним запросом (`repo.books_page`).

Файлы книг хранятся в Silo (S3-совместимое хранилище, сервис `storage` в Compose; S3 API на `S3_PORT`, веб-консоль на `S3_CONSOLE_PORT`). Ключ объекта: `<PREFIX>/books/<номер книги>/<cover|scan>-<sha256[:16]>.<расширение>`, он записан в строке `book_files`. Сервис проверяет вход и пересылает объект клиенту кусками по 64 КБ; бакет закрыт, без ключей доступа отвечает 403.

    docker compose exec app python -m scripts.load_files     # тестовый набор: 303 обложки PNG и 80 сканов PDF в базу
    docker compose exec app python -m scripts.move_files     # перенос байтов в бакет, ключ — в строку
    docker compose exec app python -m scripts.files_report   # объём в базе и в бакете

| Метод и путь | Ответ |
|--------------|-------|
| GET /api/books/{id} | карточка книги: экземпляры, обложка, список файлов |
| GET /api/books/{id}/files/{file_id} | содержимое файла (Content-Type, ETag = SHA-256) |
| POST /api/books/{id}/files | multipart: `kind` (cover, scan) и `file`; 201 и метаданные |

Страница книги в интерфейсе: `/books/{id}` (ссылка из списка книг). Результаты замеров ДЗ 3 — `results/dz3/` и `results/load/dz3-*`.
