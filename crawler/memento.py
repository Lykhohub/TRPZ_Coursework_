"""Лабораторна робота №6 — шаблон «Memento» (Знімок).

Originator  — CrawlTask (tasks.py): вміє створити знімок свого стану
              (save_state) та відновитися з нього (restore_state).
Memento     — CrawlMemento: незмінний об'єкт зі станом сканування
              (черга адрес, відвідані адреси, лічильники). Зовнішній код
              не читає і не змінює вміст — лише зберігає.
Caretaker   — CrawlHistory: зберігає знімки (контрольні точки), не
              знаючи їх структури; дозволяє повернутися до будь-якої.

Призначення в програмі: призупинити сканування і продовжити його пізніше
(навіть після перезапуску програми — знімок записується в БД), а також
відкотитися до попередньої контрольної точки.
"""
from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Optional, Set, Tuple

from .models import now_iso


@dataclass
class CrawlState:
    """Внутрішній стан сканера (належить Originator)."""
    frontier: Deque[Tuple[str, int]] = field(default_factory=deque)
    visited: Set[str] = field(default_factory=set)
    pages_done: int = 0
    errors: int = 0
    matches: int = 0


class CrawlMemento:
    """Memento. Стан зберігається у вигляді JSON-рядка, тому знімок незмінний
    і його легко записати в БД."""

    def __init__(self, state: CrawlState, label: str = ""):
        self._payload = json.dumps({
            "frontier": list(state.frontier),
            "visited": sorted(state.visited),
            "pages_done": state.pages_done,
            "errors": state.errors,
            "matches": state.matches,
        }, ensure_ascii=False)
        self.created_at = now_iso()
        self.label = label or f"{state.pages_done} сторінок"

    # Доступ до стану має лише Originator (за домовленістю — «вузький» інтерфейс
    # для Caretaker складається тільки з created_at / label / serialize).
    def _restore(self) -> CrawlState:
        data = json.loads(self._payload)
        return CrawlState(frontier=deque(tuple(x) for x in data["frontier"]),
                          visited=set(data["visited"]), pages_done=data["pages_done"],
                          errors=data["errors"], matches=data["matches"])

    def serialize(self) -> str:
        return json.dumps({"label": self.label, "created_at": self.created_at,
                           "payload": self._payload}, ensure_ascii=False)

    @classmethod
    def deserialize(cls, raw: str) -> "CrawlMemento":
        data = json.loads(raw)
        m = cls.__new__(cls)
        m._payload, m.created_at, m.label = data["payload"], data["created_at"], data["label"]
        return m

    def __repr__(self):
        return f"<CrawlMemento {self.label} @ {self.created_at}>"


class CrawlHistory:
    """Caretaker — історія контрольних точок одного сканування."""

    def __init__(self, limit: int = 20):
        self._items: List[CrawlMemento] = []
        self._limit = limit

    def push(self, memento: CrawlMemento) -> None:
        self._items.append(memento)
        if len(self._items) > self._limit:
            self._items.pop(0)

    def last(self) -> Optional[CrawlMemento]:
        return self._items[-1] if self._items else None

    def get(self, index: int) -> CrawlMemento:
        return self._items[index]

    def rollback_to(self, index: int) -> CrawlMemento:
        """Повертає знімок і відкидає всі пізніші."""
        memento = self._items[index]
        del self._items[index + 1:]
        return memento

    def __len__(self):
        return len(self._items)

    def __iter__(self):
        return iter(self._items)
