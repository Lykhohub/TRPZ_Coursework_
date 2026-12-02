"""Доменна модель (сутності предметної області) веб-сканера."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Site:
    """Відвіданий сайт (домен) та його статистика."""
    domain: str
    first_visit: str = field(default_factory=now_iso)
    last_visit: str = field(default_factory=now_iso)
    pages_visited: int = 0
    errors_count: int = 0
    id: Optional[int] = None


@dataclass
class CrawlSession:
    """Одне сканування: стартова адреса, шуканий термін, налаштування та стан."""
    start_url: str
    term: str = ""
    task_type: str = "term"          # term | structure
    max_depth: int = 2
    max_pages: int = 30
    status: str = "new"              # new | running | paused | finished | failed
    started_at: str = field(default_factory=now_iso)
    finished_at: Optional[str] = None
    pages_count: int = 0
    state_json: Optional[str] = None  # серіалізований знімок (Memento)
    id: Optional[int] = None


@dataclass
class Page:
    """Завантажена та очищена сторінка."""
    session_id: int
    site_id: int
    url: str
    title: str = ""
    status_code: int = 0
    depth: int = 0
    content_type: str = ""
    size_bytes: int = 0
    clean_text: str = ""
    meta_json: str = "{}"            # метадані: description, keywords, видалені елементи...
    fetched_at: str = field(default_factory=now_iso)
    id: Optional[int] = None


@dataclass
class Link:
    """Посилання між сторінками (ребро графа сайту)."""
    from_page_id: int
    to_url: str
    anchor: str = ""
    id: Optional[int] = None


@dataclass
class SearchResult:
    """Знайдений фрагмент тексту, що містить шуканий термін."""
    session_id: int
    page_id: int
    term: str
    snippet: str
    occurrences: int = 1
    id: Optional[int] = None
