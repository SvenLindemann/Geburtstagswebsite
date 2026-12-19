"""Registration, e-mail verification and automatic approval (Z02, Z03, Z08, Z09, PD01)."""

import logging

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation

from apps.guests.models import Person

from .models import User

log = logging.getLogger(__name__)

VERIFY_SALT = "accounts.email-verify"


def make_verification_token(user):
    return signing.dumps({"uid": user.pk, "email": user.email}, salt=VERIFY_SALT)


def read_verification_token(token):
    """Return the user for a valid token, or None. Token is bound to the exact e-mail address."""
    try:
        data = signing.loads(token, salt=VERIFY_SALT, max_age=settings.EMAIL_VERIFICATION_MAX_AGE)
    except signing.BadSignature:
        return None
    user = User.objects.filter(pk=data.get("uid"), email=data.get("email")).first()
    return user


def _send(to, subject_template, body_template, context, language):
    with translation.override(language):
        subject = render_to_string(subject_template, context).strip()
        body = render_to_string(body_template, context)
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to])


def send_verification_email(request, user):
    token = make_verification_token(user)
    url = request.build_absolute_uri(reverse("accounts:verify", args=[token]))
    _send(
        user.email,
        "accounts/email/verify_subject.txt",
        "accounts/email/verify_body.txt",
        {"user": user, "url": url},
        user.language,
    )


def send_existing_account_email(request, email, language):
    """Registration with an existing address: tell the owner, reveal nothing to the requester."""
    url = request.build_absolute_uri(reverse("accounts:password_reset"))
    _send(
        email,
        "accounts/email/existing_subject.txt",
        "accounts/email/existing_body.txt",
        {"url": url},
        language,
    )


def notify_hosts(subject, body):
    if settings.HOST_NOTIFICATION_EMAILS:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, settings.HOST_NOTIFICATION_EMAILS)


def find_auto_match(user):
    """PD01: unique name match on the invitation list AND the stored e-mail equals the verified login e-mail.

    Returns (person, reason). person is None when manual review is needed.
    """
    candidates = list(
        Person.objects.filter(
            invited=True,
            first_name__iexact=user.first_name.strip(),
            last_name__iexact=user.last_name.strip(),
        )
    )
    if not candidates:
        return None, "Kein Eintrag mit diesem Namen auf der Einladungsliste."
    if len(candidates) > 1:
        return None, "Name ist mehrdeutig (mehrere Einträge)."
    person = candidates[0]
    if hasattr(person, "account"):
        return None, "Eintrag ist bereits einem anderen Konto zugeordnet."
    if not person.contact_email or person.contact_email.strip().lower() != user.email:
        return None, "E-Mail weicht von der hinterlegten Adresse ab oder fehlt."
    return person, "Automatisch zugeordnet (Name eindeutig, hinterlegte E-Mail bestätigt)."


@transaction.atomic
def confirm_email(user):
    """Mark e-mail verified and try automatic approval. Idempotent."""
    user = User.objects.select_for_update().get(pk=user.pk)
    if user.email_verified_at is None:
        user.email_verified_at = timezone.now()
    if user.access_status == User.AccessStatus.PENDING and user.person_id is None:
        person, reason = find_auto_match(user)
        if person is not None:
            user.person = person
            user.access_status = User.AccessStatus.APPROVED
            user.auto_approved = True
            user.access_decided_at = timezone.now()
            person.language = user.language
            person.save(update_fields=["language"])
        else:
            notify_hosts(
                "Neue Registrierung zur Prüfung",
                f"Eine Registrierung wartet auf manuelle Prüfung im Adminbereich.\nGrund: {reason}",
            )
        user.review_note = reason
    user.save()
    return user


@transaction.atomic
def approve_user(user, person, decided_by):
    """Manual approval by Lena/Sven (V11). Assigns exactly one person (no foreign records)."""
    if User.objects.filter(person=person).exclude(pk=user.pk).exists():
        raise ValueError("Diese Person ist bereits einem anderen Konto zugeordnet.")
    user.person = person
    user.access_status = User.AccessStatus.APPROVED
    user.auto_approved = False
    user.access_decided_by = decided_by
    user.access_decided_at = timezone.now()
    user.save()
    if not person.invited:
        person.invited = True
        person.save(update_fields=["invited"])
    return user


def set_status(user, status, decided_by):
    user.access_status = status
    user.access_decided_by = decided_by
    user.access_decided_at = timezone.now()
    user.save()
    return user
