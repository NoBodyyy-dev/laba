"""Замеры ДЗ 3 с хоста (только стандартная библиотека Python).

    python3 tools/dz3_probe.py one --path "/api/books?page=1&size=20" --label before
    python3 tools/dz3_probe.py sqllog --path "/api/books?page=1&size=20" --label before
    python3 tools/dz3_probe.py explain --label before --sql "SELECT ..."
    python3 tools/dz3_probe.py dl --path /api/books/125/files/304 --label before-scan

one: прогрев и 30 повторов, p50/p95, число запросов к базе, контрольная сумма ответа;
sqllog: журнал PostgreSQL (log_statement=all) за один вызов;
dl: время до последнего байта файла и его SHA-256.
Результат пишется в results/dz3/<вид>-<метка>.json.
"""
import argparse
import hashlib
import http.cookiejar
import io
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# стенд: порт сервиса и схема из .env (APP_PORT, DB_SCHEMA)
S = dict(port=18081, prefix="dmitry_bogdanov")


def pct(v, p):
    s = sorted(v)
    k = (len(s) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


class Client:
    def __init__(self, base, follow=True):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        handlers = [urllib.request.HTTPCookieProcessor(self.jar)]
        if not follow:
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **k):
                    return None
            handlers.append(NoRedirect())
        self.op = urllib.request.build_opener(*handlers)

    def req(self, method, path, body=None, headers=None):
        url = path if path.startswith("http") else self.base + path
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if data else {}
        h.update(headers or {})
        r = urllib.request.Request(url, data=data, method=method, headers=h)
        t0 = time.perf_counter()
        try:
            resp = self.op.open(r, timeout=120)
            content = resp.read()          # до последнего байта
            code, hdr = resp.status, dict(resp.headers)
        except urllib.error.HTTPError as e:
            content, code, hdr = e.read(), e.code, dict(e.headers)
        ms = (time.perf_counter() - t0) * 1000
        return code, hdr, content, ms

    def login(self, user="librarian"):
        code, *_ = self.req("POST", "/api/login", {"username": user, "password": user})
        assert code == 200, code


def compose(S, *args, input=None):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True,
                          text=True, input=input)


def psql(S, sql):
    p = compose(S, "exec", "-T", "db", "psql", "-U", "library", "-d", S["prefix"], "-X", "-P", "pager=off",
                "-c", f"SET search_path TO {S['prefix']}", "-c", sql)
    return (p.stdout + p.stderr).replace("SET\n", "", 1)


def hdr(h, name):
    for k, v in h.items():
        if k.lower() == name:
            return v
    return ""


def result_digest(body):
    js = json.loads(body)
    items = js.get("items", js)
    canon = json.dumps(items, ensure_ascii=False, sort_keys=True).encode()
    return len(items), hashlib.sha256(canon).hexdigest()[:16], js


def cmd_one(S, a, c):
    for _ in range(a.warmup):
        c.req("GET", a.path)
    ms, q, dbms = [], [], []
    for _ in range(a.repeats):
        code, h, body, t = c.req("GET", a.path)
        assert code == 200, code
        ms.append(t)
        q.append(int(hdr(h, "x-db-queries") or 0))
        dbms.append(float(hdr(h, "x-db-time-ms") or 0))
    rows, dig, js = result_digest(body)
    extra = ""
    if "items" in js and js["items"] and "free" in js["items"][0]:
        extra = (f"сумма copies={sum(i['copies'] for i in js['items'])}, "
                 f"сумма free={sum(i['free'] for i in js['items'])}, total={js.get('total')}")
    out = dict(path=a.path, repeats=a.repeats, warmup=a.warmup, p50=statistics.median(ms), p95=pct(ms, 95),
               max=max(ms), db_p50=statistics.median(dbms), queries=statistics.median(q), rows=rows,
               digest=dig, extra=extra, bytes=len(body))
    print(f"GET {a.path}  (прогрев {a.warmup}, повторов {a.repeats}, учётная запись librarian)")
    print(f"  ответ: 200, строк в items: {rows}, {len(body)} байт")
    if extra:
        print(f"  {extra}")
    print(f"  контрольная сумма items (sha256, 16 знаков): {dig}")
    print(f"  запросов к базе (X-DB-Queries): {out['queries']:.0f}")
    print(f"  время, мс: p50 {out['p50']:.2f}  p95 {out['p95']:.2f}  max {out['max']:.2f}  "
          f"в базе p50 {out['db_p50']:.2f}")
    return out


