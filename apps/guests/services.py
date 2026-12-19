"""Guest data rules: drafts, submission, completeness and change requests.

Implements G01–G07, P01–P03, PD04, PD06–PD08, PD26, PD27 and TK11.
H02 (open handover point) is implemented as the proposal from the review:
submission is per person; a companion draft stays separately open.
"""

from dataclasses import dataclass, field
from datetime import date

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.services import notify_hosts

from .models import Answer, Attendance, ChangeRequest, CompanionLink, Event, GuestDraft, Person

# Fields a guest can edit on the guest-data form (besides event answers).
DATA_FIELDS = [
    "contact_email",
    "phone",
    "language",
    "overall_answer",
    "diet",
    "diet_note",
    "allergy_status",
    "allergy_text",
    "overnight",
    "has_car",
    "parking_needed",
    "street",
    "house_number",
    "postal_code",
    "city",
    "country",
    "birth_date",
]
NAME_FIELDS = ["first_name", "last_name"]
ADDRESS_FIELDS = ["street", "house_number", "postal_code", "city", "country"]

# G05/PD07: these apply immediately even after submission.
IMMEDIATE_FIELDS = {"language", "allergy_status", "allergy_text"}

FIELD_LABELS = {
    "first_name": "Vorname",
    "last_name": "Nachname",
    "contact_email": "E-Mail",
    "phone": "Handy",
    "language": "Sprache",
    "overall_answer": "Teilnahme",
    "diet": "Essenspräferenz",
    "diet_note": "Hinweis Essen",
    "allergy_status": "Allergien",
    "allergy_text": "Allergien/Unverträglichkeiten",
    "overnight": "Übernachtung",
    "has_car": "Anreise mit PKW",
    "parking_needed": "Parkplatz",
    "street": "Straße",
    "house_number": "Hausnummer",
    "postal_code": "PLZ",
    "city": "Ort",
    "country": "Land",
    "birth_date": "Geburtsdatum",
}


class VersionConflict(Exception):
    pass


@dataclass
class SubmitResult:
    applied: bool = False
    change_request: ChangeRequest | None = None
    immediate_changes: list = field(default_factory=list)
    nothing_changed: bool = False


def events():
    return list(Event.objects.all())


def person_to_data(person):
    data = {}
    for f in NAME_FIELDS + DATA_FIELDS:
        value = getattr(person, f)
        if isinstance(value, date):
            value = value.isoformat()
        data[f] = value if value is not None else ""
    answers = person.answers_by_code()
    data["events"] = {e.code: answers.get(e.code, Answer.OPEN) for e in events()}
    return data


def current_data(person):
    """What the form should show: the draft if one exists, else the valid state."""
    draft = getattr(person, "draft", None)
    if draft is not None:
        merged = person_to_data(person)
        merged.update({k: v for k, v in draft.data.items() if k != "events"})
        merged["events"].update(draft.data.get("events", {}))
        return merged, True
    return person_to_data(person), False


def normalize(data):
    """Bring form data into canonical form (strings, ISO dates, all event codes)."""
    out = {}
    for f in NAME_FIELDS + DATA_FIELDS:
        if f not in data:
            continue
        value = data.get(f)
        if isinstance(value, date):
            value = value.isoformat()
        out[f] = (value or "").strip() if isinstance(value, str) else (value or "")
    codes = [e.code for e in events()]
    ev = data.get("events", {}) or {}
    out["events"] = {c: ev.get(c) if ev.get(c) in Answer.values else Answer.OPEN for c in codes}
    if out.get("has_car") == Answer.NO:
        out["parking_needed"] = Answer.NO
    for f in ("overall_answer", "overnight", "has_car", "parking_needed"):
        if f in out and out[f] == "":
            out[f] = Answer.OPEN
    if out.get("allergy_status") == "":
        out["allergy_status"] = Person.AllergyStatus.OPEN
    # P03/PD06: a valid overall "no" means "no" for every event.
    if out.get("overall_answer") == Answer.NO:
        out["events"] = {c: Answer.NO for c in codes}
    return out


def validate_complete(data, *, confirm_all_no=False):
    """Return a dict field -> message for everything that blocks final submission (G03/G04/PD04/PD26/PD27)."""
    errors = {}
    if not data.get("first_name"):
        errors["first_name"] = _("Bitte Vornamen angeben.")
    if not data.get("last_name"):
        errors["last_name"] = _("Bitte Nachnamen angeben.")
    overall = data.get("overall_answer")
    if overall not in (Answer.YES, Answer.NO):
        errors["overall_answer"] = _("Bitte „Ich komme“ oder „Ich kann leider nicht teilnehmen“ wählen.")
        return errors
    if overall == Answer.NO:
        # PD04: event-related mandatory data is dropped; a contact stays required.
        if not data.get("contact_email"):
            errors["contact_email"] = _("Bitte eine Kontakt-E-Mail angeben.")
        return errors

    for f, msg in (("phone", _("Bitte Handynummer angeben.")), ("contact_email", _("Bitte E-Mail angeben."))):
        if not data.get(f):
            errors[f] = msg

    evs = events()
    answers = data.get("events", {})
    open_events = [e for e in evs if answers.get(e.code) not in (Answer.YES, Answer.NO)]
    if open_events:
        errors["events"] = _("Bitte für jede Veranstaltung Zusage oder Absage wählen.")
    elif not any(answers.get(e.code) == Answer.YES for e in evs):
        # P03: four single "no" answers -> ask, never reinterpret silently.
        if confirm_all_no:
            pass  # handled by caller (converted to overall no)
        else:
            errors["events"] = _(
                "Du hast alle Veranstaltungen abgesagt. Meinst du eine Gesamtabsage? Dann wähle bitte "
                "„Ich kann leider nicht teilnehmen“."
            )

    if not data.get("diet"):
        errors["diet"] = _("Bitte Essenspräferenz angeben.")
    if data.get("diet") == Person.Diet.OTHER and not data.get("diet_note"):
        errors["diet_note"] = _("Bitte Essenspräferenz beschreiben.")

    food_yes = any(answers.get(e.code) == Answer.YES and e.has_food for e in evs)
    if food_yes:
        status = data.get("allergy_status")
        if status not in (Person.AllergyStatus.NONE, Person.AllergyStatus.SOME):
            errors["allergy_status"] = _("Bitte ausdrücklich angeben, ob Allergien oder Unverträglichkeiten bestehen.")
        elif status == Person.AllergyStatus.SOME and not data.get("allergy_text"):
            errors["allergy_text"] = _("Bitte Allergien/Unverträglichkeiten beschreiben.")

    if data.get("overnight") not in (Answer.YES, Answer.NO):
        errors["overnight"] = _("Bitte angeben, ob du übernachtest.")
    if data.get("has_car") not in (Answer.YES, Answer.NO):
        errors["has_car"] = _("Bitte angeben, ob du mit dem PKW anreist.")
    elif data.get("has_car") == Answer.YES and data.get("parking_needed") not in (Answer.YES, Answer.NO):
        errors["parking_needed"] = _("Bitte angeben, ob du einen Parkplatz benötigst.")

    if data.get("overnight") == Answer.YES:  # PD26
        for f in ADDRESS_FIELDS:
            if not data.get(f):
                errors[f] = _("Bei Übernachtung erforderlich.")
        if not data.get("birth_date"):
            errors["birth_date"] = _("Bei Übernachtung erforderlich.")
    return errors


def _apply(person, data, fields=None):
    fields = fields if fields is not None else [f for f in NAME_FIELDS + DATA_FIELDS if f in data]
    for f in fields:
        value = data.get(f, "")
        if f == "birth_date":
            value = date.fromisoformat(value) if value else None
        setattr(person, f, value)
    if data.get("has_car") == Answer.NO:
        person.parking_needed = Answer.NO
    person.version += 1
    person.save()


def _apply_events(person, events_data):
    by_code = {e.code: e for e in events()}
    for code, answer in events_data.items():
        event = by_code.get(code)
        if event is None:
            continue
        Attendance.objects.update_or_create(person=person, event=event, defaults={"answer": answer})


def diff(person, data):
    """List of (field, old, new) between valid state and desired data."""
    current = person_to_data(person)
    changes = []
    for f in NAME_FIELDS + DATA_FIELDS:
        if f in data and str(current.get(f, "")) != str(data.get(f, "")):
            changes.append({"field": f, "old": current.get(f, ""), "new": data.get(f, "")})
    for code, new in data.get("events", {}).items():
        old = current["events"].get(code, Answer.OPEN)
        if old != new:
            changes.append({"field": f"event:{code}", "old": old, "new": new})
    return changes


@transaction.atomic
def save_draft(person, data, user, version):
    person = Person.objects.select_for_update().get(pk=person.pk)
    if int(version) != person.version:
        raise VersionConflict()
    data = normalize(data)
    GuestDraft.objects.update_or_create(
        person=person, defaults={"data": data, "based_on_version": person.version, "updated_by": user}
    )
    return person


def _notify_allergy(person, data):
    notify_hosts(
        f"Neuer Allergiehinweis: {person.full_name}",
        f"{person.full_name} hat Allergie-Angaben geändert:\n"
        f"Status: {data.get('allergy_status')}\nText: {data.get('allergy_text') or '-'}\n\n"
        "Die Essenslisten im Adminbereich sind bereits aktualisiert.",
    )


@transaction.atomic
def submit(person, data, user, version, guest_note=""):
    """Final submission. Before the first submission data is applied directly;
    afterwards immediate fields apply at once and the rest becomes a change request (G05/G06)."""
    person = Person.objects.select_for_update().get(pk=person.pk)
    if int(version) != person.version:
        raise VersionConflict()
    data = normalize(data)
    errors = validate_complete(data)
    if errors:
        return errors

    result = SubmitResult()
    if not person.is_submitted:
        _apply(person, data)
        _apply_events(person, data["events"])
        person.submitted_at = timezone.now()
        person.save(update_fields=["submitted_at"])
        GuestDraft.objects.filter(person=person).delete()
        if data.get("allergy_status") == Person.AllergyStatus.SOME:
            _notify_allergy(person, data)
        result.applied = True
        return result

    changes = diff(person, data)
    if not changes:
        GuestDraft.objects.filter(person=person).delete()
        result.nothing_changed = True
        return result

    immediate = [c for c in changes if c["field"] in IMMEDIATE_FIELDS]
    pending = [c for c in changes if c["field"] not in IMMEDIATE_FIELDS]
    if immediate:
        _apply(person, data, fields=[c["field"] for c in immediate])
        if any(c["field"].startswith("allergy") for c in immediate):
            _notify_allergy(person, data)
        result.immediate_changes = immediate
    if pending:
        # An older open request for the same person is replaced by the newer desired state.
        ChangeRequest.objects.filter(person=person, status=ChangeRequest.Status.PENDING).update(
            status=ChangeRequest.Status.SUPERSEDED, decided_at=timezone.now()
        )
        result.change_request = ChangeRequest.objects.create(
            person=person,
            requested_by=user,
            data=data,
            changes=pending,
            base_version=person.version,
            guest_note=guest_note,
        )
        notify_hosts(
            f"Änderungsanfrage: {person.full_name}",
            "Neue Änderungsanfrage im Adminbereich:\n"
            + "\n".join(f"- {FIELD_LABELS.get(c['field'], c['field'])}: {c['old']} → {c['new']}" for c in pending),
        )
    GuestDraft.objects.filter(person=person).delete()
    return result


@transaction.atomic
def decide_change_request(cr, approve, admin_user, note=""):
    cr = ChangeRequest.objects.select_for_update().get(pk=cr.pk)
    if cr.status != ChangeRequest.Status.PENDING:
        raise ValueError("Anfrage ist nicht mehr offen.")
    person = Person.objects.select_for_update().get(pk=cr.person_id)
    if approve:
        # "companion" changes are carried out manually by the admin (PD08); approval only records the decision.
        fields = [c["field"] for c in cr.changes if c["field"] in NAME_FIELDS + DATA_FIELDS]
        if fields:
            _apply(person, cr.data, fields=fields)
        else:
            person.version += 1
            person.save(update_fields=["version"])
        ev = {c["field"].split(":", 1)[1]: c["new"] for c in cr.changes if c["field"].startswith("event:")}
        _apply_events(person, ev)
        cr.status = ChangeRequest.Status.APPROVED
    else:
        cr.status = ChangeRequest.Status.REJECTED
    cr.decided_by = admin_user
    cr.decided_at = timezone.now()
    cr.decision_note = note
    cr.save()
    _notify_guest_decision(cr)
    return cr


def _notify_guest_decision(cr):
    """G06: automatic feedback to the guest."""
    from django.conf import settings
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils import translation

    person = cr.person
    to = None
    if hasattr(person, "account"):
        to = person.account.email
    elif person.main_person is not None and hasattr(person.main_person, "account"):
        to = person.main_person.account.email
    to = to or person.contact_email
    if not to:
        return
    with translation.override(person.language):
        body = render_to_string("guests/email/change_decision.txt", {"cr": cr, "person": person})
        subject = _("Deine Änderungsanfrage wurde bearbeitet")
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to])


# --- Companion (Z05, G02, PD08) ------------------------------------------------


def can_manage(user, person):
    """Main account manages itself and its companion (if the companion has no own login)."""
    own = user.person
    if own is None:
        return False
    if person.pk == own.pk:
        return True
    link = CompanionLink.objects.filter(main=own, companion=person).first()
    return link is not None and not hasattr(person, "account")


def companion_editable(main):
    """PD08: before the main person's first final submission the companion may be changed/removed freely."""
    return not main.is_submitted


@transaction.atomic
def add_companion(main, first_name, last_name):
    if main.is_companion:
        raise ValueError(_("Begleitpersonen können keine weitere Begleitung hinzufügen."))
    if hasattr(main, "companion_link"):
        raise ValueError(_("Es ist bereits eine Begleitperson eingetragen."))
    first_name, last_name = first_name.strip(), last_name.strip()
    if not first_name or not last_name:
        raise ValueError(_("Bitte vollständigen Namen der Begleitperson angeben."))
    duplicate = Person.objects.filter(first_name__iexact=first_name, last_name__iexact=last_name).exists()
    companion = Person.objects.create(
        first_name=first_name,
        last_name=last_name,
        language=main.language,  # PD23
        invitation_variant=main.invitation_variant,
        possible_duplicate=duplicate,
    )
    CompanionLink.objects.create(main=main, companion=companion)
    if duplicate:
        notify_hosts(
            "Begleitperson: mögliche Dublette",
            f"{main.full_name} hat {companion.full_name} als Begleitung eingetragen. "
            "Es gibt bereits eine Person mit diesem Namen. Bitte im Adminbereich prüfen und ggf. verknüpfen.",
        )
    return companion


@transaction.atomic
def remove_companion(main):
    if not companion_editable(main):
        raise ValueError(_("Nach der Einreichung bitte eine Änderungsanfrage an Lena & Sven stellen."))
    link = getattr(main, "companion_link", None)
    if link is None:
        return
    companion = link.companion
    link.delete()
    if not hasattr(companion, "account") and not companion.invited:
        companion.delete()


@transaction.atomic
def rename_companion(main, first_name, last_name):
    if not companion_editable(main):
        raise ValueError(_("Nach der Einreichung bitte eine Änderungsanfrage an Lena & Sven stellen."))
    companion = main.companion
    if not first_name.strip() or not last_name.strip():
        raise ValueError(_("Bitte vollständigen Namen der Begleitperson angeben."))
    companion.first_name, companion.last_name = first_name.strip(), last_name.strip()
    companion.version += 1
    companion.save()
    return companion


def request_companion_change(main, user, message):
    cr = ChangeRequest.objects.create(
        person=main, requested_by=user, data={}, changes=[{"field": "companion", "old": "", "new": message}],
        base_version=main.version, guest_note=message,
    )
    notify_hosts(f"Begleitperson-Änderung: {main.full_name}", message)
    return cr
