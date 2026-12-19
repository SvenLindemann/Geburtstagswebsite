"""Recipients (PD21), contact grouping (PD22/H06), language rules (K11/TK35), queue and fallback (K07/TK30)."""

import datetime
import re
from collections import OrderedDict

from django.db import transaction
from django.utils import timezone

from apps.accounts.services import notify_hosts
from apps.guests.models import Answer, Person, PersonalSettings

from .adapters import PermanentError, TransientError, adapter
from .models import Channel, Delivery, Message

MAX_ATTEMPTS = 3
BATCH = 30  # throttle per scheduler run


def normalize_phone(phone):
    digits = re.sub(r"[^\d+]", "", phone or "")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    return digits if len(digits.lstrip("+")) >= 7 else ""


def eligible_persons():
    """PD21: approved/pre-registered invitees with open or positive overall answer.

    Excluded: valid overall decline, rejected/blocked/unchecked registrations.
    """
    from apps.accounts.models import User

    qs = Person.objects.exclude(overall_answer=Answer.NO).select_related("account")
    result = []
    for p in qs:
        account = getattr(p, "account", None)
        if account is not None and account.access_status != User.AccessStatus.APPROVED:
            continue
        result.append(p)
    return result


def exclusion_reason(person):
    from apps.accounts.models import User

    if person.overall_answer == Answer.NO:
        return "Gesamtabsage"
    account = getattr(person, "account", None)
    if account is not None and account.access_status != User.AccessStatus.APPROVED:
        return f"Konto: {account.get_access_status_display()}"
    return ""


def contact_for(person, channel):
    """Own contact; a companion without own contact is reached via the main person (who manages their data)."""
    if channel == Channel.EMAIL:
        own = (person.contact_email or getattr(getattr(person, "account", None), "email", "") or "").strip().lower()
    else:
        own = normalize_phone(person.phone)
    if own:
        return own
    main = person.main_person
    return contact_for(main, channel) if main else ""


def whatsapp_allowed(persons, address):
    """K03/PD05: the people whose number it is must have allowed WhatsApp."""
    owners = [p for p in persons if normalize_phone(p.phone) == address]
    if not owners:
        owners = [p.main_person for p in persons if p.main_person] or list(persons)
    for p in owners:
        ps = PersonalSettings.objects.filter(person=p).first()
        if not (ps and ps.whatsapp_allowed):
            return False
    return True


def group_language(persons):
    """H06: a shared contact gets one message in the main guest's language."""
    mains = [p for p in persons if not p.is_companion]
    return (mains or persons)[0].language


def group_by_contact(persons, channel):
    groups = OrderedDict()
    missing = []
    for p in persons:
        addr = contact_for(p, channel)
        if not addr:
            missing.append(p)
            continue
        groups.setdefault(addr, []).append(p)
    return groups, missing


def pick_text(message, language, automatic=False):
    """K11: per language if both exist; if only one exists, that one for everybody. TK35: auto → German fallback."""
    has_de = bool(message.body_de.strip())
    has_en = bool(message.body_en.strip())
    if language == "en" and has_en:
        return message.subject_en or message.subject_de, message.body_en, "en"
    if has_de:
        return message.subject_de, message.body_de, "de"
    return message.subject_en, message.body_en, "en"


def preview(message, persons):
    """K04: recipient preview with missing contacts and exclusions visible."""
    groups, missing = group_by_contact(persons, message.channel)
    rows = []
    for addr, members in groups.items():
        lang = group_language(members)
        _s, _b, text_lang = pick_text(message, lang)
        blocked = message.channel == Channel.WHATSAPP and not whatsapp_allowed(members, addr)
        rows.append({"address": addr, "persons": members, "language": lang, "text_language": text_lang, "blocked": blocked})
    return {"rows": rows, "missing": missing}


@transaction.atomic
def queue_message(message, persons):
    """Create one delivery per contact. WhatsApp without permission: e-mail instead (if available), never WhatsApp."""
    info = preview(message, persons)
    created = []
    for row in info["rows"]:
        channel, address = message.channel, row["address"]
        if row["blocked"]:
            channel = Channel.EMAIL
            address = next((contact_for(p, Channel.EMAIL) for p in row["persons"] if contact_for(p, Channel.EMAIL)), "")
            if not address:
                continue
        subject, body, lang = pick_text(message, row["language"])
        d, new = Delivery.objects.get_or_create(
            message=message, channel=channel, address=address,
            defaults={"language": lang, "subject": subject, "body": body, "next_attempt_at": timezone.now()},
        )
        d.persons.add(*row["persons"])
        if new:
            created.append(d)
    return created, info


