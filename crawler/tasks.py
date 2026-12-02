"""Лабораторна робота №7 — шаблон «Template Method».

CrawlTask.run() — шаблонний метод: фіксує загальний алгоритм обходу сайту
(взяти адресу з черги → завантажити → розібрати → очистити → обробити →
зберегти → додати нові посилання в чергу). Конкретні задачі
перевизначають лише окремі кроки:
  * process_page()  — абстрактна операція (обов'язково);
  * accept_url(), should_follow(), on_start(), on_finish() — «хуки»
    з типовою поведінкою.

TermSearchTask     — шукає фрагменти тексту з заданим терміном.
SiteStructureTask  — будує структуру сайту (заголовки розділів, метадані).

Додатково CrawlTask є Originator для шаблону Memento (save_state/restore_state).
"""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections import Counter
from typing import Callable, List, Optional
from urllib.parse import urlparse

from .cleaning import PageCleaner
from .fetchers import FetchResult, PageFetcher
from .memento import CrawlHistory, CrawlMemento, CrawlState
from .models import CrawlSession, Link, Page, SearchResult, now_iso
from .parsing import Node, extract_links, extract_meta, extract_title, parse_html
from .repositories import UnitOfWork

SKIP_EXT = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".pdf", ".zip", ".css", ".js",
            ".mp3", ".mp4", ".ico", ".woff", ".woff2")


class CrawlTask(ABC):
    checkpoint_every = 5      # автоматичний знімок кожні N сторінок

    def __init__(self, session: CrawlSession, fetcher: PageFetcher, uow: UnitOfWork,
                 cleaner: Optional[PageCleaner] = None,
                 history: Optional[CrawlHistory] = None,
                 log: Callable[[str], None] = lambda msg: None):
        self.session = session
        self.fetcher = fetcher
        self.uow = uow
        self.cleaner = cleaner or PageCleaner()
        self.history = history if history is not None else CrawlHistory()
        self.log = log
        self.state = CrawlState()
        self.state.frontier.append((session.start_url, 0))
        self.root_domain = urlparse(session.start_url).netloc
        self.cleaning_totals: Counter = Counter()

    # ------------------------------------------------------------------
    #  ШАБЛОННИЙ МЕТОД
    # ------------------------------------------------------------------
    def run(self, should_stop: Callable[[], bool] = lambda: False) -> str:
        self.on_start()
        self._set_status("running")
        while self.state.frontier and self.state.pages_done < self.session.max_pages:
            if should_stop():
                self.checkpoint("пауза")
                self._set_status("paused")
                self.log("Сканування призупинено")
                return "paused"
            url, depth = self.state.frontier.popleft()
            if url in self.state.visited:
                continue
            self.state.visited.add(url)
            if not self.accept_url(url):
                continue

            result = self.fetcher.fetch(url)                         # 1. завантаження
            if not result.ok or not result.is_html:
                self._register_failure(url, depth, result)
                continue
            final_url = result.final_url or url                      # переадресація 301/302
            if final_url != url:
                if final_url in self.state.visited:
                    self.log(f"[редирект] {url} → {final_url} (вже оброблено)")
                    continue
                self.state.visited.add(final_url)
                url = final_url

            doc = parse_html(result.body)                            # 2. розбір
            links = extract_links(doc, result.final_url or url)
            meta = extract_meta(doc)
            title = extract_title(doc)
            report = self.cleaner.clean(doc)                         # 3. очищення
            self.cleaning_totals.update(report)
            body = doc.find("body") or doc
            text = body.get_text()

            page = self._save_page(url, depth, result, title, text, meta, report)  # 4. збереження
            self.process_page(page, doc, text)                       # 5. обробка (крок підкласу)
            self._save_links(page, links)

            if depth < self.session.max_depth:                       # 6. нові адреси
                for link_url, _ in links:
                    if link_url not in self.state.visited and self.should_follow(link_url):
                        self.state.frontier.append((link_url, depth + 1))

            self.state.pages_done += 1
            self.session.pages_count = self.state.pages_done
            self.log(f"[{self.state.pages_done}] {result.status} {url}")
            if self.state.pages_done % self.checkpoint_every == 0:
                self.checkpoint()
        self.on_finish()
        self.checkpoint("завершено")
        self.session.finished_at = now_iso()
        self._set_status("finished")
        return "finished"

    # ------------------------------------------------------------------
    #  Кроки, які перевизначають підкласи
    # ------------------------------------------------------------------
    @abstractmethod
    def process_page(self, page: Page, doc: Node, text: str) -> None:
        """Основна дія задачі над очищеною сторінкою."""

    def accept_url(self, url: str) -> bool:
        """Хук: чи завантажувати адресу. Типово — лише в межах стартового домену."""
        return urlparse(url).netloc == self.root_domain

    def should_follow(self, url: str) -> bool:
        """Хук: чи додавати посилання в чергу."""
        return urlparse(url).netloc == self.root_domain and not url.lower().endswith(SKIP_EXT)

    def on_start(self) -> None:
        """Хук: перед початком обходу."""

    def on_finish(self) -> None:
        """Хук: після завершення обходу."""

    # ------------------------------------------------------------------
    #  Memento: Originator
    # ------------------------------------------------------------------
    def save_state(self, label: str = "") -> CrawlMemento:
        return CrawlMemento(self.state, label)

    def restore_state(self, memento: CrawlMemento) -> None:
        self.state = memento._restore()
        self.session.pages_count = self.state.pages_done

    def checkpoint(self, label: str = "") -> CrawlMemento:
        memento = self.save_state(label)
        self.history.push(memento)
        self.session.state_json = memento.serialize()
        self.uow.sessions.update(self.session)
        return memento

    # ------------------------------------------------------------------
    #  Спільні (незмінні) кроки
    # ------------------------------------------------------------------
    def _set_status(self, status: str) -> None:
        self.session.status = status
        self.uow.sessions.update(self.session)

    def _register_failure(self, url: str, depth: int, result: FetchResult) -> None:
        self.state.errors += 1
        site = self.uow.sites.get_or_create(urlparse(url).netloc)
        self.uow.sites.register_visit(site, error=True)
        self.uow.pages.add(Page(session_id=self.session.id, site_id=site.id, url=url,
                                status_code=result.status, depth=depth,
                                content_type=result.content_type,
                                meta_json=json.dumps({"error": result.error}, ensure_ascii=False)))
        self.log(f"[помилка] {result.status} {url} {result.error}")

    def _save_page(self, url, depth, result, title, text, meta, report) -> Page:
        site = self.uow.sites.get_or_create(urlparse(url).netloc)
        self.uow.sites.register_visit(site)
        meta = dict(meta, removed=dict(report), from_cache=result.from_cache,
                    elapsed_ms=result.elapsed_ms)
        return self.uow.pages.add(Page(
            session_id=self.session.id, site_id=site.id, url=url, title=title,
            status_code=result.status, depth=depth, content_type=result.content_type,
            size_bytes=len(result.body.encode("utf-8")), clean_text=text,
            meta_json=json.dumps(meta, ensure_ascii=False)))

    def _save_links(self, page: Page, links) -> None:
        for to_url, anchor in links:
            self.uow.links.add(Link(from_page_id=page.id, to_url=to_url, anchor=anchor[:200]))


