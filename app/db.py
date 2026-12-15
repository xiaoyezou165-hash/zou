"""SQLite connection, schema creation, demo data and data access helpers."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import auth

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "tasktracker.db"

# Statuses used by tasks; kept as a single source of truth.
STATUSES = ("todo", "in progress", "done")


def db_path() -> Path:
    """Return the database path, allowing tests to override it via env var."""
    configured = os.environ.get("DATABASE_PATH")
    if configured:
        return Path(configured)
    return DEFAULT_DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Request-scoped connection used as a FastAPI dependency."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Create tables if missing and seed demo data when the database is empty."""
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS projects (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title       TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                owner_id    INTEGER NOT NULL,
                created_at  TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id  INTEGER NOT NULL,
                owner_id    INTEGER NOT NULL,
                title       TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status      TEXT NOT NULL DEFAULT 'todo',
                deadline    TEXT,
                priority    INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
                FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count == 0:
            seed_demo(conn)
        conn.commit()


def seed_demo(conn: sqlite3.Connection) -> None:
    """Add a demo user with a few projects and tasks on first startup."""
    demo_hash = auth.hash_password("demo1234")
    cur = conn.execute(
        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
        ("demo", demo_hash),
    )
    user_id = cur.lastrowid

    cur = conn.execute(
        "INSERT INTO projects (title, description, owner_id) VALUES (?, ?, ?)",
        ("Website redesign", "Refresh the landing page and the docs", user_id),
    )
    project_id = cur.lastrowid
    conn.executemany(
        """INSERT INTO tasks
           (project_id, owner_id, title, description, status, deadline, priority)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            (project_id, user_id, "Collect references", "Moodboard", "done", None, 2),
            (project_id, user_id, "Draft layout", "Figma wireframes", "in progress", "2026-12-19", 1),
            (project_id, user_id, "Review with team", "Feedback round", "todo", "2026-12-20", 3),
        ],
    )
    conn.execute(
        "INSERT INTO projects (title, description, owner_id) VALUES (?, ?, ?)",
        ("Exam prep", "Python for industrial environment", user_id),
    )
