"""Runs the FastAPI app inside the browser page: no server, no threads. Loaded by shell.js (see build.py)."""
import functools
import hashlib
import inspect
import io
import json
import os
import secrets
import shutil
import sqlite3
import tarfile
from contextlib import closing
from pathlib import Path

import anyio.to_thread
import js


async def _inline(func, *args, **_):                    # the browser has one thread, so endpoints run in place
    return func(*args)


anyio.to_thread.run_sync = _inline


def _pbkdf2(name, password, salt, iterations, dklen=None):   # this Python build has none; the result is the standard one
    assert name == "sha256" and dklen is None
    return bytes.fromhex(js.masarPbkdf2(password.hex(), salt.hex(), iterations))


if not hasattr(hashlib, "pbkdf2_hmac"):
    hashlib.pbkdf2_hmac = _pbkdf2

os.environ["PRICING_DATA_DIR"] = "/data"
from pricing_app import api, backup, config, db, security  # noqa: E402


def start() -> None:
    db.init()
    if not db.q1("SELECT 1 FROM users LIMIT 1"):    # nobody signs in here, so the password is random and never shown
        security.create_user("admin", security.SYSTEM_ADMIN, secrets.token_urlsafe(24), "admin", "system")


def users() -> str:
    return json.dumps(db.q("SELECT id,full_name,role FROM users WHERE active=1 ORDER BY role<>'admin',id"))


def open_session(uid: int) -> str:
    """Sign a user in without a password: this version is for one person's own browser."""
    return security.open_session(db.q1("SELECT * FROM users WHERE id=? AND active=1", (uid,)))


def settle() -> None:
    """Fold the write-ahead log into the database file before it is stored."""
    db.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")


def make_backup():
    p = backup.create(Path("/tmp/backup"), keep=1)
    return json.dumps({"name": p.name}), p.read_bytes()


def restore(data) -> None:
    """Replace the data with a backup. The archive is unpacked and checked first, so a wrong file changes nothing."""
    new, archive = Path("/tmp/restored"), Path("/tmp/restore.tar.gz")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    archive.write_bytes(data.to_bytes())
    with tarfile.open(archive) as tar:
        tar.extractall(new, filter="data")
    with closing(sqlite3.connect(f"file:{new}/pricing.db?mode=ro", uri=True)) as c:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or not c.execute("SELECT 1 FROM users WHERE active=1").fetchone():
            raise ValueError("not a usable backup")
    db.conn().close()
    db._local.conn = None
    for p in config.DATA_DIR.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    shutil.copytree(new, config.DATA_DIR, dirs_exist_ok=True)
    config.UPLOAD_DIR.mkdir(exist_ok=True)
    db.init()


async def handle(method: str, path: str, query: str, headers: str, body):
    sent, first = io.BytesIO(), {}
    data = body.to_bytes()

    async def receive():
        return {"type": "http.request", "body": data, "more_body": False}

    async def send(m):
        if m["type"] == "http.response.start":
            first.update(m)
        elif m["type"] == "http.response.body":
            sent.write(m.get("body", b""))

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "https", "path": path,
             "raw_path": path.encode(), "root_path": "", "query_string": query.encode(), "client": ("browser", 0), "server": ("masar.local", 443),
             "headers": [(k.lower().encode(), v.encode()) for k, v in json.loads(headers)]}
    await api.app(scope, receive, send)
    return json.dumps({"status": first["status"], "headers": [[k.decode(), v.decode("latin-1")] for k, v in first["headers"]]}), sent.getvalue()
