"""Графічний інтерфейс користувача — локальний веб-застосунок (відкривається в браузері).

Форми:
  /            — «Нове сканування» + список сесій
  /session     — «Результати сканування»: журнал, знайдені фрагменти, дерево сайту,
                 пауза/продовження/знімки, експорт у HTML
  /stats       — «Статистика відвіданих сайтів»
  /peers       — «P2P-мережа»: вузли, розподілений пошук, доручення сканування
"""
from __future__ import annotations

import html
import json
import os
import posixpath
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from ..service import CrawlerService

e = html.escape

CSS = """
*{box-sizing:border-box} body{font:15px/1.45 system-ui,Segoe UI,Arial,sans-serif;margin:0;background:#f4f6f8;color:#1d2733}
header{background:#1f3b57;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}
header b{font-size:18px} header a{color:#cfe3f7;text-decoration:none;margin-right:16px} header a:hover{color:#fff}
main{max-width:1150px;margin:20px auto;padding:0 20px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:8px;padding:16px 20px;margin-bottom:18px}
h1{font-size:22px;margin:4px 0 14px} h2{font-size:17px;margin:0 0 12px}
table{border-collapse:collapse;width:100%} th,td{border-bottom:1px solid #e6ebf0;padding:6px 8px;text-align:left;vertical-align:top;font-size:14px}
th{background:#f0f3f7;font-weight:600}
label{display:block;font-size:13px;color:#566;margin-bottom:3px}
input,select{padding:7px 9px;border:1px solid #c5cfd9;border-radius:5px;font:inherit;width:100%}
.grid{display:grid;grid-template-columns:2fr 1fr 1fr 1fr 1fr;gap:12px;align-items:end}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:18px}
button,.btn{background:#2a6db0;color:#fff;border:0;border-radius:5px;padding:8px 14px;font:inherit;cursor:pointer;text-decoration:none;display:inline-block}
button.gray{background:#6b7785} button.green{background:#2f8a4c}
.badge{padding:2px 8px;border-radius:10px;font-size:12px;color:#fff;background:#888}
.running{background:#2a6db0}.finished{background:#2f8a4c}.paused{background:#c98a14}.failed{background:#b33}.new{background:#888}
pre{background:#0f1720;color:#c8e1c8;padding:10px;border-radius:6px;max-height:260px;overflow:auto;font-size:12.5px}
.tree ul{list-style:none;padding-left:18px;margin:2px 0}.tree li{margin:2px 0}.tree small{color:#678}
.muted{color:#678;font-size:13px} .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
blockquote{margin:4px 0;padding:4px 10px;border-left:3px solid #2a6db0;background:#f5f8fc;font-size:13.5px}
mark{background:#ffe28a}
"""


def layout(title: str, body: str, refresh: bool = False) -> str:
    meta = '<meta http-equiv="refresh" content="2">' if refresh else ""
    return f"""<!doctype html><html lang="uk"><head><meta charset="utf-8">{meta}
<title>{e(title)} — Web Crawler</title><style>{CSS}</style></head><body>
<header><b>🕷 Web Crawler</b><nav><a href="/">Нове сканування</a><a href="/stats">Статистика</a>
<a href="/peers">P2P-мережа</a></nav></header><main>{body}</main></body></html>"""


def badge(status: str) -> str:
    names = {"new": "нова", "running": "виконується", "paused": "на паузі",
             "finished": "завершено", "failed": "помилка"}
    return f'<span class="badge {status}">{names.get(status, status)}</span>'


def highlight(text: str, term: str) -> str:
    if not term:
        return e(text)
    out, low, t = [], text.lower(), term.lower()
    i = 0
    while True:
        j = low.find(t, i)
        if j < 0:
            out.append(e(text[i:]))
            break
        out.append(e(text[i:j]) + "<mark>" + e(text[j:j + len(term)]) + "</mark>")
        i = j + len(term)
    return "".join(out)


