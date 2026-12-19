from functools import wraps
from itertools import groupby

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.content.context_processors import event_start
from apps.content.models import InfoPage, Invitation, News
from apps.guests import services
from apps.guests.forms import CompanionChangeRequestForm, CompanionForm, GuestDataForm
from apps.guests.models import ChangeRequest, Event, Person


def lang():
    return (get_language() or "de")[:2]


def guest_access_required(view):
    """Z07/Z09: server-side check on every protected view (not just hidden UI)."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not (user.has_event_access or user.is_staff):
            return redirect("accounts:status")
        if not user.is_staff:
            from apps.media.services import guest_access_open

            if not guest_access_open():  # F09: guest access ends six months after the party
                return render(request, "media/closed.html", status=403)
        return view(request, *args, **kwargs)

    return wrapper


def person_required(view):
    @wraps(view)
    @guest_access_required
    def wrapper(request, *args, **kwargs):
        if request.user.person is None:
            messages.info(request, _("Diesem Konto ist keine Gastperson zugeordnet."))
            return redirect("portal:home")
        return view(request, *args, **kwargs)

    return wrapper


def variant_for(user):
    person = getattr(user, "person", None)
    return person.invitation_variant if person else Person.InvitationVariant.REGULAR


def landing(request):
    """Z01: public cover page; only title, date, place, motif, login and registration."""
    if request.user.is_authenticated and (request.user.has_event_access or request.user.is_staff):
        return redirect("portal:home")
    return render(request, "portal/landing.html")


@guest_access_required
def home(request):
    news = News.visible()
    return render(
        request,
        "portal/home.html",
        {
            "news": [(n, n.localized("title", lang()), n.localized("body", lang())) for n in news],
            "events": Event.objects.all(),
            "lang": lang(),
            "event_start": event_start(),
        },
    )


@guest_access_required
def invitation(request):
    variant = variant_for(request.user)
    inv = Invitation.objects.filter(variant=variant).first()
    image = None
    text = ""
    if inv:
        image = (inv.image_en if lang() == "en" and inv.image_en else inv.image_de) or None
        text = inv.localized("text", lang())
    return render(request, "portal/invitation.html", {"invitation": inv, "image": image, "text": text, "variant": variant})


@guest_access_required
def invitation_image(request):
    """Z07: the invitation image is only delivered after the server-side access check."""
    inv = Invitation.objects.filter(variant=variant_for(request.user)).first()
    if inv is None:
        raise Http404
    image = (inv.image_en if lang() == "en" and inv.image_en else inv.image_de) or None
    if not image:
        raise Http404
    response = FileResponse(image.open("rb"))
    response["Cache-Control"] = "private, no-store"
    return response


@guest_access_required
def weekend(request):
    events = list(Event.objects.all())
    days = [(day, list(items)) for day, items in groupby(events, key=lambda e: e.date)]
    return render(request, "portal/weekend.html", {"days": days, "lang": lang()})


@guest_access_required
def info_page(request, section):
    if section not in InfoPage.Section.values:
        raise Http404
    page = InfoPage.objects.filter(section=section).first()
    if page and page.hidden_for_local and variant_for(request.user) == Person.InvitationVariant.LOCAL:
        page = None
    return render(
        request,
        "portal/info_page.html",
        {
            "section_label": InfoPage.Section(section).label,
            "page": page,
            "title": page.localized("title", lang()) if page else "",
            "body": page.localized("body", lang()) if page else "",
            "directory": personal.directory_entries() if section == "gaesteinfo" else None,
        },
    )




# --- Guest data -------------------------------------------------------------


def managed_people(user):
    own = user.person
    people = [own]
    companion = own.companion
    if companion is not None and not hasattr(companion, "account"):
        people.append(companion)
    return people


def person_status(person):
    from apps.guests.personal import consent_for

    data, has_draft = services.current_data(person)
    missing = services.validate_complete(services.normalize(services.person_to_data(person)))
    return {
        "person": person,
        "has_draft": has_draft,
        "submitted": person.is_submitted,
        "valid_missing": len(missing) if person.is_submitted else None,
        "pending_request": person.change_requests.filter(status=ChangeRequest.Status.PENDING).exists(),
        "consents": [consent_for(person, s) for s in ("gallery", "public")],
    }


@person_required
def my_data(request):
    main = request.user.person
    people = managed_people(request.user)
    return render(
        request,
        "portal/my_data.html",
        {
            "rows": [person_status(p) for p in people],
            "main": main,
            "is_companion": main.is_companion,
            "companion_editable": services.companion_editable(main),
            "companion_form": CompanionForm(),
            "change_form": CompanionChangeRequestForm(),
        },
    )


@person_required
def edit_person(request, person_id):
    person = get_object_or_404(Person, pk=person_id)
    if not services.can_manage(request.user, person):
        raise Http404  # do not reveal foreign records
    names_editable = person.is_companion and not person.main_person.is_submitted and not person.is_submitted
    errors = {}
    if request.method == "POST":
        form = GuestDataForm(request.POST, names_editable=names_editable)
        if form.is_valid():
            data = form.to_data()
            if not names_editable:
                data["first_name"], data["last_name"] = person.first_name, person.last_name
            if person.invitation_variant == Person.InvitationVariant.LOCAL and not data.get("overnight"):
                data["overnight"] = "no"  # H06: local guests get no accommodation questions
            action = request.POST.get("action")
            try:
                if action == "draft":
                    services.save_draft(person, data, request.user, form.cleaned_data["version"])
                    messages.success(request, _("Entwurf gespeichert. Du kannst später weitermachen."))
                    return redirect("portal:my_data")
                result = services.submit(
                    person, data, request.user, form.cleaned_data["version"], form.cleaned_data.get("guest_note", "")
                )
            except services.VersionConflict:
                messages.error(
                    request,
                    _("Die Angaben wurden zwischenzeitlich geändert. Bitte prüfe den aktuellen Stand und speichere erneut."),
                )
                return redirect("portal:edit_person", person_id=person.pk)
            if isinstance(result, dict):
                errors = result
                for field, msg in errors.items():
                    target = field if field in form.fields else None
                    if field == "events":
                        target = None
                    form.add_error(target, msg)
            else:
                if result.applied:
                    messages.success(request, _("Vielen Dank! Deine Angaben sind eingereicht."))
                elif result.change_request:
                    messages.success(
                        request,
                        _("Deine Änderung wurde an Lena & Sven zur Freigabe gesendet. Bis dahin gilt der bisherige Stand."),
                    )
                elif result.immediate_changes:
                    messages.success(request, _("Deine Änderung ist gespeichert."))
                else:
                    messages.info(request, _("Es gab keine Änderungen."))
                return redirect("portal:my_data")
    else:
        data, _has_draft = services.current_data(person)
        form = GuestDataForm(initial=GuestDataForm.initial_from(data, person.version), names_editable=names_editable)
    return render(
        request,
        "portal/edit_person.html",
        {
            "form": form,
            "person": person,
            "has_draft": hasattr(person, "draft"),
            "is_local": person.invitation_variant == Person.InvitationVariant.LOCAL,
            "pending_request": person.change_requests.filter(status=ChangeRequest.Status.PENDING).first(),
        },
    )


@require_POST
@person_required
def companion_add(request):
    form = CompanionForm(request.POST)
    if form.is_valid():
        try:
            services.add_companion(request.user.person, form.cleaned_data["first_name"], form.cleaned_data["last_name"])
            messages.success(request, _("Begleitperson hinzugefügt. Bitte ergänze ihre Angaben."))
        except ValueError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, _("Bitte vollständigen Namen der Begleitperson angeben."))
    return redirect("portal:my_data")


@require_POST
@person_required
def companion_remove(request):
    try:
        services.remove_companion(request.user.person)
        messages.success(request, _("Begleitperson entfernt."))
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("portal:my_data")


@require_POST
@person_required
def companion_change_request(request):
    form = CompanionChangeRequestForm(request.POST)
    if form.is_valid():
        services.request_companion_change(request.user.person, request.user, form.cleaned_data["message"])
        messages.success(request, _("Deine Anfrage wurde an Lena & Sven gesendet."))
    return redirect("portal:my_data")


# --- Personal decisions (B01–B06, PD25, PD28, PD44, PD05) ---------------------------

from apps.guests import personal  # noqa: E402
from apps.guests.models import ConsentText, ImageConsent  # noqa: E402


def _personal_context(person):
    texts = {s: ConsentText.active(s) for s in ConsentText.Scope.values}
    consents = {s: personal.consent_for(person, s) for s in ConsentText.Scope.values}
    rows = []
    for scope, label in ConsentText.Scope.choices:
        t = texts[scope]
        rows.append(
            {
                "scope": scope,
                "label": label,
                "text": (t.text_en if lang() == "en" and t and t.text_en else (t.text_de if t else "")),
                "channels": t.channels if t else "",
                "available": t is not None,
                "consent": consents[scope],
            }
        )
    return {"person": person, "consent_rows": rows, "ps": personal.settings_for(person)}


def _apply_personal(request, person, source):
    for scope in ConsentText.Scope.values:
        choice = request.POST.get(f"consent_{scope}")
        if choice in ("grant", "decline"):
            try:
                personal.set_image_consent(person, scope, choice == "grant", source)
            except ValueError as exc:
                messages.error(request, str(exc))
    if request.POST.get("directory_form"):
        personal.set_directory(
            person,
            request.POST.get("show_in_directory") == "on",
            request.POST.get("share_phone") == "on",
            request.POST.get("share_email") == "on",
            source,
        )
        personal.set_whatsapp(person, request.POST.get("whatsapp_allowed") == "on", source)
    messages.success(request, _("Deine Einstellungen sind gespeichert."))


@person_required
def personal_settings(request):
    person = request.user.person
    if request.method == "POST":
        _apply_personal(request, person, "login")
        return redirect("portal:personal_settings")
    return render(request, "portal/personal.html", {**_personal_context(person), "via_link": False})


def personal_link(request, token):
    """PD28/PD44: personal, purpose-bound page for a companion without login."""
    person = personal.read_link_token(token)
    if person is None:
        return render(request, "portal/personal_invalid.html", status=400)
    if request.method == "POST":
        _apply_personal(request, person, "link")
        return redirect("portal:personal_link", token=token)
    return render(request, "portal/personal.html", {**_personal_context(person), "via_link": True})


@require_POST
@person_required
def send_companion_link(request):
    companion = request.user.person.companion
    if companion is None or hasattr(companion, "account"):
        raise Http404
    if personal.send_personal_link(request, companion):
        messages.success(request, _("Der persönliche Link wurde an die Begleitung gesendet."))
    else:
        messages.error(request, _("Bitte zuerst eine E-Mail-Adresse für die Begleitung eintragen."))
    return redirect("portal:my_data")
