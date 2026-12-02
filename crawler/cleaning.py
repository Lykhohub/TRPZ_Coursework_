"""Лабораторна робота №5 — шаблон «Chain of Responsibility».

Очищення сторінки від несемантичних елементів (реклама, JavaScript,
стилі, трекери, приховані блоки, коментарі). Кожен вузол DOM передається
по ланцюжку обробників; перший обробник, який «впізнав» вузол, видаляє
його і зупиняє передачу. Якщо жоден не впізнав — вузол залишається.
Новий тип сміття додається новим обробником без зміни решти коду.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections import Counter
from typing import Optional

from .parsing import Node

AD_PATTERN = re.compile(r"(^|[\s_-])(ad|ads|advert\w*|banner|sponsor\w*|promo\w*|reklama)($|[\s_-])",
                        re.IGNORECASE)
TRACKER_DOMAINS = ("doubleclick", "googlesyndication", "adservice", "analytics", "facebook.com/tr")


class CleaningHandler(ABC):
    """Handler: зберігає посилання на наступний обробник."""

    def __init__(self):
        self._next: Optional[CleaningHandler] = None

    def set_next(self, handler: "CleaningHandler") -> "CleaningHandler":
        self._next = handler
        return handler            # дозволяє будувати ланцюжок a.set_next(b).set_next(c)

    def handle(self, node: Node, report: Counter) -> bool:
        """Повертає True, якщо вузол видалено якимось обробником ланцюжка."""
        if self.can_handle(node):
            node.remove()
            report[self.name] += 1
            return True
        if self._next is not None:
            return self._next.handle(node, report)
        return False

    @property
    def name(self) -> str:
        return type(self).__name__

    @abstractmethod
    def can_handle(self, node: Node) -> bool: ...


class ScriptHandler(CleaningHandler):
    """JavaScript: <script>, <noscript>."""
    def can_handle(self, node):
        return node.tag in ("script", "noscript")


class StyleHandler(CleaningHandler):
    """Стилі: <style>, <link rel=stylesheet>."""
    def can_handle(self, node):
        return node.tag == "style" or (node.tag == "link" and "stylesheet" in node.attrs.get("rel", ""))


class AdHandler(CleaningHandler):
    """Реклама: елементи з class/id типу ad, banner, sponsor, promo."""
    def can_handle(self, node):
        if node.is_text:
            return False
        marker = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
        return bool(AD_PATTERN.search(marker)) or node.tag in ("ins",)


class TrackerHandler(CleaningHandler):
    """Трекери: iframe/img з рекламних та аналітичних доменів, піксель 1x1."""
    def can_handle(self, node):
        if node.tag not in ("iframe", "img"):
            return False
        src = node.attrs.get("src", "")
        pixel = node.attrs.get("width") == "1" and node.attrs.get("height") == "1"
        return pixel or any(d in src for d in TRACKER_DOMAINS) or node.tag == "iframe"


class HiddenHandler(CleaningHandler):
    """Приховані елементи: атрибут hidden, aria-hidden, display:none."""
    def can_handle(self, node):
        style = node.attrs.get("style", "").replace(" ", "").lower()
        return ("hidden" in node.attrs or node.attrs.get("aria-hidden") == "true"
                or "display:none" in style)


class CommentHandler(CleaningHandler):
    """HTML-коментарі."""
    def can_handle(self, node):
        return node.tag == "#comment"


class NavigationHandler(CleaningHandler):
    """Службова навігація: меню, футер, бічні блоки."""
    def can_handle(self, node):
        return node.tag in ("nav", "footer", "aside")


def build_default_chain(remove_navigation: bool = True) -> CleaningHandler:
    head = ScriptHandler()
    tail = head.set_next(StyleHandler()).set_next(AdHandler()).set_next(TrackerHandler()) \
               .set_next(HiddenHandler()).set_next(CommentHandler())
    if remove_navigation:
        tail.set_next(NavigationHandler())
    return head


class PageCleaner:
    """Клієнт ланцюжка: проходить по DOM і віддає кожен вузол першому обробнику.
    Також прибирає атрибути-обробники подій (onclick, onload ...)."""

    def __init__(self, chain: Optional[CleaningHandler] = None):
        self.chain = chain or build_default_chain()

    def clean(self, doc: Node) -> Counter:
        report: Counter = Counter()
        for node in list(doc.iter()):
            if node is doc or not self._attached(node, doc):
                continue                      # вузол вже видалено разом із предком
            if not self.chain.handle(node, report):
                for attr in [a for a in node.attrs if a.lower().startswith("on")]:
                    del node.attrs[attr]
                    report["EventAttributes"] += 1
        return report

    @staticmethod
    def _attached(node: Node, root: Node) -> bool:
        while node.parent is not None:
            node = node.parent
        return node is root
