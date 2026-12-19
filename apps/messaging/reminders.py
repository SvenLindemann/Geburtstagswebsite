"""Automatic reminders (R01–R08, PD19/PD20/PD22/PD43, TK37/TK38). Run by the scheduler, independent of browsers."""

import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone, translation
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from apps.accounts.services import notify_hosts
from apps.guests import services as guest_services
from apps.guests.models import Answer, Person

from . import services
from .models import VIENNA, Message, ReminderHold, ReminderLog, ReminderSettings

CATEGORY_FIELDS = [
    ("overall_answer", _l("Teilnahme")),
    ("events", _l("Zu-/Absagen je Veranstaltung")),
    ("contact", _l("Kontaktdaten")),
    ("diet", _l("Essenspräferenz")),
    ("allergy", _l("Allergien/Unverträglichkeiten")),
    ("overnight", _l("Übernachtung")),
    ("travel", _l("Anreise/Parkplatz")),
    ("address", _l("Anschrift")),
]
FIELD_TO_CATEGORY = {
    "overall_answer": "overall_answer", "events": "events", "phone": "contact", "contact_email": "contact",
    "diet": "diet", "diet_note": "diet", "allergy_status": "allergy", "allergy_text": "allergy",
    "overnight": "overnight", "has_car": "travel", "parking_needed": "travel",
    "first_name": "contact", "last_name": "contact",
}


SUBMIT_LABEL = _l("Absenden der Rückmeldung")


def category_label(key):
    return str(dict(CATEGORY_FIELDS).get(key, SUBMIT_LABEL))


def missing_categories(person):
    """R01/R03/PD04: categories only – never details like allergies or address values."""
    data = guest_services.person_to_data(person)
    errors = guest_services.validate_complete(data)
    cats = []
    for field in errors:
        cat = FIELD_TO_CATEGORY.get(field, "address")
        if cat not in cats:
            cats.append(cat)
    if not cats and not person.is_submitted:
        cats.append("submit")
    ordered = [k for k, _l in CATEGORY_FIELDS if k in cats]
    return ordered + (["submit"] if "submit" in cats else [])


def stage_for(today, deadline):
    """D–7, D, then weekly. Late starters get only the current stage (PD19/R06), never a backlog."""
    if today < deadline - datetime.timedelta(days=7):
        return None
    if today < deadline:
        return "D-7"
    weeks = (today - deadline).days // 7
    return "D" if weeks == 0 else f"W{weeks}"


def held(person, kind, today):
    return ReminderHold.objects.filter(person=person, kind=kind).filter(Q(until__isnull=True) | Q(until__gte=today)).exists()


def _local_now(now):
    return (now or timezone.now()).astimezone(VIENNA)


def _due_today(cfg, now):
    return _local_now(now).time() >= cfg.send_time


def _claim(kind, stage, key):
    try:
        with transaction.atomic():
            return ReminderLog.objects.create(kind=kind, stage=stage, key=key)
    except IntegrityError:
        return None


# --- data reminders ------------------------------------------------------------------


def _data_body(cfg, language, entries):
    intro = cfg.data_text_en if language == "en" and cfg.data_text_en else cfg.data_text_de
    with translation.override(language):
        lines = [intro, ""]
        for person, cats in entries:
            lines.append(f"• {person.full_name}: " + ", ".join(str(category_label(c)) for c in cats))
        lines += [
            "",
            _("Bitte ergänze die Angaben hier (Anmeldung erforderlich):"),
            f"{settings.SITE_URL}/meine-angaben/",
            "",
            "Lena & Sven",
        ]
        subject = _("Erinnerung: Angaben zur Geburtstagsfeier")
    return subject, "\n".join(lines)


def run_data_reminders(now=None):
    cfg = ReminderSettings.get()
    now = now or timezone.now()
    if not cfg.data_enabled or now >= cfg.data_end or not _due_today(cfg, now):
        return 0
    today = _local_now(now).date()
    stage = stage_for(today, cfg.data_deadline)
    if stage is None:
        return 0
    pending = []
    for person in services.eligible_persons():
        if person.overall_answer == Answer.NO or held(person, ReminderHold.Kind.DATA, today):
            continue
        cats = missing_categories(person)
        if not cats or ReminderLog.objects.filter(kind="data", stage=stage, key=str(person.pk)).exists():
            continue
        pending.append((person, cats))
    if not pending:
        return 0
    groups, _missing = services.group_by_contact([p for p, _c in pending], cfg.channel)
    cats_by_person = {p.pk: c for p, c in pending}
    message = Message.objects.create(kind=Message.Kind.DATA_REMINDER, channel=cfg.channel, note=f"Stufe {stage}")
    count = 0
    for address, persons in groups.items():
        claimed = [p for p in persons if _claim("data", stage, str(p.pk))]
        if not claimed:
            continue
        channel = cfg.channel
        if channel == "whatsapp" and not services.whatsapp_allowed(claimed, address):
            channel, address = "email", services.contact_for(claimed[0], "email")
            if not address:
                continue
        lang = services.group_language(claimed)
        subject, body = _data_body(cfg, lang, [(p, cats_by_person[p.pk]) for p in claimed])
        d = services.create_delivery(message, channel, address, claimed, subject, body, lang, {"stage": stage})
        ReminderLog.objects.filter(kind="data", stage=stage, key__in=[str(p.pk) for p in claimed]).update(delivery=d)
        count += 1
    return count


