from __future__ import annotations

import time
import urllib.error
import urllib.request
import urllib.robotparser
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

USER_AGENT = "KPI-WebCrawler/1.0 (+lab project)"


@dataclass
class FetchResult:
    url: str
    status: int
    content_type: str = ""
    body: str = ""
    final_url: str = ""
    elapsed_ms: int = 0
    error: str = ""
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and not self.error

    @property
    def is_html(self) -> bool:
        return "html" in self.content_type.lower()


class PageFetcher(ABC):
    @abstractmethod
    def fetch(self, url: str) -> FetchResult: ...


class HttpPageFetcher(PageFetcher):
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout

    def fetch(self, url: str) -> FetchResult:
        started = time.perf_counter()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                charset = resp.headers.get_content_charset() or "utf-8"
                return FetchResult(url=url, status=resp.status, content_type=ctype,
                                   body=raw.decode(charset, errors="replace"),
                                   final_url=resp.geturl(),
                                   elapsed_ms=int((time.perf_counter() - started) * 1000))
        except urllib.error.HTTPError as e:
            return FetchResult(url=url, status=e.code, error=str(e.reason),
                               elapsed_ms=int((time.perf_counter() - started) * 1000))
        except Exception as e:
            return FetchResult(url=url, status=0, error=str(e),
                               elapsed_ms=int((time.perf_counter() - started) * 1000))


@dataclass
class FetchLogEntry:
    url: str
    status: int
    source: str
    elapsed_ms: int


class CachingFetcherProxy(PageFetcher):
    def __init__(self, real: PageFetcher, cache_ttl: float = 300.0,
                 delay_per_domain: float = 0.0, respect_robots: bool = True,
                 clock: Callable[[], float] = time.monotonic):
        self._real = real
        self._ttl = cache_ttl
        self._delay = delay_per_domain
        self._respect_robots = respect_robots
        self._clock = clock
        self._cache: Dict[str, tuple] = {}
        self._robots: Dict[str, Optional[urllib.robotparser.RobotFileParser]] = {}
        self._last_hit: Dict[str, float] = {}
        self.log: List[FetchLogEntry] = []
        self.hits = self.misses = self.blocked = 0

    def fetch(self, url: str) -> FetchResult:
        cached = self._cache.get(url)
        if cached and self._clock() - cached[0] < self._ttl:
            self.hits += 1
            result = cached[1]
            self.log.append(FetchLogEntry(url, result.status, "cache", 0))
            return FetchResult(**{**result.__dict__, "from_cache": True})

        if self._respect_robots and not self._allowed_by_robots(url):
            self.blocked += 1
            self.log.append(FetchLogEntry(url, 403, "robots", 0))
            return FetchResult(url=url, status=403, error="Заборонено robots.txt")

        self._wait_for_domain(url)
        self.misses += 1
        result = self._real.fetch(url)
        if result.ok:
            self._cache[url] = (self._clock(), result)
        self.log.append(FetchLogEntry(url, result.status, "network", result.elapsed_ms))
        return result

    def _allowed_by_robots(self, url: str) -> bool:
        parts = urlparse(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            robots = self._real.fetch(base + "/robots.txt")
            if robots.ok:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(robots.body.splitlines())
                self._robots[base] = rp
            else:
                self._robots[base] = None
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def _wait_for_domain(self, url: str) -> None:
        if self._delay <= 0:
            return
        domain = urlparse(url).netloc
        last = self._last_hit.get(domain)
        if last is not None:
            pause = self._delay - (self._clock() - last)
            if pause > 0:
                time.sleep(pause)
        self._last_hit[domain] = self._clock()

    def stats(self) -> dict:
        return {"cache_hits": self.hits, "network_requests": self.misses,
                "blocked_by_robots": self.blocked, "cached_pages": len(self._cache)}
