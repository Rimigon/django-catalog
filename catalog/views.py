from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render

from .models import Category, Product

PRODUCTS_PER_PAGE = 12

SORT_LABELS = {
    "name": "по названию",
    "price_asc": "цена ↑",
    "price_desc": "цена ↓",
    "newest": "сначала новые",
}
SORT_ORDERS = {
    "name": "name",
    "price_asc": "price",
    "price_desc": "-price",
    "newest": "-created_at",
}
DEFAULT_SORT = "name"


def product_list(request):
    products = Product.objects.select_related("category").all()

    q = (request.GET.get("q") or "").strip()
    category_name = (request.GET.get("category") or "").strip()
    sort = request.GET.get("sort") or DEFAULT_SORT
    in_stock_only = request.GET.get("in_stock") == "1"

    if q:
        products = products.filter(name__icontains=q)
    if category_name:
        products = products.filter(category__name=category_name)
    if in_stock_only:
        products = products.filter(stock__gt=0)

    order = SORT_ORDERS.get(sort, SORT_ORDERS[DEFAULT_SORT])
    products = products.order_by(order)

    page = Paginator(products, PRODUCTS_PER_PAGE).get_page(request.GET.get("page"))

    context = {
        "products": page,
        "categories": Category.objects.all(),
        "q": q,
        "category_name": category_name,
        "sort": sort,
        "in_stock_only": in_stock_only,
        "total": page.paginator.count,
        "sort_labels": SORT_LABELS,
    }
    return render(request, "catalog/product_list.html", context)


def product_detail(request, sku):
    product = get_object_or_404(Product.objects.select_related("category"), sku=sku)
    return render(request, "catalog/product_detail.html", {"product": product})
