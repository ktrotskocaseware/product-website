from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.admin.models import CHANGE, LogEntry
from django.db import models, transaction
from django.db.models import Count, F, Q
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from ks_klimat_kh.admin_mixins import AssignmentFilter, FreshnessFilter, OrderWorkflowAdminMixin
from ks_klimat_kh.money import format_price

from . import product_specs
from .admin_forms import CatalogProductForm, SpecField
from .models import (
    CatalogProduct,
    CatalogProductComponent,
    CatalogProductImage,
    CatalogProductImportSource,
    CatalogProductPrice,
    Color,
    Company,
    ConditionerOrder,
    ExchangeRate,
    Review,
)


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(ExchangeRate)
class ExchangeRateAdmin(admin.ModelAdmin):
    list_display = ("currency", "rate_to_uah", "updated_at")
    list_editable = ("rate_to_uah",)

    def has_add_permission(self, request):
        # Rows are seeded by migration for every supported foreign currency;
        # admins only ever edit the rate, never add or remove a currency here.
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Color)
class ColorAdmin(admin.ModelAdmin):
    list_display = ("name", "hash")
    search_fields = ("name", "hash")


class CatalogProductPriceInline(admin.TabularInline):
    model = CatalogProductPrice
    after_main_fields = True
    fields = ("price_type", "currency", "amount", "is_current", "updated_at")
    readonly_fields = ("updated_at",)
    verbose_name_plural = "Ціни (клієнт бачить роздрібну, комплект або блок; гривня має перевагу над валютою)"

    def get_extra(self, request, obj=None, **kwargs):
        return 0 if obj else 1

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        defaults = {"price_type": CatalogProductPrice.TYPE_RETAIL, "currency": CatalogProductPrice.CURRENCY_UAH}
        return super().formfield_for_choice_field(
            db_field, request, **{"initial": defaults.get(db_field.name), **kwargs}
        )


class CatalogProductComponentInline(admin.TabularInline):
    model = CatalogProductComponent
    fk_name = "parent_product"
    extra = 0
    autocomplete_fields = ("component_product",)
    classes = ("collapse",)
    verbose_name_plural = "Склад комплекту"


class CatalogProductImageInline(admin.TabularInline):
    model = CatalogProductImage
    fields = ("preview", "image")
    readonly_fields = ("preview",)
    extra = 0
    verbose_name_plural = "Додаткові фото"

    @admin.display(description="Фото")
    def preview(self, obj):
        return image_tag(obj.image, 80)


def image_tag(image, height):
    return format_html('<img src="{}" height="{}" alt="">', image.url, height) if image else "—"


class PhotoFilter(admin.SimpleListFilter):
    title = "головне фото"
    parameter_name = "photo"

    def lookups(self, request, model_admin):
        return (("no", "Немає"), ("yes", "Є"))

    def queryset(self, request, queryset):
        missing = Q(main_image="") | Q(main_image=None)
        if self.value() == "no":
            return queryset.filter(missing)
        if self.value() == "yes":
            return queryset.exclude(missing)
        return queryset


class OnSiteFilter(admin.SimpleListFilter):
    title = "видно на сайті"
    parameter_name = "on_site"

    def lookups(self, request, model_admin):
        return (("yes", "Так"), ("no", "Ні"))

    def queryset(self, request, queryset):
        public = CatalogProduct.objects.public().values("pk")
        if self.value() == "yes":
            return queryset.filter(pk__in=public)
        if self.value() == "no":
            return queryset.exclude(pk__in=public)
        return queryset


class PriceFilter(admin.SimpleListFilter):
    title = "ціна на сайті"
    parameter_name = "price"

    def lookups(self, request, model_admin):
        return (("no", "Немає"), ("yes", "Є"))

    def queryset(self, request, queryset):
        if self.value() in ("yes", "no"):
            return queryset.filter(price_uah__isnull=self.value() == "no")
        return queryset


class ProductPhotoForm(forms.Form):
    photo = forms.ImageField(label="Фото")


