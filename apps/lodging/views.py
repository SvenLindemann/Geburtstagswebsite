from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.content.models import InfoPage
from apps.guests.models import Answer, Person
from apps.portal.views import guest_access_required, person_required

from . import extensions
from .forms import ExtensionForm, PaymentReportForm
from .models import Booking, ExtensionConsent, ExtensionRequest, PaymentReport
from .services import booking_for


def lang():
    return (get_language() or "de")[:2]


def _base_url(request):
    return request.build_absolute_uri("/")


def _managed(user):
    own = user.person
    people = [own]
    if own.companion is not None and not hasattr(own.companion, "account"):
        people.append(own.companion)
    return people


def _booking_context(booking, viewer):
    req = booking.extension_requests.filter(status__in=ExtensionRequest.ACTIVE).first()
    consent = None
    if req:
        consent = req.current_consents().filter(person=viewer).first()
    hotel = booking.hotel
    return {
        "booking": booking,
        "hotel": hotel,
        "roommates": [o.person for o in booking.occupancies.select_related("person")],
        "nights": [(n, n in booking.host_nights) for n in booking.nights],
        "active_request": req,
        "my_consent": consent,
        "consents": req.current_consents().select_related("person") if req else [],
        "cancellation_terms": hotel.cancellation_terms_en if lang() == "en" and hotel.cancellation_terms_en else hotel.cancellation_terms_de,
        "parking_info": hotel.parking_info_en if lang() == "en" and hotel.parking_info_en else hotel.parking_info_de,
        "price_per_night": booking.category.extra_night_price,
        "show_payment": booking.amount_due > 0,
        "is_adult_occupant": booking.occupancies.filter(person=viewer, is_adult=True).exists(),
        "extension_form": ExtensionForm(initial={"new_check_in": booking.check_in, "new_check_out": booking.check_out}),
        "payment_form": PaymentReportForm(),
    }


@guest_access_required
def overview(request):
    """U01/U02: the 'Übernachtung' section shows the real assignment or an open status, never an invented booking."""
    page = InfoPage.objects.filter(section="uebernachtung").first()
    person = request.user.person
    if person is not None and person.invitation_variant == Person.InvitationVariant.LOCAL and page and page.hidden_for_local:
        page = None
    rows = []
    if person is not None:
        for p in _managed(request.user):
            booking = booking_for(p)
            ctx = {"person": p, "overnight": p.overnight}
            if booking is not None:
                ctx.update(_booking_context(booking, person if p == person else p))
                ctx["viewer_is_self"] = p == person
            rows.append(ctx)
    # Merge identical bookings (main + companion in the same unit): show once.
    seen, unique_rows = set(), []
    for r in rows:
        key = r.get("booking").pk if r.get("booking") else f"p{r['person'].pk}"
        if key in seen:
            continue
        seen.add(key)
        unique_rows.append(r)
    return render(
        request,
        "lodging/overview.html",
        {
            "page": page,
            "page_body": (page.localized("body", lang()) if page else ""),
            "rows": unique_rows,
            "Answer": Answer,
        },
    )


def _own_booking(request, booking_id):
    booking = get_object_or_404(Booking, pk=booking_id)
    managed = _managed(request.user)
    if not booking.occupancies.filter(person__in=managed).exists():
        raise Http404
    return booking


@require_POST
@person_required
def request_extension(request, booking_id):
    booking = _own_booking(request, booking_id)
    form = ExtensionForm(request.POST)
    if form.is_valid():
        try:
            extensions.create_request(
                booking, request.user.person, form.cleaned_data["new_check_in"], form.cleaned_data["new_check_out"], _base_url(request)
            )
            messages.success(request, _("Deine Anfrage ist gespeichert und das Zimmer vorläufig reserviert. Alle Mitbewohner werden um Zustimmung gebeten."))
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, m)
    else:
        messages.error(request, _("Bitte gültige Daten angeben."))
    return redirect("lodging:overview")


@require_POST
@person_required
def withdraw_extension(request, request_id):
    req = get_object_or_404(ExtensionRequest, pk=request_id)
    _own_booking(request, req.booking_id)
    try:
        extensions.withdraw(req, request.user.person)
        messages.success(request, _("Anfrage zurückgezogen."))
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("lodging:overview")


@require_POST
@person_required
def consent_logged_in(request, consent_id):
    consent = get_object_or_404(ExtensionConsent, pk=consent_id)
    # Only the person themselves decides (no consent on behalf of others).
    if consent.person_id != request.user.person.pk:
        raise Http404
    decision = request.POST.get("decision")
    if decision not in (ExtensionConsent.Decision.YES, ExtensionConsent.Decision.NO):
        raise Http404
    try:
        extensions.decide_consent(consent, decision, "login")
        messages.success(request, _("Danke, deine Entscheidung ist gespeichert."))
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("lodging:overview")


def consent_link(request, token):
    """H04: personal, purpose-bound consent link for occupants without own login."""
    consent = extensions.read_consent_token(token)
    if consent is None:
        return render(request, "lodging/consent_invalid.html", status=400)
    req = consent.request
    done = None
    if request.method == "POST":
        decision = request.POST.get("decision")
        if decision in (ExtensionConsent.Decision.YES, ExtensionConsent.Decision.NO):
            try:
                extensions.decide_consent(consent, decision, "link")
                consent.refresh_from_db()
                done = consent.decision
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
    return render(
        request,
        "lodging/consent.html",
        {"consent": consent, "req": req, "booking": req.booking, "done": done, "active": req.is_active and consent.offer_version == req.offer_version},
    )


@require_POST
@person_required
def report_payment(request, booking_id):
    booking = _own_booking(request, booking_id)
    form = PaymentReportForm(request.POST)
    if form.is_valid() and booking.amount_due > 0:
        PaymentReport.objects.create(
            booking=booking, person=request.user.person, reported_by=request.user,
            amount=form.cleaned_data.get("amount"), note=form.cleaned_data.get("note", ""),
        )
        from apps.accounts.services import notify_hosts

        notify_hosts(
            f"Zahlung gemeldet: {booking.booking_number}",
            f"{request.user.person.full_name} meldet eine Überweisung ({form.cleaned_data.get('amount') or 'Betrag nicht angegeben'}). "
            "Bitte mit dem Hotel abgleichen und den Eingang im Adminbereich bestätigen.",
        )
        messages.success(request, _("Danke! Wir gleichen die Zahlung mit dem Hotel ab. Bis dahin gilt sie als in Prüfung."))
    return redirect("lodging:overview")
