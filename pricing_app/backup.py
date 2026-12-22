"""Back up the database and uploaded documents to one archive, or restore one into an empty data folder.

    python -m pricing_app.backup create  <folder> [--keep 30]
    python -m pricing_app.backup restore <archive>
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import config


def create(folder: Path, keep: int = 30) -> Path:
    if not config.DB_PATH.is_file():
        raise SystemExit(f"No database at {config.DB_PATH}")
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"pricing-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.tar.gz"
    part = out.with_suffix(".part")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        snap = Path(tmp) / "pricing.db"
        # SQLite's own backup is consistent while the app is running; files are written before their database row,
        # so archiving them after the database leaves no row without its file.
        with closing(sqlite3.connect(config.DB_PATH)) as src, closing(sqlite3.connect(snap)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise SystemExit("The database copy failed its integrity check")
        with tarfile.open(part, "w:gz") as tar:
            tar.add(snap, "pricing.db")
            tar.add(config.UPLOAD_DIR, "uploads")
    os.chmod(part, 0o600)
    part.rename(out)
    for old in sorted(folder.glob("pricing-*.tar.gz"))[:-keep]:
        old.unlink()
    return out


def restore(archive: Path) -> None:
    if config.DB_PATH.exists() or any(config.UPLOAD_DIR.iterdir()):
        raise SystemExit(f"{config.DATA_DIR} already holds data. Restore only into an empty folder.")
    with tarfile.open(archive) as tar:
        tar.extractall(config.DATA_DIR, filter="data")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("folder", type=Path)
    c.add_argument("--keep", type=int, default=30, help="number of archives to keep (1 or more)")
    sub.add_parser("restore").add_argument("archive", type=Path)
    a = p.parse_args()
    if a.cmd == "restore":
        restore(a.archive)
        print("Restored into", config.DATA_DIR)
    elif a.keep < 1:
        sys.exit("--keep must be 1 or more")
    else:
        print("Backup written:", create(a.folder, a.keep))


if __name__ == "__main__":
    main()
