"""Common message layer (TK25–TK30), inbox (K06/TK29) and reminders (R01–R08, TK37/TK38)."""

import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.guests.models import Person

VIENNA = ZoneInfo("Europe/Vienna")


class Channel(models.TextChoices):
    EMAIL = "email", _("E-Mail")
    WHATSAPP = "whatsapp", _("WhatsApp")


class Message(models.Model):
    class Kind(models.TextChoices):
        MANUAL = "manual", _("Einzel-/Rundnachricht")
        NEWS = "news", _("News-Versand")
        DATA_REMINDER = "data_reminder", _("Datenerinnerung")
        PAYMENT_REMINDER = "payment_reminder", _("Zahlungserinnerung")

    kind = models.CharField(_("Anlass"), max_length=20, choices=Kind.choices, default=Kind.MANUAL)
    channel = models.CharField(_("Kanal"), max_length=10, choices=Channel.choices, default=Channel.EMAIL)
    subject_de = models.CharField(_("Betreff (DE)"), max_length=200, blank=True)
    body_de = models.TextField(_("Text (DE)"), blank=True)
    subject_en = models.CharField(_("Betreff (EN)"), max_length=200, blank=True)
    body_en = models.TextField(_("Text (EN)"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(_("Erstellt am"), auto_now_add=True)
    note = models.CharField(_("Hinweis"), max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Nachricht")
        verbose_name_plural = _("Nachrichten")

    def __str__(self):
        return f"{self.get_kind_display()}: {self.subject_de or self.subject_en or self.body_de[:40]}"


class Delivery(models.Model):
    """One delivery per contact (PD22) and channel, with its own rendered text and status (TK28)."""

    class Status(models.TextChoices):
        PLANNED = "planned", _("Geplant")
        PROCESSING = "processing", _("In Bearbeitung")
        SENT = "sent", _("Gesendet")
        DELIVERED = "delivered", _("Zugestellt")
        FAILED = "failed", _("Fehlgeschlagen")
        SKIPPED = "skipped", _("Nicht mehr nötig")

    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="deliveries")
    channel = models.CharField(_("Kanal"), max_length=10, choices=Channel.choices)
    address = models.CharField(_("Kontakt"), max_length=254)
    language = models.CharField(_("Sprache"), max_length=2, default="de")
    persons = models.ManyToManyField(Person, related_name="deliveries", verbose_name=_("Personen"))
    subject = models.CharField(_("Betreff"), max_length=200, blank=True)
    body = models.TextField(_("Text"))
    meta = models.JSONField(default=dict, blank=True)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.PLANNED)
    error = models.CharField(_("Fehler"), max_length=255, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    provider_id = models.CharField(max_length=255, blank=True, db_index=True)
    fallback_of = models.OneToOneField("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="fallback")
    sent_at = models.DateTimeField(_("Gesendet am"), null=True, blank=True)
    updated_at = models.DateTimeField(_("Aktualisiert"), auto_now=True)

    class Meta:
        ordering = ["message", "address"]
        verbose_name = _("Zustellung")
        verbose_name_plural = _("Zustellungen")

    def __str__(self):
        return f"{self.get_channel_display()} → {self.address}: {self.get_status_display()}"


class InboundMessage(models.Model):
    """K06/TK29: event replies by e-mail/WhatsApp, visible only to Lena/Sven/Eventmanager."""

    class Status(models.TextChoices):
        OPEN = "open", _("Offen")
        DONE = "done", _("Erledigt")

    channel = models.CharField(_("Kanal"), max_length=10, choices=Channel.choices)
    sender = models.CharField(_("Absender"), max_length=254)
    subject = models.CharField(_("Betreff"), max_length=255, blank=True)
    body = models.TextField(_("Text"), blank=True)
    provider_id = models.CharField(max_length=255, unique=True)
    in_reply_to = models.ForeignKey(Delivery, null=True, blank=True, on_delete=models.SET_NULL, verbose_name=_("Antwort auf"))
    candidates = models.ManyToManyField(Person, blank=True, related_name="+", verbose_name=_("Mögliche Personen"))
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Zugeordnete Person"))
    handler = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Bearbeiter"))
    status = models.CharField(_("Status"), max_length=5, choices=Status.choices, default=Status.OPEN)
    note = models.TextField(_("Interne Notiz"), blank=True)
    received_at = models.DateTimeField(_("Empfangen am"), auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]
        verbose_name = _("Eingang")
        verbose_name_plural = _("Eingangspostfach")

    def __str__(self):
        return f"{self.get_channel_display()} {self.sender}: {self.subject or self.body[:40]}"

    @property
    def is_ambiguous(self):
        return self.person_id is None


def default_data_end():
    return datetime.datetime(2027, 4, 30, 18, 0, tzinfo=VIENNA)


class ReminderSettings(models.Model):
    """R01/R04/TK31: deadline, send time, primary channel and texts are maintained in the admin."""

    data_enabled = models.BooleanField(_("Datenerinnerungen aktiv"), default=False)
    data_deadline = models.DateField(_("Rückmeldefrist"), default=datetime.date(2027, 2, 28))
    data_end = models.DateTimeField(_("Datenerinnerungen enden"), default=default_data_end)
    send_time = models.TimeField(_("Versandzeit (Europe/Vienna)"), default=datetime.time(10, 0))
    channel = models.CharField(_("Primärer Kanal"), max_length=10, choices=Channel.choices, default=Channel.EMAIL)
    data_text_de = models.TextField(
        _("Einleitung Datenerinnerung (DE)"),
        default="Hallo,\n\nfür die Geburtstagsfeier von Lena & Sven fehlen uns noch ein paar Angaben:",
    )
    data_text_en = models.TextField(
        _("Einleitung Datenerinnerung (EN)"),
        default="Hello,\n\nwe still need a few details for Lena & Sven's birthday celebration:",
    )
    payment_enabled = models.BooleanField(_("Zahlungserinnerungen aktiv"), default=False)
    payment_check_days = models.PositiveSmallIntegerField(_("Prüfzeit nach gemeldeter Zahlung (Tage)"), default=5)
    payment_text_de = models.TextField(
        _("Einleitung Zahlungserinnerung (DE)"),
        default="Hallo,\n\nfür eure bestätigten Zusatznächte ist noch ein Betrag offen:",
    )
    payment_text_en = models.TextField(
        _("Einleitung Zahlungserinnerung (EN)"),
        default="Hello,\n\nthere is still an open amount for your confirmed extra nights:",
    )

    class Meta:
        verbose_name = _("Erinnerungs-Einstellungen")
        verbose_name_plural = _("Erinnerungs-Einstellungen")

    def __str__(self):
        return str(_("Erinnerungs-Einstellungen"))

    @classmethod
    def get(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class ReminderHold(models.Model):
    """PD19/R06: Lena/Sven/Eventmanager can pause reminders per person."""

    class Kind(models.TextChoices):
        DATA = "data", _("Datenerinnerungen")
        PAYMENT = "payment", _("Zahlungserinnerungen")

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="reminder_holds", verbose_name=_("Person"))
    kind = models.CharField(_("Art"), max_length=8, choices=Kind.choices)
    until = models.DateField(_("Pausiert bis einschließlich"), null=True, blank=True, help_text=_("leer = bis auf Weiteres"))
    note = models.CharField(_("Grund"), max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Erinnerungspause")
        verbose_name_plural = _("Erinnerungspausen")

    def __str__(self):
        return f"{self.person} – {self.get_kind_display()}"


class ReminderLog(models.Model):
    """Prevents duplicate stages (R05): one entry per person (data) or booking (payment) and stage."""

    kind = models.CharField(max_length=8)
    stage = models.CharField(max_length=20)
    key = models.CharField(max_length=40)
    delivery = models.ForeignKey(Delivery, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "stage", "key"], name="reminder_stage_once")]
