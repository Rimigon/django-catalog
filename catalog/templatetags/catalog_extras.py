from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def money(value):
    """1299.99 -> '1 299,99 ₽' — тот же формат, что принимает импорт из CSV."""
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return value
    integral = f"{int(amount):,}".replace(",", " ")
    fraction = f"{amount:.2f}".split(".")[1]
    return mark_safe(f"{integral},{fraction} &#8381;")
