# Web Crawler — ТРПЗ, варіант 11

Веб-сканер: обходить сайт за посиланнями, розпізнає структуру сторінок, збирає
фрагменти тексту із заданим терміном, видаляє несемантичні елементи (рекламу,
JavaScript, стилі, трекери), зберігає результати в SQLite та експортує їх як
структурований набір HTML-файлів, веде статистику відвіданих сайтів і метадані.

Шаблони: **Proxy** (лаб. 4), **Chain of Responsibility** (лаб. 5), **Memento** (лаб. 6),
**Template Method** (лаб. 7), **Composite** (лаб. 8), **P2P** (лаб. 9),
а також **Repository** (лаб. 2).

## Запуск

Потрібен лише Python 3.9+ (сторонні залежності не потрібні).

```bash
python run.py --demo          # інтерфейс: http://127.0.0.1:8080, демо-сайт: http://127.0.0.1:8000
```

Другий P2P-вузол (в іншому терміналі):

```bash
python run.py --port 8081 --p2p-port 9002 --db node2.db --peer 127.0.0.1:9001
```

Тести:

```bash
python -m unittest discover -s tests -v
```

## Структура

| Файл | Призначення |
|---|---|
| `crawler/models.py` | доменні сутності |
| `crawler/db.py`, `crawler/repositories.py` | БД SQLite, шаблон Repository |
| `crawler/parsing.py` | розбір HTML у DOM, посилання, метадані |
| `crawler/fetchers.py` | **Proxy**: кеш, robots.txt, затримка, журнал |
| `crawler/cleaning.py` | **Chain of Responsibility**: очищення сторінок |
| `crawler/memento.py` | **Memento**: пауза/продовження, контрольні точки |
| `crawler/tasks.py` | **Template Method**: алгоритм обходу |
| `crawler/sitetree.py` | **Composite**: дерево сайту, експорт у HTML |
| `crawler/p2p/peer.py` | **P2P**: вузол мережі сканерів |
| `crawler/service.py` | сервісний шар (фонові сесії) |
| `crawler/web/app.py` | графічний інтерфейс (форми у браузері) |
| `demo_server.py`, `demo_site/` | локальний тестовий сайт |
