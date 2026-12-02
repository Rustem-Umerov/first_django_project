from django.db.models import Q, QuerySet

from users.models import CustomUser

from .models import Category, Product


def get_accessible_products(
    *, user: CustomUser, queryset: QuerySet[Product], permission: str
) -> QuerySet[Product]:
    """Возвращает QuerySet продуктов, доступных пользователю."""

    # Суперпользователь видит абсолютно все продукты.
    if user.is_superuser:
        return queryset

    # Если нет права, то только собственные продукты.
    if not user.has_perm(permission):
        return queryset.filter(author=user)

    # Модератор видит все продукты, кроме чужих черновиков.
    return queryset.exclude(Q(status=Product.Status.DRAFT) & ~Q(author=user))


def get_products_by_category(*, category: Category) -> QuerySet[Product]:
    """
    Возвращает опубликованные продукты определенной категории.
    """

    return Product.objects.filter(category=category, status=Product.Status.PUBLISHED)
