"""Extra-night requests with personal consents (PD11, PD12, PD14, PD15, N01, N05, V08, V12, TK14–TK16, H04, H05)."""

import datetime
from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.accounts.services import notify_hosts

from .models import Booking, CategoryNight, ExtensionConsent, ExtensionRequest, nights_between
from .services import used_units

CONSENT_SALT = "lodging.extension-consent"


def consent_token(consent):
    return signing.dumps({"c": consent.pk, "v": consent.offer_version}, salt=CONSENT_SALT)


def read_consent_token(token):
    """Link is bound to one person, one request and one offer version (H04/PD28-style)."""
    try:
        data = signing.loads(token, salt=CONSENT_SALT, max_age=60 * 60 * 24 * 60)
    except signing.BadSignature:
        return None
    consent = ExtensionConsent.objects.select_related("request__booking__category__hotel", "person").filter(pk=data.get("c")).first()
    if consent is None or consent.offer_version != data.get("v"):
        return None
    if consent.offer_version != consent.request.offer_version:
        return None  # PD12: a link for an outdated offer is no longer valid
    return consent


def contact_email_for(person):
    if hasattr(person, "account"):
        return person.account.email
    return person.contact_email


def _send_consent_link(consent, base_url):
    email = contact_email_for(consent.person)
    if not email:
        return False
    url = base_url.rstrip("/") + reverse("lodging:consent", args=[consent_token(consent)])
    with translation.override(consent.person.language):
        subject = _("Bitte bestätige die Zusatznächte für dein Zimmer")
        body = render_to_string("lodging/email/consent_request.txt", {"consent": consent, "req": consent.request, "url": url})
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [email])
    return True


def _lock_extra_nights(booking, new_in, new_out, exclude_request_id=None):
    current = set(booking.nights)
    extra = [n for n in nights_between(new_in, new_out) if n not in current]
    locked = {
        cn.night: cn for cn in CategoryNight.objects.select_for_update().filter(category=booking.category, night__in=extra)
    }
    problems = []
    for night in extra:
        cn = locked.get(night)
        if cn is None:
            problems.append(_("%(d)s: für diese Nacht gibt es kein Kontingent") % {"d": night.strftime("%d.%m.%Y")})
        elif used_units(booking.category, night, exclude_request_id=exclude_request_id) + 1 > cn.total_units:
            problems.append(_("%(d)s: leider kein freies Zimmer dieser Kategorie") % {"d": night.strftime("%d.%m.%Y")})
    if problems:
        raise ValidationError(problems)
    return extra


@transaction.atomic
def create_request(booking, person, new_in, new_out, base_url):
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status not in Booking.ACTIVE:
        raise ValidationError(_("Diese Buchung ist nicht aktiv."))
    occ = booking.occupancies.filter(person=person).first()
    if occ is None or not occ.is_adult:
        raise ValidationError(_("Nur volljährige Mitbewohner dieser Einheit können Zusatznächte anfragen."))
    # N05: a second concurrent request is a conflict, never a silent overwrite.
    if booking.extension_requests.filter(status__in=ExtensionRequest.ACTIVE).exists():
        raise ValidationError(_("Für dieses Zimmer gibt es bereits eine offene Anfrage."))
    # N01: only adjacent nights, keep the existing stay fully.
    if new_in > booking.check_in or new_out < booking.check_out:
        raise ValidationError(_("Der bisherige Zeitraum muss vollständig enthalten bleiben."))
    if new_in == booking.check_in and new_out == booking.check_out:
        raise ValidationError(_("Bitte mindestens eine zusätzliche Nacht wählen."))
    if new_out <= new_in:
        raise ValidationError(_("Abreise muss nach der Anreise liegen."))
    extra = _lock_extra_nights(booking, new_in, new_out)
    price = booking.category.extra_night_price
    total = (price * len(extra)).quantize(Decimal("0.01")) if price is not None else None
    req = ExtensionRequest.objects.create(
        booking=booking, requested_by=person, new_check_in=new_in, new_check_out=new_out,
        price_per_night=price, total_price=total,
    )
    _create_consents(req, requester=person, base_url=base_url)
    notify_hosts(
        f"Zusatznacht-Anfrage {booking.booking_number}",
        f"{person.full_name} fragt Zusatznächte an: {new_in:%d.%m.%Y} – {new_out:%d.%m.%Y} "
        f"({len(extra)} Nächte, {'auf Anfrage' if total is None else f'{total} {booking.category.currency}'}).",
    )
    return req


def _create_consents(req, requester=None, base_url=""):
    adults = [o.person for o in req.booking.occupancies.select_related("person") if o.is_adult]
    for p in adults:
        if p == requester and req.offer_version == 1:
            ExtensionConsent.objects.create(
                request=req, person=p, offer_version=req.offer_version,
                decision=ExtensionConsent.Decision.YES, decided_at=timezone.now(), via="anfrage",
            )
        else:
            consent = ExtensionConsent.objects.create(request=req, person=p, offer_version=req.offer_version)
            _send_consent_link(consent, base_url)
    _advance(req)


