// Проверка одновременного доступа: три выдачи одного и того же экземпляра
// разным читателям отправляются одновременно (http.batch). Правильный ответ —
// одна 201 и две 409 copy_busy. После прогона — python -m scripts.check_integrity.
//
//   k6 run load/race_issue.js        (load/pool.json берётся рядом со скриптом)
import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE || 'http://localhost:18081';
const POOL = JSON.parse(open(__ENV.POOL || './pool.json'));
const N = Number(__ENV.N || 40);

export const options = { vus: 1, iterations: N };

export function setup() {
  const r = http.post(`${BASE}/api/login`, JSON.stringify({ username: 'librarian', password: 'librarian' }),
    { headers: { 'Content-Type': 'application/json' } });
  return { cookie: `session=${r.cookies.session[0].value}` };
}

export default function (ctx) {
  const copy = POOL.free_copies[__ITER % POOL.free_copies.length];
  const p = { headers: { Cookie: ctx.cookie, 'Content-Type': 'application/json' }, responseType: 'none' };
  const res = http.batch([0, 1, 2].map((i) => ['POST', `${BASE}/api/loans`,
    JSON.stringify({ reader_id: POOL.ok_readers[(__ITER * 3 + i) % POOL.ok_readers.length], copy_id: copy }), p]));
  const created = res.filter((r) => r.status === 201).length;
  check(created, { 'ровно одна выдача': (n) => n === 1 });
  console.log(`copy=${copy} statuses=${res.map((r) => r.status).join(',')}`);
}
