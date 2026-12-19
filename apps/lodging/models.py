"""Accommodation, contingents, bookings, payments and parking (U01–U07, N01–N11, V05–V08, V12, V14, PD16–PD18, PD35, PD41, TK13–TK18).

A Booking is one sold accommodation unit (single/double room, studio, apartment) with its occupants.
Costs belong to the unit and are shown once per unit, never multiplied by persons.
"""

import datetime
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum
from django.utils.translation import gettext_lazy as _

from apps.guests.models import Person

HOST_CHECK_IN = datetime.date(2027, 4, 30)
HOST_CHECK_OUT = datetime.date(2027, 5, 2)  # N02: host nights 30.04./01.05. and 01.05./02.05.


def nights_between(check_in, check_out):
    """TK13: arrival inclusive, departure exclusive (N11)."""
    days = (check_out - check_in).days
    return [check_in + datetime.timedelta(days=i) for i in range(max(days, 0))]


class Hotel(models.Model):
    name = models.CharField(_("Name"), max_length=150)
    address = models.CharField(_("Adresse"), max_length=255, blank=True)
    website = models.URLField(_("Website"), blank=True)
    contact = models.CharField(_("Ansprechpartner/Telefon"), max_length=255, blank=True)
    check_in_info = models.CharField(_("Check-in"), max_length=120, blank=True)
    check_out_info = models.CharField(_("Check-out"), max_length=120, blank=True)
    parking_info_de = models.TextField(_("Parkhinweise (DE)"), blank=True)
    parking_info_en = models.TextField(_("Parkhinweise (EN)"), blank=True)
    cancellation_terms_de = models.TextField(_("Stornobedingungen (DE)"), blank=True)
    cancellation_terms_en = models.TextField(_("Stornobedingungen (EN)"), blank=True)
    bank_account_holder = models.CharField(_("Kontoinhaber"), max_length=150, blank=True)
    iban = models.CharField(_("IBAN"), max_length=40, blank=True)
    bic = models.CharField(_("BIC"), max_length=20, blank=True)
    payment_reference_confirmed = models.BooleanField(
        _("Verwendungszweck vom Hotel bestätigt"),
        default=False,
        help_text=_("PD17: Erst dann Buchungsnummer + Gastname als Verwendungszweck anzeigen."),
    )

    class Meta:
        ordering = ["name"]
        verbose_name = _("Hotel")
        verbose_name_plural = _("Hotels")

    def __str__(self):
        return self.name

    @property
    def bank_details_complete(self):
        return bool(self.bank_account_holder and self.iban)


class UnitCategory(models.Model):
    class UnitType(models.TextChoices):
        SINGLE = "single", _("Einzelzimmer")
        DOUBLE = "double", _("Doppelzimmer")
        STUDIO = "studio", _("Studio")
        APARTMENT = "apartment", _("Apartment")

    hotel = models.ForeignKey(Hotel, on_delete=models.PROTECT, related_name="categories", verbose_name=_("Hotel"))
    name = models.CharField(_("Kategorie"), max_length=120)
    unit_type = models.CharField(_("Typ"), max_length=10, choices=UnitType.choices)
    max_occupancy = models.PositiveSmallIntegerField(_("Maximale Belegung"), default=2)
    extra_night_price = models.DecimalField(
        _("Preis je Zusatznacht und Einheit"),
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Leer = „auf Anfrage“ (N03). Preis gilt pro Einheit, nicht pro Person."),
    )
    currency = models.CharField(_("Währung"), max_length=3, default="EUR")

    class Meta:
        ordering = ["hotel__name", "name"]
        verbose_name = _("Zimmerkategorie")
        verbose_name_plural = _("Zimmerkategorien")

    def __str__(self):
        return f"{self.hotel} – {self.name} ({self.get_unit_type_display()})"


class CategoryNight(models.Model):
    """V05/TK13: contingent per hotel category and night."""

    category = models.ForeignKey(UnitCategory, on_delete=models.CASCADE, related_name="nights", verbose_name=_("Kategorie"))
    night = models.DateField(_("Nacht (Anreisedatum)"))
    total_units = models.PositiveIntegerField(_("Kontingent (Einheiten)"))

    class Meta:
        ordering = ["category", "night"]
        unique_together = [("category", "night")]
        verbose_name = _("Kontingent je Nacht")
        verbose_name_plural = _("Kontingente je Nacht")

    def __str__(self):
        return f"{self.category} {self.night:%d.%m.%Y}: {self.total_units}"


