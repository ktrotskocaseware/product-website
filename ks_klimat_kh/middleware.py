from django.conf import settings

HEADER_SETTINGS = {
    "Permissions-Policy": "PERMISSIONS_POLICY",
    "Content-Security-Policy": "CONTENT_SECURITY_POLICY",
}


class SecurityHeadersMiddleware:
    """Add the configured browser security policies to every response."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        for header, setting in HEADER_SETTINGS.items():
            policy = getattr(settings, setting, "")
            if policy:
                response.headers.setdefault(header, policy)
        return response
