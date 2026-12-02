"""Сервісний шар: керує сесіями сканування у фонових потоках.
Через нього працюють і веб-інтерфейс, і P2P-вузол."""
from __future__ import annotations

import json
import os
import threading
from collections import defaultdict
from typing import Dict, List, Optional

from .db import Database
from .fetchers import CachingFetcherProxy, HttpPageFetcher, PageFetcher
from .memento import CrawlHistory, CrawlMemento
from .models import CrawlSession
from .repositories import UnitOfWork
from .sitetree import SiteSection, build_site_tree
from .tasks import CrawlTask, create_task


class CrawlerService:
    def __init__(self, db_path: str = "crawler.db", fetcher: Optional[PageFetcher] = None,
                 export_dir: str = "export"):
        self.db = Database(db_path)
        self.uow = UnitOfWork(self.db)
        self.fetcher = fetcher or CachingFetcherProxy(HttpPageFetcher(), delay_per_domain=0.2)
        self.export_dir = export_dir
        self._threads: Dict[int, threading.Thread] = {}
        self._stop_flags: Dict[int, threading.Event] = {}
        self._histories: Dict[int, CrawlHistory] = defaultdict(CrawlHistory)
        self._logs: Dict[int, List[str]] = defaultdict(list)
        # сесії, що «зависли» у running після аварійного виходу, вважаємо призупиненими
        for s in self.uow.sessions.list():
            if s.status == "running":
                s.status = "paused"
                self.uow.sessions.update(s)

    # ---------------- керування скануванням ----------------
    def start(self, start_url: str, term: str = "", task_type: str = "term",
              max_depth: int = 2, max_pages: int = 30, wait: bool = False) -> CrawlSession:
        session = self.uow.sessions.add(CrawlSession(
            start_url=start_url.strip(), term=term.strip(), task_type=task_type,
            max_depth=int(max_depth), max_pages=int(max_pages)))
        self._launch(session, memento=None, wait=wait)
        return session

    def pause(self, session_id: int) -> None:
        flag = self._stop_flags.get(session_id)
        if flag:
            flag.set()

    def resume(self, session_id: int, checkpoint: Optional[int] = None,
               wait: bool = False) -> CrawlSession:
        session = self.uow.sessions.get(session_id)
        if self.is_running(session_id):
            return session
        history = self._histories[session_id]
        if checkpoint is not None and checkpoint < len(history):
            memento = history.rollback_to(checkpoint)
        elif session.state_json:
            memento = CrawlMemento.deserialize(session.state_json)
        else:
            memento = None
        self._launch(session, memento, wait=wait)
        return session

    def _launch(self, session: CrawlSession, memento: Optional[CrawlMemento], wait: bool):
        flag = threading.Event()
        self._stop_flags[session.id] = flag
        task = self._make_task(session)
        if memento is not None:
            task.restore_state(memento)
            self._log(session.id, f"Відновлено зі знімка: {memento.label} ({memento.created_at})")

        def worker():
            try:
                task.run(should_stop=flag.is_set)
            except Exception as e:  # помилку показуємо в журналі сесії
                session.status = "failed"
                self.uow.sessions.update(session)
                self._log(session.id, f"Помилка: {e}")

        t = threading.Thread(target=worker, daemon=True)
        self._threads[session.id] = t
        t.start()
        if wait:
            t.join()

    def _make_task(self, session: CrawlSession) -> CrawlTask:
        return create_task(session, fetcher=self.fetcher, uow=self.uow,
                           history=self._histories[session.id],
                           log=lambda msg, sid=session.id: self._log(sid, msg))

    def is_running(self, session_id: int) -> bool:
        t = self._threads.get(session_id)
        return bool(t and t.is_alive())

    def _log(self, session_id: int, msg: str) -> None:
        self._logs[session_id].append(msg)

    # ---------------- читання даних для UI ----------------
    def sessions(self):
        return self.uow.sessions.list()

    def session(self, session_id: int):
        return self.uow.sessions.get(session_id)

    def log(self, session_id: int) -> List[str]:
        return list(self._logs[session_id])

    def checkpoints(self, session_id: int):
        return list(self._histories[session_id])

    def pages(self, session_id: int):
        return self.uow.pages.by_session(session_id)

    def results(self, session_id: int):
        return self.uow.results.by_session(session_id)

    def site_stats(self):
        return self.uow.sites.top_sites()

    def fetch_stats(self) -> dict:
        return self.fetcher.stats() if hasattr(self.fetcher, "stats") else {}

    def site_tree(self, session_id: int) -> SiteSection:
        results = self.results(session_id)
        matches = {r.page_id: r.occurrences for r in results}
        snippets = {r.page_id: r.snippet.split(" … ") for r in results}
        return build_site_tree(self.pages(session_id), matches, snippets)

    def export(self, session_id: int) -> str:
        target = os.path.join(self.export_dir, f"session_{session_id}")
        files = self.site_tree(session_id).export(target)
        self._log(session_id, f"Експортовано {len(files)} файлів у {target}")
        return target

    def cleaning_summary(self, session_id: int) -> Dict[str, int]:
        total: Dict[str, int] = defaultdict(int)
        for p in self.pages(session_id):
            for k, v in json.loads(p.meta_json).get("removed", {}).items():
                total[k] += v
        return dict(total)
