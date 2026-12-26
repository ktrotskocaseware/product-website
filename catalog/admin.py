from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.db.models import Q
from django.template.response import TemplateResponse

from ks_klimat_kh.admin_mixins import AssignmentFilter, FreshnessFilter, OrderWorkflowAdminMixin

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
    extra = 0
    readonly_fields = ("created_at", "updated_at")


class CatalogProductComponentInline(admin.TabularInline):
    model = CatalogProductComponent
    fk_name = "parent_product"
    extra = 0
    autocomplete_fields = ("component_product",)


class CatalogProductImageInline(admin.TabularInline):
    model = CatalogProductImage
    extra = 0
    readonly_fields = ("created_at",)


class CatalogProductImportSourceInline(admin.TabularInline):
    model = CatalogProductImportSource
    extra = 0
    readonly_fields = ("imported_at",)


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


class ProductPhotoForm(forms.Form):
    photo = forms.ImageField(label="Фото")


@admin.register(CatalogProduct)
class CatalogProductAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "brand",
        "product_type",
        "category",
        "series",
        "recommended_area_m2",
        "rating_avg",
        "rating_count",
        "warranty_months",
        "is_in_stock",
        "is_active",
        "is_indexable",
        "updated_at",
    )
    list_filter = (
        PhotoFilter,
        "brand",
        "product_type",
        "category",
        "is_in_stock",
        "warranty_months",
        "rating_count",
        "is_active",
        "is_indexable",
        "colors",
    )
    search_fields = ("name", "model", "brand__name", "series", "source_key", "country", "energy_class")
    list_select_related = ("brand",)
    readonly_fields = ("source_key", "rating_avg", "rating_count", "created_at", "updated_at")
    filter_horizontal = ("colors",)
    inlines = (
        CatalogProductPriceInline,
        CatalogProductComponentInline,
        CatalogProductImageInline,
        CatalogProductImportSourceInline,
    )
    actions = ("set_photo",)

    @admin.action(description="Додати одне фото вибраним товарам", permissions=["change"])
    def set_photo(self, request, queryset):
        """One series usually shares one photo, so it is uploaded only once."""
        form = ProductPhotoForm(*((request.POST, request.FILES) if "save_photo" in request.POST else ()))
        products = list(queryset.select_related("brand"))
        if form.is_valid() and products:
            photo = form.cleaned_data["photo"]
            field = CatalogProduct._meta.get_field("main_image")
            name = field.storage.save(field.generate_filename(products[0], photo.name), photo)
            for product in products:
                product.main_image = name
                product.save(update_fields=["main_image", "updated_at"])
                self.log_change(request, product, "Додано фото для групи товарів.")
            self.message_user(request, f"Фото додано товарам: {len(products)}.", messages.SUCCESS)
            return None
        context = {
            **self.admin_site.each_context(request),
            "title": "Фото для вибраних товарів",
            "products": products,
            "form": form,
            "checkbox_name": ACTION_CHECKBOX_NAME,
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
