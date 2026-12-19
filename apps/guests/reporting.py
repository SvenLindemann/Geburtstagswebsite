"""One query basis for dashboard, lists and exports (TK12, V04, E01–E05)."""

from collections import OrderedDict

from django.db.models import Prefetch

from apps.accounts.models import User

from .models import Answer, Attendance, ChangeRequest, Event, Person
from .services import normalize, person_to_data, validate_complete

ANSWER_DE = {"yes": "Ja", "no": "Nein", "open": "Offen", "": ""}


def base_people():
    """Everyone the hosts invited, everyone with an approved account, and every companion."""
    return (
        Person.objects.select_related("companion_link__companion", "companion_of__main")
        .prefetch_related(Prefetch("attendances", queryset=Attendance.objects.select_related("event")))
        .order_by("last_name", "first_name")
    )


def is_missing_data(person):
    """A person who said yes but whose valid state is incomplete, or who never submitted."""
    if person.overall_answer == Answer.NO:
        return False
    return not person.is_submitted or bool(validate_complete(normalize(person_to_data(person))))


def dashboard_numbers():
    people = list(base_people())
    yes = [p for p in people if p.overall_answer == Answer.YES]
    no = [p for p in people if p.overall_answer == Answer.NO]
    open_ = [p for p in people if p.overall_answer == Answer.OPEN]
    events = list(Event.objects.all())
    per_event = []
    for e in events:
        answers = [a for p in people for a in p.attendances.all() if a.event_id == e.id]
        per_event.append(
            {
                "event": e,
                "yes": sum(1 for a in answers if a.answer == Answer.YES),
                "no": sum(1 for a in answers if a.answer == Answer.NO),
            }
        )
    return {
        # V04: guest count = explicit yes, incl. companions; open/no shown separately
        "guests_yes": len(yes),
        "guests_no": len(no),
        "guests_open": len(open_),
        "pending_registrations": User.objects.filter(
            access_status=User.AccessStatus.PENDING, email_verified_at__isnull=False, is_staff=False
        ).count(),
        "unverified_registrations": User.objects.filter(email_verified_at__isnull=True, is_staff=False).count(),
        "pending_changes": ChangeRequest.objects.filter(status=ChangeRequest.Status.PENDING).count(),
        "missing_data": sum(1 for p in yes if is_missing_data(p)),
        "overnight_people": sum(1 for p in yes if p.overnight == Answer.YES),
        "allergies": sum(1 for p in yes if p.allergy_status == Person.AllergyStatus.SOME),
        "per_event": per_event,
        "possible_duplicates": sum(1 for p in people if p.possible_duplicate),
        **lodging_numbers(yes),
    }


def lodging_numbers(yes_people):
    """V04/V06/V14/PD35: open need counted as persons; assigned units counted once per unit."""
    from apps.lodging.extensions import overdue_follow_ups
    from apps.lodging.models import Booking, ExtensionRequest, Occupancy, PaymentReport, UnitCategory

    assigned = set(
        Occupancy.objects.filter(booking__status__in=Booking.ACTIVE).values_list("person_id", flat=True)
    )
    open_need = [p for p in yes_people if p.overnight == Answer.YES and p.pk not in assigned]
    units = []
    for value, label in UnitCategory.UnitType.choices:
        qs = Booking.objects.filter(category__unit_type=value)
        units.append(
            {
                "label": label,
                "provisional": qs.filter(status=Booking.Status.PROVISIONAL).count(),
                "confirmed": qs.filter(status=Booking.Status.CONFIRMED).count(),
            }
        )
    open_balance = [b for b in Booking.objects.filter(status__in=Booking.ACTIVE) if b.balance > 0]
    overpaid = [b for b in Booking.objects.filter(status__in=Booking.ACTIVE) if b.balance < 0]
    return {
        "open_overnight_need_persons": len(open_need),
        "units_by_type": units,
        "units_confirmed": Booking.objects.filter(status=Booking.Status.CONFIRMED).count(),
        "units_provisional": Booking.objects.filter(status=Booking.Status.PROVISIONAL).count(),
        "extension_open": ExtensionRequest.objects.filter(status__in=ExtensionRequest.ACTIVE).count(),
        "extension_overdue": overdue_follow_ups().count(),
        "payment_reports_open": PaymentReport.objects.filter(status=PaymentReport.Status.REPORTED).count(),
        "bookings_with_balance": len(open_balance),
        "bookings_overpaid": len(overpaid),
    }


# --- Export definitions (E03: selectable columns, a default view per list) ---------


def _answer(person, code):
    for a in person.attendances.all():
        if a.event.code == code:
            return ANSWER_DE[a.answer]
    return "Offen"


def _relation(p):
    if p.is_companion:
        return f"Begleitung von {p.companion_of.main.full_name}"
    link = getattr(p, "companion_link", None)
    return f"Hauptperson, Begleitung: {link.companion.full_name}" if link else "Hauptperson"


def _diet(p):
    label = p.get_diet_display() if p.diet else ""
    return f"{label} ({p.diet_note})" if p.diet_note else label


def _allergy(p):
    if p.allergy_status == Person.AllergyStatus.SOME:
        return p.allergy_text
    if p.allergy_status == Person.AllergyStatus.NONE:
        return "Keine"
    return "Nicht beantwortet"


COMMON_COLUMNS = OrderedDict(
    [
        ("last_name", ("Nachname", lambda p: p.last_name)),
        ("first_name", ("Vorname", lambda p: p.first_name)),
        ("relation", ("Zuordnung", _relation)),
        ("overall", ("Teilnahme", lambda p: ANSWER_DE[p.overall_answer])),
        ("submitted", ("Eingereicht", lambda p: "Ja" if p.is_submitted else "Nein")),
        ("email", ("E-Mail", lambda p: p.contact_email)),
        ("phone", ("Handy", lambda p: p.phone)),
        ("language", ("Sprache", lambda p: "Deutsch" if p.language == "de" else "Englisch")),
        ("variant", ("Einladungsfassung", lambda p: p.get_invitation_variant_display())),
        ("diet", ("Essenspräferenz", _diet)),
        ("allergy", ("Allergien/Unverträglichkeiten", _allergy)),
        ("overnight", ("Übernachtung", lambda p: ANSWER_DE[p.overnight])),
        ("car", ("PKW", lambda p: ANSWER_DE[p.has_car])),
        ("parking", ("Parkplatz", lambda p: ANSWER_DE[p.parking_needed])),
        ("address", ("Anschrift", lambda p: ", ".join(x for x in [f"{p.street} {p.house_number}".strip(), f"{p.postal_code} {p.city}".strip(), p.country] if x))),
        ("birth_date", ("Geburtsdatum", lambda p: p.birth_date.strftime("%d.%m.%Y") if p.birth_date else "")),
    ]
)


def event_columns():
    cols = OrderedDict()
    for e in Event.objects.all():
        cols[f"event:{e.code}"] = (e.title_de, lambda p, code=e.code: _answer(p, code))
    return cols


def list_types():
    """Each list: label, allowed columns, default columns, row filter (per event/day)."""
    events = list(Event.objects.all())
    types = OrderedDict()
    all_cols = list(COMMON_COLUMNS) + list(event_columns())
    types["guests"] = {
        "label": "Gästeliste",
        "columns": all_cols,
        "default": ["last_name", "first_name", "relation", "overall", "submitted", "email", "phone", "overnight"]
        + list(event_columns()),
        "filter": lambda p: True,
    }
    # PD27: gastronomy lists contain only purpose-bound data (no address, birthday, room, payment).
    meal_cols = ["last_name", "first_name", "relation", "diet", "allergy"]
    for e in events:
        types[f"meal:{e.code}"] = {
            "label": f"Essensliste {e.title_de}",
            "columns": meal_cols,
            "default": meal_cols,
            "filter": lambda p, code=e.code: _answer(p, code) == "Ja",
            "only_if": e.has_food,
        }
        types[f"entry:{e.code}"] = {
            "label": f"Einlassliste {e.title_de}",
            "columns": ["last_name", "first_name", "relation", "phone"],
            "default": ["last_name", "first_name", "relation"],
            "filter": lambda p, code=e.code: _answer(p, code) == "Ja",
        }
    days = OrderedDict()
    for e in events:
        if e.has_food:
            days.setdefault(e.date, []).append(e.code)
    for day, codes in days.items():
        types[f"mealday:{day.isoformat()}"] = {
            "label": f"Essensliste {day.strftime('%d.%m.%Y')} (Tag)",
            "columns": meal_cols,
            "default": meal_cols,
            "filter": lambda p, codes=codes: any(_answer(p, c) == "Ja" for c in codes),
        }
    return OrderedDict((k, v) for k, v in types.items() if v.get("only_if", True))


HOTEL_COLUMNS = OrderedDict(
    [
        ("booking_number", ("Buchungsnummer", lambda b: b.booking_number)),
        ("category", ("Kategorie", lambda b: b.category.name)),
        ("type", ("Typ", lambda b: b.category.get_unit_type_display())),
        ("unit", ("Zimmer/Einheit", lambda b: b.unit_label)),
        ("occupants", ("Personen", lambda b: ", ".join(o.person.full_name for o in b.occupancies.all()))),
        ("count", ("Anzahl Personen", lambda b: b.occupancies.count())),
        ("check_in", ("Anreise", lambda b: b.check_in.strftime("%d.%m.%Y"))),
        ("check_out", ("Abreise", lambda b: b.check_out.strftime("%d.%m.%Y"))),
        ("host_nights", ("Gastgebernächte", lambda b: len(b.host_nights & set(b.nights)))),
        ("extra_nights", ("Zusatznächte", lambda b: len(b.extra_nights))),
        ("status", ("Status", lambda b: b.get_status_display())),
        ("due", ("Sollbetrag Zimmer", lambda b: float(b.amount_due))),
        ("paid", ("Bestätigt bezahlt", lambda b: float(b.amount_paid))),
        ("balance", ("Restbetrag", lambda b: float(b.balance))),
    ]
)


def hotel_list_types():
    from apps.lodging.models import Hotel

    return OrderedDict(
        (f"hotel:{h.pk}", {"label": f"Hotelliste {h.name}", "columns": list(HOTEL_COLUMNS), "default": list(HOTEL_COLUMNS), "hotel": h})
        for h in Hotel.objects.all()
    )


def build_hotel_rows(list_key, columns):
    from apps.lodging.models import Booking

    lt = hotel_list_types()[list_key]
    allowed = [c for c in columns if c in HOTEL_COLUMNS] or lt["default"]
    header = [HOTEL_COLUMNS[c][0] for c in allowed]
    bookings = (
        Booking.objects.filter(category__hotel=lt["hotel"], status__in=Booking.ACTIVE)
        .select_related("category")
        .prefetch_related("occupancies__person")
    )
    rows = [[HOTEL_COLUMNS[c][1](b) for c in allowed] for b in bookings]
    return lt["label"], header, rows


def all_columns():
    cols = OrderedDict(COMMON_COLUMNS)
    cols.update(event_columns())
    return cols


def build_rows(list_key, columns):
    lt = list_types()[list_key]
    allowed = [c for c in columns if c in lt["columns"]] or lt["default"]
    defs = all_columns()
    header = [defs[c][0] for c in allowed]
    rows = [[defs[c][1](p) for c in allowed] for p in base_people() if lt["filter"](p)]
    return lt["label"], header, rows
