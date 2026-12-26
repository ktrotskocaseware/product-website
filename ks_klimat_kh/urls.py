from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.generic import RedirectView

from ks_klimat_kh.internal_api import internal_telegram_report, internal_telegram_update
from ks_klimat_kh.public_api import product_detail as api_product_detail
from ks_klimat_kh.public_api import product_list as api_product_list
from ks_klimat_kh.sitemaps import CatalogProductSitemap, StaticViewSitemap
from ks_klimat_kh.telegram_bot import manager_take_order, telegram_webhook
from ks_klimat_kh.views import admin_login, healthz, robots_txt

sitemaps = {
    "static": StaticViewSitemap,
    "conditioners": CatalogProductSitemap,
}


urlpatterns = [
    path(
        "admin/quick-assign/<str:order_type>/<int:order_id>/",
        manager_take_order,
        name="manager_take_order",
    ),
    path("admin/login/", admin_login),
    path("admin/", admin.site.urls),
    path("", RedirectView.as_view(url="/service/home/")),
    path("robots.txt", robots_txt, name="robots_txt"),
    path("healthz/", healthz, name="healthz"),
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="django.contrib.sitemaps.views.sitemap"),
    path("accounts/", include("allauth.urls")),
    path("catalog/", include("catalog.urls")),
    path("service/", include("service.urls")),
    path("api/v1/products/", api_product_list, name="api_product_list"),
    path("api/v1/products/<slug:slug>/", api_product_detail, name="api_product_detail"),
    path("telegram/webhook/<str:secret>/", telegram_webhook, name="telegram_webhook"),
    path("internal/telegram/updates/", internal_telegram_update, name="internal_telegram_update"),
    path("internal/service-reports/telegram/", internal_telegram_report, name="internal_telegram_report"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = "ks_klimat_kh.views.bad_request"
handler403 = "ks_klimat_kh.views.permission_denied"
handler404 = "ks_klimat_kh.views.page_not_found"
handler500 = "ks_klimat_kh.views.server_error"
