"""Backups of the database together with the key file that makes it readable.

A backup is a folder: backups/2026-12-24_18-30-05/ with yantguard.db and secret.key, next to the live database.
Whoever has that folder can read the saved provider keys and chats, so it must be kept somewhere safe.
How to restore one is described in docs/DASHBOARD.md.
"""
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.governance.db import db_path, init_db
from app.governance.users import GovernanceError

NAME_FORMAT = "%Y-%m-%d_%H-%M-%S"
DB_NAME, KEY_NAME, UNFINISHED = "yantguard.db", "secret.key", ".unfinished"


def backup_dir() -> Path:
    return db_path().parent / "backups"


def make_backup() -> dict:
    """Copy the database (safe while it is in use) and the key file. A failed backup leaves nothing behind."""
    init_db()
    key = db_path().parent / KEY_NAME
    folder = backup_dir() / datetime.now().strftime(NAME_FORMAT)
    work = folder.with_name(folder.name + UNFINISHED)
    if folder.exists() or work.exists():
        raise GovernanceError("A backup was made a moment ago. Try again in a second.")
    try:
        work.mkdir(parents=True, mode=0o700)
        with closing(sqlite3.connect(db_path())) as live, closing(sqlite3.connect(work / DB_NAME)) as copy:
            live.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise GovernanceError("The backup could not be read back, so it was not kept.")
        if key.exists() and not os.getenv("YANTGUARD_SECRET_KEY", "").strip():  # that key wins over the file
            shutil.copy2(key, work / KEY_NAME)
        work.rename(folder)
    except (OSError, sqlite3.Error) as exc:
        raise GovernanceError(f"The backup could not be saved ({type(exc).__name__}). Is the disk full?") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return describe(folder)


def describe(folder: Path) -> dict:
    made = datetime.strptime(folder.name, NAME_FORMAT).astimezone()
    return {"at": made.isoformat(), "folder": str(folder), "has_key": (folder / KEY_NAME).exists()}


def last_backup() -> dict | None:
    for folder in sorted(backup_dir().glob("*"), reverse=True):
        try:
            return describe(folder)
        except ValueError:  # not a folder this module made, or an unfinished one
            continue
    return None