def create_delivery(message, channel, address, persons, subject, body, language, meta=None):
    d = Delivery.objects.create(
        message=message, channel=channel, address=address, language=language, subject=subject, body=body,
        meta=meta or {}, next_attempt_at=timezone.now(),
    )
    d.persons.add(*persons)
    return d


def _fallback(delivery):
    """K07: switch once to the other usable and allowed channel."""
    if delivery.fallback_of_id is not None or hasattr(delivery, "fallback"):
        return None
    persons = list(delivery.persons.all())
    other = Channel.EMAIL if delivery.channel == Channel.WHATSAPP else Channel.WHATSAPP
    address = next((contact_for(p, other) for p in persons if contact_for(p, other)), "")
    if not address or not adapter(other).available():
        return None
    if other == Channel.WHATSAPP and not whatsapp_allowed(persons, address):
        return None
    fb = create_delivery(delivery.message, other, address, persons, delivery.subject, delivery.body, delivery.language, delivery.meta)
    fb.fallback_of = delivery
    fb.save(update_fields=["fallback_of"])
    return fb


def mark_failed(delivery, error):
    delivery.status = Delivery.Status.FAILED
    delivery.error = error[:255]
    delivery.save()
    fb = _fallback(delivery)
    if fb is None:
        names = ", ".join(p.full_name for p in delivery.persons.all())
        notify_hosts(
            f"Nachricht nicht zustellbar: {names}",
            f"Zustellung an {delivery.address} ({delivery.get_channel_display()}) ist fehlgeschlagen: {error}\n"
            "Ein weiterer Kanal steht nicht zur Verfügung. Bitte im Adminbereich unter Nachrichten prüfen.",
        )
    return fb


def still_needed(delivery):
    """R05/TK37: re-check reminders right before sending."""
    from . import reminders

    kind = delivery.message.kind
    if kind == Message.Kind.DATA_REMINDER:
        return reminders.data_reminder_still_needed(delivery)
    if kind == Message.Kind.PAYMENT_REMINDER:
        return reminders.payment_reminder_still_needed(delivery)
    if delivery.channel == Channel.WHATSAPP:
        return whatsapp_allowed(list(delivery.persons.all()), delivery.address)
    return True


def send_delivery(delivery):
    if not still_needed(delivery):
        if delivery.channel == Channel.WHATSAPP and delivery.message.kind == Message.Kind.MANUAL:
            return mark_failed(delivery, "WhatsApp-Erlaubnis wurde zurückgenommen.")
        delivery.status = Delivery.Status.SKIPPED
        delivery.save()
        return None
    delivery.status = Delivery.Status.PROCESSING
    delivery.attempts += 1
    delivery.save()
    try:
        provider_id = adapter(delivery.channel).send(delivery)
    except TransientError as exc:
        if delivery.attempts >= MAX_ATTEMPTS:
            return mark_failed(delivery, str(exc))
        delivery.status = Delivery.Status.PLANNED
        delivery.error = str(exc)[:255]
        delivery.next_attempt_at = timezone.now() + datetime.timedelta(minutes=5 * delivery.attempts)
        delivery.save()
        return None
    except PermanentError as exc:
        return mark_failed(delivery, str(exc))
    delivery.status = Delivery.Status.SENT
    delivery.provider_id = provider_id or ""
    delivery.sent_at = timezone.now()
    delivery.error = ""
    delivery.save()
    return None


def process_queue(limit=BATCH):
    now = timezone.now()
    ids = list(
        Delivery.objects.filter(status=Delivery.Status.PLANNED, next_attempt_at__lte=now)
        .order_by("next_attempt_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    done = 0
    for pk in ids:
        with transaction.atomic():
            d = Delivery.objects.select_for_update(skip_locked=True).filter(pk=pk, status=Delivery.Status.PLANNED).first()
            if d is None:
                continue
            send_delivery(d)
            done += 1
    return done


# --- provider callbacks (TK28) ---------------------------------------------------------

STATUS_MAP = {
    "sent": Delivery.Status.SENT,
    "delivered": Delivery.Status.DELIVERED,
    "read": Delivery.Status.DELIVERED,  # missing read receipts are never an error
}


def apply_status(provider_id, status, error=""):
    d = Delivery.objects.filter(provider_id=provider_id).first()
    if d is None:
        return None
    if status == "failed":
        if d.status != Delivery.Status.FAILED:
            mark_failed(d, error or "Zustellung fehlgeschlagen")
        return d
    new = STATUS_MAP.get(status)
    if new is None:
        return d  # unknown states are never shown as delivered
    if not (d.status == Delivery.Status.DELIVERED and new == Delivery.Status.SENT):
        d.status = new
        d.save(update_fields=["status", "updated_at"])
    return d