class Views:
    def __init__(self, service: CrawlerService, peer=None):
        self.s = service
        self.peer = peer

    # ---------- Форма 1: нове сканування ----------
    def index(self) -> str:
        rows = "".join(
            f"<tr><td>#{x.id}</td><td><a href='/session?id={x.id}'>{e(x.start_url)}</a></td>"
            f"<td>{e(x.term) or '—'}</td><td>{'пошук терміна' if x.task_type == 'term' else 'структура'}</td>"
            f"<td>{x.pages_count}</td><td>{badge(x.status)}</td><td class='muted'>{e(x.started_at)}</td></tr>"
            for x in self.s.sessions()) or "<tr><td colspan=7 class='muted'>Ще немає сканувань</td></tr>"
        return layout("Нове сканування", f"""
<h1>Нове сканування</h1>
<div class="card"><form method="post" action="/start"><div class="grid">
 <div><label>Стартова адреса</label><input name="url" value="http://127.0.0.1:8000/" required></div>
 <div><label>Шуканий термін</label><input name="term" value="Python"></div>
 <div><label>Тип задачі</label><select name="task_type">
   <option value="term">Пошук терміна</option><option value="structure">Структура сайту</option></select></div>
 <div><label>Глибина</label><input name="max_depth" type="number" min="0" max="10" value="3"></div>
 <div><label>Макс. сторінок</label><input name="max_pages" type="number" min="1" max="1000" value="40"></div>
</div><p><button>▶ Почати сканування</button></p></form></div>
<div class="card"><h2>Історія сканувань</h2><table>
<tr><th>№</th><th>Адреса</th><th>Термін</th><th>Задача</th><th>Сторінок</th><th>Статус</th><th>Початок</th></tr>
{rows}</table></div>""")

    # ---------- Форма 2: результати сканування ----------
    def session(self, sid: int) -> str:
        x = self.s.session(sid)
        if x is None:
            return layout("Не знайдено", "<h1>Сесію не знайдено</h1>")
        running = self.s.is_running(sid)
        results = self.s.results(sid)
        pages = self.s.pages(sid)
        res_html = "".join(
            f"<tr><td>{r.occurrences}</td><td>"
            + "".join(f"<blockquote>{highlight(sn, x.term)}</blockquote>" for sn in r.snippet.split(' … '))
            + f"</td><td><a href='{e(p.url)}' target=_blank>{e(p.title or p.url)}</a></td></tr>"
            for r in results for p in pages if p.id == r.page_id) \
            or "<tr><td colspan=3 class='muted'>Немає збігів</td></tr>"
        page_rows = "".join(
            f"<tr><td>{p.status_code}</td><td>{p.depth}</td><td><a href='{e(p.url)}' target=_blank>{e(p.url)}</a></td>"
            f"<td>{e(p.title)}</td><td>{p.size_bytes}</td></tr>" for p in pages)
        cleaning = "".join(f"<tr><td>{e(k)}</td><td>{v}</td></tr>"
                           for k, v in sorted(self.s.cleaning_summary(sid).items()))
        checkpoints = list(self.s.checkpoints(sid))
        cp_html = "".join(
            f"<form method=post action='/resume' style='display:inline'><input type=hidden name=id value={sid}>"
            f"<input type=hidden name=checkpoint value={i}><button class='gray' title='{e(m.created_at)}'>"
            f"↶ {e(m.label)}</button></form> " for i, m in enumerate(checkpoints)) \
            or "<span class='muted'>Знімків ще немає (створюються кожні 5 сторінок і при паузі)</span>"
        tree = self.s.site_tree(sid)
        controls = (f"<form method=post action='/pause'><input type=hidden name=id value={sid}>"
                    f"<button class='gray'>⏸ Пауза</button></form>") if running else \
                   (f"<form method=post action='/resume'><input type=hidden name=id value={sid}>"
                    f"<button>▶ Продовжити з останнього знімка</button></form>"
                    if x.status in ("paused", "failed") else "")
        export = (f"<form method=post action='/export'><input type=hidden name=id value={sid}>"
                  f"<button class='green'>⇩ Експорт у HTML-файли</button></form>")
        log = "\n".join(self.s.log(sid)[-200:])
        return layout(f"Сесія #{sid}", f"""
<h1>Сесія #{sid} {badge(x.status)}</h1>
<div class="card"><div class="row">
 <div style="flex:1"><b>{e(x.start_url)}</b><div class="muted">термін: «{e(x.term) or '—'}» · глибина {x.max_depth}
 · ліміт {x.max_pages} · оброблено сторінок: {x.pages_count} · початок {e(x.started_at)}
 {(' · завершено ' + e(x.finished_at)) if x.finished_at else ''}</div></div>
 {controls}{export}</div>
 <p style="margin-bottom:0"><b>Контрольні точки (Memento):</b> {cp_html}</p></div>
<div class="grid2">
 <div class="card"><h2>Журнал</h2><pre>{e(log) or '…'}</pre></div>
 <div class="card"><h2>Структура сайту (Composite)</h2>
  <p class="muted">Сторінок: {tree.count_pages()} · обсяг {tree.total_size()} байт · збігів: {tree.total_matches()}</p>
  <div class="tree"><ul>{tree.render() if tree.count_pages() else ''}</ul></div></div>
</div>
<div class="card"><h2>Знайдені фрагменти з терміном «{e(x.term)}»</h2>
<table><tr><th>К-сть</th><th>Фрагменти</th><th>Сторінка</th></tr>{res_html}</table></div>
<div class="grid2">
 <div class="card"><h2>Видалені несемантичні елементи (Chain of Responsibility)</h2>
  <table><tr><th>Обробник</th><th>Видалено</th></tr>{cleaning}</table></div>
 <div class="card"><h2>Завантаження (Proxy)</h2><table>
  {''.join(f'<tr><td>{e(k)}</td><td>{v}</td></tr>' for k, v in self.s.fetch_stats().items())}</table></div>
</div>
<div class="card"><h2>Відвідані сторінки</h2><table>
<tr><th>HTTP</th><th>Глиб.</th><th>URL</th><th>Заголовок</th><th>Байт</th></tr>{page_rows}</table></div>
""", refresh=running)

    # ---------- Форма 3: статистика ----------
    def stats(self) -> str:
        sites = "".join(f"<tr><td>{e(s.domain)}</td><td>{s.pages_visited}</td><td>{s.errors_count}</td>"
                        f"<td>{e(s.first_visit)}</td><td>{e(s.last_visit)}</td></tr>"
                        for s in self.s.site_stats())
        sessions = self.s.sessions()
        total_pages = sum(x.pages_count for x in sessions)
        return layout("Статистика", f"""<h1>Статистика відвіданих сайтів</h1>
<div class="card"><div class="row"><div>Сесій: <b>{len(sessions)}</b></div><div>Сторінок: <b>{total_pages}</b></div>
<div>Сайтів: <b>{len(self.s.site_stats())}</b></div></div></div>
<div class="card"><table><tr><th>Домен</th><th>Відвідано сторінок</th><th>Помилок</th><th>Перший візит</th>
<th>Останній візит</th></tr>{sites}</table></div>""")

    # ---------- Форма 4: P2P ----------
    def peers(self, search_term: str = "", results: Optional[list] = None, message: str = "") -> str:
        if self.peer is None:
            return layout("P2P", "<h1>P2P вимкнено</h1><p>Запустіть з параметром --p2p-port</p>")
        p = self.peer
        known = "".join(f"<tr><td>{e(k)}</td><td>{e(v.address)}</td><td>"
                        f"<form method=post action='/peers/delegate' class=row>"
                        f"<input type=hidden name=peer value='{e(k)}'><input name=url placeholder='URL для сканування' "
                        f"style='width:260px'><input name=term placeholder='термін' style='width:110px'>"
                        f"<button>Доручити</button></form></td></tr>" for k, v in p.known.items()) \
            or "<tr><td colspan=3 class='muted'>Немає підключених вузлів</td></tr>"
        res = ""
        if results is not None:
            res = "<div class='card'><h2>Результати пошуку в мережі: «%s» (%d)</h2><table>" \
                  "<tr><th>Вузол</th><th>Фрагмент</th><th>Сторінка</th></tr>%s</table></div>" % (
                      e(search_term), len(results),
                      "".join(f"<tr><td>{e(r['peer'])}</td><td>{highlight(r['snippet'][:300], search_term)}</td>"
                              f"<td><a href='{e(r['url'])}'>{e(r['title'] or r['url'])}</a></td></tr>"
                              for r in results))
        events = "\n".join(p.events[-30:])
        return layout("P2P-мережа", f"""<h1>P2P-мережа сканерів</h1>
<div class="card">Цей вузол: <b>{e(p.info.id)}</b> · {e(p.info.address)} {('· ' + e(message)) if message else ''}</div>
<div class="grid2">
 <div class="card"><h2>Підключитися до вузла</h2><form method=post action="/peers/connect" class="row">
  <input name="address" placeholder="127.0.0.1:9002" value="" style="width:220px"><button>Підключитися</button></form></div>
 <div class="card"><h2>Розподілений пошук</h2><form method=post action="/peers/search" class="row">
  <input name="term" value="{e(search_term)}" placeholder="термін" style="width:220px"><button>Шукати в мережі</button></form></div>
</div>
{res}
<div class="card"><h2>Відомі вузли</h2><table><tr><th>ID</th><th>Адреса</th><th>Доручити сканування</th></tr>{known}</table></div>
<div class="card"><h2>Події вузла</h2><pre>{e(events)}</pre></div>""")