class Booking(models.Model):
    class Status(models.TextChoices):
        PROVISIONAL = "provisional", _("Vorläufig reserviert")
        CONFIRMED = "confirmed", _("Bestätigt")
        CANCELLED = "cancelled", _("Storniert/freigegeben")

    ACTIVE = (Status.PROVISIONAL, Status.CONFIRMED)

    booking_number = models.CharField(_("Buchungsnummer"), max_length=20, unique=True, editable=False)
    category = models.ForeignKey(UnitCategory, on_delete=models.PROTECT, related_name="bookings", verbose_name=_("Kategorie"))
    unit_label = models.CharField(_("Zimmer/Einheit"), max_length=60, blank=True, help_text=_("z. B. Zimmernummer, falls bekannt"))
    status = models.CharField(_("Status"), max_length=12, choices=Status.choices, default=Status.PROVISIONAL)
    host_check_in = models.DateField(_("Gastgeberzeitraum ab"), default=HOST_CHECK_IN)
    host_check_out = models.DateField(_("Gastgeberzeitraum bis"), default=HOST_CHECK_OUT)
    check_in = models.DateField(_("Anreise"), default=HOST_CHECK_IN)
    check_out = models.DateField(_("Abreise"), default=HOST_CHECK_OUT)
    confirmed_extra_amount = models.DecimalField(
        _("Bestätigter Betrag Zusatznächte"),
        max_digits=9,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text=_("Vom Hotel bestätigter Gesamtbetrag der Einheit (TK17: ändert sich nicht still mit Preisänderungen)."),
    )
    fees_amount = models.DecimalField(_("Sonstige Gebühren"), max_digits=9, decimal_places=2, default=Decimal("0.00"))
    fees_note = models.CharField(_("Gebühren-Hinweis"), max_length=255, blank=True)
    extra_confirmed_at = models.DateField(_("Zusatznächte bestätigt am"), null=True, blank=True)
    free_cancellation_until = models.DateField(_("Kostenlos stornierbar bis"), null=True, blank=True)
    admin_note = models.TextField(_("Interne Notiz"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["category__hotel__name", "booking_number"]
        verbose_name = _("Buchung (Unterkunftseinheit)")
        verbose_name_plural = _("Buchungen (Unterkunftseinheiten)")

    def __str__(self):
        return f"{self.booking_number} – {self.category}"

    @property
    def hotel(self):
        return self.category.hotel

    @property
    def nights(self):
        return nights_between(self.check_in, self.check_out)

    @property
    def host_nights(self):
        return set(nights_between(self.host_check_in, self.host_check_out))

    @property
    def extra_nights(self):
        return [n for n in self.nights if n not in self.host_nights]

    @property
    def amount_due(self):
        return (self.confirmed_extra_amount or Decimal(0)) + (self.fees_amount or Decimal(0))

    @property
    def amount_paid(self):
        return self.payments.aggregate(s=Sum("amount"))["s"] or Decimal("0.00")

    @property
    def balance(self):
        """Positive = still open, negative = overpaid/refund case (PD16)."""
        return self.amount_due - self.amount_paid

    @property
    def payment_due_date(self):
        """N09/TK18: 14 days before the actual arrival; if confirmed later than that, immediately (None)."""
        if self.amount_due <= 0:
            return None
        due = self.check_in - datetime.timedelta(days=14)
        if self.extra_confirmed_at and self.extra_confirmed_at > due:
            return None
        return due

    @property
    def has_open_report(self):
        return self.payment_reports.filter(status=PaymentReport.Status.REPORTED).exists()

    def clean(self):
        errors = {}
        if self.check_out <= self.check_in:
            errors["check_out"] = _("Abreise muss nach der Anreise liegen.")
        if self.host_check_out <= self.host_check_in:
            errors["host_check_out"] = _("Gastgeberzeitraum ungültig.")
        # TK16/N01: only adjacent extension, the host period stays fully included.
        if self.check_in > self.host_check_in or self.check_out < self.host_check_out:
            errors["check_in"] = _("Der Aufenthalt muss den Gastgeberzeitraum vollständig enthalten.")
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.booking_number:
            last = Booking.objects.order_by("-id").values_list("id", flat=True).first() or 0
            self.booking_number = f"LS-{last + 1:04d}"
            while Booking.objects.filter(booking_number=self.booking_number).exists():
                last += 1
                self.booking_number = f"LS-{last + 1:04d}"
        super().save(*args, **kwargs)


class Occupancy(models.Model):
    """A person assigned to a unit. A person has at most one unit (V14: open need until assigned)."""

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="occupancies", verbose_name=_("Buchung"))
    person = models.OneToOneField(Person, on_delete=models.CASCADE, related_name="occupancy", verbose_name=_("Person"))
    is_adult = models.BooleanField(_("Volljährig"), default=True)

    class Meta:
        verbose_name = _("Belegung")
        verbose_name_plural = _("Belegungen")

    def __str__(self):
        return f"{self.person} in {self.booking.booking_number}"


class PaymentEntry(models.Model):
    """PD16: payment received according to the hotel; only hosts/event manager record these."""

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payments", verbose_name=_("Buchung"))
    amount = models.DecimalField(_("Betrag"), max_digits=9, decimal_places=2)
    received_on = models.DateField(_("Eingang laut Hotel am"))
    paid_by = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Gezahlt von")
    )
    note = models.CharField(_("Notiz"), max_length=255, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_on"]
        verbose_name = _("Bestätigter Zahlungseingang")
        verbose_name_plural = _("Bestätigte Zahlungseingänge")


class PaymentReport(models.Model):
    """PD20: a guest reports a transfer; this never marks the booking as paid."""

    class Status(models.TextChoices):
        REPORTED = "reported", _("Gemeldet, in Prüfung")
        CHECKED = "checked", _("Geprüft")

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payment_reports", verbose_name=_("Buchung"))
    person = models.ForeignKey(Person, null=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Gemeldet für"))
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reported_at = models.DateTimeField(_("Gemeldet am"), auto_now_add=True)
    amount = models.DecimalField(_("Betrag laut Gast"), max_digits=9, decimal_places=2, null=True, blank=True)
    note = models.CharField(_("Hinweis des Gastes"), max_length=255, blank=True)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.REPORTED)

    class Meta:
        ordering = ["-reported_at"]
        verbose_name = _("Zahlungsmeldung")
        verbose_name_plural = _("Zahlungsmeldungen")


class Vehicle(models.Model):
    """N06/PD18: actual vehicles; a shared car counts once. Parking costs are covered by the hosts."""

    class Status(models.TextChoices):
        WISH = "wish", _("Wunsch")
        CONFIRMED = "confirmed", _("Stellplatz bestätigt")
        DECLINED = "declined", _("Nicht verfügbar")

    persons = models.ManyToManyField(Person, related_name="vehicles", verbose_name=_("Personen"))
    plate = models.CharField(_("Kennzeichen"), max_length=20, blank=True)
    description = models.CharField(_("Fahrzeug"), max_length=100, blank=True)
    booking = models.ForeignKey(
        Booking, null=True, blank=True, on_delete=models.SET_NULL, related_name="vehicles", verbose_name=_("Unterkunft")
    )
    parking_location = models.CharField(_("Parkplatz"), max_length=150, blank=True)
    date_from = models.DateField(_("Von"), null=True, blank=True)
    date_to = models.DateField(_("Bis"), null=True, blank=True)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.WISH)

    class Meta:
        verbose_name = _("Fahrzeug/Stellplatz")
        verbose_name_plural = _("Fahrzeuge/Stellplätze")

    def __str__(self):
        return self.plate or self.description or f"Fahrzeug {self.pk}"


