"""Импорт товаров из CSV в каталог.

Колонки (первая строка — заголовок)::

    sku,name,price,category,stock

Ожидаемый формат price — число с запятой или точкой, пробелы тысяч
допускаются ("1 299,99", "1299.99", "299,90").

Поведение:

* битая строка не валит весь импорт — строка логируется с причиной и
  пропускается, импорт продолжается;
* повторный запуск безопасен: товар с существующим sku обновляется,
  дубли не создаются (идемпотентность);
* ``--dry-run`` — только проверка и отчёт, в БД ничего не пишется;
* категория создаётся автоматически при первом упоминании;
* весь импорт выполняется в одной транзакции: если что-то падает на
  середине — откатывается всё, а не половина.
"""

import csv
import logging
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import Category, Product

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ("sku", "name", "price")
OPTIONAL_COLUMNS = ("category", "stock", "description")


class Command(BaseCommand):
    help = "Импорт товаров из CSV (sku,name,price,category,stock)"

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Путь к CSV-файлу")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Проверить данные и показать отчёт, ничего не записывая в БД",
        )

    def handle(self, *args, **options):
        path = options["file"]
        dry_run = options["dry_run"]
        verbosity = options["verbosity"]

        try:
            rows = self._read_rows(path)
        except (FileNotFoundError, PermissionError) as exc:
            raise CommandError(f"Не удалось открыть файл: {path} ({exc})") from exc
        except csv.Error as exc:
            raise CommandError(f"Ошибка чтения CSV: {exc}") from exc

        # Фаза 1: разбор и валидация без единого обращения к БД.
        valid, skipped = self._parse_rows(rows, verbosity)

        # Фаза 2: запись — только если не dry-run.
        created = updated = 0
        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"Dry-run: {len(valid)} валидных строк(и), {len(skipped)} пропущено. "
                    "В БД ничего не записано."
                )
            )
        elif valid:
            created, updated = self._persist(valid, verbosity)

        self._print_summary(len(rows), created, updated, skipped, dry_run)

    # ------------------------------------------------------------------ helpers

    def _read_rows(self, path):
        # utf-8-sig снимает BOM, который Excel добавляет в UTF-8 CSV.
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            missing = [
                c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])
            ]
            if missing:
                raise CommandError(
                    f"В CSV нет обязательных колонок: {', '.join(missing)}. "
                    f"Ожидаются: {', '.join(REQUIRED_COLUMNS + OPTIONAL_COLUMNS)}"
                )
            rows = list(reader)
        # Номер строки в исходном файле (строка 1 — заголовок), для отчётов.
        for idx, row in enumerate(rows, start=2):
            row["line_num"] = idx
        return rows

    def _parse_rows(self, rows, verbosity):
        """Возвращает (валидные_строки, список_ошибок). БД не касается."""
        valid, errors = [], []
        seen_skus = set()

        for row in rows:
            line = row.get("line_num", "?")
            sku = (row.get("sku") or "").strip()

            if not sku:
                errors.append((line, "пустой sku"))
                continue
            if sku in seen_skus:
                errors.append((line, f"дубликат sku '{sku}' внутри файла"))
                continue

            try:
                price = self._parse_price(row.get("price"))
                stock = self._parse_stock(row.get("stock"))
            except (InvalidOperation, ValueError) as exc:
                errors.append((line, str(exc)))
                continue

            seen_skus.add(sku)
            valid.append(
                {
                    "sku": sku,
                    "name": (row.get("name") or "").strip(),
                    "price": price,
                    "stock": stock,
                    "category": (row.get("category") or "").strip() or None,
                    "description": (row.get("description") or "").strip(),
                }
            )

        for line, reason in errors:
            logger.warning("Строка %s пропущена: %s", line, reason)
            if verbosity >= 2:
                self.stdout.write(self.style.WARNING(f"  строка {line}: {reason}"))

        return valid, errors

    @staticmethod
    def _parse_price(raw):
        """'1 299,99' | '1299.99' | '299,90' -> Decimal('1299.99')."""
        value = (raw or "").strip().replace("\u00a0", "").replace(" ", "")
        if not value:
            raise ValueError("пустая цена")
        if "," in value:  # русский формат: 1.299,99
            value = value.replace(".", "").replace(",", ".")
        try:
            price = Decimal(value)
        except InvalidOperation:
            raise ValueError(f"цена '{raw.strip()}' не является числом") from None
        if price < 0:
            raise ValueError("цена не может быть отрицательной")
        return price

    @staticmethod
    def _parse_stock(raw):
        value = (raw or "").strip()
        if not value:
            return 0
        normalized = value.replace(",", ".")
        try:
            if any(c in normalized for c in "."):
                stock = int(float(normalized))
            else:
                stock = int(normalized)
        except ValueError:
            raise ValueError(f"остаток '{raw.strip()}' не является числом") from None
        if stock < 0:
            raise ValueError("остаток не может быть отрицательным")
        return stock

    def _persist(self, valid, verbosity):
        created = updated = 0
        try:
            with transaction.atomic():
                for item in valid:
                    category = None
                    if item["category"]:
                        category, _ = Category.objects.get_or_create(
                            name=item["category"]
                        )
                    _, was_created = Product.objects.update_or_create(
                        sku=item["sku"],
                        defaults={
                            "name": item["name"],
                            "price": item["price"],
                            "stock": item["stock"],
                            "category": category,
                            "description": item["description"],
                        },
                    )
                    created += int(was_created)
                    updated += int(not was_created)
                    if verbosity >= 2:
                        action = "создан" if was_created else "обновлён"
                        self.stdout.write(f"  {action}: {item['sku']} — {item['name']}")
        except Exception as exc:
            raise CommandError(
                f"Импорт прерван, все изменения откачены: {exc}"
            ) from exc
        return created, updated

    def _print_summary(self, processed, created, updated, skipped, dry_run):
        base = (
            f"Обработано строк: {processed} | создано: {created} | "
            f"обновлено: {updated} | пропущено: {len(skipped)}"
        )
        if dry_run:
            self.stdout.write(self.style.WARNING(base))
        else:
            self.stdout.write(self.style.SUCCESS(f"Импорт завершён. {base}"))
