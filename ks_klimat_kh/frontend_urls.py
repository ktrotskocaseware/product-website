from django.conf import settings
from django.conf.urls.static import static
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.generic import RedirectView

from ks_klimat_kh.sitemaps import sitemaps
from ks_klimat_kh.views import healthz, robots_txt

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="home", permanent=True)),
    path("robots.txt", robots_txt, name="robots_txt"),
    path("healthz/", healthz, name="healthz"),
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="django.contrib.sitemaps.views.sitemap"),
    path("accounts/", include("allauth.urls")),
    path("catalog/", include("catalog.urls")),
    path("service/", include("service.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = "ks_klimat_kh.views.bad_request"
handler403 = "ks_klimat_kh.views.permission_denied"
handler404 = "ks_klimat_kh.views.page_not_found"
handler500 = "ks_klimat_kh.views.server_error"
