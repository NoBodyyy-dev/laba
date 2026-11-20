// Нагрузочный тест сервиса выдачи книг (ДЗ 2, вариант 1, префикс dmitry_bogdanov).
//
// Открытая модель нагрузки: k6 подаёт RATE запросов в секунду независимо от того,
// успел ли сервис ответить на предыдущие (исполнитель constant-arrival-rate).
// Не хватило виртуальных пользователей — запрос не отправляется и попадает
// в dropped_iterations.
//
//   k6 run -e SCENARIO=mixed -e RATE=8 -e DURATION=30s load/library.js
//   k6 run -e SCENARIO=heavy -e RATE=2 load/library.js
//
// Перед запуском: база наполнена заново (scripts.seed work) и собран
// load/pool.json (scripts.load_pool) — см. README.md, раздел «Нагрузочный тест».
import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE || 'http://localhost:18081';
const SCENARIO = __ENV.SCENARIO || 'mixed';      // mixed — профиль, heavy — тяжёлая операция
const RATE = Number(__ENV.RATE || 2);             // запросов в секунду
const DURATION = __ENV.DURATION || '30s';         // длительность ступени
const USER = __ENV.LOAD_USER || 'librarian';
const POOL = JSON.parse(open(__ENV.POOL || './pool.json'));

// Порог курса: p95 < 500 мс и доля ошибок < 1 %. Считается только по запросам
// сценария, вход в setup() в него не попадает.
export const options = {
  scenarios: {
    [SCENARIO]: {
      executor: 'constant-arrival-rate',
      exec: SCENARIO,
      rate: RATE,
      timeUnit: '1s',
      duration: DURATION,
      preAllocatedVUs: Math.max(10, RATE * 2),
      maxVUs: Math.max(50, RATE * 10),
    },
  },
  thresholds: {
    [`http_req_duration{scenario:${SCENARIO}}`]: ['p(95)<500'],
    [`http_req_failed{scenario:${SCENARIO}}`]: ['rate<0.01'],
  },
  summaryTrendStats: ['med', 'p(95)', 'max', 'avg'],
  setupTimeout: '60s',
};

// Отказы по правилам варианта (экземпляр на руках, у читателя просрочка,
// выдача уже закрыта) — ожидаемый ответ 409, а не ошибка.
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 299 }, 409));

// Профиль нагрузки: доли операций в общем потоке, сумма — 100.
// Обоснование весов — в отчёте, таблица «Профиль нагрузки».
const PROFILE = [
  ['loans', 25],          // список выдач — главный экран библиотекаря
  ['loans_overdue', 5],   // должники — сверка несколько раз за смену
  ['loan', 12],           // карточка выдачи — открывается из списка
  ['reader', 15],         // карточка читателя — при каждом обращении к стойке
  ['books', 8],           // список книг — просмотр фонда по страницам
  ['books_search', 15],   // поиск книги по названию или автору
  ['issue', 10],          // выдача экземпляра
  ['return', 9],          // приём возврата
  ['summary', 1],         // сводка — заведующий, раз в несколько часов
];
const TOTAL = PROFILE.reduce((s, [, w]) => s + w, 0);

const WORDS = ['сад', 'берег', 'город', 'путь', 'дом', 'лес', 'ветер', 'остров', 'мост', 'маяк',
  'архив', 'перевал', 'Тихий', 'Северный', 'Ночной', 'Зимний', 'Ларин', 'Ершов', 'Зорин', 'Белов'];

const pick = (a) => a[Math.floor(Math.random() * a.length)];
const rnd = (n) => 1 + Math.floor(Math.random() * n);

export function setup() {
  const res = http.post(`${BASE}/api/login`, JSON.stringify({ username: USER, password: USER }),
    { headers: { 'Content-Type': 'application/json' } });
  check(res, { 'login 200': (r) => r.status === 200 });
  return { cookie: `session=${res.cookies.session[0].value}` };
}

function call(ctx, op) {
  const p = { headers: { Cookie: ctx.cookie, 'Content-Type': 'application/json' }, tags: { op }, timeout: '20s' };
  switch (op) {
    case 'loans':
      return http.get(`${BASE}/api/loans?page=${rnd(50)}&size=20`, p);
    case 'loans_overdue':
      return http.get(`${BASE}/api/loans?status=overdue&page=${rnd(20)}&size=20`, p);
    case 'loan':
      return http.get(`${BASE}/api/loans/${rnd(POOL.max_loan)}`, p);
    case 'reader':
      return http.get(`${BASE}/api/readers/${rnd(POOL.readers)}`, p);
    case 'books':
      return http.get(`${BASE}/api/books?page=${rnd(POOL.book_pages)}&size=20`, p);
    case 'books_search':
      return http.get(`${BASE}/api/books?q=${encodeURIComponent(pick(WORDS))}&page=1&size=20`, p);
    case 'issue':
      return http.post(`${BASE}/api/loans`,
        JSON.stringify({ reader_id: pick(POOL.ok_readers), copy_id: pick(POOL.free_copies) }), p);
    case 'return':
      return http.post(`${BASE}/api/loans/${pick(POOL.active_loans)}/return`, null, p);
    case 'summary':
      return http.get(`${BASE}/api/summary`, p);
  }
}

export function mixed(ctx) {
  let x = Math.random() * TOTAL;
  for (const [op, w] of PROFILE) {
    if ((x -= w) < 0) return call(ctx, op);
  }
}

// Самая тяжёлая операция по замерам первого задания: список книг,
// p50 157,15 мс и 83 запроса к базе на рабочем наполнении.
export function heavy(ctx) {
  return call(ctx, 'books');
}