def _advance(req):
    if req.status == ExtensionRequest.Status.CONSENTS and req.all_consented:
        req.status = ExtensionRequest.Status.HOTEL
        req.save(update_fields=["status"])
        notify_hosts(
            f"Zusatznächte {req.booking.booking_number}: alle Zustimmungen da",
            "Bitte beim Hotel anfragen und die Anfrage im Adminbereich bestätigen oder ablehnen.",
        )


@transaction.atomic
def decide_consent(consent, decision, via):
    consent = ExtensionConsent.objects.select_for_update().select_related("request").get(pk=consent.pk)
    req = ExtensionRequest.objects.select_for_update().get(pk=consent.request_id)
    if not req.is_active or consent.offer_version != req.offer_version:
        raise ValidationError(_("Diese Anfrage ist nicht mehr offen oder das Angebot hat sich geändert."))
    consent.decision = decision
    consent.decided_at = timezone.now()
    consent.via = via
    consent.save()
    if decision == ExtensionConsent.Decision.NO:
        # H04: a refusal goes to manual handling; the held nights are NOT released automatically.
        notify_hosts(
            f"Zusatznächte {req.booking.booking_number}: Zustimmung abgelehnt",
            f"{consent.person.full_name} hat der Verlängerung nicht zugestimmt. Bitte im Adminbereich klären.",
        )
    _advance(req)
    return consent


@transaction.atomic
def withdraw(req, person):
    req = ExtensionRequest.objects.select_for_update().get(pk=req.pk)
    if not req.is_active:
        raise ValidationError(_("Diese Anfrage ist nicht mehr offen."))
    if req.requested_by_id != person.pk:
        raise ValidationError(_("Nur die anfragende Person kann die Anfrage zurückziehen."))
    req.status = ExtensionRequest.Status.WITHDRAWN
    req.decided_at = timezone.now()
    req.save()
    notify_hosts(f"Zusatznacht-Anfrage {req.booking.booking_number} zurückgezogen", f"{person.full_name} hat die Anfrage zurückgezogen.")
    return req


@transaction.atomic
def new_offer_version(req, total_price, terms, base_url, requires_room_change=False, room_change_details=""):
    """PD12/PD14: changed price or conditions -> all adults must consent again to the new version."""
    req = ExtensionRequest.objects.select_for_update().get(pk=req.pk)
    if not req.is_active:
        raise ValidationError("Anfrage ist nicht mehr offen.")
    req.offer_version += 1
    req.total_price = total_price
    req.offer_terms = terms
    req.requires_room_change = requires_room_change
    req.room_change_details = room_change_details
    req.status = ExtensionRequest.Status.CONSENTS
    req.save()
    _create_consents(req, requester=None, base_url=base_url)
    return req


@transaction.atomic
def confirm(req, admin_user):
    """V12: convert the same request into the confirmed booking after all consents and hotel confirmation."""
    req = ExtensionRequest.objects.select_for_update().get(pk=req.pk)
    booking = Booking.objects.select_for_update().get(pk=req.booking_id)
    if req.status != ExtensionRequest.Status.HOTEL or not req.all_consented:
        raise ValidationError("Es fehlen Zustimmungen aller Mitbewohner zur aktuellen Angebotsversion.")
    if req.total_price is None:
        raise ValidationError("Bitte zuerst den vom Hotel bestätigten Gesamtpreis als Angebotsversion eintragen.")
    req.status = ExtensionRequest.Status.CONFIRMED
    req.decided_at = timezone.now()
    req.assignee = req.assignee or admin_user
    req.save()
    booking.check_in = req.new_check_in
    booking.check_out = req.new_check_out
    booking.confirmed_extra_amount = (booking.confirmed_extra_amount or Decimal(0)) + req.total_price
    booking.extra_confirmed_at = timezone.localdate()
    booking.full_clean()
    booking.save()
    _notify_occupants(req, confirmed=True)
    return req


@transaction.atomic
def reject(req, admin_user, note=""):
    """Only hosts/event manager release held nights (V08/V12)."""
    req = ExtensionRequest.objects.select_for_update().get(pk=req.pk)
    if not req.is_active:
        raise ValidationError("Anfrage ist nicht mehr offen.")
    req.status = ExtensionRequest.Status.REJECTED
    req.decided_at = timezone.now()
    req.decision_note = note
    req.assignee = req.assignee or admin_user
    req.save()
    _notify_occupants(req, confirmed=False)
    return req


def _notify_occupants(req, confirmed):
    sent = set()
    for occ in req.booking.occupancies.select_related("person"):
        email = contact_email_for(occ.person)
        if not email or email in sent:  # PD22: shared contact only once
            continue
        sent.add(email)
        with translation.override(occ.person.language):
            subject = _("Deine Zusatznächte sind bestätigt") if confirmed else _("Deine Anfrage für Zusatznächte")
            body = render_to_string("lodging/email/extension_decision.txt", {"req": req, "confirmed": confirmed})
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [email])


def overdue_follow_ups(today=None):
    today = today or timezone.localdate()
    return ExtensionRequest.objects.filter(status__in=ExtensionRequest.ACTIVE, follow_up_on__lte=today)
