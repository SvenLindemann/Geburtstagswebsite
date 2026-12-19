"""Protected gallery (F01–F13, PD29–PD31, TK19–TK23, TK36)."""

import datetime
import uuid
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.guests.models import ConsentText, Person

VIENNA = ZoneInfo("Europe/Vienna")
DEFAULT_ACCESS_END = datetime.datetime(2027, 11, 2, 23, 59, tzinfo=VIENNA)


class GallerySettings(models.Model):
    """F02/F09/TK31: hashtag and access end are maintained in the admin, never hard-coded."""

    hashtag = models.CharField(_("Hashtag"), max_length=80, blank=True, help_text=_("z. B. #LenaSven100 – leer = keine Anzeige"))
    hashtag_note_de = models.CharField(_("Hinweis zum Hashtag (DE)"), max_length=255, blank=True)
    hashtag_note_en = models.CharField(_("Hinweis zum Hashtag (EN)"), max_length=255, blank=True)
    uploads_open = models.BooleanField(_("Gäste-Uploads möglich"), default=True)
    guest_access_end = models.DateTimeField(
        _("Ende Gästezugang"), default=DEFAULT_ACCESS_END, help_text=_("F09: danach kein Zugriff mehr, auch nicht über alte Links.")
    )
    package_max_mb = models.PositiveIntegerField(_("Maximale Paketgröße (MB)"), default=2000)

    class Meta:
        verbose_name = _("Galerie-Einstellungen")
        verbose_name_plural = _("Galerie-Einstellungen")

    def __str__(self):
        return str(_("Galerie-Einstellungen"))

    @classmethod
    def get(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class EventDay(models.TextChoices):
    FRI = "fri", _("Freitag")
    SAT = "sat", _("Samstag")
    SUN = "sun", _("Sonntag")
    OTHER = "other", _("Sonstige")


class UploadBatch(models.Model):
    """F05: the rights confirmation is documented for the selected upload set."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    confirmation_text = models.TextField(_("Bestätigter Text"))
    confirmed_at = models.DateTimeField(_("Bestätigt am"), auto_now_add=True)

    class Meta:
        verbose_name = _("Upload-Satz")
        verbose_name_plural = _("Upload-Sätze")

    def __str__(self):
        return f"{self.user} {self.confirmed_at:%d.%m.%Y %H:%M}"


def original_path(instance, filename):
    return f"gallery/originals/{instance.pk}{instance.extension}"


def thumb_path(instance, filename):
    return f"gallery/thumbs/{instance.pk}.jpg"


def display_path(instance, filename):
    return f"gallery/display/{instance.pk}.jpg"


class MediaItem(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "photo", _("Foto")
        VIDEO = "video", _("Video")

    class Status(models.TextChoices):
        VISIBLE = "visible", _("Sichtbar")
        HIDDEN = "hidden", _("Vorübergehend ausgeblendet")
        DELETED = "deleted", _("Gelöscht")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(UploadBatch, null=True, on_delete=models.SET_NULL, related_name="items")
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="media_items", verbose_name=_("Hochgeladen von")
    )
    kind = models.CharField(_("Art"), max_length=5, choices=Kind.choices)
    extension = models.CharField(max_length=6)
    file = models.FileField(_("Datei"), upload_to=original_path, max_length=200)
    thumbnail = models.ImageField(_("Vorschau"), upload_to=thumb_path, blank=True, max_length=200)
    display = models.ImageField(_("Mobile Größe"), upload_to=display_path, blank=True, max_length=200)
    original_name = models.CharField(_("Originalname"), max_length=255, blank=True)
    content_type = models.CharField(_("Dateityp"), max_length=60)
    size = models.BigIntegerField(_("Größe (Bytes)"))
    sha256 = models.CharField(max_length=64, db_index=True)
    duration = models.FloatField(_("Dauer (s)"), null=True, blank=True)
    captured_at = models.DateTimeField(_("Aufnahmezeitpunkt"), null=True, blank=True)
    event_day = models.CharField(_("Eventtag"), max_length=5, choices=EventDay.choices, default=EventDay.OTHER)
    status = models.CharField(_("Status"), max_length=8, choices=Status.choices, default=Status.VISIBLE)
    status_note = models.CharField(_("Grund/Notiz"), max_length=255, blank=True)
    created_at = models.DateTimeField(_("Hochgeladen am"), auto_now_add=True)

    class Meta:
        ordering = ["captured_at", "created_at"]
        verbose_name = _("Foto/Video")
        verbose_name_plural = _("Fotos & Videos")
        constraints = [models.UniqueConstraint(fields=["uploader", "sha256"], name="media_unique_per_uploader")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.original_name or self.pk}"

    @property
    def is_visible(self):
        return self.status == self.Status.VISIBLE


class MediaReport(models.Model):
    """F11/F13/PD29: report case; never removes the item automatically."""

    class Status(models.TextChoices):
        OPEN = "open", _("Offen")
        IN_PROGRESS = "in_progress", _("In Bearbeitung")
        DONE = "done", _("Erledigt")

    item = models.ForeignKey(MediaItem, on_delete=models.CASCADE, related_name="reports", verbose_name=_("Aufnahme"))
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Gemeldet von"))
    reason = models.TextField(_("Grund"))
    status = models.CharField(_("Status"), max_length=12, choices=Status.choices, default=Status.OPEN)
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Bearbeiter")
    )
    decision = models.TextField(_("Entscheidung"), blank=True)
    response = models.TextField(_("Rückmeldung an meldende Person"), blank=True)
    response_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(_("Gemeldet am"), auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Medienmeldung")
        verbose_name_plural = _("Medienmeldungen")

    def __str__(self):
        return f"#{self.pk} {self.item}"


class WithdrawalCase(models.Model):
    """PD44/TK36: a withdrawn image consent triggers handling of existing media (no face recognition, H07)."""

    class Status(models.TextChoices):
        OPEN = "open", _("Offen")
        IN_PROGRESS = "in_progress", _("In Bearbeitung")
        DONE = "done", _("Erledigt")

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="withdrawal_cases", verbose_name=_("Person"))
    scope = models.CharField(_("Bereich"), max_length=10, choices=ConsentText.Scope.choices)
    status = models.CharField(_("Status"), max_length=12, choices=Status.choices, default=Status.OPEN)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.TextField(_("Bearbeitung"), blank=True, help_text=_("Welche Aufnahmen wurden geprüft/ausgeblendet/gelöscht?"))
    created_at = models.DateTimeField(_("Eröffnet am"), auto_now_add=True)
    closed_at = models.DateTimeField(_("Erledigt am"), null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Rücknahme-Vorgang")
        verbose_name_plural = _("Rücknahme-Vorgänge")

    def __str__(self):
        return f"{self.person} – {self.get_scope_display()}"


class DownloadPackage(models.Model):
    """F08/PD30: total download split per day and size; built in the background, rebuilt only when content changes."""

    class Status(models.TextChoices):
        REQUESTED = "requested", _("Angefordert")
        BUILDING = "building", _("Wird erstellt")
        READY = "ready", _("Bereit")
        FAILED = "failed", _("Fehler")
        STALE = "stale", _("Veraltet")

    day = models.CharField(_("Eventtag"), max_length=5, choices=EventDay.choices)
    part = models.PositiveSmallIntegerField(_("Teil"), default=1)
    item_ids = models.JSONField(default=list)
    signature = models.CharField(max_length=64)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.REQUESTED)
    file = models.FileField(upload_to="gallery/packages/", blank=True, max_length=200)
    size = models.BigIntegerField(_("Größe"), default=0)
    error = models.CharField(max_length=255, blank=True)
    built_at = models.DateTimeField(null=True, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["day", "part"]
        verbose_name = _("Downloadpaket")
        verbose_name_plural = _("Downloadpakete")

    def __str__(self):
        return f"{self.get_day_display()} – Teil {self.part}"