def cmd_sqllog(S, a, c):
    from datetime import datetime, timezone
    psql(S, "ALTER SYSTEM SET log_statement = 'all'")
    psql(S, "SELECT pg_reload_conf()")
    time.sleep(1.5)
    c.req("GET", a.path)                        # прогрев: соединения пула получают новый параметр
    time.sleep(1.5)
    t0 = datetime.now(timezone.utc)
    code, h, body, t = c.req("GET", a.path)
    t1 = datetime.now(timezone.utc)
    time.sleep(1.0)
    psql(S, "ALTER SYSTEM RESET log_statement")
    psql(S, "SELECT pg_reload_conf()")
    p = compose(S, "logs", "db", "--since", t0.strftime("%Y-%m-%dT%H:%M:%SZ"), "--no-log-prefix")
    lines = []
    for l in (p.stdout + p.stderr).splitlines():
        try:
            ts = datetime.strptime(l[:23], "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if not (t0 <= ts <= t1):
            continue
        if "execute" in l or "statement:" in l or "DETAIL:" in l:
            lines.append(l)
    nq = sum(1 for l in lines if "execute" in l or "statement:" in l)
    print(f"GET {a.path} -> {code}, X-DB-Queries: {hdr(h, 'x-db-queries')}, {t:.1f} мс")
    print(f"запросов в журнале PostgreSQL (log_statement=all) за один вызов: {nq}")
    return dict(path=a.path, queries=int(hdr(h, "x-db-queries") or 0), ms=t, lines=lines, logged=nq)


def cmd_explain(S, a, c):
    txt = psql(S, "EXPLAIN (ANALYZE, BUFFERS) " + a.sql)
    print(txt.rstrip())
    return dict(sql=a.sql, plan=txt)


def cmd_dl(S, a, c):
    for _ in range(a.warmup):
        c.req("GET", a.path)
    ms = []
    for _ in range(a.repeats):
        code, h, body, t = c.req("GET", a.path)
        assert code == 200, (code, body[:200])
        ms.append(t)
    sha = hashlib.sha256(body).hexdigest()
    out = dict(path=a.path, bytes=len(body), sha256=sha, p50=statistics.median(ms), p95=pct(ms, 95), max=max(ms),
               min=min(ms), repeats=a.repeats, ctype=hdr(h, "content-type"), queries=hdr(h, "x-db-queries"))
    print(f"GET {a.path}  (прогрев {a.warmup}, повторов {a.repeats}, тело читается до последнего байта)")
    print(f"  {len(body)} байт, {out['ctype']}, sha256 {sha}")
    print(f"  время до последнего байта, мс: p50 {out['p50']:.2f}  p95 {out['p95']:.2f}  "
          f"min {out['min']:.2f}  max {out['max']:.2f}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["one", "sqllog", "explain", "dl"])
    ap.add_argument("--path")
    ap.add_argument("--sql")
    ap.add_argument("--label", required=True)
    ap.add_argument("--repeats", type=int, default=30)
    ap.add_argument("--warmup", type=int, default=5)
    a = ap.parse_args()
    c = Client(f"http://localhost:{S['port']}")
    c.login()
    buf = io.StringIO()
    with redirect_stdout(buf):
        res = globals()["cmd_" + a.kind](S, a, c)
    text = buf.getvalue()
    sys.stdout.write(text)
    out = ROOT / "results" / "dz3"
    out.mkdir(parents=True, exist_ok=True)
    res["printed"] = text
    res["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (out / f"{a.kind}-{a.label}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
