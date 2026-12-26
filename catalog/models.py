from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.text import slugify

from catalog import product_specs
from ks_klimat_kh.order_status import (
    ORDER_STATUS_CHOICES,
    ORDER_STATUS_DONE,
    ORDER_STATUS_NEW,
)

# Windows metafiles, taken from Excel price lists. No browser displays them.
UNSUPPORTED_IMAGE_EXTENSIONS = (".emf", ".wmf")


class CompanyQuerySet(models.QuerySet):
    def with_public_products(self):
        return self.filter(pk__in=CatalogProduct.objects.public().values("brand"))


class Company(models.Model):
    name = models.CharField("Назва", max_length=100)
    logo = models.ImageField("Логотип", upload_to="logos/", default=None, null=True, blank=True)

    objects = CompanyQuerySet.as_manager()

    class Meta:
        verbose_name = "Виробник"
        verbose_name_plural = "Виробники"

    def __str__(self):
        return self.name


class Color(models.Model):
    name = models.CharField("Назва", max_length=100)
    hash = models.CharField(
        "Код кольору",
        max_length=7,
        null=True,
        blank=True,
        default=None,
        validators=[
            RegexValidator(
                regex=r"^#[0-9A-Fa-f]{6}$",
                message="Вкажіть колір у форматі #RRGGBB.",
                code="invalid_hex_color",
            )
        ],
    )

    class Meta:
        verbose_name = "Колір"
        verbose_name_plural = "Кольори"

    def __str__(self):
        return self.name


# Price-list notation that customers would not understand. "HEAT PUMP" there only
# means that the air conditioner can heat, so the product type is shown instead.
SOURCE_TYPE_LABELS = {
    "vrf": "VRF-система",
    "INVERTER": "Інверторний",
    "ON/OFF": "Неінверторний",
    "HEAT PUMP": "",
}


class CatalogProductQuerySet(models.QuerySet):
    def public(self):
        return self.filter(
            is_active=True,
            is_indexable=True,
            product_type__in=CatalogProduct.PUBLIC_TYPES,
        )

    def photos_first(self):
        """Orders by name, but products without a photo come last."""
        gallery = CatalogProductImage.objects.filter(product=models.OuterRef("pk")).exclude(image="")
        return self.annotate(
            has_photo=models.Case(
                models.When(models.Q(main_image__gt="") | models.Exists(gallery), then=models.Value(1)),
                default=models.Value(0),
            )
        ).order_by("-has_photo", "name")


