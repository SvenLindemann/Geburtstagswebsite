from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext_lazy as _

from . import services
from .models import User
from .roles import is_host


class UserChangeForm(forms.ModelForm):
    class Meta:
        model = User
        fields = "__all__"


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserChangeForm
    ordering = ["-date_joined"]
    list_display = [
        "email",
        "first_name",
        "last_name",
        "email_verified_badge",
        "access_status",
        "auto_approved",
        "person",
        "is_staff",
        "date_joined",
    ]
    list_filter = ["access_status", "is_staff", "auto_approved", "groups"]
    search_fields = ["email", "first_name", "last_name", "person__first_name", "person__last_name"]
    autocomplete_fields = ["person"]
    readonly_fields = [
        "email_verified_at",
        "access_decided_at",
        "access_decided_by",
        "auto_approved",
        "review_note",
        "last_login",
        "date_joined",
    ]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("Registrierung"), {"fields": ("first_name", "last_name", "language", "date_joined", "email_verified_at")}),
        (
            _("Freischaltung"),
            {"fields": ("access_status", "person", "review_note", "auto_approved", "access_decided_at", "access_decided_by")},
        ),
        (_("Adminzugang (nur Lena/Sven)"), {"fields": ("is_active", "is_staff", "is_superuser", "groups")}),
        (_("Sonstiges"), {"fields": ("last_login",)}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),)
    actions = ["approve_selected", "reject_selected", "block_selected"]

    @admin.display(boolean=True, description=_("E-Mail bestätigt"))
    def email_verified_badge(self, obj):
        return obj.email_verified

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        if not is_host(request.user):
            # V11/V13: only Lena/Sven decide registrations and grant admin access.
            ro += ["access_status", "person", "is_staff", "is_superuser", "groups", "is_active"]
        return ro

    def save_model(self, request, obj, form, change):
        if change and "access_status" in form.changed_data:
            if not is_host(request.user):
                raise PermissionDenied
            if obj.access_status == User.AccessStatus.APPROVED and obj.person is None:
                messages.error(request, _("Zum Freischalten muss eine Person zugeordnet sein."))
                obj.access_status = User.AccessStatus.PENDING
            obj.access_decided_by = request.user
            from django.utils import timezone

            obj.access_decided_at = timezone.now()
            obj.auto_approved = False
        super().save_model(request, obj, form, change)

    def _require_host(self, request):
        if not is_host(request.user):
            raise PermissionDenied

    @admin.action(description=_("Freischalten (Person muss zugeordnet sein)"))
    def approve_selected(self, request, queryset):
        self._require_host(request)
        done = 0
        for user in queryset:
            if user.person is None:
                messages.warning(request, f"{user.email}: keine Person zugeordnet – bitte zuerst zuordnen.")
                continue
            try:
                services.approve_user(user, user.person, request.user)
                done += 1
            except ValueError as exc:
                messages.error(request, f"{user.email}: {exc}")
        if done:
            messages.success(request, f"{done} Konto/Konten freigeschaltet.")

    @admin.action(description=_("Ablehnen"))
    def reject_selected(self, request, queryset):
        self._require_host(request)
        for user in queryset:
            services.set_status(user, User.AccessStatus.REJECTED, request.user)

    @admin.action(description=_("Sperren (Zugang entziehen)"))
    def block_selected(self, request, queryset):
        self._require_host(request)
        for user in queryset:
            services.set_status(user, User.AccessStatus.BLOCKED, request.user)
