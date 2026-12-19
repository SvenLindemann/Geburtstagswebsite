"""Personal decisions (B01–B06, PD02, PD05, PD25, PD28, PD44): only the person decides, via login or a personal link."""

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.accounts.services import notify_hosts

from .models import ConsentEvent, ConsentText, ImageConsent, PersonalSettings

LINK_SALT = "guests.personal-settings"
LINK_MAX_AGE = 60 * 60 * 24 * 30


def settings_for(person):
    obj, _ = PersonalSettings.objects.get_or_create(person=person)
    return obj


def consent_for(person, scope):
    obj, _ = ImageConsent.objects.get_or_create(person=person, scope=scope)
    return obj


def make_link_token(person):
    return signing.dumps({"p": person.pk}, salt=LINK_SALT)


def read_link_token(token):
    from .models import Person

    try:
        data = signing.loads(token, salt=LINK_SALT, max_age=LINK_MAX_AGE)
    except signing.BadSignature:
        return None
    person = Person.objects.filter(pk=data.get("p")).first()
    if person is None or hasattr(person, "account"):
        # People with their own login decide in their account (PD09).
        return None
    return person


def send_personal_link(request, person):
    """PD28: purpose-bound link for a companion without own login, sent to their contact address."""
    if not person.contact_email:
        return False
    url = request.build_absolute_uri(reverse("portal:personal_link", args=[make_link_token(person)]))
    main = person.main_person
    with translation.override(person.language):
        subject = _("Deine persönlichen Freigaben für die Geburtstagswebsite")
        body = render_to_string("guests/email/personal_link.txt", {"person": person, "url": url, "main": main})
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [person.contact_email])
    return True


@transaction.atomic
def set_image_consent(person, scope, grant, source):
    consent = ImageConsent.objects.select_for_update().get_or_create(person=person, scope=scope)[0]
    old = consent.status
    if grant:
        text = ConsentText.active(scope)
        if text is None:
            raise ValueError(_("Der Freigabetext ist noch nicht freigegeben."))
        new = ImageConsent.Status.GRANTED
        consent.text = text
    else:
        new = ImageConsent.Status.WITHDRAWN if old == ImageConsent.Status.GRANTED else ImageConsent.Status.DECLINED
    if new == old:
        return consent
    consent.status = new
    consent.changed_at = timezone.now()
    consent.source = source
    consent.save()
    ConsentEvent.objects.create(
        person=person, kind=f"image:{scope}", old_value=old, new_value=new, text=consent.text, source=source
    )
    if new == ImageConsent.Status.WITHDRAWN:
        _on_withdrawal(person, scope)
    return consent


def _on_withdrawal(person, scope):
    """PD44: withdrawal applies to new publications at once and opens a case for existing media."""
    from apps.media.services import open_withdrawal_case

    open_withdrawal_case(person, scope)
    if scope == ConsentText.Scope.PUBLIC:
        notify_hosts(
            f"Social-Media-Freigabe zurückgenommen: {person.full_name}",
            "Bitte eigene Instagram-/Facebook-Beiträge mit dieser Person prüfen (manueller Schritt).",
        )


@transaction.atomic
def set_directory(person, show, phone, email, source):
    ps = PersonalSettings.objects.select_for_update().get_or_create(person=person)[0]
    for field, value in (("show_in_directory", show), ("share_phone", phone), ("share_email", email)):
        old = getattr(ps, field)
        if old != value:
            setattr(ps, field, value)
            ConsentEvent.objects.create(person=person, kind=f"directory:{field}", old_value=str(old), new_value=str(value), source=source)
    ps.save()
    return ps


@transaction.atomic
def set_whatsapp(person, allowed, source):
    ps = PersonalSettings.objects.select_for_update().get_or_create(person=person)[0]
    if ps.whatsapp_allowed != allowed:
        ConsentEvent.objects.create(
            person=person, kind="whatsapp", old_value=str(ps.whatsapp_allowed), new_value=str(allowed),
            contact=person.phone, source=source,
        )
        ps.whatsapp_allowed = allowed
        ps.whatsapp_changed_at = timezone.now()
        ps.save()
    return ps


def directory_entries():
    """PD25: only people who attend AND chose to be visible; contact details only if shared separately."""
    from .models import Answer

    qs = PersonalSettings.objects.filter(show_in_directory=True, person__overall_answer=Answer.YES).select_related("person")
    return [
        {
            "name": ps.person.full_name,
            "phone": ps.person.phone if ps.share_phone else "",
            "email": ps.person.contact_email if ps.share_email else "",
        }
        for ps in sorted(qs, key=lambda x: (x.person.last_name, x.person.first_name))
    ]
