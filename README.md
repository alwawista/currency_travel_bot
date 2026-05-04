# Currency Travel Bot

**Travel wallet in Telegram**: создавайте поездки, фиксируйте расходы в локальной валюте и сразу видьте остаток в двух валютах.

Проект помогает путешественнику контролировать бюджет без таблиц и ручных пересчетов. Курсы подтягиваются через `exchangerate.host`, данные пользователя хранятся локально в SQLite.

---
Persistent storage module
---

This repository includes a standalone persistent storage module for the bot:

- `session_store.py` — SessionStore class (SQLite backend, in-memory LRU cache, idempotent expenses).
- `migrations.py` — simple migration runner with file locking (Linux only, uses fcntl).
- `currency_resolver.py` — helper to resolve currency codes from country names (optional fuzzy matching).
- Tests: `test_session_store.py`, `test_currency_resolver.py` (run with `pytest`).

Important notes and production limitations
- This storage implementation is intended for a single-process deployment (SQLite + fcntl).
- The migration locking uses `fcntl.flock` and thus is supported on Unix-like platforms. The module is tested on Linux.
- There are no background threads inside the store. Cleanup of old sessions must be scheduled externally (example below).
- Backups: keep regular copies of the SQLite file; do not rely on WAL without backups.
- Monitor metrics exported by `SessionStore.get_stats()` and include an external metrics exporter (Prometheus example below).
- The fuzzy country resolver is experimental — enable only with user confirmation and additional verification.
 - Optional dependency: `pycountry` can be used to improve normalization of country names.
   Install with `pip install pycountry` and enable by calling `resolve_currency(..., use_pycountry=True)`.

Installation & tests

1. Create a virtualenv and install dev deps:

```bash
python -m venv venv
source venv/bin/activate
pip install -U pip
pip install pytest
```

2. Run tests:

```bash
pytest
```

Example integration: APScheduler cleanup

```python
from apscheduler.schedulers.background import BackgroundScheduler
from session_store import SessionStore

store = SessionStore('/path/to/db.sqlite')

def cleanup_job():
    deleted = store.cleanup_old_sessions()
    print('deleted', deleted)

sched = BackgroundScheduler()
sched.add_job(cleanup_job, 'interval', minutes=30)
sched.start()
```

Prometheus metrics example (push metrics externally)

```python
from prometheus_client import Gauge

g = Gauge('sessions_cache_size_bytes', 'Cache size bytes')
stats = store.get_stats()
g.set(stats['cache_size_bytes'])
```

Migrations

- Apply migrations are run automatically by `SessionStore` on init.
- You can also call the `apply_migrations(conn, db_path, target_version)` function manually.
- Down migrations remove tables and do not preserve data — this is intentional.

Platform

- Linux recommended (due to fcntl usage).

Experimental fuzzy resolver

- `currency_resolver.resolve_currency(country_input, use_fuzzy=True)` may return fuzzy matches.
- It's experimental: log warnings and prefer to confirm with the user when a fuzzy match occurs.

Production recommendations

- Run only one process against the DB file.
- Schedule cleanup externally; do regular backups of the sqlite file.
- Export and monitor `SessionStore.get_stats()` with Prometheus/Grafana.
- Consider migrating to a client-server DB for multi-process production workloads.

Repository layout

Recommended structure for this project:

```
currency-travel-bot/
├── README.md
├── requirements.txt
├── .gitignore
├── bot.py
├── session_store.py
├── migrations.py
├── currency_resolver.py
├── current_api.py
├── database.py
├── tests/
│   ├── test_session_store.py
│   └── test_currency_resolver.py
└── docs/
    └── project_documentation.md
```

Continuous integration

A GitHub Actions workflow is included at `.github/workflows/pytest.yml` that runs `pytest` on push and pull requests to `main`/`master`.

How to contribute / branches

- Use feature branches for new work, keep `main` stable.
- Add tests for new functionality and ensure `pytest` passes locally before merging.


## Product Pitch

Пользователь открывает бота, создает путешествие (`Россия -> Италия`), вводит стартовую сумму в домашней валюте и сразу получает эквивалент в валюте поездки.  
Далее отправляет любые суммы трат обычными сообщениями, а бот:

- пересчитывает сумму в домашнюю валюту;
- предлагает подтверждение расхода кнопками;
- сохраняет операцию в историю;
- обновляет баланс в обеих валютах.

## Why This Product

- **Zero-friction UX** — расходы можно вводить как обычный текст (`125.5`), без сложных форм.
- **Dual-currency control** — баланс одновременно в валюте поездки и домашней валюте.
- **Trip-based structure** — несколько поездок на пользователя, быстрое переключение между ними.
- **Safe config** — токены и ключи берутся из переменных окружения через `load_dotenv()`.
- **MVP-ready architecture** — модульная структура для быстрого роста продукта.

## Core Features

- создание нового путешествия с валютной парой;
- автоматическое определение валюты по стране (базовый словарь);
- конвертация бюджета и расходов через API;
- ручное изменение курса (например, курс обменника на месте);
- история расходов по активному путешествию;
- inline-меню + slash-команды для навигации.

## User Flow

1. `/start` -> главное меню.
2. `Создать новое путешествие` -> страна выезда -> страна назначения.
3. Бот показывает курс и предлагает подтвердить или ввести вручную.
4. Пользователь вводит стартовый бюджет.
5. Любое число в чате = потенциальный расход.
6. `✅ Да` -> расход сохранен, баланс обновлен.

## Commands

- `/start` — вход в бота и меню
- `/newtrip` — запуск сценария создания поездки
- `/switch` — список поездок и выбор активной
- `/balance` — текущий остаток
- `/history` — последние расходы
- `/setrate` — ручная корректировка курса

## Tech Stack

- Python 3.10+
- [pytelegrambotapi](https://github.com/eternnoir/pyTelegramBotAPI)
- [requests](https://pypi.org/project/requests/)
- [python-dotenv](https://pypi.org/project/python-dotenv/)
- SQLite
- [exchangerate.host](https://exchangerate.host/)

## Project Structure

```text
currency-travel-bot/
├─ bot.py
├─ current_api.py
├─ database.py
├─ requirements.txt
├─ .env.example
├─ travel_finance_bot_lesson.md
└─ travel_finance_bot_methodical_guide.md
```

## Quick Start (Windows)

```bash
git clone <YOUR_REPO_URL>
cd currency-travel-bot
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Создайте `.env` по образцу `.env.example`:

```env
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
CURRENCY_API_KEY=your_currency_api_key
```

Запуск:

```bash
python bot.py
```

## Environment Variables

- `TELEGRAM_BOT_TOKEN` — токен бота от `@BotFather`
- `CURRENCY_API_KEY` — ключ `exchangerate.host`

> `.env` хранится локально и не коммитится. В репозитории оставляйте только `.env.example`.

## MVP Limits

- словарь стран/валют пока базовый;
- нет категорий расходов;
- нет экспорта отчетов.

## Product Roadmap

- расширенный country/currency mapping;
- категории расходов;
- экспорт в CSV;
- бюджетные лимиты и уведомления;
- аналитика и отчеты по поездкам.

## License

Учебный проект. При публикации в open source рекомендуется добавить `LICENSE` (например, MIT).
