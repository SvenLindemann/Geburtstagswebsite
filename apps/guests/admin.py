from django.contrib import admin, messages
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from apps.accounts.roles import can_manage_guests

from . import services
from .models import Attendance, ChangeRequest, CompanionLink, Event, GuestDraft, Person


class GuestDataPermissionMixin:
    """PD03: the photographer has no access to general guest data, even if a permission is set by mistake."""

    def has_module_permission(self, request):
        return can_manage_guests(request.user) and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return can_manage_guests(request.user) and super().has_view_permission(request, obj)


class AttendanceInline(admin.TabularInline):
    model = Attendance
    extra = 0
    fields = ["event", "answer", "updated_at"]
    readonly_fields = ["updated_at"]


class CompanionInline(admin.StackedInline):
    model = CompanionLink
    fk_name = "main"
    extra = 0
    max_num = 1
    autocomplete_fields = ["companion"]
    verbose_name = _("Begleitperson")


@admin.register(Person)
class PersonAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = [
        "last_name",
        "first_name",
        "role_badge",
        "invited",
        "invitation_variant",
        "overall_answer",
        "submitted_badge",
        "allergy_status",
        "overnight",
        "has_account",
        "possible_duplicate",
    ]
    list_filter = ["invited", "invitation_variant", "overall_answer", "overnight", "allergy_status", "possible_duplicate"]
    search_fields = ["first_name", "last_name", "contact_email", "phone"]
    readonly_fields = ["submitted_at", "version", "created_at", "updated_at"]
    inlines = [CompanionInline, AttendanceInline]
    fieldsets = (
        (None, {"fields": ("first_name", "last_name", "contact_email", "phone", "language")}),
        (_("Einladung"), {"fields": ("invited", "invitation_variant", "possible_duplicate", "admin_note")}),
        (_("Teilnahme & Organisation"), {"fields": ("overall_answer", "overnight", "has_car", "parking_needed")}),
        (_("Essen"), {"fields": ("diet", "diet_note", "allergy_status", "allergy_text")}),
        (_("Anschrift (nur bei Übernachtung)"), {"fields": ("street", "house_number", "postal_code", "city", "country", "birth_date")}),
        (_("Status"), {"fields": ("submitted_at", "version", "created_at", "updated_at")}),
    )

    @admin.display(description=_("Rolle"))
    def role_badge(self, obj):
        return _("Begleitung") if obj.is_companion else _("Hauptperson")

    @admin.display(boolean=True, description=_("Eingereicht"))
    def submitted_badge(self, obj):
        return obj.is_submitted

    @admin.display(boolean=True, description=_("Konto"))
    def has_account(self, obj):
        return hasattr(obj, "account")

    def save_model(self, request, obj, form, change):
        if change:
            obj.version += 1  # TK11: guest forms opened before this change get a version conflict
        super().save_model(request, obj, form, change)


@admin.register(Event)
class EventAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["title_de", "code", "date", "start_time", "location_name", "has_food", "is_confirmed"]
    ordering = ["date", "sort_order"]

    def get_readonly_fields(self, request, obj=None):
        # P03: answers bind to the stable code; it can't change once created.
        return ["code"] if obj else []


@admin.register(ChangeRequest)
class ChangeRequestAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["person", "requested_at", "status", "summary", "decided_by", "decided_at"]
    list_filter = ["status"]
    search_fields = ["person__first_name", "person__last_name"]
    readonly_fields = [
        "person",
        "requested_by",
        "requested_at",
        "changes_table",
        "guest_note",
        "base_version",
        "status",
        "decided_by",
        "decided_at",
    ]
    fields = readonly_fields + ["decision_note"]
    actions = ["approve", "reject"]

    def has_add_permission(self, request):
        return False

    @admin.display(description=_("Änderungen"))
    def summary(self, obj):
        return ", ".join(services.FIELD_LABELS.get(c["field"], c["field"]) for c in obj.changes)

    @admin.display(description=_("Änderungen im Detail"))
    def changes_table(self, obj):
        rows = "".join(
            format_html(
                "<tr><td>{}</td><td>{}</td><td><strong>{}</strong></td></tr>",
                services.FIELD_LABELS.get(c["field"], c["field"]),
                c["old"],
                c["new"],
            )
            for c in obj.changes
        )
        return format_html("<table><tr><th>Feld</th><th>Bisher</th><th>Gewünscht</th></tr>{}</table>", rows)

    def _decide(self, request, queryset, approve):
        for cr in queryset:
            try:
                services.decide_change_request(cr, approve, request.user, cr.decision_note)
            except ValueError as exc:
                messages.warning(request, f"{cr}: {exc}")
        messages.success(request, _("Entscheidung gespeichert, Gast wurde benachrichtigt."))

    @admin.action(description=_("Genehmigen"))
    def approve(self, request, queryset):
        self._decide(request, queryset, True)

    @admin.action(description=_("Ablehnen"))
    def reject(self, request, queryset):
        self._decide(request, queryset, False)


@admin.register(GuestDraft)
class GuestDraftAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["person", "updated_at", "updated_by"]
    readonly_fields = ["person", "data", "based_on_version", "updated_at", "updated_by"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# --- Personal decisions (R3): visible to Lena/Sven/Eventmanager, never set on someone's behalf (TK34) ---

from .models import ConsentEvent, ConsentText, ImageConsent, PersonalSettings  # noqa: E402


@admin.register(ConsentText)
class ConsentTextAdmin(admin.ModelAdmin):
    list_display = ("__str__", "is_active", "channels", "created_at")
    list_filter = ("scope", "is_active")

    def get_readonly_fields(self, request, obj=None):
        # B06: a text people already agreed to stays unchanged – publish a new version instead.
        if obj and ImageConsent.objects.filter(text=obj).exists():
            return ("scope", "version", "text_de", "text_en", "channels")
        return ()


class _ReadOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ImageConsent)
class ImageConsentAdmin(_ReadOnly):
    list_display = ("person", "scope", "status", "text", "changed_at", "source")
    list_filter = ("scope", "status")
    search_fields = ("person__first_name", "person__last_name")


@admin.register(PersonalSettings)
class PersonalSettingsAdmin(_ReadOnly):
    list_display = ("person", "show_in_directory", "share_phone", "share_email", "whatsapp_allowed", "updated_at")
    list_filter = ("whatsapp_allowed", "show_in_directory")
    search_fields = ("person__first_name", "person__last_name")


@admin.register(ConsentEvent)
class ConsentEventAdmin(_ReadOnly):
    list_display = ("at", "person", "kind", "old_value", "new_value", "source", "contact")
    list_filter = ("kind", "source")
    search_fields = ("person__first_name", "person__last_name")
