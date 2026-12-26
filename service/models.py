from django.conf import settings
from django.db import models

from ks_klimat_kh.order_status import (
    ORDER_STATUS_CHOICES,
    ORDER_STATUS_DONE,
    ORDER_STATUS_NEW,
)


class AirConditioningService(models.Model):
    CURRENCY_UAH = "UAH"
    CURRENCY_USD = "USD"
    CURRENCY_EUR = "EUR"
    CURRENCY_CHOICES = (
        (CURRENCY_UAH, "UAH"),
        (CURRENCY_USD, "USD"),
        (CURRENCY_EUR, "EUR"),
    )

    service_name = models.CharField("Назва", max_length=100)
    service_price = models.CharField("Ціна на сайті", max_length=100)
    price_from = models.DecimalField("Ціна від", max_digits=12, decimal_places=2, null=True, blank=True, db_index=True)
    currency = models.CharField("Валюта", max_length=3, choices=CURRENCY_CHOICES, default=CURRENCY_UAH)

    class Meta:
        verbose_name = "Послуга"
        verbose_name_plural = "Послуги"

    def __str__(self):
        return self.service_name


class Order(models.Model):
    name = models.CharField(max_length=100, verbose_name="Ім'я")
    phone = models.CharField(max_length=100, verbose_name="Телефон")
    place = models.CharField(max_length=100, verbose_name="Послуга")
    status = models.CharField(
        "Статус", max_length=20, choices=ORDER_STATUS_CHOICES, default=ORDER_STATUS_NEW, db_index=True
    )
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="home_orders",
        verbose_name="Менеджер",
    )
    admin_comment = models.TextField("Коментар менеджера", blank=True, default="")
    source_page = models.CharField("Сторінка заявки", max_length=255, blank=True, default="", db_index=True)
    client_ip = models.GenericIPAddressField("IP-адреса клієнта", null=True, blank=True)
    unaccepted_reminded_at = models.DateTimeField("Нагадування про неприйняту заявку", null=True, blank=True)
    service_reminder_6m_sent_at = models.DateTimeField("Нагадування про сервіс, 6 міс.", null=True, blank=True)
    service_reminder_12m_sent_at = models.DateTimeField("Нагадування про сервіс, 12 міс.", null=True, blank=True)
    completed_at = models.DateTimeField("Завершено", null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("Створено", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Заявка з головної сторінки"
        verbose_name_plural = "Заявки з головної сторінки"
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


class ServiceOrder(models.Model):
    name = models.CharField(max_length=100, verbose_name="Ім'я")
    phone = models.CharField(max_length=100, verbose_name="Телефон")
    # Joined names of every selected service, so its length has no fixed bound.
    place = models.TextField(verbose_name="Послуги", null=True, default="")
    address = models.CharField(max_length=100, verbose_name="Адреса")
    status = models.CharField(
        "Статус", max_length=20, choices=ORDER_STATUS_CHOICES, default=ORDER_STATUS_NEW, db_index=True
    )
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="service_orders",
        verbose_name="Менеджер",
    )
    admin_comment = models.TextField("Коментар менеджера", blank=True, default="")
    source_page = models.CharField("Сторінка заявки", max_length=255, blank=True, default="", db_index=True)
    client_ip = models.GenericIPAddressField("IP-адреса клієнта", null=True, blank=True)
    unaccepted_reminded_at = models.DateTimeField("Нагадування про неприйняту заявку", null=True, blank=True)
    service_reminder_6m_sent_at = models.DateTimeField("Нагадування про сервіс, 6 міс.", null=True, blank=True)
    service_reminder_12m_sent_at = models.DateTimeField("Нагадування про сервіс, 12 міс.", null=True, blank=True)
    completed_at = models.DateTimeField("Завершено", null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("Створено", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Замовлення послуг"
        verbose_name_plural = "Замовлення послуг"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("status", "created_at")),
            models.Index(fields=("manager", "status")),
        ]

    def __str__(self):
        return self.name

    @property
    def service_summary(self):
        names = list(self.items.values_list("name_snapshot", flat=True))
        return ", ".join(names) if names else self.place

    def save(self, *args, **kwargs):
        from django.utils import timezone

        if self.status == ORDER_STATUS_DONE and self.completed_at is None:
            self.completed_at = timezone.now()
        elif self.status != ORDER_STATUS_DONE:
            self.completed_at = None
        super().save(*args, **kwargs)


class ServiceOrderItem(models.Model):
    order = models.ForeignKey(ServiceOrder, on_delete=models.CASCADE, related_name="items", verbose_name="Замовлення")
    service = models.ForeignKey(
        AirConditioningService,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
        verbose_name="Послуга",
    )
    name_snapshot = models.CharField("Назва в замовленні", max_length=100)
    price_snapshot = models.CharField("Ціна в замовленні", max_length=100, blank=True, default="")
    created_at = models.DateTimeField("Створено", auto_now_add=True)

    class Meta:
        verbose_name = "Послуга в замовленні"
        verbose_name_plural = "Послуги в замовленні"
        ordering = ("id",)
        constraints = [
            models.UniqueConstraint(fields=("order", "service"), name="uniq_service_order_item_service"),
        ]

    def __str__(self):
        return f"{self.order_id}: {self.name_snapshot}"


class BotLead(models.Model):
    INTENT_CONSULT = "consultation"
    INTENT_PICK_MODEL = "pick_model"
    INTENT_CHOICES = [
        (INTENT_CONSULT, "Хочу консультацію"),
        (INTENT_PICK_MODEL, "Підібрати модель"),
    ]

    STATUS_NEW = "new"
    STATUS_IN_PROGRESS = "in_progress"
    STATUS_DONE = "done"
    STATUS_CHOICES = [
        (STATUS_NEW, "Нова"),
        (STATUS_IN_PROGRESS, "У роботі"),
        (STATUS_DONE, "Завершена"),
    ]

    telegram_user_id = models.BigIntegerField("Telegram ID", db_index=True)
    telegram_username = models.CharField("Нік у Telegram", max_length=150, blank=True, default="")
    full_name = models.CharField("Ім'я", max_length=200, blank=True, default="")
    phone = models.CharField("Телефон", max_length=32, blank=True, default="")
    intent = models.CharField("Запит", max_length=30, choices=INTENT_CHOICES)
    message = models.TextField("Повідомлення", blank=True, default="")
    status = models.CharField("Статус", max_length=20, choices=STATUS_CHOICES, default=STATUS_NEW, db_index=True)
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bot_leads",
        verbose_name="Менеджер",
    )
    created_at = models.DateTimeField("Створено", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        verbose_name = "Заявка з Telegram"
        verbose_name_plural = "Заявки з Telegram"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.get_intent_display()} ({self.telegram_user_id})"
