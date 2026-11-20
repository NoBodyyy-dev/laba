"""Ступенчатое испытание: k6 по ступеням + ряд потребления ресурсов.

Перед каждой ступенью база наполняется заново (операции записи добавляют
данные) и собирается load/pool.json; ступень начинается, когда процессор
приложения и базы вернулся к простою. Во время ступени раз в секунду
снимаются docker stats (процессор и память контейнеров app и db) и число
соединений с базой из pg_stat_activity — всех и выполняющих запрос.

    python3 load/run_steps.py --scenario mixed --rates 2,4,8,16,32,64 --label mixed
    python3 load/run_steps.py --scenario heavy --rates 1,2,4,8 --label heavy --profile-at 4

Результаты — results/load/<label>/: step-<rate>.json (итог ступени и разбивка
по операциям), resources-<rate>.csv (ряд по времени), k6-<rate>.txt (вывод k6),
check-<rate>.txt (проверка целостности), applog-<rate>.txt (журнал сервиса).
Только стандартная библиотека Python и docker compose.
"""
import argparse
import csv
import json
import os
import statistics
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def env():
    e = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            e[k.strip()] = v.strip()
    return e


ENV = env()
PREFIX = ENV["PREFIX"]


def sh(cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, **kw)


def container(svc):
    return sh(["docker", "compose", "ps", "-q", svc]).stdout.strip()


def pct(values, p):
    s = sorted(values)
    if not s:
        return 0.0
    k = (len(s) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def cpu_now(ids):
    out = sh(["docker", "stats", "--no-stream", "--format", "{{.ID}} {{.CPUPerc}}"] + ids).stdout
    return {line.split()[0]: float(line.split()[1].rstrip("%")) for line in out.splitlines() if line.strip()}


def wait_idle(ids, limit=3.0, timeout=180):
    """Ждёт, пока процессор app и db два замера подряд ниже limit %."""
    t0, calm = time.time(), 0
    while time.time() - t0 < timeout:
        c = cpu_now(ids)
        calm = calm + 1 if c and max(c.values()) < limit else 0
        if calm >= 2:
            return time.time() - t0
        time.sleep(1)
    return time.time() - t0


class Sampler:
    """docker stats в потоковом режиме + pg_stat_activity раз в секунду."""

    SQL = ("SELECT count(*), count(*) FILTER (WHERE state = 'active') FROM pg_stat_activity"
           " WHERE datname = current_database() AND backend_type = 'client backend'"
           " AND pid <> pg_backend_pid()")

    def __init__(self, ids, names):
        self.ids, self.names = ids, names
        self.rows, self.stop_flag = [], threading.Event()
        self.t0 = time.time()

    def _stats(self):
        p = subprocess.Popen(["docker", "stats", "--format", "{{json .}}"] + self.ids,
                             stdout=subprocess.PIPE, text=True, cwd=ROOT)
        for line in p.stdout:
            if self.stop_flag.is_set():
                break
            line = line.strip().lstrip("\x1b[2J\x1b[H")
            i = line.find("{")
            if i < 0:
                continue
            try:
                d = json.loads(line[i:])
            except json.JSONDecodeError:
                continue
            name = self.names.get(d["ID"][:12])
            if name:
                mem = d["MemUsage"].split("/")[0].strip()
                self.rows.append({"t": round(time.time() - self.t0, 2), "kind": name,
                                  "cpu": float(d["CPUPerc"].rstrip("%")), "mem_mib": to_mib(mem)})
        p.kill()

    def _pg(self):
        while not self.stop_flag.is_set():
            t = time.time()
            out = sh(["docker", "compose", "exec", "-T", "db", "psql", "-U", "library", "-d", PREFIX,
                      "-At", "-F", " ", "-c", self.SQL]).stdout.split()
            if len(out) == 2:
                self.rows.append({"t": round(t - self.t0, 2), "kind": "pg",
                                  "conn": int(out[0]), "active": int(out[1])})
            time.sleep(max(0, 1 - (time.time() - t)))

    def start(self):
        self.threads = [threading.Thread(target=f, daemon=True) for f in (self._stats, self._pg)]
        for th in self.threads:
            th.start()

    def stop(self):
        self.stop_flag.set()
        time.sleep(1.2)


def to_mib(s):
    units = {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "B": 1 / 1024 / 1024, "kB": 1 / 1024, "MB": 1, "GB": 1024}
    for u in sorted(units, key=len, reverse=True):
        if s.endswith(u):
            return round(float(s[: -len(u)]) * units[u], 1)
    return 0.0


def parse_k6_csv(path, scenario, duration_s):
    dur, failed, ops, dropped, codes = [], [], {}, 0, {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            m = r["metric_name"]
            if m == "dropped_iterations":
                dropped += int(float(r["metric_value"]))
                continue
            if r.get("scenario") != scenario:
                continue
            op = dict(kv.split("=", 1) for kv in r["extra_tags"].split("&") if "=" in kv).get("op", "?")
            o = ops.setdefault(op, {"dur": [], "fail": 0, "n": 0, "status": {}})
            if m == "http_req_duration":
                v = float(r["metric_value"])
                dur.append(v)
                o["dur"].append(v)
                o["n"] += 1
                st = r["status"]
                o["status"][st] = o["status"].get(st, 0) + 1
                codes[st] = codes.get(st, 0) + 1
            elif m == "http_req_failed":
                failed.append(float(r["metric_value"]))
                o["fail"] += int(float(r["metric_value"]))
    n = len(dur)
    res = {
        "requests": n,
        "med": round(pct(dur, 50), 2),
        "p95": round(pct(dur, 95), 2),
        "max": round(max(dur), 2) if dur else 0.0,
        "err_rate": round(sum(failed) / len(failed), 4) if failed else 0.0,
        "errors": int(sum(failed)),
        "dropped": dropped,
        "actual_rate": round(n / duration_s, 2),
        "status": codes,
        "ops": {k: {"n": v["n"], "med": round(pct(v["dur"], 50), 2), "p95": round(pct(v["dur"], 95), 2),
                    "max": round(max(v["dur"]), 2) if v["dur"] else 0.0, "fail": v["fail"],
                    "status": v["status"]} for k, v in sorted(ops.items())},
    }
    return res


def run_step(a, rate, out, ids, names):
    t_prep = time.time()
    seed = sh(["docker", "compose", "exec", "-T", "app", "python", "-m", "scripts.seed", "work"])
    pool = sh(["docker", "compose", "exec", "-T", "app", "python", "-m", "scripts.load_pool"])
    (ROOT / "load" / "pool.json").write_text(pool.stdout)
    idle = wait_idle(ids)
    print(f"[{a.label} {rate}/s] seed: {seed.stdout.strip()} | idle after {idle:.0f}s", flush=True)

    smp = Sampler(ids, names)
    smp.start()
    time.sleep(3)                                      # 3 с простоя до ступени — точка отсчёта на графике
    since = time.strftime("%Y-%m-%dT%H:%M:%S")
    k6_t0 = time.time() - smp.t0
    raw = out / "raw"
    raw.mkdir(exist_ok=True)
    cmd = ["k6", "run", "-q", "-e", f"BASE={a.base}", "-e", f"SCENARIO={a.scenario}", "-e", f"RATE={rate}",
           "-e", f"DURATION={a.duration}s", "-e", f"POOL={ROOT / 'load' / 'pool.json'}",
           "--out", f"csv={raw / f'k6-{rate}.csv'}", "--summary-export", str(out / f"summary-{rate}.json"),
           str(ROOT / "load" / "library.js")]
    prof = None
    if a.profile_at == rate:
        prof = threading.Thread(target=profile, args=(a, out), daemon=True)
        threading.Timer(8, prof.start).start()
    k6 = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    k6_t1 = time.time() - smp.t0
    time.sleep(3)
    smp.stop()
    if prof:
        prof.join()

    (out / f"k6-{rate}.txt").write_text(" ".join(cmd[:13]) + " ...\n\n" + k6.stdout + k6.stderr)
    res = parse_k6_csv(raw / f"k6-{rate}.csv", a.scenario, a.duration)
    res.update(rate=rate, passed=k6.returncode == 0, k6_exit=k6.returncode,
               t_start=round(k6_t0, 2), t_end=round(k6_t1, 2))
    chk = sh(["docker", "compose", "exec", "-T", "app", "python", "-m", "scripts.check_integrity"]).stdout
    (out / f"check-{rate}.txt").write_text(chk)
    res["integrity"] = chk.splitlines()[0] if chk else ""
    log = sh(["docker", "compose", "logs", "app", "--since", since, "--no-log-prefix"]).stdout
    (out / f"applog-{rate}.txt").write_text(log)
    res["applog_errors"] = sum(1 for l in log.splitlines() if "Traceback" in l or " 500 " in l)

    with open(out / f"resources-{rate}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["t", "kind", "cpu", "mem_mib", "conn", "active"])
        w.writeheader()
        w.writerows(sorted(smp.rows, key=lambda r: r["t"]))
    app_cpu = [r["cpu"] for r in smp.rows if r["kind"] == "app" and k6_t0 + 2 <= r["t"] <= k6_t1]
    db_cpu = [r["cpu"] for r in smp.rows if r["kind"] == "db" and k6_t0 + 2 <= r["t"] <= k6_t1]
    act = [r["active"] for r in smp.rows if r["kind"] == "pg" and k6_t0 + 2 <= r["t"] <= k6_t1]
    con = [r["conn"] for r in smp.rows if r["kind"] == "pg" and k6_t0 + 2 <= r["t"] <= k6_t1]
    res["res"] = {
        "app_cpu_med": round(statistics.median(app_cpu), 1) if app_cpu else 0,
        "app_cpu_max": round(max(app_cpu), 1) if app_cpu else 0,
        "db_cpu_med": round(statistics.median(db_cpu), 1) if db_cpu else 0,
        "db_cpu_max": round(max(db_cpu), 1) if db_cpu else 0,
        "pg_active_med": statistics.median(act) if act else 0,
        "pg_active_max": max(act) if act else 0,
        "pg_conn_max": max(con) if con else 0,
    }
    (out / f"step-{rate}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(f"[{a.label} {rate}/s] med={res['med']} p95={res['p95']} max={res['max']} err={res['err_rate']:.2%} "
          f"dropped={res['dropped']} actual={res['actual_rate']}/s pass={res['passed']} "
          f"app_cpu~{res['res']['app_cpu_med']}% db_cpu~{res['res']['db_cpu_med']}% "
          f"active<= {res['res']['pg_active_max']} | {res['integrity']} | applog_err={res['applog_errors']}",
          flush=True)
    return res


def profile(a, out):
    """py-spy под нагрузкой: сырые стеки (для таблицы функций) и флеймграф SVG."""
    pid_args = ["--pid", "1", "--subprocesses"]
    base = ["docker", "compose", "exec", "-T", "app", "py-spy", "record", *pid_args,
            "--duration", str(a.profile_seconds), "--rate", "100", "--nonblocking"]
    procs = [
        subprocess.Popen(base + ["--format", "raw", "--output", "/tmp/profile.txt"], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True),
        subprocess.Popen(base + ["--output", "/tmp/profile.svg"], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True),
        subprocess.Popen(base + ["--idle", "--format", "raw", "--output", "/tmp/profile-idle.txt"], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True),
    ]
    logs = [p.communicate()[0] for p in procs]
    (out / "pyspy.log").write_text("\n---\n".join(logs))
    cid = container("app")
    for f in ("profile.txt", "profile.svg", "profile-idle.txt"):
        sh(["docker", "cp", f"{cid}:/tmp/{f}", str(out / f)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=["mixed", "heavy"], required=True)
    ap.add_argument("--rates", required=True, help="ступени через запятую, запросов в секунду")
    ap.add_argument("--duration", type=int, default=30, help="длительность ступени, с")
    ap.add_argument("--label", required=True)
    ap.add_argument("--base", default=f"http://localhost:{ENV.get('APP_PORT', '8080')}")
    ap.add_argument("--extra-after-fail", type=int, default=0,
                    help="сколько ступеней пройти после первой, не выдержавшей порог")
    ap.add_argument("--profile-at", type=float, default=None, help="на какой ступени снять py-spy")
    ap.add_argument("--profile-seconds", type=int, default=15)
    a = ap.parse_args()
    out = ROOT / "results" / "load" / a.label
    out.mkdir(parents=True, exist_ok=True)
    ids = [container("app"), container("db")]
    names = {ids[0][:12]: "app", ids[1][:12]: "db"}
    meta = {"scenario": a.scenario, "duration": a.duration, "base": a.base,
            "commit": sh(["git", "rev-parse", "--short", "HEAD"]).stdout.strip(),
            "workers": os.environ.get("WORKERS", "1"), "pool_max": os.environ.get("POOL_MAX", "10"),
            "k6": sh(["k6", "version"]).stdout.strip(), "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    steps, after = [], None
    for r in a.rates.split(","):
        rate = float(r) if "." in r else int(r)
        res = run_step(a, rate, out, ids, names)
        steps.append(res)
        if not res["passed"]:
            after = 0 if after is None else after + 1
            if after >= a.extra_after_fail:
                break
    meta["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (out / "series.json").write_text(json.dumps({"meta": meta, "steps": steps}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
