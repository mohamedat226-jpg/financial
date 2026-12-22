"""Runs the FastAPI app inside the browser page: no server, no threads. Loaded by shell.js (see build.py)."""
import functools
import hashlib
import inspect
import io
import json
import os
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


def has_data() -> bool:
    return config.DB_PATH.is_file()


def start(password: str | None = None) -> None:
    if password:
        security.check_password(password)
    db.init()
    if password:
        security.create_user("admin", "System Administrator", password, "admin", "system")


def settle() -> None:
    """Fold the write-ahead log into the database file before it is stored."""
    db.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")


def make_backup():
    p = backup.create(Path("/tmp/backup"), keep=1)
    return json.dumps({"name": p.name}), p.read_bytes()


def restore(data) -> None:
    p = Path("/tmp/restore.tar.gz")
    p.write_bytes(data.to_bytes())
    backup.restore(p)
    if not has_data():
        raise ValueError("not a backup of this app")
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
