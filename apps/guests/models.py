from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class Answer(models.TextChoices):
    OPEN = "open", _("Offen")
    YES = "yes", _("Ja")
    NO = "no", _("Nein")


class Event(models.Model):
    """One of the four events (P02). `code` is the stable ID that answers bind to (P03)."""

    code = models.SlugField(_("Stabile Event-ID"), unique=True, max_length=40)
    sort_order = models.PositiveSmallIntegerField(_("Reihenfolge"), default=0)
    title_de = models.CharField(_("Titel (DE)"), max_length=120)
    title_en = models.CharField(_("Titel (EN)"), max_length=120, blank=True)
    date = models.DateField(_("Datum"))
    start_time = models.TimeField(_("Beginn"))
    start_is_approximate = models.BooleanField(_("Beginn ca."), default=False)
    end_time = models.TimeField(_("Ende"), null=True, blank=True)
    end_is_approximate = models.BooleanField(_("Ende ca."), default=False)
    location_name = models.CharField(_("Location"), max_length=120)
    address = models.CharField(_("Adresse"), max_length=255, blank=True)
    website = models.URLField(_("Offizielle Website"), blank=True)
    maps_url = models.URLField(_("Kartenlink"), blank=True)
    description_de = models.TextField(_("Beschreibung (DE)"), blank=True)
    description_en = models.TextField(_("Beschreibung (EN)"), blank=True)
    dresscode_de = models.CharField(_("Dresscode (DE)"), max_length=200, blank=True)
    dresscode_en = models.CharField(_("Dresscode (EN)"), max_length=200, blank=True)
    equipment_de = models.CharField(_("Ausrüstung (DE)"), max_length=200, blank=True)
    equipment_en = models.CharField(_("Ausrüstung (EN)"), max_length=200, blank=True)
    meeting_point_de = models.CharField(_("Treffpunkt / Anfahrt (DE)"), max_length=255, blank=True)
    meeting_point_en = models.CharField(_("Treffpunkt / Anfahrt (EN)"), max_length=255, blank=True)
    next_transfer_de = models.TextField(_("Weg zur nächsten Station (DE)"), blank=True)
    next_transfer_en = models.TextField(_("Weg zur nächsten Station (EN)"), blank=True)
    has_food = models.BooleanField(_("Mit Essen"), default=True)
    is_confirmed = models.BooleanField(
        _("Zeit/Ort bestätigt"), default=False, help_text=_("W04: Unbestätigte Angaben werden als offen markiert.")
    )

    class Meta:
        ordering = ["date", "sort_order", "start_time"]
        verbose_name = _("Veranstaltung")
        verbose_name_plural = _("Veranstaltungen")

    def __str__(self):
        return self.title_de

    def localized(self, field, lang):
        if lang == "en":
            value = getattr(self, f"{field}_en", "")
            if value:
                return value
        return getattr(self, f"{field}_de", "")


