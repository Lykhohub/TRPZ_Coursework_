"""Локальний демонстраційний сайт для перевірки сканера без інтернету.

    python demo_server.py            # http://127.0.0.1:8000/

Сторінки навмисно містять рекламу, скрипти, стилі, трекери та приховані
блоки, щоб було видно роботу ланцюжка очищення; є також 404 і редирект.
"""
import argparse
import http.server
import os
import socketserver

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_site")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def do_GET(self):
        if self.path == "/old-news":
            self.send_response(301)
            self.send_header("Location", "/news/")
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        pass


def serve(port: int = 8000):
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("127.0.0.1", port), Handler) as httpd:
        print(f"Демо-сайт: http://127.0.0.1:{port}/")
        httpd.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    serve(ap.parse_args().port)
