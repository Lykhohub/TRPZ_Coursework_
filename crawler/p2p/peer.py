"""Лабораторна робота №9 — однорангова (P2P) взаємодія.

Кожен екземпляр програми — рівноправний вузол (Peer): він одночасно
є сервером (приймає запити по TCP) і клієнтом (надсилає запити іншим).
Центрального сервера немає. Обмін — JSON-повідомлення, одне на рядок.

Повідомлення протоколу:
  HELLO   {peer}                 — знайомство; у відповідь PEERS (gossip-обмін списком вузлів)
  PEERS   {peers: [...]}         — відомі вузли
  SEARCH  {term, ttl, query_id}  — розподілений пошук по базах усіх вузлів;
                                   вузол відповідає своїми результатами і пересилає
                                   запит сусідам, поки ttl > 0 (захист від циклів — query_id)
  RESULTS {results: [...]}
  CRAWL   {url, term, ...}       — доручити вузлу сканування (розподіл роботи)
  ACCEPTED{session_id}
  STATS   {}                     — статистика вузла
  ERROR   {message}
"""
from __future__ import annotations

import json
import socket
import socketserver
import threading
import uuid
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional

PROTOCOL_VERSION = 1


def local_ip() -> str:
    """IP-адреса цього комп'ютера в локальній мережі (пакети фактично не надсилаються)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


@dataclass(frozen=True)
class PeerInfo:
    id: str
    host: str
    port: int

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"


class PeerProtocol:
    """Кодування/декодування повідомлень і надсилання запиту іншому вузлу."""

    @staticmethod
    def encode(msg_type: str, **payload) -> bytes:
        return (json.dumps({"v": PROTOCOL_VERSION, "type": msg_type, **payload},
                           ensure_ascii=False) + "\n").encode("utf-8")

    @staticmethod
    def decode(line: bytes) -> dict:
        return json.loads(line.decode("utf-8"))

    @classmethod
    def request(cls, host: str, port: int, msg_type: str, timeout: float = 5.0, **payload) -> dict:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(cls.encode(msg_type, **payload))
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
        return cls.decode(buf)


class Peer:
    """Вузол P2P-мережі сканерів."""

    def __init__(self, service, host: str = "127.0.0.1", port: int = 9001,
                 peer_id: Optional[str] = None):
        self.service = service              # CrawlerService цього вузла
        self.bind_host = host
        # при прослуховуванні всіх інтерфейсів (0.0.0.0) іншим вузлам повідомляємо реальну IP-адресу
        public = local_ip() if host in ("0.0.0.0", "") else host
        self.info = PeerInfo(peer_id or uuid.uuid4().hex[:8], public, port)
        self.known: Dict[str, PeerInfo] = {}
        self._seen_queries: set = set()
        self._lock = threading.Lock()
        self._server: Optional[socketserver.ThreadingTCPServer] = None
        self.events: List[str] = []

    # ----------------------- серверна частина -----------------------
    def start(self) -> "Peer":
        peer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                line = self.rfile.readline()
                if not line:
                    return
                try:
                    response = peer.dispatch(PeerProtocol.decode(line))
                except Exception as e:  # некоректне повідомлення не валить вузол
                    response = PeerProtocol.encode("ERROR", message=str(e))
                self.wfile.write(response)

        socketserver.ThreadingTCPServer.allow_reuse_address = True
        self._server = socketserver.ThreadingTCPServer((self.bind_host, self.info.port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self._event(f"Вузол {self.info.id} слухає {self.info.address}")
        return self

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    def dispatch(self, msg: dict) -> bytes:
        handler = getattr(self, f"_on_{msg.get('type', '').lower()}", None)
        if handler is None:
            return PeerProtocol.encode("ERROR", message=f"Невідомий тип {msg.get('type')}")
        return handler(msg)

    def _on_hello(self, msg):
        sender = PeerInfo(**msg["peer"])
        self._add_peer(sender)
        peers = [asdict(p) for p in self.known.values() if p.id != sender.id] + [asdict(self.info)]
        return PeerProtocol.encode("PEERS", peers=peers)

    def _on_search(self, msg):
        qid, term, ttl = msg["query_id"], msg["term"], int(msg.get("ttl", 0))
        with self._lock:
            if qid in self._seen_queries:            # запит уже оброблявся — цикл у мережі
                return PeerProtocol.encode("RESULTS", results=[])
            self._seen_queries.add(qid)
        results = self._local_results(term)
        if ttl > 0:
            exclude = {msg.get("from")}
            results += self._forward_search(term, ttl - 1, qid, exclude)
        self._event(f"SEARCH «{term}» від {msg.get('from')}: {len(results)} результатів")
        return PeerProtocol.encode("RESULTS", results=results)

    def _on_crawl(self, msg):
        session = self.service.start(msg["url"], term=msg.get("term", ""),
                                     task_type=msg.get("task_type", "term"),
                                     max_depth=msg.get("max_depth", 2),
                                     max_pages=msg.get("max_pages", 20))
        self._event(f"Отримано завдання CRAWL {msg['url']} від {msg.get('from')} → сесія #{session.id}")
        return PeerProtocol.encode("ACCEPTED", session_id=session.id, peer=self.info.id)

    def _on_stats(self, msg):
        sites = [{"domain": s.domain, "pages": s.pages_visited} for s in self.service.site_stats()]
        return PeerProtocol.encode("STATS", peer=self.info.id, sessions=len(self.service.sessions()),
                                   sites=sites)

    # ----------------------- клієнтська частина -----------------------
    def connect(self, host: str, port: int) -> List[PeerInfo]:
        """Підключитися до відомого вузла та дізнатися про інших (bootstrap)."""
        reply = PeerProtocol.request(host, port, "HELLO", peer=asdict(self.info))
        added = []
        for p in reply.get("peers", []):
            info = PeerInfo(**p)
            if info.id != self.info.id and info.id not in self.known:
                self._add_peer(info)
                added.append(info)
        # повідомляємо новим знайомим про себе
        for info in added:
            if info.port != port or info.host != host:
                try:
                    PeerProtocol.request(info.host, info.port, "HELLO", peer=asdict(self.info))
                except OSError:
                    pass
        return added

    def search_network(self, term: str, ttl: int = 2) -> List[dict]:
        """Пошук терміна в локальній базі та в базах усіх досяжних вузлів."""
        qid = uuid.uuid4().hex
        with self._lock:
            self._seen_queries.add(qid)
        return self._local_results(term) + self._forward_search(term, ttl, qid, set())

    def delegate_crawl(self, peer_id: str, url: str, term: str = "", **options) -> dict:
        p = self.known[peer_id]
        return PeerProtocol.request(p.host, p.port, "CRAWL", url=url, term=term,
                                    **options, **{"from": self.info.id})

    def distribute(self, urls: List[str], term: str = "", **options) -> List[dict]:
        """Розподіляє список стартових адрес між собою та відомими вузлами (по колу)."""
        nodes = [None] + list(self.known)       # None — цей вузол
        replies = []
        for i, url in enumerate(urls):
            node = nodes[i % len(nodes)]
            if node is None:
                s = self.service.start(url, term=term, **options)
                replies.append({"type": "ACCEPTED", "session_id": s.id, "peer": self.info.id})
            else:
                replies.append(self.delegate_crawl(node, url, term, **options))
        return replies

    def peer_stats(self, peer_id: str) -> dict:
        p = self.known[peer_id]
        return PeerProtocol.request(p.host, p.port, "STATS")

    # ----------------------- допоміжне -----------------------
    def _local_results(self, term: str) -> List[dict]:
        rows = self.service.uow.results.search(term)
        return [dict(r, peer=self.info.id) for r in rows]

    def _forward_search(self, term, ttl, qid, exclude) -> List[dict]:
        results: List[dict] = []
        for p in list(self.known.values()):
            if p.id in exclude:
                continue
            try:
                reply = PeerProtocol.request(p.host, p.port, "SEARCH", term=term, ttl=ttl,
                                             query_id=qid, **{"from": self.info.id})
                results += reply.get("results", [])
            except OSError:
                self._event(f"Вузол {p.id} ({p.address}) недоступний — видалено")
                with self._lock:
                    self.known.pop(p.id, None)
        return results

    def _add_peer(self, info: PeerInfo) -> None:
        if info.id == self.info.id:
            return
        with self._lock:
            is_new = info.id not in self.known
            self.known[info.id] = info
        if is_new:
            self._event(f"Новий вузол {info.id} ({info.address})")

    def _event(self, text: str) -> None:
        self.events.append(text)
        del self.events[:-100]
