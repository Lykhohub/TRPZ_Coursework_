"""Лабораторна робота №8 — шаблон «Composite».

Структура просканованого сайту як дерево «частина — ціле»:
  SiteComponent — Component: спільний інтерфейс для розділу та сторінки.
  PageLeaf      — Leaf: окрема сторінка.
  SiteSection   — Composite: розділ сайту (сегмент шляху URL), містить
                  підрозділи та сторінки.
Клієнт однаково викликає count_pages(), total_size(), total_matches(),
render() і export() як для однієї сторінки, так і для всього сайту.
export() зберігає знайдені дані як структурований набір HTML-файлів
(папки = розділи сайту, index.html у кожній папці).
"""
from __future__ import annotations

import html
import os
import re
from abc import ABC, abstractmethod
from typing import Dict, Iterable, List, Optional
from urllib.parse import urlparse

from .models import Page


def _slug(text: str) -> str:
    text = re.sub(r"[^\w.-]+", "_", text, flags=re.UNICODE).strip("_")
    return text[:60] or "index"


class SiteComponent(ABC):
    def __init__(self, name: str):
        self.name = name
        self.parent: Optional[SiteSection] = None

    # операції, спільні для листків і контейнерів
    @abstractmethod
    def count_pages(self) -> int: ...

    @abstractmethod
    def total_size(self) -> int: ...

    @abstractmethod
    def total_matches(self) -> int: ...

    @abstractmethod
    def render(self, level: int = 0) -> str:
        """HTML-представлення фрагмента дерева (вкладений список)."""

    @abstractmethod
    def export(self, directory: str) -> List[str]:
        """Записує файли й повертає список створених шляхів."""

    # керування дітьми — тільки в контейнера
    def is_composite(self) -> bool:
        return False


class PageLeaf(SiteComponent):
    def __init__(self, page: Page, matches: int = 0, snippets: Iterable[str] = ()):
        path = urlparse(page.url).path.rstrip("/").split("/")[-1]
        super().__init__(path or "index")
        self.page = page
        self.matches = matches
        self.snippets = list(snippets)

    def count_pages(self):
        return 1

    def total_size(self):
        return self.page.size_bytes

    def total_matches(self):
        return self.matches

    def file_name(self) -> str:
        base = _slug(os.path.splitext(self.name)[0])
        return f"page_{self.page.id}_{base}.html"

    def render(self, level=0):
        badge = f" <b>[{self.matches}]</b>" if self.matches else ""
        return (f'<li class="page"><a href="{html.escape(self.page.url)}">'
                f'{html.escape(self.page.title or self.name)}</a>{badge}</li>')

    def export(self, directory):
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, self.file_name())
        snippets = "".join(f"<blockquote>{html.escape(s)}</blockquote>" for s in self.snippets)
        paragraphs = "".join(f"<p>{html.escape(p)}</p>" for p in self.page.clean_text.splitlines())
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"""<!doctype html><html lang="uk"><head><meta charset="utf-8">
<title>{html.escape(self.page.title)}</title></head><body>
<p><a href="index.html">↑ до розділу</a></p>
<h1>{html.escape(self.page.title or self.name)}</h1>
<p>Джерело: <a href="{html.escape(self.page.url)}">{html.escape(self.page.url)}</a><br>
HTTP {self.page.status_code} · {self.page.size_bytes} байт · глибина {self.page.depth} ·
{self.page.fetched_at}</p>
{"<h2>Знайдені фрагменти</h2>" + snippets if snippets else ""}
<h2>Очищений текст</h2>{paragraphs}
</body></html>""")
        return [path]


class SiteSection(SiteComponent):
    def __init__(self, name: str):
        super().__init__(name)
        self.children: List[SiteComponent] = []

    def is_composite(self):
        return True

    def add(self, component: SiteComponent) -> SiteComponent:
        component.parent = self
        self.children.append(component)
        return component

    def remove(self, component: SiteComponent) -> None:
        self.children.remove(component)
        component.parent = None

    def get_section(self, name: str) -> "SiteSection":
        for c in self.children:
            if isinstance(c, SiteSection) and c.name == name:
                return c
        return self.add(SiteSection(name))  # type: ignore[return-value]

    def count_pages(self):
        return sum(c.count_pages() for c in self.children)

    def total_size(self):
        return sum(c.total_size() for c in self.children)

    def total_matches(self):
        return sum(c.total_matches() for c in self.children)

    def render(self, level=0):
        items = "".join(c.render(level + 1) for c in
                        sorted(self.children, key=lambda c: (not c.is_composite(), c.name)))
        return (f'<li class="section"><span>📁 {html.escape(self.name)}</span> '
                f'<small>({self.count_pages()} стор., {self.total_matches()} збігів)</small>'
                f'<ul>{items}</ul></li>')

    def export(self, directory):
        os.makedirs(directory, exist_ok=True)
        created: List[str] = []
        rows = []
        for c in self.children:
            if isinstance(c, SiteSection):
                sub = os.path.join(directory, _slug(c.name))
                created += c.export(sub)
                rows.append(f'<li>📁 <a href="{_slug(c.name)}/index.html">{html.escape(c.name)}</a> '
                            f'— {c.count_pages()} стор.</li>')
            else:
                created += c.export(directory)
                rows.append(f'<li><a href="{c.file_name()}">'
                            f'{html.escape(c.page.title or c.name)}</a>'
                            f'{" — збігів: " + str(c.matches) if c.matches else ""}</li>')
        index = os.path.join(directory, "index.html")
        up = '<p><a href="../index.html">↑ вгору</a></p>' if self.parent else ""
        with open(index, "w", encoding="utf-8") as f:
            f.write(f"""<!doctype html><html lang="uk"><head><meta charset="utf-8">
<title>{html.escape(self.name)}</title></head><body>{up}
<h1>Розділ: {html.escape(self.name)}</h1>
<p>Сторінок: {self.count_pages()} · обсяг: {self.total_size()} байт ·
збігів терміна: {self.total_matches()}</p><ul>{"".join(rows)}</ul></body></html>""")
        return created + [index]


def build_site_tree(pages: Iterable[Page], matches: Dict[int, int] = None,
                    snippets: Dict[int, List[str]] = None) -> SiteSection:
    """Будує дерево з плоского списку сторінок: кожен сегмент шляху — розділ."""
    matches, snippets = matches or {}, snippets or {}
    pages = [p for p in pages if 200 <= p.status_code < 300]
    root = SiteSection(urlparse(pages[0].url).netloc if pages else "site")
    for page in pages:
        segments = [s for s in urlparse(page.url).path.split("/") if s]
        if segments and "." in segments[-1]:
            segments = segments[:-1]                  # останній сегмент — файл
        elif segments and not urlparse(page.url).path.endswith("/"):
            segments = segments[:-1]
        node = root
        for seg in segments:
            node = node.get_section(seg)
        node.add(PageLeaf(page, matches.get(page.id, 0), snippets.get(page.id, [])))
    return root