class Person(models.Model):
    """A guest as a person (TK07), independent of any login account."""

    class InvitationVariant(models.TextChoices):
        REGULAR = "regular", _("Reguläre Einladung")
        LOCAL = "local", _("Kitzbüheler Fassung (ohne Anreise/Übernachtung)")

    class Diet(models.TextChoices):
        ALL = "all", _("Alles")
        VEGETARIAN = "vegetarian", _("Vegetarisch")
        VEGAN = "vegan", _("Vegan")
        OTHER = "other", _("Andere")

    class AllergyStatus(models.TextChoices):
        OPEN = "open", _("Nicht beantwortet")
        NONE = "none", _("Keine Allergien/Unverträglichkeiten")
        SOME = "some", _("Allergien/Unverträglichkeiten vorhanden")

    first_name = models.CharField(_("Vorname"), max_length=100)
    last_name = models.CharField(_("Nachname"), max_length=100)
    contact_email = models.EmailField(_("Kontakt-E-Mail"), blank=True)
    phone = models.CharField(_("Handy"), max_length=40, blank=True)
    language = models.CharField(_("Sprache"), max_length=2, choices=[("de", "Deutsch"), ("en", "English")], default="de")

    invited = models.BooleanField(
        _("Auf Einladungsliste"), default=False, help_text=_("Von Lena/Sven eingeladener Eintrag (Grundlage für Z02).")
    )
    invitation_variant = models.CharField(
        _("Einladungsfassung"), max_length=10, choices=InvitationVariant.choices, default=InvitationVariant.REGULAR
    )

    overall_answer = models.CharField(_("Gesamtantwort"), max_length=4, choices=Answer.choices, default=Answer.OPEN)
    diet = models.CharField(_("Essenspräferenz"), max_length=12, choices=Diet.choices, blank=True)
    diet_note = models.CharField(_("Essenspräferenz Hinweis"), max_length=255, blank=True)
    allergy_status = models.CharField(
        _("Allergien"), max_length=4, choices=AllergyStatus.choices, default=AllergyStatus.OPEN
    )
    allergy_text = models.TextField(_("Allergien/Unverträglichkeiten"), blank=True)
    overnight = models.CharField(_("Übernachtung"), max_length=4, choices=Answer.choices, default=Answer.OPEN)
    has_car = models.CharField(_("Anreise mit PKW"), max_length=4, choices=Answer.choices, default=Answer.OPEN)
    parking_needed = models.CharField(_("Parkplatz benötigt"), max_length=4, choices=Answer.choices, default=Answer.OPEN)

    street = models.CharField(_("Straße"), max_length=150, blank=True)
    house_number = models.CharField(_("Hausnummer"), max_length=20, blank=True)
    postal_code = models.CharField(_("PLZ"), max_length=20, blank=True)
    city = models.CharField(_("Ort"), max_length=100, blank=True)
    country = models.CharField(_("Land"), max_length=60, blank=True)
    birth_date = models.DateField(_("Geburtsdatum"), null=True, blank=True)

    submitted_at = models.DateTimeField(_("Erstmals eingereicht am"), null=True, blank=True)
    version = models.PositiveIntegerField(_("Version"), default=1)
    admin_note = models.TextField(_("Interne Notiz"), blank=True)
    possible_duplicate = models.BooleanField(
        _("Mögliche Dublette prüfen"), default=False, help_text=_("Name passt zu einem bestehenden Eintrag (H03).")
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        verbose_name = _("Person")
        verbose_name_plural = _("Personen")
        indexes = [models.Index(fields=["last_name", "first_name"]), models.Index(fields=["contact_email"])]

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def full_name(self):
        return str(self)

    @property
    def is_submitted(self):
        return self.submitted_at is not None

    @property
    def main_person(self):
        """The managing main person if this person is a companion."""
        link = getattr(self, "companion_of", None)
        return link.main if link else None

    @property
    def companion(self):
        link = getattr(self, "companion_link", None)
        return link.companion if link else None

    @property
    def is_companion(self):
        return hasattr(self, "companion_of")

    def answers_by_code(self):
        return {a.event.code: a.answer for a in self.attendances.select_related("event")}


class CompanionLink(models.Model):
    """Z05/TK08: at most one companion per main person, no chains."""

    main = models.OneToOneField(Person, on_delete=models.CASCADE, related_name="companion_link", verbose_name=_("Hauptperson"))
    companion = models.OneToOneField(
        Person, on_delete=models.CASCADE, related_name="companion_of", verbose_name=_("Begleitperson")
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Begleitperson-Verknüpfung")
        verbose_name_plural = _("Begleitperson-Verknüpfungen")
        constraints = [models.CheckConstraint(condition=~Q(main=models.F("companion")), name="companion_not_self")]

    def clean(self):
        if self.main_id and CompanionLink.objects.filter(companion_id=self.main_id).exclude(pk=self.pk).exists():
            raise ValidationError(_("Eine Begleitperson kann keine eigene Begleitperson haben."))
        if self.companion_id and CompanionLink.objects.filter(main_id=self.companion_id).exclude(pk=self.pk).exists():
            raise ValidationError(_("Diese Person ist bereits Hauptperson mit eigener Begleitung."))

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.main} + {self.companion}"


class Attendance(models.Model):
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="attendances")
    event = models.ForeignKey(Event, on_delete=models.PROTECT, related_name="attendances")
    answer = models.CharField(_("Antwort"), max_length=4, choices=Answer.choices, default=Answer.OPEN)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("person", "event")]
        verbose_name = _("Eventantwort")
        verbose_name_plural = _("Eventantworten")

    def __str__(self):
        return f"{self.person} – {self.event.code}: {self.answer}"


class GuestDraft(models.Model):
    """G07/TK11: an incomplete draft stored separately from the valid submitted state."""

    person = models.OneToOneField(Person, on_delete=models.CASCADE, related_name="draft")
    data = models.JSONField(default=dict)
    based_on_version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = _("Entwurf")
        verbose_name_plural = _("Entwürfe")


