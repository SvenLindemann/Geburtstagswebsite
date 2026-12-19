from django.contrib import admin
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html

from apps.accounts.roles import can_manage_guests

from .models import Delivery, InboundMessage, Message, ReminderHold, ReminderSettings


class GuestAdminOnly:
    """K01/K06/PD03: only Lena/Sven/Eventmanager – never the photographer."""

    def has_module_permission(self, request):
        return can_manage_guests(request.user) and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return can_manage_guests(request.user) and super().has_view_permission(request, obj)


class DeliveryInline(admin.TabularInline):
    model = Delivery
    fk_name = "message"
    extra = 0
    can_delete = False
    fields = ("address", "channel", "language", "who", "status", "error", "attempts", "sent_at", "fallback_of")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Personen")
    def who(self, obj):
        return ", ".join(p.full_name for p in obj.persons.all())


@admin.register(Message)
class MessageAdmin(GuestAdminOnly, admin.ModelAdmin):
    list_display = ("__str__", "kind", "channel", "created_at", "created_by", "summary")
    list_filter = ("kind", "channel")
    readonly_fields = ("kind", "channel", "subject_de", "body_de", "subject_en", "body_en", "created_by", "created_at", "note")
    inlines = [DeliveryInline]

    def add_view(self, request, form_url="", extra_context=None):
        return redirect("admin_compose")

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Zustellungen")
    def summary(self, obj):
        counts = {}
        for d in obj.deliveries.all():
            counts[d.get_status_display()] = counts.get(d.get_status_display(), 0) + 1
        return ", ".join(f"{k}: {v}" for k, v in counts.items()) or "–"


@admin.register(Delivery)
class DeliveryAdmin(GuestAdminOnly, admin.ModelAdmin):
    list_display = ("message", "address", "channel", "status", "error", "attempts", "sent_at", "updated_at")
    list_filter = ("status", "channel", "message__kind")
    search_fields = ("address", "persons__last_name")
    readonly_fields = [f.name for f in Delivery._meta.fields] + ["persons"]
    actions = ["retry"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="Fehlgeschlagene erneut einplanen")
    def retry(self, request, queryset):
        from django.utils import timezone

        n = queryset.filter(status=Delivery.Status.FAILED).update(status=Delivery.Status.PLANNED, attempts=0, next_attempt_at=timezone.now())
        self.message_user(request, f"{n} Zustellung(en) neu eingeplant.")


@admin.register(InboundMessage)
class InboundMessageAdmin(GuestAdminOnly, admin.ModelAdmin):
    list_display = ("received_at", "channel", "sender", "subject_or_text", "person", "ambiguous", "status", "handler")
    list_filter = ("status", "channel")
    search_fields = ("sender", "subject", "body")
    readonly_fields = ("channel", "sender", "subject", "body", "received_at", "reply_link", "candidate_list")
    fields = ("received_at", "channel", "sender", "subject", "body", "reply_link", "candidate_list", "person", "status", "handler", "note")
    autocomplete_fields = ()

    def has_add_permission(self, request):
        return False

    @admin.display(description="Inhalt")
    def subject_or_text(self, obj):
        return obj.subject or obj.body[:60]

    @admin.display(description="Zuordnung offen", boolean=True)
    def ambiguous(self, obj):
        return obj.person_id is None

    @admin.display(description="Antwort auf")
    def reply_link(self, obj):
        if not obj.in_reply_to:
            return "–"
        url = reverse("admin:messaging_message_change", args=[obj.in_reply_to.message_id])
        return format_html('<a href="{}">{}</a>', url, obj.in_reply_to.message)

    @admin.display(description="Mögliche Personen")
    def candidate_list(self, obj):
        return ", ".join(p.full_name for p in obj.candidates.all()) or "keine – bitte manuell zuordnen"

    def save_model(self, request, obj, form, change):
        if obj.handler is None:
            obj.handler = request.user
        super().save_model(request, obj, form, change)


@admin.register(ReminderSettings)
class ReminderSettingsAdmin(GuestAdminOnly, admin.ModelAdmin):
    fieldsets = (
        ("Datenerinnerungen", {"fields": ("data_enabled", "data_deadline", "data_end", "data_text_de", "data_text_en")}),
        ("Zahlungserinnerungen", {"fields": ("payment_enabled", "payment_check_days", "payment_text_de", "payment_text_en")}),
        ("Versand", {"fields": ("send_time", "channel"), "description": "Erinnerungen: D–7, am Fristtag (D) und danach wöchentlich, jeweils ab der Versandzeit."}),
    )

    def has_add_permission(self, request):
        return not ReminderSettings.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReminderHold)
class ReminderHoldAdmin(GuestAdminOnly, admin.ModelAdmin):
    list_display = ("person", "kind", "until", "note", "created_by")
    list_filter = ("kind",)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
