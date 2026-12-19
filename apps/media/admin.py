from django.contrib import admin, messages
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from . import services
from .models import DownloadPackage, GallerySettings, MediaItem, MediaReport, UploadBatch, WithdrawalCase


@admin.register(GallerySettings)
class GallerySettingsAdmin(admin.ModelAdmin):
    list_display = ("__str__", "hashtag", "uploads_open", "guest_access_end")

    def has_add_permission(self, request):
        return not GallerySettings.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


def _preview(item, size=90):
    if item.thumbnail and item.status != MediaItem.Status.DELETED:
        return format_html('<img src="{}" width="{}" style="border-radius:6px">', reverse("media:file", args=[item.pk, "vorschau"]), size)
    return "▶" if item.kind == MediaItem.Kind.VIDEO else "–"


@admin.register(MediaItem)
class MediaItemAdmin(admin.ModelAdmin):
    list_display = ("preview", "kind", "event_day", "captured_at", "uploader_name", "status", "open_reports", "created_at")
    list_filter = ("status", "kind", "event_day")
    list_editable = ("event_day",)
    actions = ["hide", "show", "soft_delete"]
    readonly_fields = (
        "preview_large", "kind", "original_name", "content_type", "size", "duration", "captured_at", "uploader_name", "batch", "created_at", "status",
    )
    fields = ("preview_large", "event_day", "status", "status_note", "kind", "original_name", "content_type", "size", "duration", "captured_at", "uploader_name", "batch", "created_at")
    list_per_page = 50

    def has_add_permission(self, request):
        return False  # uploads go through the upload page with rights confirmation (F05)

    def has_delete_permission(self, request, obj=None):
        return False  # deletion removes the files but keeps the record (audit)

    @admin.display(description="Vorschau")
    def preview(self, obj):
        return _preview(obj)

    @admin.display(description="Vorschau")
    def preview_large(self, obj):
        link = format_html('<a href="{}" target="_blank">Öffnen</a>', reverse("media:item", args=[obj.pk]))
        return format_html("{}<br>{}", _preview(obj, 320), link)

    @admin.display(description="Hochgeladen von")
    def uploader_name(self, obj):
        return obj.uploader.get_full_name() if obj.uploader else "–"

    @admin.display(description="Offene Meldungen")
    def open_reports(self, obj):
        return obj.reports.exclude(status=MediaReport.Status.DONE).count() or ""

    @admin.action(description="Vorübergehend ausblenden")
    def hide(self, request, queryset):
        for item in queryset.exclude(status=MediaItem.Status.DELETED):
            services.set_item_status(item, MediaItem.Status.HIDDEN, f"Ausgeblendet von {request.user}")
        messages.success(request, "Ausgeblendet.")

    @admin.action(description="Wieder anzeigen")
    def show(self, request, queryset):
        for item in queryset.filter(status=MediaItem.Status.HIDDEN):
            services.set_item_status(item, MediaItem.Status.VISIBLE)
        messages.success(request, "Wieder sichtbar.")

    @admin.action(description="Endgültig löschen (Dateien entfernen)")
    def soft_delete(self, request, queryset):
        for item in queryset.exclude(status=MediaItem.Status.DELETED):
            services.set_item_status(item, MediaItem.Status.DELETED, f"Gelöscht von {request.user}")
        messages.success(request, "Gelöscht.")

    def save_model(self, request, obj, form, change):
        if change and "event_day" in form.changed_data:
            services.mark_packages_stale(form.initial.get("event_day"))
            services.mark_packages_stale(obj.event_day)
        super().save_model(request, obj, form, change)


@admin.register(MediaReport)
class MediaReportAdmin(admin.ModelAdmin):
    list_display = ("__str__", "preview", "status", "assignee", "reporter_name", "created_at")
    list_filter = ("status",)
    readonly_fields = ("preview_large", "item_status", "reporter_name", "reason", "created_at", "response_sent_at")
    fields = ("preview_large", "item_status", "reporter_name", "reason", "created_at", "status", "assignee", "decision", "response", "response_sent_at")
    actions = ["hide_items"]

    def has_add_permission(self, request):
        return False

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "assignee":
            from django.contrib.auth import get_user_model

            kwargs["queryset"] = get_user_model().objects.filter(is_staff=True, is_active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="Aufnahme")
    def preview(self, obj):
        return _preview(obj.item, 60)

    @admin.display(description="Aufnahme")
    def preview_large(self, obj):
        return format_html(
            '{}<br><a href="{}">Aufnahme verwalten (ausblenden/löschen)</a>',
            _preview(obj.item, 320),
            reverse("admin:media_mediaitem_change", args=[obj.item.pk]),
        )

    @admin.display(description="Status der Aufnahme")
    def item_status(self, obj):
        return obj.item.get_status_display()

    @admin.display(description="Gemeldet von")
    def reporter_name(self, obj):
        return obj.reporter.get_full_name() if obj.reporter else "–"

    @admin.action(description="Gemeldete Aufnahmen vorübergehend ausblenden")
    def hide_items(self, request, queryset):
        for r in queryset.select_related("item"):
            if r.item.status == MediaItem.Status.VISIBLE:
                services.set_item_status(r.item, MediaItem.Status.HIDDEN, f"Meldung #{r.pk}")
            if r.status == MediaReport.Status.OPEN:
                r.status = MediaReport.Status.IN_PROGRESS
                r.assignee = r.assignee or request.user
                r.save()
        messages.success(request, "Ausgeblendet.")

    def save_model(self, request, obj, form, change):
        if obj.assignee is None and obj.status != MediaReport.Status.OPEN:
            obj.assignee = request.user
        super().save_model(request, obj, form, change)
        if "response" in form.changed_data and obj.response:
            if services.send_report_response(obj):
                messages.info(request, "Rückmeldung an die meldende Person gesendet.")


@admin.register(WithdrawalCase)
class WithdrawalCaseAdmin(admin.ModelAdmin):
    list_display = ("person_name", "scope", "status", "handled_by", "created_at", "closed_at")
    list_filter = ("status", "scope")
    readonly_fields = ("person_name", "scope", "created_at", "closed_at", "handled_by")
    fields = ("person_name", "scope", "created_at", "status", "note", "handled_by", "closed_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Person")
    def person_name(self, obj):
        return obj.person.full_name  # only the name – no further guest data for the photographer (PD03)

    def save_model(self, request, obj, form, change):
        obj.handled_by = request.user
        if obj.status == WithdrawalCase.Status.DONE and not obj.closed_at:
            obj.closed_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(UploadBatch)
class UploadBatchAdmin(admin.ModelAdmin):
    list_display = ("__str__", "confirmed_at", "item_count")
    readonly_fields = ("user", "confirmation_text", "confirmed_at")

    def has_add_permission(self, request):
        return False

    @admin.display(description="Dateien")
    def item_count(self, obj):
        return obj.items.count()


@admin.register(DownloadPackage)
class DownloadPackageAdmin(admin.ModelAdmin):
    list_display = ("__str__", "status", "size", "built_at", "error")
    list_filter = ("status", "day")
    readonly_fields = ("day", "part", "status", "size", "built_at", "error", "signature")
    exclude = ("item_ids", "file")

    def has_add_permission(self, request):
        return False