class ExtensionRequest(models.Model):
    """PD11/N05/V08/V12/TK15: a request for adjacent extra nights for a whole unit.

    While active it holds the extra nights in the contingent (no automatic expiry).
    H05 (decided 19.12.2026): guests can only create or withdraw a request; any other change
    (partial cancellation, person leaving, different dates) is done by hosts/event manager in the admin.
    """

    class Status(models.TextChoices):
        CONSENTS = "consents", _("Zustimmungen ausstehend")
        HOTEL = "hotel", _("Hotelprüfung")
        CONFIRMED = "confirmed", _("Bestätigt")
        REJECTED = "rejected", _("Abgelehnt/freigegeben")
        WITHDRAWN = "withdrawn", _("Zurückgezogen")

    ACTIVE = (Status.CONSENTS, Status.HOTEL)

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="extension_requests", verbose_name=_("Buchung"))
    requested_by = models.ForeignKey(Person, null=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Angefragt von"))
    requested_at = models.DateTimeField(_("Angefragt am"), auto_now_add=True)
    new_check_in = models.DateField(_("Gewünschte Anreise"))
    new_check_out = models.DateField(_("Gewünschte Abreise"))
    offer_version = models.PositiveIntegerField(_("Angebotsversion"), default=1)
    price_per_night = models.DecimalField(_("Preis je Nacht (Einheit)"), max_digits=8, decimal_places=2, null=True, blank=True)
    total_price = models.DecimalField(
        _("Gesamtpreis Zusatznächte (Einheit)"), max_digits=9, decimal_places=2, null=True, blank=True,
        help_text=_("Leer = auf Anfrage. Eine Änderung erzeugt eine neue Angebotsversion (PD12)."),
    )
    offer_terms = models.TextField(_("Angebotsbedingungen (Leistungen, Gebühren, Storno)"), blank=True)
    requires_room_change = models.BooleanField(_("Zimmerwechsel nötig"), default=False)
    room_change_details = models.CharField(_("Details Zimmerwechsel"), max_length=255, blank=True)
    status = models.CharField(_("Status"), max_length=10, choices=Status.choices, default=Status.CONSENTS)
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Zuständig")
    )
    last_hotel_contact = models.DateField(_("Letzte Hotelrückmeldung"), null=True, blank=True)
    follow_up_on = models.DateField(_("Wiedervorlage"), null=True, blank=True)
    decided_at = models.DateTimeField(_("Entschieden am"), null=True, blank=True)
    decision_note = models.TextField(_("Notiz"), blank=True)

    class Meta:
        ordering = ["-requested_at"]
        verbose_name = _("Zusatznacht-Anfrage")
        verbose_name_plural = _("Zusatznacht-Anfragen")

    def __str__(self):
        return f"{self.booking.booking_number}: {self.new_check_in:%d.%m.} – {self.new_check_out:%d.%m.}"

    @property
    def is_active(self):
        return self.status in self.ACTIVE

    @property
    def extra_nights(self):
        current = set(self.booking.nights)
        return [n for n in nights_between(self.new_check_in, self.new_check_out) if n not in current]

    def current_consents(self):
        return self.consents.filter(offer_version=self.offer_version)

    @property
    def all_consented(self):
        consents = list(self.current_consents())
        return bool(consents) and all(c.decision == ExtensionConsent.Decision.YES for c in consents)


class ExtensionConsent(models.Model):
    """H04: personal consent of every adult co-occupant to one offer version, also without own login."""

    class Decision(models.TextChoices):
        OPEN = "open", _("Offen")
        YES = "yes", _("Zugestimmt")
        NO = "no", _("Abgelehnt")

    request = models.ForeignKey(ExtensionRequest, on_delete=models.CASCADE, related_name="consents")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="extension_consents", verbose_name=_("Person"))
    offer_version = models.PositiveIntegerField(_("Angebotsversion"))
    decision = models.CharField(_("Entscheidung"), max_length=4, choices=Decision.choices, default=Decision.OPEN)
    decided_at = models.DateTimeField(_("Entschieden am"), null=True, blank=True)
    via = models.CharField(_("Über"), max_length=20, blank=True, help_text=_("login, link oder anfrage"))

    class Meta:
        unique_together = [("request", "person", "offer_version")]
        verbose_name = _("Zustimmung")
        verbose_name_plural = _("Zustimmungen")