def make_handler(views: Views, export_dir: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body: str, code: int = 200, ctype="text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, location: str):
            self.send_response(303)
            self.send_header("Location", location)
            self.end_headers()

        def _form(self) -> dict:
            length = int(self.headers.get("Content-Length", 0))
            return {k: v[0] for k, v in urllib.parse.parse_qs(
                self.rfile.read(length).decode("utf-8"), keep_blank_values=True).items()}

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            if url.path == "/":
                return self._send(views.index())
            if url.path == "/session":
                return self._send(views.session(int(q.get("id", 0))))
            if url.path == "/stats":
                return self._send(views.stats())
            if url.path == "/peers":
                return self._send(views.peers())
            if url.path.startswith("/files/"):
                return self._serve_file(url.path[len("/files/"):])
            self._send(layout("404", "<h1>404 — сторінку не знайдено</h1>"), 404)

        def _serve_file(self, rel: str):
            rel = posixpath.normpath(urllib.parse.unquote(rel)).lstrip("/")
            path = os.path.abspath(os.path.join(export_dir, rel))
            if not path.startswith(os.path.abspath(export_dir)) or not os.path.isfile(path):
                return self._send("Not found", 404, "text/plain; charset=utf-8")
            with open(path, encoding="utf-8") as f:
                self._send(f.read())

        def do_POST(self):
            f = self._form()
            s = views.s
            try:
                if self.path == "/start":
                    x = s.start(f["url"], f.get("term", ""), f.get("task_type", "term"),
                                int(f.get("max_depth", 2)), int(f.get("max_pages", 30)))
                    return self._redirect(f"/session?id={x.id}")
                if self.path == "/pause":
                    s.pause(int(f["id"]))
                    return self._redirect(f"/session?id={f['id']}")
                if self.path == "/resume":
                    cp = int(f["checkpoint"]) if f.get("checkpoint") else None
                    s.resume(int(f["id"]), checkpoint=cp)
                    return self._redirect(f"/session?id={f['id']}")
                if self.path == "/export":
                    target = s.export(int(f["id"]))
                    rel = os.path.relpath(target, export_dir).replace(os.sep, "/")
                    return self._redirect(f"/files/{rel}/index.html")
                if self.path == "/peers/connect":
                    host, port = f["address"].rsplit(":", 1)
                    added = views.peer.connect(host.strip(), int(port))
                    return self._send(views.peers(message=f"Підключено, нових вузлів: {len(added)}"))
                if self.path == "/peers/search":
                    results = views.peer.search_network(f["term"])
                    return self._send(views.peers(f["term"], results))
                if self.path == "/peers/delegate":
                    r = views.peer.delegate_crawl(f["peer"], f["url"], f.get("term", ""))
                    return self._send(views.peers(message=f"Вузол {r.get('peer')} прийняв завдання, "
                                                          f"сесія #{r.get('session_id')}"))
            except Exception as ex:
                return self._send(layout("Помилка", f"<h1>Помилка</h1><p>{e(str(ex))}</p>"
                                                    f"<p><a href='javascript:history.back()'>Назад</a></p>"), 400)
            self._send(layout("404", "<h1>404</h1>"), 404)

    return Handler


def serve(views: Views, host: str, port: int, export_dir: str) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(views, export_dir))
    return httpd
