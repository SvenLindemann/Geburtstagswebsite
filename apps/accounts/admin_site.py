from django.conf import settings
from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm
from django_otp.admin import OTPAdminAuthenticationForm, OTPAdminSite


class SecureAdminSite(OTPAdminSite):
    """Q04: two-factor login for all admin roles. Can be switched off only for local development."""

    site_header = "Lena & Sven – Adminbereich"
    site_title = "Lena & Sven Admin"
    index_title = "Verwaltung"
    index_template = "admin/custom_index.html"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.login_form = OTPAdminAuthenticationForm if settings.ADMIN_REQUIRE_OTP else AdminAuthenticationForm

    def has_permission(self, request):
        if settings.ADMIN_REQUIRE_OTP:
            return super().has_permission(request)
        return AdminSite.has_permission(self, request)
