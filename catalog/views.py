from typing import cast

from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.cache import cache
from django.db.models import QuerySet
from django.http import HttpRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
    View,
)

from users.models import CustomUser

from .forms import ProductFilter, ProductForm
from .models import Category, Contact, Product
from .services import get_accessible_products, get_products_by_category

PER_PAGE = 12


# Классовый контролер для главной страницы
class HomeListViews(ListView):
    """Главная страница каталога с пагинацией."""

    model = Product
    template_name = "catalog/public/home.html"
    context_object_name = "products"
    paginate_by = PER_PAGE

    def get_queryset(self):
        """Возвращает только опубликованные объекты Product (status=PUBLISHED)"""

        queryset = cache.get("products_queryset")

        if queryset is None:
            queryset = super().get_queryset().filter(status=Product.Status.PUBLISHED)
            cache.set("products_queryset", queryset, 60 * 15)

        return queryset

    def get_context_data(self, **kwargs) -> dict:
        """Добавляет кастомный диапазон страниц (page_range) в контекст."""

        context = super().get_context_data(**kwargs)

        # Формирование диапазона страниц, для навигации
        current_page = context["page_obj"].number
        total_page = context["paginator"].num_pages

        start_page = max(current_page - 5, 1)
        end_page = min(current_page + 5, total_page)

        page_range = range(start_page, end_page + 1)

        context["page_range"] = page_range
        return context


# Классовый контролер для страницы контактов
class ContactsViews(View):
    """Контроллер страницы контактов."""

    model = Contact
    template_name = "catalog/public/contacts.html"

    def basic_context(self) -> dict:
        """Базовый контекст, который нужен и для GET, и для POST."""

        return {
            "contacts": self.model.objects.all(),
        }

    def get(self, request: HttpRequest):
        """Обработка GET-запроса: просто показать страницу."""

        context = self.basic_context()
        return render(
            request=request, template_name=self.template_name, context=context
        )

    def post(self, request: HttpRequest):
        """Обработка POST-запроса: обработать форму и показать результат."""

        context = self.basic_context()

        name = request.POST.get("name", "").strip()
        phone = request.POST.get("phone", "").strip()
        message = request.POST.get("message", "").strip()

        if not name or not phone or not message:
            context["error_message"] = "Ошибка: заполните все поля"
        else:
            context["success_message"] = "Ваше сообщение успешно отправлено"

        return render(
            request=request, template_name=self.template_name, context=context
        )


@method_decorator(cache_page(60 * 15), name="dispatch")
class ProductDetailView(DetailView):
    """Страница с подробной информацией о продукте."""

    model = Product
    template_name = "catalog/public/product_detail.html"
    context_object_name = "product"


# Классовый контролер для страницы создания нового продукта
class DashboardProductCreateView(LoginRequiredMixin, CreateView):
    """Страница создания нового продукта."""

    model = Product
    form_class = ProductForm
    template_name = "catalog/dashboard/dashboard_product_create.html"

    def form_valid(self, form: ProductForm):
        """
        Переопределение метода:
        создаем объект, но не сохраняем, так как pk еще нет
        получаем фото, и удаляем его из объекта
        сохраняем объект
        если фото было, то возвращаем его в объект
        сохраняем объект с фото (уже есть pk)
        передаем объект в self.object
        вызываем form_valid из родительского класса
        """

        # Создаём объект без сохранения
        product: Product = form.save(commit=False)

        # Назначаем автора
        product.author = self.request.user

        # Забираем файл из cleaned_data
        image = form.cleaned_data.get("image")

        # Временно убираем файл, чтобы сохранить объект и получить pk
        product.image = None
        product.save()

        # Если файл был — присваиваем и сохраняем ещё раз
        if image:
            product.image = image
            product.save()

        # Сообщаем CreateView, какой объект создан
        self.object = product

        # Вызываем get_success_url
        return redirect(self.get_success_url())

    def get_success_url(self):
        """Куда перенаправлять после успешного создания."""

        return reverse_lazy(
            "catalog_dashboard:dashboard_product_detail", kwargs={"pk": self.object.pk}
        )


