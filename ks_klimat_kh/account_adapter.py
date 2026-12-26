from allauth.account.adapter import DefaultAccountAdapter

from ks_klimat_kh.rate_limit import get_client_ip


class AccountAdapter(DefaultAccountAdapter):
    def get_client_ip(self, request):
        """Share one proxy-aware rule with the site's own rate limits, so a
        forged X-Forwarded-For cannot bypass the login limits."""
        return get_client_ip(request) or "unknown"
