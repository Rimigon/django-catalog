import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from catalog.models import Category, Product

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def run_import(csv_text, **kwargs):
    """Запускает команду импорта с CSV из строки, возвращает вывод."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "products.csv"
        path.write_text(csv_text, encoding="utf-8")
        out = StringIO()
        call_command(
            "import_products", file=str(path), stdout=out, stderr=StringIO(), **kwargs
        )
        return out.getvalue()


class ImportProductsTests(TestCase):
    def test_import_creates_products_and_categories(self):
        out = run_import(
            "sku,name,price,category,stock\n"
            'A1,Кружка,"1 299,99",Посуда,10\n'
            "B2,Чайник,2499.00,Посуда,3\n"
            'C3,Кабель,"199,90",,0\n'
        )
        self.assertEqual(Product.objects.count(), 3)
        self.assertEqual(Category.objects.count(), 1)  # "Посуда" создана один раз
        self.assertEqual(Product.objects.get(sku="A1").price, Decimal("1299.99"))
        self.assertEqual(Product.objects.get(sku="B2").price, Decimal("2499.00"))
        self.assertEqual(Product.objects.get(sku="C3").price, Decimal("199.90"))
        self.assertEqual(Product.objects.get(sku="C3").category, None)
        self.assertIn("создано: 3", out)

    def test_import_is_idempotent(self):
        csv_text = "sku,name,price,category,stock\nA1,Кружка,100.00,Посуда,5\n"
        run_import(csv_text)
        out = run_import(
            "sku,name,price,category,stock\nA1,Кружка новая,150.00,Посуда,7\n"
        )

        self.assertEqual(Product.objects.count(), 1)  # дублей не появилось
        product = Product.objects.get(sku="A1")
        self.assertEqual(product.name, "Кружка новая")
        self.assertEqual(product.price, Decimal("150.00"))
        self.assertIn("создано: 0", out)
        self.assertIn("обновлено: 1", out)

    def test_skips_rows_with_errors(self):
        # пустой sku, битая цена, отрицательный остаток, дубликат внутри файла
        out = run_import(
            "sku,name,price,category,stock\n"
            "A1,Ок,100.00,Посуда,1\n"
            ",Нет артикула,100.00,Посуда,1\n"
            "B2,Битая цена,abc,Посуда,1\n"
            "C3,Минус,100.00,Посуда,-1\n"
            "A1,Дубль,200.00,Посуда,1\n"
        )
        self.assertEqual(Product.objects.count(), 1)
        self.assertIn("пропущено: 4", out)

    def test_price_formats(self):
        from catalog.management.commands.import_products import Command

        c = Command()
        self.assertEqual(c._parse_price("1 299,99"), Decimal("1299.99"))
        self.assertEqual(c._parse_price("1 299.99"), Decimal("1299.99"))
        self.assertEqual(c._parse_price("1299.99"), Decimal("1299.99"))
        self.assertEqual(c._parse_price("299,90"), Decimal("299.90"))
        self.assertEqual(c._parse_price("1000"), Decimal("1000"))

    def test_dry_run_writes_nothing(self):
        out = run_import(
            "sku,name,price,category,stock\nA1,Кружка,100.00,Посуда,5\n",
            dry_run=True,
        )
        self.assertEqual(Product.objects.count(), 0)
        self.assertEqual(Category.objects.count(), 0)
        self.assertIn("Dry-run", out)
        self.assertIn("В БД ничего не записано", out)

    def test_missing_required_column_raises(self):
        with self.assertRaises(CommandError):
            run_import("sku,name,stock\nA1,Кружка,5\n")

    def test_missing_file_raises(self):
        with self.assertRaises(CommandError):
            call_command("import_products", file="/nonexistent/foo.csv")

    def test_empty_file_is_ok(self):
        out = run_import("sku,name,price,category,stock\n")
        self.assertEqual(Product.objects.count(), 0)
        self.assertIn("Обработано строк: 0", out)

    def test_bundled_sample_file_imports_cleanly(self):
        sample = PROJECT_ROOT / "data" / "sample_products.csv"
        out = StringIO()
        call_command("import_products", file=str(sample), stdout=out, stderr=StringIO())
        self.assertIn("пропущено: 0", out.getvalue())
        self.assertEqual(Product.objects.count(), 30)


class CatalogViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        electronics = Category.objects.create(name="Электроника")
        dishes = Category.objects.create(name="Посуда")
        # Lower-case names so icontains matches Cyrillic on SQLite test DB;
        # Postgres handles case-insensitive Cyrillic out of the box.
        Product.objects.create(
            sku="EL-1", name="наушники", price=100, stock=5, category=electronics
        )
        Product.objects.create(
            sku="EL-2", name="колонка", price=200, stock=0, category=electronics
        )
        Product.objects.create(
            sku="PS-1",
            name="кружка",
            price=50,
            stock=2,
            category=dishes,
            description="Термостойкая кружка",
        )

    def test_list_page_renders(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "наушники")
        self.assertContains(resp, "Электроника")

    def test_search_filters_products(self):
        resp = self.client.get("/", {"q": "кружка"})
        self.assertContains(resp, "кружка")
        self.assertNotContains(resp, "наушники")

    def test_category_filter(self):
        resp = self.client.get("/", {"category": "Электроника"})
        self.assertContains(resp, "наушники")
        self.assertNotContains(resp, "кружка")

    def test_in_stock_filter_hides_zero_stock(self):
        resp = self.client.get("/", {"in_stock": "1"})
        self.assertContains(resp, "наушники")
        self.assertNotContains(resp, "колонка")

    def test_list_ignores_garbage_page_param(self):
        resp = self.client.get("/", {"page": "999"})
        self.assertEqual(resp.status_code, 200)

    def test_detail_page_renders(self):
        resp = self.client.get("/products/EL-1/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "наушники")
        self.assertContains(resp, "100,00")

    def test_detail_page_404(self):
        self.assertEqual(self.client.get("/products/NOPE-1/").status_code, 404)
