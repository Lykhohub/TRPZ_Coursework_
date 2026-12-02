"""Розбір HTML у просте DOM-дерево та витягання з нього даних
(заголовок, метадані, посилання, текст)."""
from __future__ import annotations

from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple
from urllib.parse import urldefrag, urljoin

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}
BLOCK_TAGS = {"p", "div", "section", "article", "li", "ul", "ol", "h1", "h2", "h3",
              "h4", "h5", "h6", "tr", "table", "br", "header", "footer", "main",
              "blockquote", "pre", "nav", "aside", "body", "title"}


class Node:
    """Вузол DOM. Для текстових вузлів tag == '#text'."""

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None,
                 text: str = "", parent: Optional["Node"] = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.text = text
        self.parent = parent
        self.children: List[Node] = []

    @property
    def is_text(self) -> bool:
        return self.tag == "#text"

    def append(self, child: "Node") -> None:
        child.parent = self
        self.children.append(child)

    def remove(self) -> None:
        if self.parent is not None:
            self.parent.children.remove(self)
            self.parent = None

    def iter(self):
        """Обхід дерева в глибину (включно з поточним вузлом)."""
        yield self
        for child in list(self.children):
            yield from child.iter()

    def find_all(self, tag: str) -> List["Node"]:
        return [n for n in self.iter() if n.tag == tag]

    def find(self, tag: str) -> Optional["Node"]:
        return next((n for n in self.iter() if n.tag == tag), None)

    def get_text(self) -> str:
        parts: List[str] = []
        self._collect_text(parts)
        lines = [" ".join(line.split()) for line in "".join(parts).splitlines()]
        return "\n".join(line for line in lines if line)

    def _collect_text(self, parts: List[str]) -> None:
        if self.is_text:
            parts.append(self.text)
            return
        if self.tag in ("script", "style", "#comment"):
            return
        for c in self.children:
            c._collect_text(parts)
        if self.tag in BLOCK_TAGS:
            parts.append("\n")

    def to_html(self) -> str:
        if self.is_text:
            return self.text
        if self.tag == "#comment":
            return f"<!--{self.text}-->"
        if self.tag == "#document":
            return "".join(c.to_html() for c in self.children)
        attrs = "".join(f' {k}="{v}"' if v is not None else f" {k}" for k, v in self.attrs.items())
        if self.tag in VOID_TAGS:
            return f"<{self.tag}{attrs}>"
        return f"<{self.tag}{attrs}>{''.join(c.to_html() for c in self.children)}</{self.tag}>"

    def __repr__(self):
        return f"<Node {self.tag} children={len(self.children)}>"


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: (v if v is not None else "") for k, v in attrs})
        self.current.append(node)
        if tag not in VOID_TAGS:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.append(Node(tag, {k: (v or "") for k, v in attrs}))

    def handle_endtag(self, tag):
        node = self.current
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.current = node.parent

    def handle_data(self, data):
        if data:
            self.current.append(Node("#text", text=data))

    def handle_comment(self, data):
        self.current.append(Node("#comment", text=data))


def parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def extract_title(doc: Node) -> str:
    t = doc.find("title")
    return " ".join(t.get_text().split()) if t else ""


def extract_meta(doc: Node) -> Dict[str, str]:
    meta: Dict[str, str] = {}
    for m in doc.find_all("meta"):
        name = (m.attrs.get("name") or m.attrs.get("property") or "").lower()
        if name and "content" in m.attrs:
            meta[name] = m.attrs["content"]
    html = doc.find("html")
    if html and html.attrs.get("lang"):
        meta["lang"] = html.attrs["lang"]
    return meta


def extract_links(doc: Node, base_url: str) -> List[Tuple[str, str]]:
    """Повертає список (абсолютна_адреса, текст_посилання) без дублікатів."""
    seen, result = set(), []
    for a in doc.find_all("a"):
        href = a.attrs.get("href", "").strip()
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        url, _ = urldefrag(urljoin(base_url, href))
        if url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            result.append((url, " ".join(a.get_text().split())))
    return result
