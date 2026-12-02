"""Шаблон Repository: класи доступу до даних.

Кожен репозиторій інкапсулює SQL-запити для однієї сутності, тож решта
програми працює з об'єктами доменної моделі, а не з таблицями.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, fields
from typing import Generic, List, Optional, Type, TypeVar

from .db import Database
from .models import CrawlSession, Link, Page, SearchResult, Site, now_iso

T = TypeVar("T")


class Repository(ABC, Generic[T]):
    """Узагальнений інтерфейс репозиторію (CRUD)."""

    @abstractmethod
    def add(self, entity: T) -> T: ...

    @abstractmethod
    def get(self, entity_id: int) -> Optional[T]: ...

    @abstractmethod
    def list(self) -> List[T]: ...

    @abstractmethod
    def update(self, entity: T) -> None: ...

    @abstractmethod
    def delete(self, entity_id: int) -> None: ...


class SqliteRepository(Repository[T]):
    """Базова реалізація для SQLite: SQL будується з полів dataclass."""

    table: str = ""
    entity_cls: Type[T]

    def __init__(self, db: Database):
        self.db = db

    def _columns(self) -> List[str]:
        return [f.name for f in fields(self.entity_cls) if f.name != "id"]

    def _to_entity(self, row) -> T:
        return self.entity_cls(**dict(row))

    def add(self, entity: T) -> T:
        cols = self._columns()
        data = asdict(entity)
        sql = (f"INSERT INTO {self.table} ({', '.join(cols)}) "
               f"VALUES ({', '.join('?' for _ in cols)})")
        cur = self.db.execute(sql, tuple(data[c] for c in cols))
        entity.id = cur.lastrowid
        return entity

    def get(self, entity_id: int) -> Optional[T]:
        rows = self.db.query(f"SELECT * FROM {self.table} WHERE id = ?", (entity_id,))
        return self._to_entity(rows[0]) if rows else None

    def list(self) -> List[T]:
        return [self._to_entity(r) for r in self.db.query(f"SELECT * FROM {self.table} ORDER BY id")]

    def update(self, entity: T) -> None:
        cols = self._columns()
        data = asdict(entity)
        sql = f"UPDATE {self.table} SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?"
        self.db.execute(sql, tuple(data[c] for c in cols) + (entity.id,))

    def delete(self, entity_id: int) -> None:
        self.db.execute(f"DELETE FROM {self.table} WHERE id = ?", (entity_id,))


class SiteRepository(SqliteRepository[Site]):
    table, entity_cls = "sites", Site

    def get_by_domain(self, domain: str) -> Optional[Site]:
        rows = self.db.query("SELECT * FROM sites WHERE domain = ?", (domain,))
        return self._to_entity(rows[0]) if rows else None

    def get_or_create(self, domain: str) -> Site:
        site = self.get_by_domain(domain)
        return site if site else self.add(Site(domain=domain))

    def register_visit(self, site: Site, error: bool = False) -> None:
        site.pages_visited += 1
        site.errors_count += 1 if error else 0
        site.last_visit = now_iso()
        self.update(site)

    def top_sites(self, limit: int = 20) -> List[Site]:
        rows = self.db.query("SELECT * FROM sites ORDER BY pages_visited DESC LIMIT ?", (limit,))
        return [self._to_entity(r) for r in rows]


class SessionRepository(SqliteRepository[CrawlSession]):
    table, entity_cls = "crawl_sessions", CrawlSession

    def list(self) -> List[CrawlSession]:
        return [self._to_entity(r) for r in
                self.db.query("SELECT * FROM crawl_sessions ORDER BY id DESC")]


class PageRepository(SqliteRepository[Page]):
    table, entity_cls = "pages", Page

    def by_session(self, session_id: int) -> List[Page]:
        rows = self.db.query("SELECT * FROM pages WHERE session_id = ? ORDER BY id", (session_id,))
        return [self._to_entity(r) for r in rows]


class LinkRepository(SqliteRepository[Link]):
    table, entity_cls = "links", Link

    def from_page(self, page_id: int) -> List[Link]:
        rows = self.db.query("SELECT * FROM links WHERE from_page_id = ?", (page_id,))
        return [self._to_entity(r) for r in rows]


class SearchResultRepository(SqliteRepository[SearchResult]):
    table, entity_cls = "search_results", SearchResult

    def by_session(self, session_id: int) -> List[SearchResult]:
        rows = self.db.query("SELECT * FROM search_results WHERE session_id = ? ORDER BY id",
                             (session_id,))
        return [self._to_entity(r) for r in rows]

    def search(self, term: str, limit: int = 50) -> List[dict]:
        """Пошук по всіх збережених результатах (використовується P2P-вузлом)."""
        rows = self.db.query(
            "SELECT r.term, r.snippet, r.occurrences, p.url, p.title "
            "FROM search_results r JOIN pages p ON p.id = r.page_id "
            "WHERE lower(r.term) = lower(?) OR lower(r.snippet) LIKE lower(?) "
            "ORDER BY r.occurrences DESC LIMIT ?", (term, f"%{term}%", limit))
        return [dict(r) for r in rows]


class UnitOfWork:
    """Збирає всі репозиторії над однією БД в одному місці."""

    def __init__(self, db: Database):
        self.db = db
        self.sites = SiteRepository(db)
        self.sessions = SessionRepository(db)
        self.pages = PageRepository(db)
        self.links = LinkRepository(db)
        self.results = SearchResultRepository(db)