@admin.register(CatalogProduct)
class CatalogProductAdmin(admin.ModelAdmin):
    form = CatalogProductForm
    formfield_overrides = {models.ManyToManyField: {"widget": forms.CheckboxSelectMultiple}}
    list_display = (
        "photo_preview",
        "name",
        "brand",
        "site_price",
        "is_in_stock",
        "is_indexable",
        "on_site",
    )
    list_display_links = ("photo_preview", "name")
    list_editable = ("is_in_stock", "is_indexable")
    list_filter = (OnSiteFilter, PhotoFilter, PriceFilter, "is_in_stock", "product_type", "brand", "colors")
    list_per_page = 50
    search_fields = ("name", "model", "brand__name", "series", "source_key", "country", "energy_class")
    search_help_text = "Пошук за назвою, моделлю, брендом або серією"
    list_select_related = ("brand",)
    save_on_top = True
    readonly_fields = (
        "photo_preview",
        "site_price",
        "on_site",
        "specs",
        "source_key",
        "rating_avg",
        "rating_count",
        "created_at",
        "updated_at",
    )
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("name", "brand"),
                    ("product_type", "series"),
                    ("is_in_stock", "is_indexable"),
                    ("site_price", "on_site"),
                    ("photo_preview", "main_image"),
                )
            },
        ),
        (
            "Характеристики",
            {
                "fields": (
                    ("recommended_area_m2", "power_btu"),
                    ("capacity_cooling", "capacity_heating"),
                    ("power_consumption_cooling", "refrigerant"),
                    ("dimensions_inner", "dimensions_outer"),
                    ("energy_class", "country"),
                    "warranty_months",
                    "colors",
                )
            },
        ),
        (
            "Опис",
            {
                "description": "Порожній або технічний опис (на кшталт «Series: …») сайт замінює текстом із характеристик.",
                "fields": ("description",),
            },
        ),
        (
            "Службові дані",
            {
                "classes": ("collapse",),
                "fields": (
                    "model",
                    "slug",
                    "is_active",
                    ("category", "subcategory"),
                    "short_description",
                    "specs",
                    "source_key",
                    ("rating_avg", "rating_count"),
                    ("created_at", "updated_at"),
                ),
            },
        ),
    )
    inlines = (CatalogProductPriceInline, CatalogProductImageInline, CatalogProductComponentInline)
    actions = ("set_photo", "mark_in_stock", "mark_out_of_stock", "show_on_site", "hide_from_site", "make_copy")

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("prices", "images")

    def view_on_site(self, obj):
        # The separate backend of the split deployment does not serve the catalog itself.
        return reverse("conditioner_detail", args=[obj.slug], urlconf="ks_klimat_kh.urls") if obj.is_public else None

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if self.has_change_permission(request, obj) or not obj:
            return fieldsets
        # Spec inputs are not model fields, so the read-only page cannot show them.
        specs = {name for name, field in CatalogProductForm.declared_fields.items() if isinstance(field, SpecField)}
        visible = []
        for title, options in fieldsets:
            fields = [row for row in options["fields"] if isinstance(row, str) or not specs.issuperset(row)]
            if len(fields) < len(options["fields"]):
                fields.append("known_specs")
            visible.append((title, {**options, "fields": fields}))
        return visible

    @admin.display(description="Технічні дані")
    def known_specs(self, obj):
        return "; ".join(f"{label}: {value}" for label, value in product_specs.product_specs(obj)) or "—"

    @admin.display(description="Фото")
    def photo_preview(self, obj):
        return image_tag(obj.photo, 48)

    @admin.display(description="Ціна на сайті", ordering="price_uah")
    def site_price(self, obj):
        return format_price(obj) if obj.pk else "—"

    @admin.display(description="Видно на сайті", boolean=True)
    def on_site(self, obj):
        return obj.is_public

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if change and "main_image" in form.changed_data:
            self._forget_photo(form.instance, form.initial.get("main_image"))
        product = CatalogProduct.objects.get(pk=form.instance.pk)
        if not product.is_public:
            self.message_user(request, "Товар збережено, але на сайті його не видно.", messages.WARNING)
        elif not product.primary_offer:
            self.message_user(request, "На сайті замість ціни буде «Ціну уточнюйте».", messages.WARNING)
        if form.hidden_specs:
            self.message_user(
                request,
                f"Сайт не покаже: {', '.join(form.hidden_specs)}. Перевірте формат і чи узгоджується значення "
                "з охолодженням та моделлю в назві.",
                messages.WARNING,
            )
        repeated = product.prices.filter(is_current=True).order_by().values("price_type", "currency")
        if repeated.annotate(rows=Count("pk")).filter(rows__gt=1).exists():
            self.message_user(
                request,
                "Є кілька чинних цін одного виду й валюти. Зніміть позначку «Діє» зі старих, "
                f"бо зараз на сайті: {format_price(product)}.",
                messages.WARNING,
            )

    @staticmethod
    def _forget_photo(product, photo):
        """The import kept the main photo in the gallery too, where the replaced
        one would still be shown to customers."""
        if photo:
            product.images.filter(image=str(photo)).delete()

    @staticmethod
    def _save_selected(request, products, values):
        """All or nothing, in a few queries: the selection may be the whole catalog."""
        with transaction.atomic():
            selected = CatalogProduct.objects.filter(pk__in=[product.pk for product in products])
            selected.update(**values, updated_at=timezone.now())
            message = [{"changed": {"fields": list(values)}}]
            LogEntry.objects.log_actions(request.user.pk, products, CHANGE, change_message=message)

    def _update_selected(self, request, queryset, **values):
        products = list(queryset)
        for product in products:
            for field, value in values.items():
                setattr(product, field, value)
        self._save_selected(request, products, values)
        self.message_user(request, f"Оновлено товарів: {len(products)}.", messages.SUCCESS)
        return products

    @admin.action(description="Позначити «В наявності»", permissions=["change"])
    def mark_in_stock(self, request, queryset):
        self._update_selected(request, queryset, is_in_stock=True)

    @admin.action(description="Позначити «Немає в наявності»", permissions=["change"])
    def mark_out_of_stock(self, request, queryset):
        self._update_selected(request, queryset, is_in_stock=False)

    @admin.action(description="Показати на сайті", permissions=["change"])
    def show_on_site(self, request, queryset):
        products = self._update_selected(request, queryset, is_active=True, is_indexable=True)
        if hidden := sum(not product.is_public for product in products):
            self.message_user(request, f"Не видно через тип товару: {hidden}.", messages.WARNING)

    @admin.action(description="Сховати з сайту", permissions=["change"])
    def hide_from_site(self, request, queryset):
        self._update_selected(request, queryset, is_indexable=False)

    @admin.action(description="Створити копію товару", permissions=["add"])
    @transaction.atomic
    def make_copy(self, request, queryset):
        """Models of one series differ in a few fields only."""
        if len(queryset) != 1:
            self.message_user(request, "Виберіть один товар для копіювання.", messages.WARNING)
            return None
        source = queryset[0]
        product = CatalogProduct.objects.get(pk=source.pk)
        product.pk = None
        product._state.adding = True
        product.name = f"{source.name[:240]} (копія)"
        product.model = product.slug = product.source_key = ""
        product.price_uah = product.rating_avg = None
        product.rating_count = 0
        product.is_indexable = False
        product.save()
        product.colors.set(source.colors.all())
        for price in source.prices.filter(is_current=True):
            product.prices.create(price_type=price.price_type, currency=price.currency, amount=price.amount)
        for image in source.images.exclude(image=""):
            product.images.create(image=image.image.name)
        for part in source.components.all():
            product.components.create(
                component_product=part.component_product, role=part.role, quantity=part.quantity, notes=part.notes
            )
        self.log_addition(request, product, "Створено копію товару.")
        self.message_user(
            request, "Копію створено. Змініть назву й дані, потім увімкніть показ на сайті.", messages.SUCCESS
        )
        return redirect("admin:catalog_catalogproduct_change", product.pk)

    @admin.action(description="Замінити головне фото у вибраних товарів", permissions=["change"])
    def set_photo(self, request, queryset):
        """One series usually shares one photo, so it is uploaded only once."""
        form = ProductPhotoForm(*((request.POST, request.FILES) if "save_photo" in request.POST else ()))
        products = list(queryset.select_related("brand"))
        if form.is_valid() and products:
            photo = form.cleaned_data["photo"]
            field = CatalogProduct._meta.get_field("main_image")
            path = field.generate_filename(products[0], photo.name)
            name = field.storage.save(path, photo, max_length=field.max_length)
            with transaction.atomic():
                replaced = CatalogProductImage.objects.filter(product__in=products, image=F("product__main_image"))
                replaced.delete()
                self._save_selected(request, products, {field.name: name})
            self.message_user(request, f"Головне фото замінено, товарів: {len(products)}.", messages.SUCCESS)
            return None
        context = {
            **self.admin_site.each_context(request),
            "title": "Фото для вибраних товарів",
            "products": products,
            "form": form,
            "checkbox_name": ACTION_CHECKBOX_NAME,
            # Thousands of hidden fields would exceed the limit of one request.
            "select_across": request.POST.get("select_across") == "1",
        }
        return TemplateResponse(request, "admin/set_product_photo.html", context)


