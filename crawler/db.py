"""Підключення до SQLite та створення структури бази даних."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS sites (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    domain        TEXT    NOT NULL UNIQUE,
    first_visit   TEXT    NOT NULL,
    last_visit    TEXT    NOT NULL,
    pages_visited INTEGER NOT NULL DEFAULT 0,
    errors_count  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS crawl_sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    start_url   TEXT    NOT NULL,
    term        TEXT    NOT NULL DEFAULT '',
    task_type   TEXT    NOT NULL DEFAULT 'term',
    max_depth   INTEGER NOT NULL DEFAULT 2,
    max_pages   INTEGER NOT NULL DEFAULT 30,
    status      TEXT    NOT NULL DEFAULT 'new',
    started_at  TEXT    NOT NULL,
    finished_at TEXT,
    pages_count INTEGER NOT NULL DEFAULT 0,
    state_json  TEXT
);

CREATE TABLE IF NOT EXISTS pages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES crawl_sessions(id) ON DELETE CASCADE,
    site_id      INTEGER NOT NULL REFERENCES sites(id),
    url          TEXT    NOT NULL,
    title        TEXT    NOT NULL DEFAULT '',
    status_code  INTEGER NOT NULL DEFAULT 0,
    depth        INTEGER NOT NULL DEFAULT 0,
    content_type TEXT    NOT NULL DEFAULT '',
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    clean_text   TEXT    NOT NULL DEFAULT '',
    meta_json    TEXT    NOT NULL DEFAULT '{}',
    fetched_at   TEXT    NOT NULL,
    UNIQUE (session_id, url)
);

CREATE TABLE IF NOT EXISTS links (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    from_page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    to_url       TEXT    NOT NULL,
    anchor       TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS search_results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES crawl_sessions(id) ON DELETE CASCADE,
    page_id     INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    term        TEXT    NOT NULL,
    snippet     TEXT    NOT NULL,
    occurrences INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS ix_pages_session   ON pages(session_id);
CREATE INDEX IF NOT EXISTS ix_results_session ON search_results(session_id);
CREATE INDEX IF NOT EXISTS ix_results_term    ON search_results(term);
"""


class Database:
    """Тонка обгортка над sqlite3: одне з'єднання, захищене блокуванням
    (сканування виконується у фоновому потоці, а UI читає дані паралельно)."""

    def __init__(self, path: str = "crawler.db"):
        self.path = path
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self.lock = threading.RLock()
        with self.lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def query(self, sql: str, params: tuple = ()) -> list:
        with self.lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self):
        self._conn.close()
