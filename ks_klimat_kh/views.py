from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string

from ks_klimat_kh.rate_limit import check_rate_limit, rate_limited_response


def healthz(request):
    return JsonResponse({"ok": True, "checks": {"web": "ok"}})


def admin_login(request):
    """The stock admin login has no brute-force protection of its own."""
    if request.method == "POST":
        limit = check_rate_limit(request, "admin_login")
        if limit.limited:
            return rate_limited_response(request, limit)
    return admin.site.login(request)


def robots_txt(request):
    site_url = getattr(settings, "SITE_URL", "").rstrip("/")
    if not site_url:
        site_url = f"{request.scheme}://{request.get_host()}"

    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin/",
        "Disallow: /accounts/",
        "Disallow: /telegram/",
        f"Sitemap: {site_url}/sitemap.xml",
        "",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain")


def bad_request(request, exception):
    return render(request, "errors/400.html", status=400)


def permission_denied(request, exception):
    return render(request, "errors/403.html", status=403)


def page_not_found(request, exception):
    return render(request, "errors/404.html", status=404)


def server_error(request):
    """Rendered without a request, so no context processor queries a database
    that may be the very thing that failed."""
    return HttpResponse(render_to_string("errors/500.html"), status=500)