@admin.register(CatalogProductPrice)
class CatalogProductPriceAdmin(admin.ModelAdmin):
    list_display = ("product", "price_type", "currency", "amount", "source_sheet", "source_row", "is_current")
    list_filter = ("price_type", "currency", "is_current", "source_sheet")
    search_fields = ("product__name", "product__model", "source_sheet")
    list_select_related = ("product",)


@admin.register(CatalogProductComponent)
class CatalogProductComponentAdmin(admin.ModelAdmin):
    list_display = ("parent_product", "role", "component_product", "quantity")
    list_filter = ("role",)
    search_fields = ("parent_product__name", "component_product__name")
    autocomplete_fields = ("parent_product", "component_product")


@admin.register(CatalogProductImage)
class CatalogProductImageAdmin(admin.ModelAdmin):
    list_display = ("product", "source_sheet", "anchor_row", "anchor_col", "is_primary")
    list_filter = ("is_primary", "source_sheet")
    search_fields = ("product__name", "source_sheet")
    list_select_related = ("product",)


@admin.register(CatalogProductImportSource)
class CatalogProductImportSourceAdmin(admin.ModelAdmin):
    list_display = ("product", "source_file", "source_sheet", "source_row", "imported_at")
    list_filter = ("source_file", "source_sheet")
    search_fields = ("product__name", "source_file", "source_sheet", "source_hash")
    list_select_related = ("product",)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("conditioner", "user", "rating")
    list_filter = ("rating", "conditioner")
    search_fields = ("user__username", "user__email", "conditioner__name")
    list_select_related = ("conditioner", "user")


