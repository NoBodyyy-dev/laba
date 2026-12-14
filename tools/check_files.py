"""Проверка после переноса: перенесённый и новый файл, доступ без входа, бакет без подписи.

    python3 tools/check_files.py --old URL --new-file PATH --upload URL --field kind|role --kind scan --bucket-url URL
"""
import argparse
import hashlib
import io
import json
import mimetypes
import sys
import time
import urllib.error
import urllib.request
import uuid
from contextlib import redirect_stdout

from dz3_probe import ROOT, S, Client


def multipart(fields, file_field, name, data, ctype):
    b = uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    out.write(f"--{b}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{name}\"\r\n"
              f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n")
    out.write(f"--{b}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={b}"


def raw_get(url):
    try:
        r = urllib.request.urlopen(url, timeout=30)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--old-meta", required=True, help="size:sha256 из строки до переноса")
    ap.add_argument("--new-file", required=True)
    ap.add_argument("--upload", required=True)
    ap.add_argument("--field", default="kind")
    ap.add_argument("--kind", default="scan")
    ap.add_argument("--bucket-url", required=True)
    a = ap.parse_args()
    c = Client(f"http://localhost:{S['port']}")
    c.login()
    res = {}
    buf = io.StringIO()
    with redirect_stdout(buf):
        size0, sha0 = a.old_meta.split(":")
        code, h, body, t = c.req("GET", a.old)
        ok = len(body) == int(size0) and hashlib.sha256(body).hexdigest() == sha0
        res["old"] = dict(url=a.old, size_db=int(size0), sha_db=sha0, size=len(body),
                          sha=hashlib.sha256(body).hexdigest(), code=code, ok=ok)
        print(f"перенесённый файл {a.old}: {code}, {len(body)} байт (в строке {size0}), "
              f"sha256 {res['old']['sha'][:16]}… {'совпадает' if ok else 'НЕ СОВПАДАЕТ'}")
        data = open(a.new_file, "rb").read()
        ctype = mimetypes.guess_type(a.new_file)[0] or "application/octet-stream"
        name = a.new_file.rsplit("/", 1)[-1]
        mp, mct = multipart({a.field: a.kind}, "file", name, data, ctype)
        r = urllib.request.Request(c.base + a.upload, data=mp, method="POST", headers={"Content-Type": mct})
        resp = c.op.open(r, timeout=60)
        meta = json.loads(resp.read())
        href = meta.get("url") or meta.get("href")
        code, h, body, t = c.req("GET", href)
        sha_local = hashlib.sha256(data).hexdigest()
        ok2 = hashlib.sha256(body).hexdigest() == sha_local == meta["sha256"] and len(body) == len(data)
        res["new"] = dict(file=name, size=len(data), sha=sha_local, meta=meta, size_back=len(body),
                          sha_back=hashlib.sha256(body).hexdigest(), ok=ok2, upload_status=resp.status)
        print(f"новый файл {name}: загружен ({resp.status}), {len(data)} байт, sha256 {sha_local[:16]}…")
        print(f"  скачан {href}: {code}, {len(body)} байт, sha256 {res['new']['sha_back'][:16]}… "
              f"{'совпадает' if ok2 else 'НЕ СОВПАДАЕТ'}")
        anon = Client(c.base)
        code_anon, *_ = anon.req("GET", a.old)
        code_anon_up, *_ = anon.req("POST", a.upload, {"x": 1})
        res["anon"] = dict(get=code_anon, post=code_anon_up)
        print(f"без входа: GET {a.old} -> {code_anon}, POST {a.upload} -> {code_anon_up}")
        bc, bb = raw_get(a.bucket_url)
        res["bucket"] = dict(url=a.bucket_url, code=bc, body=bb[:300].decode(errors="replace"))
        print(f"объект напрямую из бакета без подписи: {bc}")
    text = buf.getvalue()
    sys.stdout.write(text)
    res["printed"] = text
    res["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (ROOT / "results" / "dz3" / "check-files.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
