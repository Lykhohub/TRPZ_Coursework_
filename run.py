"""Точка входу: запускає вузол веб-сканера з графічним інтерфейсом у браузері.

    python run.py                                    # UI: http://127.0.0.1:8080, P2P: 9001
    python run.py --port 8081 --p2p-port 9002 --db node2.db --peer 127.0.0.1:9001
    python run.py --demo                             # додатково запустити демо-сайт на :8000
"""
import argparse
import os
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from crawler.p2p.peer import Peer          # noqa: E402
from crawler.service import CrawlerService  # noqa: E402
from crawler.web.app import Views, serve    # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Web Crawler (КПІ, ТРПЗ, варіант 11)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080, help="порт веб-інтерфейсу")
    ap.add_argument("--db", default="crawler.db", help="файл бази даних SQLite")
    ap.add_argument("--export-dir", default="export")
    ap.add_argument("--p2p-port", type=int, default=9001, help="порт P2P-вузла (0 — вимкнути)")
    ap.add_argument("--peer", action="append", default=[], help="адреса відомого вузла host:port")
    ap.add_argument("--demo", action="store_true", help="запустити демо-сайт на порту 8000")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    if args.demo:
        import demo_server
        threading.Thread(target=demo_server.serve, args=(8000,), daemon=True).start()

    service = CrawlerService(args.db, export_dir=args.export_dir)
    peer = None
    if args.p2p_port:
        peer = Peer(service, args.host, args.p2p_port).start()
        for address in args.peer:
            host, port = address.rsplit(":", 1)
            try:
                peer.connect(host, int(port))
            except OSError as ex:
                print(f"Не вдалося підключитися до {address}: {ex}")

    httpd = serve(Views(service, peer), args.host, args.port, args.export_dir)
    url = f"http://{args.host}:{args.port}/"
    print(f"Web Crawler запущено: {url}  (Ctrl+C — вихід)")
    if peer:
        print(f"P2P-вузол {peer.info.id} на {peer.info.address}")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if peer:
            peer.stop()


if __name__ == "__main__":
    main()
