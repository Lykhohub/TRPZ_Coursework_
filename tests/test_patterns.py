"""Модульні тести: по одному набору на кожен шаблон проєктування.
Запуск:  python -m unittest discover -s tests -v
"""
import os
import shutil
import tempfile
import unittest
from collections import Counter

from crawler.cleaning import AdHandler, PageCleaner, ScriptHandler, StyleHandler
from crawler.db import Database
from crawler.fetchers import CachingFetcherProxy, FetchResult, PageFetcher
from crawler.memento import CrawlHistory, CrawlMemento
from crawler.models import CrawlSession, Page, Site
from crawler.parsing import extract_links, parse_html
from crawler.repositories import UnitOfWork
from crawler.sitetree import PageLeaf, SiteSection, build_site_tree
from crawler.tasks import SiteStructureTask, TermSearchTask

SITE = {
    "http://t.local/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /secret/"),
    "http://t.local/": (200, "text/html", '<html><head><title>Home</title></head><body>'
                        '<script>x()</script><div class="ad">BUY</div><p>Python is great.</p>'
                        '<a href="/a.html">A</a> <a href="/docs/b.html">B</a> <a href="/secret/x.html">S</a>'
                        '<a href="http://other.com/">ext</a></body></html>'),
    "http://t.local/a.html": (200, "text/html", "<title>A</title><body><h1>Page A</h1><p>No term.</p>"
                              '<a href="/">home</a></body>'),
    "http://t.local/docs/b.html": (200, "text/html", "<title>B</title><body><h2>Docs</h2>"
                                   "<p>Python docs. Python again!</p></body>"),
}


class FakeFetcher(PageFetcher):
    """Підставний RealSubject без мережі; рахує звернення."""
    def __init__(self):
        self.calls = Counter()

    def fetch(self, url):
        self.calls[url] += 1
        status, ctype, body = SITE.get(url, (404, "text/html", ""))
        return FetchResult(url=url, status=status, content_type=ctype, body=body, final_url=url,
                           error="" if status == 200 else "Not Found")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.uow = UnitOfWork(Database(os.path.join(self.tmp, "t.db")))

    def tearDown(self):
        self.uow.db.close()
        shutil.rmtree(self.tmp)


class RepositoryTests(Base):
    def test_crud(self):
        site = self.uow.sites.add(Site(domain="example.com"))
        self.assertIsNotNone(site.id)
        site.pages_visited = 5
        self.uow.sites.update(site)
        self.assertEqual(self.uow.sites.get(site.id).pages_visited, 5)
        self.assertEqual(self.uow.sites.get_or_create("example.com").id, site.id)
        self.uow.sites.delete(site.id)
        self.assertIsNone(self.uow.sites.get(site.id))

    def test_cascade_delete(self):
        s = self.uow.sessions.add(CrawlSession(start_url="http://t/"))
        site = self.uow.sites.get_or_create("t")
        page = self.uow.pages.add(Page(session_id=s.id, site_id=site.id, url="http://t/", status_code=200))
        from crawler.models import SearchResult
        self.uow.results.add(SearchResult(session_id=s.id, page_id=page.id, term="x", snippet="x y"))
        self.uow.sessions.delete(s.id)
        self.assertEqual((len(self.uow.pages.list()), len(self.uow.results.list())), (0, 0))
        self.assertIsNotNone(self.uow.sites.get(site.id))      # сайт не залежить від сесії

    def test_special_queries(self):
        site = self.uow.sites.get_or_create("a.com")
        for _ in range(3):
            self.uow.sites.register_visit(site)
        self.uow.sites.register_visit(self.uow.sites.get_or_create("b.com"), error=True)
        top = self.uow.sites.top_sites()
        self.assertEqual([x.domain for x in top], ["a.com", "b.com"])
        self.assertEqual(top[1].errors_count, 1)


class ProxyTests(unittest.TestCase):
    def test_cache_and_robots(self):
        real = FakeFetcher()
        proxy = CachingFetcherProxy(real)
        self.assertTrue(proxy.fetch("http://t.local/").ok)
        self.assertTrue(proxy.fetch("http://t.local/").from_cache)      # другий раз — з кешу
        self.assertEqual(real.calls["http://t.local/"], 1)
        blocked = proxy.fetch("http://t.local/secret/x.html")
        self.assertEqual(blocked.status, 403)
        self.assertEqual(real.calls["http://t.local/secret/x.html"], 0)  # до реального об'єкта не дійшло

    def test_cache_expires(self):
        now = [0.0]
        real = FakeFetcher()
        proxy = CachingFetcherProxy(real, cache_ttl=10, respect_robots=False, clock=lambda: now[0])
        proxy.fetch("http://t.local/")
        now[0] = 11
        proxy.fetch("http://t.local/")
        self.assertEqual(real.calls["http://t.local/"], 2)


class ChainTests(unittest.TestCase):
    def test_chain_removes_junk(self):
        doc = parse_html('<body onclick="x()"><script>a()</script><style>p{}</style>'
                         '<div id="banner-top">ad</div><iframe src="//doubleclick.net"></iframe>'
                         '<p hidden>h</p><!-- c --><p>Text</p></body>')
        report = PageCleaner().clean(doc)
        self.assertEqual(doc.get_text().strip(), "Text")
        for name in ("ScriptHandler", "StyleHandler", "AdHandler", "TrackerHandler",
                     "HiddenHandler", "CommentHandler", "EventAttributes"):
            self.assertEqual(report[name], 1, name)

    def test_first_handler_wins(self):
        # <script class="ad"> підходить двом обробникам, але видаляє лише перший у ланцюжку
        chain = ScriptHandler()
        chain.set_next(StyleHandler()).set_next(AdHandler())
        doc = parse_html('<script class="ad"></script>')
        report = PageCleaner(chain).clean(doc)
        self.assertEqual(report, Counter({"ScriptHandler": 1}))