class DashboardProductsListView(LoginRequiredMixin, ListView):
    """Страница каталога в личном кабинете с пагинацией."""

    model = Product
    template_name = "catalog/dashboard/dashboard_products_list.html"
    context_object_name = "products"
    paginate_by = PER_PAGE

    def get_accessible_queryset(self) -> QuerySet[Product]:
        """Возвращает базовый QuerySet с учетом прав доступа пользователя."""

        return get_accessible_products(
            user=self.request.user,
            queryset=super().get_queryset(),
            permission="catalog.can_view_all_products_except_foreign_drafts",
        )

    def get_filterset(self) -> ProductFilter:
        """Возвращает объект ProductFilter."""

        # Если у объекта(self) нет атрибута _filterset, то он будет создан.
        if not hasattr(self, "_filterset"):
            self._filterset = ProductFilter(
                self.request.GET, queryset=self.get_accessible_queryset()
            )

        return self._filterset

    def get_queryset(self):
        """Возвращает финальный отфильтрованный список продуктов."""

        return self.get_filterset().qs

    def get_context_data(self, **kwargs) -> dict:
        """Добавляет кастомный диапазон страниц и текущий статус в контекст."""

        context = super().get_context_data(**kwargs)

        # Формирование диапазона страниц, для навигации
        current_page = context["page_obj"].number
        total_pages = context["paginator"].num_pages

        start_page = max(current_page - 5, 1)
        end_page = min(current_page + 5, total_pages)

        page_range = range(start_page, end_page + 1)

        context["page_range"] = page_range

        # Передаем фильтр в шаблон
        context["filter"] = self.get_filterset()

        # Далее создается копия request.GET.
        # Если есть ключ "page", то он удаляется. Если есть ключ "status", то он тоже удаляется.
        # Удаление страницы нужно для правильной пагинации,
        # потому что при переходе на новою страницу, передается новый номер страницы.
        # Удаление статуса нужно, чтобы при изменении статуса, сбрасывался предыдущий.
        # Потом словарь, переводится в строку-ссылку.
        # Это необходимо чтобы в шаблонах не нужно было писать параметры по отдельности.
        request_get = self.request.GET.copy()
        request_get.pop("page", None)  # удаление ключа "page"
        request_get.pop("status", None)  # удаление ключа "status"
        context["filter_params"] = request_get.urlencode()

        # Данная проверка вернет True/False. Чтобы понять пользователь модератор или нет.
        context["is_moderator"] = self.request.user.has_perm(
            "catalog.can_view_all_products_except_foreign_drafts"
        )

        return context


class DashboardView(LoginRequiredMixin, TemplateView):
    """Главная страница Личного кабинета"""

    template_name = "catalog/dashboard/dashboard_home.html"


class DashboardProductDetailView(LoginRequiredMixin, DetailView):  # type: ignore[type-arg]
    """Страница с подробной информацией о продукте в Личном кабинете"""

    model = Product
    template_name = "catalog/dashboard/dashboard_product_detail.html"
    context_object_name = "product"

    def get_queryset(self):
        """Возвращает продукты, доступные пользователю."""

        return get_accessible_products(
            user=self.request.user,
            queryset=super().get_queryset(),
            permission="catalog.can_view_all_products_except_foreign_drafts",
        )


class DashboardProductUpdateView(LoginRequiredMixin, UpdateView):
    """Обновление продукта"""

    model = Product
    form_class = ProductForm
    template_name = "catalog/dashboard/dashboard_product_update.html"

    def get_queryset(self) -> QuerySet[Product]:
        """Возвращает продукты, доступные пользователю для редактирования."""

        queryset = Product.objects.exclude(
            status=Product.Status.PENDING,
        )

        # Суперпользователь видит абсолютно все продукты, кроме PENDING.
        if self.request.user.is_superuser:
            return queryset

        user = cast(CustomUser, self.request.user)
        return queryset.filter(author=user)

    def form_valid(self, form):
        """Если отредактирован опубликованный продукт, то переносим его в Черновик."""

        response = super().form_valid(form)

        if self.object.is_published and form.has_changed():
            self.object.status = Product.Status.DRAFT
            self.object.save(update_fields=["status"])

        return response

    def get_success_url(self):
        """Куда перенаправлять после успешного обновления."""

        return reverse_lazy(
            "catalog_dashboard:dashboard_product_detail", kwargs={"pk": self.object.pk}
        )