class ChangeRequest(models.Model):
    """G05/G06: organisational changes after submission need approval."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Offen")
        APPROVED = "approved", _("Genehmigt")
        REJECTED = "rejected", _("Abgelehnt")
        SUPERSEDED = "superseded", _("Ersetzt")

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="change_requests", verbose_name=_("Person"))
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Angefragt von")
    )
    requested_at = models.DateTimeField(_("Angefragt am"), auto_now_add=True)
    data = models.JSONField(_("Gewünschter Stand"), default=dict)
    changes = models.JSONField(_("Änderungen"), default=list)
    base_version = models.PositiveIntegerField(default=1)
    guest_note = models.TextField(_("Nachricht des Gastes"), blank=True)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Entschieden von")
    )
    decided_at = models.DateTimeField(_("Entschieden am"), null=True, blank=True)
    decision_note = models.TextField(_("Begründung"), blank=True)

    class Meta:
        ordering = ["-requested_at"]
        verbose_name = _("Änderungsanfrage")
        verbose_name_plural = _("Änderungsanfragen")

    def __str__(self):
        return f"{self.person} ({self.get_status_display()})"


class ConsentText(models.Model):
    """B03: the wording shown before a decision. Only an approved (active) version can be agreed to."""

    class Scope(models.TextChoices):
        GALLERY = "gallery", _("Geschützte Galerie")
        PUBLIC = "public", _("Öffentliche Gastgeberkanäle (Instagram/Facebook)")

    scope = models.CharField(_("Bereich"), max_length=10, choices=Scope.choices)
    version = models.PositiveIntegerField(_("Version"))
    text_de = models.TextField(_("Text (DE)"))
    text_en = models.TextField(_("Text (EN)"), blank=True)
    channels = models.CharField(_("Benannte Kanäle/Konten"), max_length=255, blank=True, help_text=_("z. B. Instagram @…, Facebook-Seite …"))
    is_active = models.BooleanField(_("Freigegeben/aktiv"), default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("scope", "version")]
        ordering = ["scope", "-version"]
        verbose_name = _("Freigabetext")
        verbose_name_plural = _("Freigabetexte")

    def __str__(self):
        return f"{self.get_scope_display()} v{self.version}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_active:
            ConsentText.objects.filter(scope=self.scope).exclude(pk=self.pk).update(is_active=False)

    @classmethod
    def active(cls, scope):
        return cls.objects.filter(scope=scope, is_active=True).first()


class ImageConsent(models.Model):
    """B01/B02/B06: current personal decision per scope. Never preset, never set on behalf of someone else."""

    class Status(models.TextChoices):
        OPEN = "open", _("Offen")
        GRANTED = "granted", _("Erteilt")
        DECLINED = "declined", _("Abgelehnt")
        WITHDRAWN = "withdrawn", _("Zurückgenommen")

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="image_consents")
    scope = models.CharField(_("Bereich"), max_length=10, choices=ConsentText.Scope.choices)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.OPEN)
    text = models.ForeignKey(ConsentText, null=True, blank=True, on_delete=models.PROTECT, verbose_name=_("Textversion"))
    changed_at = models.DateTimeField(_("Geändert am"), null=True, blank=True)
    source = models.CharField(_("Quelle"), max_length=20, blank=True)

    class Meta:
        unique_together = [("person", "scope")]
        verbose_name = _("Bildfreigabe")
        verbose_name_plural = _("Bildfreigaben")

    def __str__(self):
        return f"{self.person} – {self.get_scope_display()}: {self.get_status_display()}"

    @property
    def is_granted(self):
        return self.status == self.Status.GRANTED


class ConsentEvent(models.Model):
    """B06: append-only history of personal settings (image consents, directory, WhatsApp permission)."""

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="consent_events")
    kind = models.CharField(_("Art"), max_length=30)
    old_value = models.CharField(_("Vorher"), max_length=30, blank=True)
    new_value = models.CharField(_("Nachher"), max_length=30)
    text = models.ForeignKey(ConsentText, null=True, blank=True, on_delete=models.PROTECT)
    contact = models.CharField(_("Kontakt"), max_length=120, blank=True)
    source = models.CharField(_("Quelle"), max_length=20, help_text=_("login oder link"))
    at = models.DateTimeField(_("Zeitpunkt"), auto_now_add=True)

    class Meta:
        ordering = ["-at"]
        verbose_name = _("Freigabe-Protokoll")
        verbose_name_plural = _("Freigabe-Protokoll")


class PersonalSettings(models.Model):
    """U04/U05/PD25 directory visibility and K03/PD05 WhatsApp permission – decided by the person personally."""

    person = models.OneToOneField(Person, on_delete=models.CASCADE, related_name="personal")
    show_in_directory = models.BooleanField(_("Teilnahme im Gästeverzeichnis zeigen"), default=False)
    share_phone = models.BooleanField(_("Telefon im Verzeichnis zeigen"), default=False)
    share_email = models.BooleanField(_("E-Mail im Verzeichnis zeigen"), default=False)
    whatsapp_allowed = models.BooleanField(_("Nachrichten per WhatsApp erlaubt"), default=False)
    whatsapp_changed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Persönliche Einstellungen")
        verbose_name_plural = _("Persönliche Einstellungen")