class TermSearchTask(CrawlTask):
    """Збирає інформацію про зазначений термін: речення, де він зустрічається."""

    def on_start(self):
        if not self.session.term:
            raise ValueError("Для пошуку потрібно вказати термін")
        self._pattern = re.compile(re.escape(self.session.term), re.IGNORECASE)
        self.log(f"Пошук терміна «{self.session.term}» з {self.session.start_url}")

    def process_page(self, page, doc, text):
        found: List[str] = []
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
            if self._pattern.search(sentence):
                found.append(sentence.strip())
        if found:
            snippet = " … ".join(found[:3])[:600]
            count = len(self._pattern.findall(text))
            self.state.matches += count
            self.uow.results.add(SearchResult(session_id=self.session.id, page_id=page.id,
                                              term=self.session.term, snippet=snippet,
                                              occurrences=count))

    def on_finish(self):
        self.log(f"Знайдено згадок: {self.state.matches}")


class SiteStructureTask(CrawlTask):
    """Розпізнає структуру сторінок: зберігає дерево заголовків h1–h3."""

    def process_page(self, page, doc, text):
        outline = [{"level": int(n.tag[1]), "text": " ".join(n.get_text().split())}
                   for n in doc.iter() if n.tag in ("h1", "h2", "h3")]
        meta = json.loads(page.meta_json)
        meta["outline"] = outline
        page.meta_json = json.dumps(meta, ensure_ascii=False)
        self.uow.pages.update(page)


def create_task(session: CrawlSession, **kwargs) -> CrawlTask:
    tasks = {"term": TermSearchTask, "structure": SiteStructureTask}
    return tasks[session.task_type](session, **kwargs)