class TemplateMethodAndMementoTests(Base):
    def _session(self, **kw):
        return self.uow.sessions.add(CrawlSession(start_url="http://t.local/", max_depth=3, **kw))

    def test_term_search(self):
        s = self._session(term="python")
        task = TermSearchTask(s, CachingFetcherProxy(FakeFetcher()), self.uow)
        self.assertEqual(task.run(), "finished")
        urls = {p.url for p in self.uow.pages.by_session(s.id)}
        self.assertIn("http://t.local/docs/b.html", urls)
        self.assertNotIn("http://other.com/", urls)                   # чужий домен не скануємо
        self.assertEqual(task.state.matches, 3)
        self.assertEqual(len(self.uow.results.by_session(s.id)), 2)

    def test_structure_task(self):
        s = self._session(task_type="structure")
        SiteStructureTask(s, FakeFetcher(), self.uow).run()
        b = [p for p in self.uow.pages.by_session(s.id) if p.url.endswith("b.html")][0]
        self.assertIn('"outline": [{"level": 2, "text": "Docs"}]', b.meta_json)

    def test_pause_and_resume_from_memento(self):
        s = self._session(term="python")
        history = CrawlHistory()
        t1 = TermSearchTask(s, FakeFetcher(), self.uow, history=history)
        calls = iter([False, True])                       # одна сторінка, потім пауза
        self.assertEqual(t1.run(should_stop=lambda: next(calls, True)), "paused")
        self.assertEqual(t1.state.pages_done, 1)
        self.assertEqual(len(history), 1)
        # новий об'єкт задачі відновлюється зі знімка, збереженого в БД
        saved = CrawlMemento.deserialize(self.uow.sessions.get(s.id).state_json)
        t2 = TermSearchTask(s, FakeFetcher(), self.uow)
        t2.restore_state(saved)
        self.assertEqual(t2.run(), "finished")
        self.assertEqual(t2.state.pages_done, 3)
        self.assertEqual(len(self.uow.pages.by_session(s.id)), 4)   # 3 сторінки + /secret/ (404, без проксі)
        self.assertEqual(t2.state.matches, 3)

    def test_rollback(self):
        h = CrawlHistory()
        s = self._session(term="python")
        t = TermSearchTask(s, FakeFetcher(), self.uow, history=h)
        t.checkpoint("a"); t.state.pages_done = 7; t.checkpoint("b")
        t.restore_state(h.rollback_to(0))
        self.assertEqual(t.state.pages_done, 0)
        self.assertEqual(len(h), 1)


class CompositeTests(Base):
    def test_tree(self):
        mk = lambda i, url, size: Page(session_id=1, site_id=1, url=url, title=url, status_code=200,
                                       size_bytes=size, id=i)
        pages = [mk(1, "http://t/", 10), mk(2, "http://t/docs/a.html", 20),
                 mk(3, "http://t/docs/api/b.html", 30), mk(4, "http://t/blog/c.html", 40)]
        root = build_site_tree(pages, matches={2: 3, 3: 1})
        self.assertEqual(root.count_pages(), 4)
        self.assertEqual(root.total_size(), 100)
        self.assertEqual(root.total_matches(), 4)
        docs = root.get_section("docs")
        self.assertEqual((docs.count_pages(), docs.total_size()), (2, 50))  # однаково для піддерева
        leaf = PageLeaf(pages[0])
        self.assertEqual(leaf.count_pages(), 1)                              # і для листка
        files = root.export(os.path.join(self.tmp, "out"))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "out", "docs", "api", "index.html")))
        self.assertEqual(len([f for f in files if os.path.basename(f) == "index.html"]), 4)


class ParsingTests(unittest.TestCase):
    def test_links(self):
        doc = parse_html('<a href="/x#top">x</a><a href="mailto:a@b">m</a><a href="https://e.com/y">y</a>')
        self.assertEqual(extract_links(doc, "http://t/"), [("http://t/x", "x"), ("https://e.com/y", "y")])


class P2PTests(Base):
    def test_search_across_peers(self):
        from crawler.p2p.peer import Peer
        from crawler.service import CrawlerService
        a = Peer(CrawlerService(os.path.join(self.tmp, "a.db"), fetcher=FakeFetcher()), port=9301, peer_id="A").start()
        b = Peer(CrawlerService(os.path.join(self.tmp, "b.db"), fetcher=FakeFetcher()), port=9302, peer_id="B").start()
        try:
            b.connect("127.0.0.1", 9301)
            self.assertIn("A", b.known)
            self.assertIn("B", a.known)                            # A дізнався про B з HELLO
            a.service.start("http://t.local/", term="python", wait=True)
            results = b.search_network("python")
            self.assertTrue(results and all(r["peer"] == "A" for r in results))
        finally:
            a.stop(); b.stop()


if __name__ == "__main__":
    unittest.main()