class DashboardProductDeleteView(LoginRequiredMixin, DeleteView):
    """Удаление продукта"""

    model = Product
    context_object_name = "product"
    success_url = reverse_lazy("catalog_dashboard:dashboard_products_list")

    def get_queryset(self) -> QuerySet[Product]:
        """Возвращает базовый QuerySet с учетом прав доступа пользователя."""

        return get_accessible_products(
            user=self.request.user,
            queryset=super().get_queryset(),
            permission="catalog.delete_product",
        )


class ReturnProductToDraftView(LoginRequiredMixin, View):
    """Контроллер для перевода продукта в черновик."""

    def post(self, request: HttpRequest, pk: int):
        """Переводит продукт в черновик."""

        # Сначала берем ВСЕ продукты в нужных статусах
        queryset = Product.objects.filter(
            status__in=[
                Product.Status.PUBLISHED,
                Product.Status.PENDING,
            ],
        )

        # Если у пользователя нет прав модератора,
        # фильтруем по авторству - только свои собственные продукты
        if not request.user.has_perm("catalog.can_unpublish_product"):
            queryset = queryset.filter(author=request.user)

        product = get_object_or_404(queryset, pk=pk)

        product.status = Product.Status.DRAFT
        product.save(update_fields=["status"])

        return redirect("catalog_dashboard:dashboard_product_detail", pk=pk)


class SubmitProductForModerationView(LoginRequiredMixin, View):
    """Контроллер для отправки продукта автора на модерацию."""

    def post(self, request: HttpRequest, pk: int):
        """Отправляет продукт на модерацию."""

        queryset = Product.objects.filter(
            status__in=[
                Product.Status.DRAFT,
                Product.Status.ARCHIVED,
            ],
        )

        if not request.user.is_superuser:
            queryset = queryset.filter(author=request.user)

        product = get_object_or_404(queryset, pk=pk)

        product.status = Product.Status.PENDING
        product.save(update_fields=["status"])

        return redirect("catalog_dashboard:dashboard_product_detail", pk=pk)


class PublishProductView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Контроллер для опубликования продукта."""

    permission_required = "catalog.can_publish_product"

    def post(self, request: HttpRequest, pk: int):
        """Переводит продукт в опубликованные."""

        queryset = Product.objects.filter(
            status=Product.Status.PENDING,
        )

        product = get_object_or_404(queryset, pk=pk)

        product.status = Product.Status.PUBLISHED
        product.save(update_fields=["status"])

        return redirect("catalog_dashboard:dashboard_product_detail", pk=pk)


class SubmitProductToArchiveView(LoginRequiredMixin, View):
    """Контроллер для отправки продукта автора в архив."""

    def post(self, request: HttpRequest, pk: int):
        """Переводит продукт в архив."""

        queryset = Product.objects.filter(
            status=Product.Status.PUBLISHED,
        )

        if not request.user.is_superuser:
            queryset = queryset.filter(author=request.user)

        product = get_object_or_404(queryset, pk=pk)

        product.status = Product.Status.ARCHIVED
        product.save(update_fields=["status"])

        return redirect("catalog_dashboard:dashboard_product_detail", pk=pk)


class CategoryProductsView(ListView):
    """Контроллер страницы с продуктами определенной категории."""

    model = Product
    template_name = "catalog/public/category_products.html"
    context_object_name = "products"
    paginate_by = PER_PAGE

    def get_queryset(self) -> QuerySet[Product]:
        """Возвращает отфильтрованные продукты по категории и по статусу."""

        category_pk = self.kwargs["pk"]
        self.category = get_object_or_404(Category, pk=category_pk)

        cache_key = f"category_{category_pk}"
        queryset = cache.get(cache_key)

        if queryset is None:
            queryset = get_products_by_category(category=self.category)
            cache.set(cache_key, queryset, 60 * 15)

        return queryset

    def get_context_data(self, **kwargs) -> dict:
        """Добавляет кастомный диапазон страниц (page_range) в контекст."""

        context = super().get_context_data(**kwargs)

        # Формирование диапазона страниц, для навигации
        current_page = context["page_obj"].number
        total_page = context["paginator"].num_pages

        start_page = max(current_page - 5, 1)
        end_page = min(current_page + 5, total_page)

        page_range = range(start_page, end_page + 1)

        context["page_range"] = page_range

        # Добавляем объект категории.
        context["category"] = self.category

        # Добавляем общее количество объектов
        context["products_count"] = context["paginator"].count

        return context