@admin.register(ConditionerOrder)
class ConditionerOrderAdmin(OrderWorkflowAdminMixin, admin.ModelAdmin):
    list_display = (
        "status_badge",
        "status",
        "created_at",
        "name",
        "phone_link",
        "conditioner",
        "color",
        "manager",
        "age_display",
    )
    list_display_links = ("name",)
    readonly_fields = OrderWorkflowAdminMixin.readonly_fields + ("price_amount", "price_currency", "price_uah")
    list_editable = ("status", "manager")
    list_filter = ("status", AssignmentFilter, FreshnessFilter, "conditioner", "color", "manager", "created_at")
    search_fields = ("name", "phone", "address", "conditioner__name", "source_page", "admin_comment")
    list_select_related = ("conditioner", "color", "manager")
    fieldsets = (
        ("Клієнт", {"fields": ("name", "phone", "address")}),
        ("Заявка", {"fields": ("conditioner", "color", "price_amount", "price_currency", "price_uah")}),
        ("Обробка", {"fields": ("status", "manager", "admin_comment")}),
        (
            "Службові дані",
            {
                "fields": (
                    "source_page",
                    "client_ip",
                    "unaccepted_reminded_at",
                    "service_reminder_6m_sent_at",
                    "service_reminder_12m_sent_at",
                    "completed_at",
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )
