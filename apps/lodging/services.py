"""Contingent checks (TK14) and booking helpers."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .models import Booking, CategoryNight, ExtensionRequest, nights_between


def used_units(category, night, exclude_booking_id=None, exclude_request_id=None):
    """Units in use on a night: active bookings covering it plus active extension requests holding it."""
    qs = Booking.objects.filter(
        category=category, status__in=Booking.ACTIVE, check_in__lte=night, check_out__gt=night
    )
    if exclude_booking_id:
        qs = qs.exclude(pk=exclude_booking_id)
    holds = (
        ExtensionRequest.objects.filter(
            booking__category=category,
            booking__status__in=Booking.ACTIVE,
            status__in=ExtensionRequest.ACTIVE,
            new_check_in__lte=night,
            new_check_out__gt=night,
        )
        .exclude(booking__check_in__lte=night, booking__check_out__gt=night)
    )
    if exclude_request_id:
        holds = holds.exclude(pk=exclude_request_id)
    return qs.count() + holds.count()


def availability(category, check_in, check_out, exclude_booking_id=None):
    """Return list of (night, total or None, used, free) for every night of the stay."""
    rows = {cn.night: cn.total_units for cn in CategoryNight.objects.filter(category=category, night__gte=check_in, night__lt=check_out)}
    result = []
    for night in nights_between(check_in, check_out):
        total = rows.get(night)
        used = used_units(category, night, exclude_booking_id)
        free = None if total is None else total - used
        result.append((night, total, used, free))
    return result


def check_and_lock(booking):
    """TK14: check the contingent for every night inside one transaction, locking the contingent rows.

    Two concurrent saves on the last free unit serialize on the same rows, so at most one succeeds.
    Missing contingent data never produces a seemingly valid booking (TK17).
    """
    if booking.status not in Booking.ACTIVE:
        return
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("check_and_lock must run inside a transaction")
    nights = nights_between(booking.check_in, booking.check_out)
    locked = {
        cn.night: cn
        for cn in CategoryNight.objects.select_for_update().filter(category=booking.category, night__in=nights)
    }
    # Also lock the competing bookings of this category so counts are stable.
    list(
        Booking.objects.select_for_update()
        .filter(category=booking.category, status__in=Booking.ACTIVE)
        .filter(Q(check_in__lt=booking.check_out) & Q(check_out__gt=booking.check_in))
        .values_list("id", flat=True)
    )
    problems = []
    for night in nights:
        cn = locked.get(night)
        if cn is None:
            problems.append(f"{night:%d.%m.%Y}: kein Kontingent hinterlegt")
            continue
        if used_units(booking.category, night, booking.pk) + 1 > cn.total_units:
            problems.append(f"{night:%d.%m.%Y}: keine freie Einheit in dieser Kategorie")
    if problems:
        raise ValidationError("Kontingent reicht nicht: " + "; ".join(problems))


@transaction.atomic
def save_booking(booking):
    booking.full_clean()
    check_and_lock(booking)
    booking.save()
    return booking


def validate_occupants(booking, persons):
    if len(persons) > booking.category.max_occupancy:
        raise ValidationError(
            f"Höchstens {booking.category.max_occupancy} Personen in {booking.category.get_unit_type_display()}."
        )


def booking_for(person):
    occ = getattr(person, "occupancy", None)
    if occ is None or occ.booking.status not in Booking.ACTIVE:
        return None
    return occ.booking
