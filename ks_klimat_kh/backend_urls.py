from django.contrib import admin
from django.urls import path

from ks_klimat_kh.internal_api import internal_telegram_update
from ks_klimat_kh.views import healthz

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz/", healthz, name="healthz"),
    path("internal/telegram/updates/", internal_telegram_update, name="internal_telegram_update"),
]
