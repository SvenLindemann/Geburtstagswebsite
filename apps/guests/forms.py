from django import forms
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from .models import Answer, Event, Person

YES_NO = [("yes", _("Ja")), ("no", _("Nein"))]
ATTEND = [("yes", _("Ich komme")), ("no", _("Ich kann leider nicht teilnehmen"))]
EVENT_ANSWER = [("yes", _("Zusage")), ("no", _("Absage"))]


class GuestDataForm(forms.Form):
    """Guest data for one person. Fields are not `required` at form level:
    drafts may be incomplete (G07); completeness is checked by services.validate_complete."""

    version = forms.IntegerField(widget=forms.HiddenInput)
    first_name = forms.CharField(label=_("Vorname"), max_length=100, required=False)
    last_name = forms.CharField(label=_("Nachname"), max_length=100, required=False)
    overall_answer = forms.ChoiceField(label=_("Teilnahme"), choices=ATTEND, widget=forms.RadioSelect, required=False)
    contact_email = forms.EmailField(label=_("E-Mail"), required=False)
    phone = forms.CharField(label=_("Handy"), max_length=40, required=False)
    language = forms.ChoiceField(label=_("Sprache"), choices=[("de", "Deutsch"), ("en", "English")])
    diet = forms.ChoiceField(
        label=_("Essenspräferenz"), choices=[("", "—")] + list(Person.Diet.choices), required=False
    )
    diet_note = forms.CharField(label=_("Hinweis zur Essenspräferenz"), max_length=255, required=False)
    allergy_status = forms.ChoiceField(
        label=_("Allergien oder Unverträglichkeiten?"),
        choices=[("none", _("Keine")), ("some", _("Ja, folgende:"))],
        widget=forms.RadioSelect,
        required=False,
    )
    allergy_text = forms.CharField(label=_("Allergien/Unverträglichkeiten"), widget=forms.Textarea(attrs={"rows": 2}), required=False)
    overnight = forms.ChoiceField(label=_("Übernachtung"), choices=YES_NO, widget=forms.RadioSelect, required=False)
    has_car = forms.ChoiceField(label=_("Anreise mit eigenem PKW"), choices=YES_NO, widget=forms.RadioSelect, required=False)
    parking_needed = forms.ChoiceField(label=_("Parkplatz benötigt"), choices=YES_NO, widget=forms.RadioSelect, required=False)
    street = forms.CharField(label=_("Straße"), max_length=150, required=False)
    house_number = forms.CharField(label=_("Hausnummer"), max_length=20, required=False)
    postal_code = forms.CharField(label=_("PLZ"), max_length=20, required=False)
    city = forms.CharField(label=_("Ort"), max_length=100, required=False)
    country = forms.CharField(label=_("Land"), max_length=60, required=False)
    birth_date = forms.DateField(
        label=_("Geburtsdatum"), required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    guest_note = forms.CharField(
        label=_("Nachricht an Lena & Sven (optional)"), widget=forms.Textarea(attrs={"rows": 2}), required=False
    )

    def __init__(self, *args, names_editable=False, show_overnight=True, **kwargs):
        super().__init__(*args, **kwargs)
        lang = (get_language() or "de")[:2]
        self.event_fields = []
        for event in Event.objects.all():
            name = f"event_{event.code}"
            self.fields[name] = forms.ChoiceField(
                label=event.localized("title", lang),
                choices=EVENT_ANSWER,
                widget=forms.RadioSelect,
                required=False,
            )
            self.event_fields.append((name, event))
        if not names_editable:
            self.fields["first_name"].disabled = True
            self.fields["last_name"].disabled = True
        self.show_overnight = show_overnight

    def to_data(self):
        cd = self.cleaned_data
        data = {k: cd.get(k) or "" for k in self.fields if not k.startswith("event_") and k not in ("version", "guest_note")}
        if cd.get("birth_date"):
            data["birth_date"] = cd["birth_date"].isoformat()
        data["events"] = {event.code: cd.get(name) or Answer.OPEN for name, event in self.event_fields}
        return data

    @classmethod
    def initial_from(cls, data, version):
        initial = {k: v for k, v in data.items() if k != "events"}
        for code, answer in data.get("events", {}).items():
            if answer in (Answer.YES, Answer.NO):
                initial[f"event_{code}"] = answer
        for k in ("overall_answer", "overnight", "has_car", "parking_needed"):
            if initial.get(k) == Answer.OPEN:
                initial[k] = ""
        if initial.get("allergy_status") == "open":
            initial["allergy_status"] = ""
        initial["version"] = version
        return initial


class CompanionForm(forms.Form):
    first_name = forms.CharField(label=_("Vorname der Begleitperson"), max_length=100)
    last_name = forms.CharField(label=_("Nachname der Begleitperson"), max_length=100)


class CompanionChangeRequestForm(forms.Form):
    message = forms.CharField(
        label=_("Was soll sich bei deiner Begleitung ändern?"), widget=forms.Textarea(attrs={"rows": 3}), max_length=2000
    )