def data_reminder_still_needed(delivery):
    cfg = ReminderSettings.get()
    now = timezone.now()
    if not cfg.data_enabled or now >= cfg.data_end:
        return False
    today = _local_now(now).date()
    for p in delivery.persons.all():
        p.refresh_from_db()
        if p.overall_answer != Answer.NO and missing_categories(p) and not held(p, ReminderHold.Kind.DATA, today):
            return True
    return False


# --- payment reminders ------------------------------------------------------------------


def _payment_body(cfg, language, booking):
    intro = cfg.payment_text_en if language == "en" and cfg.payment_text_en else cfg.payment_text_de
    hotel = booking.hotel
    with translation.override(language):
        lines = [
            intro,
            "",
            f"{_('Buchung')}: {booking.booking_number} – {hotel.name}",
            f"{_('Offener Betrag (einmal pro Einheit)')}: {booking.balance:.2f} {booking.category.currency}",
        ]
        if booking.payment_due_date:
            lines.append(f"{_('Fällig bis')}: {booking.payment_due_date:%d.%m.%Y}")
        if hotel.bank_details_complete:
            lines += [f"{_('Kontoinhaber')}: {hotel.bank_account_holder}", f"IBAN: {hotel.iban}", f"BIC: {hotel.bic}"]
            lines.append(f"{_('Verwendungszweck')}: {booking.booking_number}")
        lines += ["", _("Details und „Zahlung gemeldet“ findest du hier:"), f"{settings.SITE_URL}/unterkunft/", "", "Lena & Sven"]
        subject = _("Erinnerung: offener Betrag für Zusatznächte")
    return subject, "\n".join(lines)


def payment_paused(cfg, booking, now):
    from apps.lodging.models import PaymentReport

    report = booking.payment_reports.filter(status=PaymentReport.Status.REPORTED).order_by("-reported_at").first()
    if report is None:
        return False
    if now < report.reported_at + datetime.timedelta(days=cfg.payment_check_days):
        return True
    # PD20: check period over without full confirmation -> resume and give admins a follow-up once.
    if _claim("payreview", "report", str(report.pk)):
        notify_hosts(
            f"Wiedervorlage Zahlung {booking.booking_number}",
            f"Zahlung wurde am {report.reported_at.astimezone(VIENNA):%d.%m.%Y} gemeldet, ist aber noch nicht vollständig bestätigt. "
            f"Offen: {booking.balance:.2f}. Zahlungserinnerungen laufen wieder.",
        )
    return False


def payment_candidates():
    from apps.lodging.models import Booking

    for b in Booking.objects.exclude(status="cancelled").select_related("category__hotel"):
        if b.amount_due > 0 and b.balance > 0 and b.extra_confirmed_at:
            yield b


def run_payment_reminders(now=None):
    cfg = ReminderSettings.get()
    now = now or timezone.now()
    if not cfg.payment_enabled or not _due_today(cfg, now):
        return 0
    today = _local_now(now).date()
    message = None
    count = 0
    for booking in payment_candidates():
        due = booking.payment_due_date or booking.extra_confirmed_at
        stage = stage_for(today, due)
        if stage is None or payment_paused(cfg, booking, now):
            continue
        persons = [o.person for o in booking.occupancies.select_related("person")]
        persons = [p for p in persons if not held(p, ReminderHold.Kind.PAYMENT, today)]
        if not persons or not _claim("payment", stage, str(booking.pk)):
            continue
        message = message or Message.objects.create(kind=Message.Kind.PAYMENT_REMINDER, channel=cfg.channel)
        groups, _missing = services.group_by_contact(persons, cfg.channel)
        for address, members in groups.items():
            channel = cfg.channel
            if channel == "whatsapp" and not services.whatsapp_allowed(members, address):
                channel, address = "email", services.contact_for(members[0], "email")
                if not address:
                    continue
            lang = services.group_language(members)
            subject, body = _payment_body(cfg, lang, booking)
            services.create_delivery(message, channel, address, members, subject, body, lang, {"booking": booking.pk, "stage": stage})
            count += 1
    return count


def payment_reminder_still_needed(delivery):
    from apps.lodging.models import Booking

    cfg = ReminderSettings.get()
    booking = Booking.objects.filter(pk=delivery.meta.get("booking")).first()
    if not cfg.payment_enabled or booking is None or booking.balance <= 0:
        return False
    return not payment_paused(cfg, booking, timezone.now())


def run_all(now=None):
    return {"data": run_data_reminders(now), "payment": run_payment_reminders(now)}
