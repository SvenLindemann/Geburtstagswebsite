"""Inbound event replies (K06/TK26/TK29): assign by contact and conversation, keep ambiguous cases for manual review."""

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.accounts.services import notify_hosts
from apps.guests.models import Person

from .models import Channel, Delivery, InboundMessage
from .services import normalize_phone


def persons_for(channel, sender):
    if channel == Channel.EMAIL:
        email = sender.strip().lower()
        return list(Person.objects.filter(Q(contact_email__iexact=email) | Q(account__email__iexact=email)).distinct())
    phone = normalize_phone(sender if sender.startswith("+") else "+" + sender)
    return [p for p in Person.objects.exclude(phone="") if normalize_phone(p.phone) == phone]


def receive(channel, sender, provider_id, body, subject="", reply_to_id=""):
    reply = Delivery.objects.filter(provider_id=reply_to_id.strip("<>")).first() if reply_to_id else None
    candidates = persons_for(channel, sender)
    if reply is not None:
        in_reply = list(reply.persons.all())
        candidates = [p for p in candidates if p in in_reply] or in_reply
    try:
        with transaction.atomic():
            msg = InboundMessage.objects.create(
                channel=channel, sender=sender, subject=subject[:255], body=body, provider_id=provider_id, in_reply_to=reply,
                person=candidates[0] if len(candidates) == 1 else None,
            )
    except IntegrityError:
        return None  # duplicate webhook delivery
    msg.candidates.set(candidates)
    notify_hosts(
        f"Neue Antwort im Eventpostfach ({msg.get_channel_display()})",
        "Im Adminbereich unter Nachrichten → Eingangspostfach ansehen."
        + ("" if msg.person else " Zuordnung bitte manuell prüfen."),
    )
    return msg
