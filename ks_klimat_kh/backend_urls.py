from django.contrib import admin
from django.urls import path

from ks_klimat_kh.internal_api import internal_telegram_report, internal_telegram_update
from ks_klimat_kh.public_api import product_detail as api_product_detail
from ks_klimat_kh.public_api import product_list as api_product_list
from ks_klimat_kh.telegram_bot import manager_take_order
from ks_klimat_kh.views import admin_login, healthz

urlpatterns = [
    path(
        "admin/quick-assign/<str:order_type>/<int:order_id>/",
        manager_take_order,
        name="manager_take_order",
    ),
    path("admin/login/", admin_login),
    path("admin/", admin.site.urls),
    path("healthz/", healthz, name="healthz"),
    path("api/v1/products/", api_product_list, name="api_product_list"),
    path("api/v1/products/<slug:slug>/", api_product_detail, name="api_product_detail"),
    path("internal/telegram/updates/", internal_telegram_update, name="internal_telegram_update"),
    path("internal/service-reports/telegram/", internal_telegram_report, name="internal_telegram_report"),
]