class CatalogProduct(models.Model):
    TYPE_AIR_CONDITIONER = "air_conditioner"
    TYPE_AIR_CONDITIONER_SET = "air_conditioner_set"
    TYPE_INDOOR_UNIT = "indoor_unit"
    TYPE_OUTDOOR_UNIT = "outdoor_unit"
    TYPE_PANEL = "panel"
    TYPE_ACCESSORY = "accessory"
    TYPE_VENTILATION = "ventilation"
    TYPE_HEAT_PUMP = "heat_pump"
    TYPE_MULTI_SPLIT = "multi_split"
    TYPE_SEMI_INDUSTRIAL = "semi_industrial"
    TYPE_OTHER = "other"
    TYPE_CHOICES = [
        (TYPE_AIR_CONDITIONER, "Кондиціонер"),
        (TYPE_AIR_CONDITIONER_SET, "Комплект кондиціонера"),
        (TYPE_INDOOR_UNIT, "Внутрішній блок"),
        (TYPE_OUTDOOR_UNIT, "Зовнішній блок"),
        (TYPE_PANEL, "Панель"),
        (TYPE_ACCESSORY, "Аксесуар"),
        (TYPE_VENTILATION, "Вентиляція"),
        (TYPE_HEAT_PUMP, "Тепловий насос"),
        (TYPE_MULTI_SPLIT, "Мульти-спліт"),
        (TYPE_SEMI_INDUSTRIAL, "Напівпромисловий"),
        (TYPE_OTHER, "Інше"),
    ]
    # Single source of truth for which product types are exposed on public catalog
    # pages, the sitemap, and the read-only /api/v1/products/ contract.
    PUBLIC_TYPES = (
        TYPE_AIR_CONDITIONER,
        TYPE_AIR_CONDITIONER_SET,
        TYPE_MULTI_SPLIT,
        TYPE_SEMI_INDUSTRIAL,
        TYPE_HEAT_PUMP,
    )

    brand = models.ForeignKey(
        Company, on_delete=models.PROTECT, related_name="catalog_products", verbose_name="Виробник"
    )
    name = models.CharField("Назва", max_length=255)
    model = models.CharField(
        "Модель", blank=True, help_text="Порожнє поле заповниться назвою.", max_length=255, db_index=True
    )
    slug = models.SlugField(
        "Адреса сторінки",
        blank=True,
        help_text="Створюється автоматично. Зміна зламає старі посилання на товар.",
        max_length=255,
        unique=True,
    )
    source_key = models.CharField("Ключ імпорту", max_length=255, unique=True, db_index=True)
    category = models.CharField("Категорія", max_length=120, default="catalog", db_index=True)
    subcategory = models.CharField("Підкатегорія", max_length=120, blank=True, default="", db_index=True)
    series = models.CharField("Серія", max_length=180, blank=True, default="", db_index=True)
    product_type = models.CharField(
        "Тип товару", max_length=50, choices=TYPE_CHOICES, default=TYPE_AIR_CONDITIONER, db_index=True
    )
    short_description = models.TextField("Короткий опис", blank=True, default="")
    description = models.TextField("Опис", blank=True, default="")
    specs = models.JSONField("Дані з прайсу", default=dict, blank=True)
    main_image = models.ImageField("Головне фото", upload_to="catalog/products/", blank=True, null=True)
    recommended_area_m2 = models.PositiveIntegerField("Площа, м²", null=True, blank=True, db_index=True)
    power_btu = models.PositiveIntegerField("Потужність, BTU", null=True, blank=True)
    energy_class = models.CharField("Клас енергоефективності", max_length=20, blank=True, default="")
    country = models.CharField("Країна виробництва", max_length=100, blank=True, default="")
    # Denormalized primary_price_uah, so the catalog can sort by price in SQL.
    # Maintained by catalog.pricing whenever a price or an exchange rate changes.
    price_uah = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True, db_index=True, editable=False
    )
    is_in_stock = models.BooleanField("В наявності", default=True, db_index=True)
    warranty_months = models.PositiveSmallIntegerField("Гарантія, міс.", default=24, db_index=True)
    rating_avg = models.DecimalField("Рейтинг", max_digits=3, decimal_places=2, null=True, blank=True, db_index=True)
    rating_count = models.PositiveIntegerField("Кількість відгуків", default=0, db_index=True)
    colors = models.ManyToManyField(Color, blank=True, related_name="catalog_products", verbose_name="Кольори")
    is_active = models.BooleanField("Активний", default=True, db_index=True)
    is_indexable = models.BooleanField("Показувати на сайті", default=True, db_index=True)
    created_at = models.DateTimeField("Створено", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    objects = CatalogProductQuerySet.as_manager()

    class Meta:
        verbose_name = "Товар"
        verbose_name_plural = "Товари"
        ordering = ("brand__name", "model")
        indexes = [
            models.Index(fields=("brand", "model")),
            models.Index(fields=("category", "series")),
            # Matches the public catalog/API query shape: CatalogProduct.objects.public()
            # filters on is_active/is_indexable/product_type and the catalog list view
            # then orders by name (catalog/views.py::catalog, ks_klimat_kh/public_api.py).
            models.Index(
                fields=("is_active", "is_indexable", "product_type", "name"),
                name="catalog_public_listing_idx",
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        # Only the price-list import knows these values. Products added by hand get their own.
        if self._state.adding:
            unique = uuid4().hex
            self.model = self.model or self.name
            self.source_key = self.source_key or f"manual:{unique}"
            self.slug = self.slug or "-".join(filter(None, (slugify(f"{self.brand} {self.name}")[:200], unique[:10])))
        super().save(*args, **kwargs)

    @property
    def is_public(self):
        """The same rule as CatalogProductQuerySet.public() for one product."""
        return self.is_active and self.is_indexable and self.product_type in self.PUBLIC_TYPES

    @property
    def company(self):
        return self.brand

    @property
    def photo(self):
        return next(iter(self.photos), None)

    @property
    def photos(self):
        """Images that browsers can show, the main one first, without repeats."""
        images = [self.main_image, *(item.image for item in self.images.all())]
        unique = {image.name: image for image in images if image}
        return [image for name, image in unique.items() if not name.lower().endswith(UNSUPPORTED_IMAGE_EXTENSIONS)]

    @cached_property
    def primary_offer(self):
        """The current customer-facing price. Dealer, gross and wholesale prices
        are internal: a product that has only those is shown as "price on
        request" and must never fall back to one of them."""
        currency_order = (
            CatalogProductPrice.CURRENCY_UAH,
            CatalogProductPrice.CURRENCY_USD,
            CatalogProductPrice.CURRENCY_EUR,
        )
        offers = [
            price
            for price in self.prices.all()
            if price.is_current
            and price.amount > 0
            and price.price_type in CatalogProductPrice.PUBLIC_TYPES
            and price.currency in currency_order
        ]
        return min(
            offers,
            key=lambda price: (
                currency_order.index(price.currency),
                CatalogProductPrice.PUBLIC_TYPES.index(price.price_type),
            ),
            default=None,
        )

    @property
    def primary_price(self):
        return self.primary_offer.amount if self.primary_offer else None

    @property
    def primary_currency(self):
        return self.primary_offer.currency if self.primary_offer else ""

    @property
    def price(self):
        return self.primary_price

    @property
    def primary_price_uah(self):
        """The UAH-equivalent of the primary offer. This is the value catalog
        sorting and price filters use, so products priced in USD/EUR compare
        fairly against products priced directly in UAH. None only when there
        is no price at all, or a foreign price has no configured exchange
        rate yet (never a guessed conversion)."""
        return self.primary_offer.amount_in_uah() if self.primary_offer else None

    @property
    def primary_price_is_foreign(self):
        """True when the primary offer's real currency is not UAH, so
        templates know to show the original foreign-currency price alongside
        the converted UAH price."""
        return bool(self.primary_offer) and self.primary_offer.currency != CatalogProductPrice.CURRENCY_UAH

    def get_conditioner_type_display(self):
        source_type = self.specs.get("source_product_type")
        return (
            self.specs.get("legacy_conditioner_type")
            or SOURCE_TYPE_LABELS.get(source_type, source_type)
            or self.get_product_type_display()
        )

    @property
    def unit_form(self):
        return product_specs.unit_form(self)


class CatalogProductPrice(models.Model):
    TYPE_BLOCK = "block"
    TYPE_SET = "set"
    TYPE_WHOLESALE = "wholesale"
    TYPE_RETAIL = "retail"
    TYPE_DEALER = "dealer"
    TYPE_GROSS = "gross"
    TYPE_CHOICES = [
        (TYPE_BLOCK, "Блок"),
        (TYPE_SET, "Комплект"),
        (TYPE_WHOLESALE, "Гуртова (внутрішня)"),
        (TYPE_RETAIL, "Роздрібна"),
        (TYPE_DEALER, "Дилерська (внутрішня)"),
        (TYPE_GROSS, "Гросс (внутрішня)"),
    ]

    # Customer-facing price types, in order of preference.
    PUBLIC_TYPES = (TYPE_RETAIL, TYPE_SET, TYPE_BLOCK)

    CURRENCY_UAH = "UAH"
    CURRENCY_USD = "USD"
    CURRENCY_EUR = "EUR"
    CURRENCY_CHOICES = [
        (CURRENCY_UAH, "UAH"),
        (CURRENCY_USD, "USD"),
        (CURRENCY_EUR, "EUR"),
    ]

    product = models.ForeignKey(CatalogProduct, on_delete=models.CASCADE, related_name="prices", verbose_name="Товар")
    price_type = models.CharField("Вид ціни", max_length=30, choices=TYPE_CHOICES)
    currency = models.CharField("Валюта", max_length=3, choices=CURRENCY_CHOICES)
    amount = models.DecimalField("Сума", max_digits=12, decimal_places=2)
    source_sheet = models.CharField("Аркуш прайсу", max_length=100, blank=True, default="")
    source_row = models.PositiveIntegerField("Рядок прайсу", null=True, blank=True)
    is_current = models.BooleanField("Діє", default=True, db_index=True)
    created_at = models.DateTimeField("Створено", auto_now_add=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Ціна"
        verbose_name_plural = "Ціни"
        ordering = ("product", "price_type", "currency")
        constraints = [
            models.UniqueConstraint(
                fields=("product", "price_type", "currency", "source_sheet", "source_row"),
                name="uniq_catalog_product_price_source",
            )
        ]
        indexes = [
            models.Index(fields=("price_type", "currency")),
        ]

    def __str__(self):
        return f"{self.product}: {self.get_price_type_display()}, {self.amount} {self.currency}"

    def amount_in_uah(self):
        """Convert this price to UAH using the admin-managed exchange rate, so
        catalog sorting/filtering can compare products priced in different
        currencies. Returns None (never a guessed number) when the currency is
        foreign and no rate has been configured yet."""
        if self.currency == CatalogProductPrice.CURRENCY_UAH:
            return self.amount
        rate = ExchangeRate.get_rates().get(self.currency)
        if rate is None:
            return None
        return (self.amount * rate).quantize(Decimal("0.01"))


class ExchangeRate(models.Model):
    """Admin-managed currency-to-UAH rate. Rates change over time, so this is
    a small database table an admin updates, never a hardcoded number."""

    CURRENCY_CHOICES = [
        choice for choice in CatalogProductPrice.CURRENCY_CHOICES if choice[0] != CatalogProductPrice.CURRENCY_UAH
    ]

    currency = models.CharField("Валюта", max_length=3, choices=CURRENCY_CHOICES, unique=True)
    rate_to_uah = models.DecimalField(
        "Курс до гривні",
        max_digits=10,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Скільки гривень коштує одна одиниця цієї валюти.",
    )
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Курс валюти"
        verbose_name_plural = "Курси валют"

    def __str__(self):
        return f"{self.currency}: {self.rate_to_uah or '—'}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self._clear_rate_cache()
        self._refresh_product_prices()

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)
        self._clear_rate_cache()
        self._refresh_product_prices()

    @staticmethod
    def _clear_rate_cache():
        from django.core.cache import cache

        cache.delete("catalog_exchange_rates")

    def _refresh_product_prices(self):
        from catalog.pricing import refresh_price_uah

        refresh_price_uah(CatalogProduct.objects.filter(prices__currency=self.currency).distinct())

    @classmethod
    def get_rates(cls):
        from django.core.cache import cache

        rates = cache.get("catalog_exchange_rates")
        if rates is None:
            rates = dict(cls.objects.exclude(rate_to_uah__isnull=True).values_list("currency", "rate_to_uah"))
            cache.set("catalog_exchange_rates", rates, 300)
        return rates


class CatalogProductComponent(models.Model):
    ROLE_INDOOR = "indoor"
    ROLE_OUTDOOR = "outdoor"
    ROLE_PANEL = "panel"
    ROLE_REMOTE = "remote"
    ROLE_OPTION = "option"
    ROLE_COMPATIBLE_ACCESSORY = "compatible_accessory"
    ROLE_CHOICES = [
        (ROLE_INDOOR, "Внутрішній блок"),
        (ROLE_OUTDOOR, "Зовнішній блок"),
        (ROLE_PANEL, "Панель"),
        (ROLE_REMOTE, "Пульт"),
        (ROLE_OPTION, "Опція"),
        # Distinct from the roles above: those describe parts physically
        # included in one sellable set. This describes an accessory sold as
        # its own catalog entry (e.g. a central controller) that a customer
        # can additionally use with parent_product, without being bundled
        # into its price or "package contents".
        (ROLE_COMPATIBLE_ACCESSORY, "Сумісний аксесуар"),
    ]

    parent_product = models.ForeignKey(
        CatalogProduct, on_delete=models.CASCADE, related_name="components", verbose_name="Комплект"
    )
    component_product = models.ForeignKey(
        CatalogProduct, on_delete=models.CASCADE, related_name="used_in_sets", verbose_name="Складова"
    )
    role = models.CharField("Роль", max_length=30, choices=ROLE_CHOICES)
    quantity = models.PositiveSmallIntegerField("Кількість", default=1)
    notes = models.TextField("Примітки", blank=True, default="")

    class Meta:
        verbose_name = "Складова комплекту"
        verbose_name_plural = "Складові комплектів"
        constraints = [
            models.UniqueConstraint(
                fields=("parent_product", "component_product", "role"),
                name="uniq_catalog_product_component_role",
            )
        ]

    def __str__(self):
        return f"{self.parent_product} -> {self.component_product} ({self.role})"


class CatalogProductImage(models.Model):
    product = models.ForeignKey(CatalogProduct, on_delete=models.CASCADE, related_name="images", verbose_name="Товар")
    image = models.ImageField("Файл", upload_to="catalog/products/", blank=True, null=True)
    source_sheet = models.CharField("Аркуш прайсу", max_length=100, blank=True, default="")
    anchor_row = models.PositiveIntegerField("Рядок", null=True, blank=True)
    anchor_col = models.PositiveIntegerField("Стовпець", null=True, blank=True)
    is_primary = models.BooleanField("Головне", default=False, db_index=True)
    created_at = models.DateTimeField("Створено", auto_now_add=True)

    class Meta:
        verbose_name = "Фото товару"
        verbose_name_plural = "Фото товарів"
        constraints = [
            models.UniqueConstraint(
                fields=("product", "source_sheet", "anchor_row", "anchor_col"),
                name="uniq_catalog_product_image_anchor",
            )
        ]

    def __str__(self):
        return f"{self.product} image"


class CatalogProductImportSource(models.Model):
    product = models.ForeignKey(
        CatalogProduct, on_delete=models.CASCADE, related_name="import_sources", verbose_name="Товар"
    )
    source_file = models.CharField("Файл", max_length=255)
    source_sheet = models.CharField("Аркуш", max_length=100)
    source_row = models.PositiveIntegerField("Рядок")
    source_hash = models.CharField("Хеш", max_length=64, db_index=True)
    raw_row_json = models.JSONField("Рядок прайсу", default=dict, blank=True)
    imported_at = models.DateTimeField("Імпортовано", auto_now=True)

    class Meta:
        verbose_name = "Джерело імпорту"
        verbose_name_plural = "Джерела імпорту"
        constraints = [
            models.UniqueConstraint(
                fields=("source_file", "source_sheet", "source_row"),
                name="uniq_catalog_product_import_source",
            )
        ]
        indexes = [
            models.Index(fields=("source_sheet", "source_row")),
        ]

    def __str__(self):
        return f"{self.source_sheet}:{self.source_row}"


class Review(models.Model):
    conditioner = models.ForeignKey(CatalogProduct, on_delete=models.CASCADE, verbose_name="Товар")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Користувач")
    text = models.TextField("Текст")
    rating = models.IntegerField("Оцінка", null=True)
    is_superseded = models.BooleanField("Замінено новішим", default=False, db_index=True)
    created_at = models.DateTimeField("Створено", default=timezone.now, db_index=True, editable=False)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Відгук"
        verbose_name_plural = "Відгуки"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_between_1_and_5",
            ),
            models.UniqueConstraint(
                fields=("conditioner", "user"),
                condition=models.Q(is_superseded=False),
                name="uniq_active_review_per_user_product",
            ),
        ]

    @property
    def author_name(self):
        """A public name. The username is derived from the email address, so
        showing it would disclose part of the customer's contact data."""
        return self.user.first_name.strip() or "Покупець"

    def __str__(self):
        return f"Review: {self.user.get_username()} ({self.conditioner})"


class ConditionerOrder(models.Model):
    name = models.CharField(max_length=100, verbose_name="Ім'я")
    phone = models.CharField(max_length=100, verbose_name="Телефон")
    address = models.CharField(max_length=100, verbose_name="Адреса")
    conditioner = models.ForeignKey(CatalogProduct, on_delete=models.PROTECT, verbose_name="Товар")
    color = models.ForeignKey(Color, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Колір")
    status = models.CharField(
        "Статус", max_length=20, choices=ORDER_STATUS_CHOICES, default=ORDER_STATUS_NEW, db_index=True
    )
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conditioner_orders",
        verbose_name="Менеджер",
    )
    admin_comment = models.TextField("Коментар менеджера", blank=True, default="")
    # The offer shown to the customer when the order was placed. Catalog prices
    # and exchange rates change later; this is what was actually promised.
    price_amount = models.DecimalField("Ціна", max_digits=12, decimal_places=2, null=True, blank=True)
    price_currency = models.CharField("Валюта", max_length=3, blank=True, default="")
    price_uah = models.DecimalField("Ціна, грн", max_digits=14, decimal_places=2, null=True, blank=True)
    source_page = models.CharField("Сторінка заявки", max_length=255, blank=True, default="", db_index=True)
    client_ip = models.GenericIPAddressField("IP-адреса клієнта", null=True, blank=True)
    unaccepted_reminded_at = models.DateTimeField("Нагадування про неприйняту заявку", null=True, blank=True)
    service_reminder_6m_sent_at = models.DateTimeField("Нагадування про сервіс, 6 міс.", null=True, blank=True)
    service_reminder_12m_sent_at = models.DateTimeField("Нагадування про сервіс, 12 міс.", null=True, blank=True)
    completed_at = models.DateTimeField("Завершено", null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("Створено", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Заявка на товар"
        verbose_name_plural = "Заявки на товари"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("status", "created_at")),
            models.Index(fields=("manager", "status")),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        from django.utils import timezone

        if self.status == ORDER_STATUS_DONE and self.completed_at is None:
            self.completed_at = timezone.now()
        elif self.status != ORDER_STATUS_DONE:
            self.completed_at = None
        super().save(*args, **kwargs)
