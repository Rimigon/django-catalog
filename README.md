# Django Catalog — импорт товаров из CSV

Небольшой Django-проект, который делает ровно одну вещь, но аккуратно:
**каталог товаров + безопасный импорт из CSV через management-команду**.

Стек: **Django 5.2 · PostgreSQL 16** (SQLite для локальных запусков) · **Docker / docker-compose**.

## Что внутри

- Модели `Product` (sku, name, price, stock, category, is_active) и `Category`.
- Django Admin для просмотра и ручной корректировки данных.
- Management-команда `import_products` — импорт CSV с защитой от ошибок.
- 9 тестов на импорт (валидные данные, идемпотентность, битые строки, dry-run).

## Почему импорт сделан так

Импорт данных — операция, которую делают многократно и где легко навредить.
Поэтому в команде заложены четыре принципа:

1. **Dry-run по умолчанию.** `--dry-run` проверяет данные и показывает отчёт,
   не записывая в БД ни строчки. Реальный импорт запускается только после
   проверки на реальном файле.
2. **Битая строка не валит всё.** Строка с ошибкой логируется с причиной и
   номером строки и пропускается, остальные импортируются.
3. **Идемпотентность.** Повторный запуск обновляет существующие товары
   (`update_or_create` по sku) — дубли не создаются, безопасно перезапускать
   после падения на середине.
4. **Одна транзакция.** Если что-то падает в процессе — откатывается всё,
   а не половина каталога.

Формат цены — как его присылают на практике: `1 299,99`, `1299.99`, `299,90`.

## Быстрый старт (локально, без Docker)

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate

# проверить данные, ничего не записывая:
python manage.py import_products --file data/sample_products.csv --dry-run

# реальный импорт:
python manage.py import_products --file data/sample_products.csv

# повторный запуск — ничего не задвоится, только обновит:
python manage.py import_products --file data/sample_products.csv

# посмотреть, что пропущено и почему (для битого файла):
python manage.py import_products --file data/sample_products_broken.csv --verbosity 2
```

Пример вывода (файл с ошибками):

```text
WARNING Строка 3 пропущена: пустой sku
WARNING Строка 4 пропущена: цена 'abc' не является числом
WARNING Строка 5 пропущена: дубликат sku 'A1' внутри файла
Импорт завершён. Обработано строк: 5 | создано: 1 | обновлено: 0 | пропущено: 4
```

Админка: `python manage.py runserver` → <http://127.0.0.1:8000/admin/>
(суперпользователь: `python manage.py createsuperuser`).

## Запуск с PostgreSQL через Docker

```bash
docker compose up --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py import_products --file data/sample_products.csv --dry-run
```

`DATABASE_URL` в compose-файле переключает проект с SQLite на PostgreSQL 16 —
это единственная разница в конфигурации.

## Тесты

```bash
python manage.py test
```

Покрыто: создание товаров и категорий, парсинг форматов цен, идемпотентность
повторного запуска, пропуск битых строк, dry-run без записи в БД, отсутствие
обязательной колонки, пустой файл, импорт приложенного примера.

Статическая проверка типов (опционально):

```bash
pip install -r requirements-dev.txt
pyright
```

## Структура

```text
django-catalog/
├── config/          # настройки, urls, wsgi/asgi
├── catalog/
│   ├── models.py    # Product, Category
│   ├── admin.py     # админка
│   ├── management/commands/import_products.py   # ядро импорта
│   └── tests/test_import_products.py            # 9 тестов
├── data/            # примеры: хороший и битый CSV
├── Dockerfile
└── docker-compose.yml   # postgres + web
```

## Чего здесь нет (осознанно)

API, авторизация, фронтенд — проект собран как минимальный, но честный
пример работы с Django ORM, миграциями, management-командами и данными.
В реальной системе рядом с этим каталогом стояли бы DRF-эндпоинты,
Celery и обработка заявок — но это уже следующий слой.
