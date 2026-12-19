"""Compose individual and broadcast messages (K01/K02/K04/K11, H08). Only Lena/Sven/Eventmanager."""

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.roles import can_manage_guests
from apps.guests.models import Person

from . import services
from .models import Channel, Message


class ComposeForm(forms.Form):
    TARGET_CHOICES = [("all", "Alle Gäste (Rundnachricht nach PD21)"), ("one", "Einzelner Gast")]
    target = forms.ChoiceField(label="Empfänger", choices=TARGET_CHOICES, widget=forms.RadioSelect, initial="all")
    person = forms.ModelChoiceField(label="Gast", queryset=Person.objects.all(), required=False)
    channel = forms.ChoiceField(label="Kanal", choices=Channel.choices, initial=Channel.EMAIL)
    subject_de = forms.CharField(label="Betreff (DE)", required=False, max_length=200)
    body_de = forms.CharField(label="Text (DE)", required=False, widget=forms.Textarea(attrs={"rows": 8}))
    subject_en = forms.CharField(label="Betreff (EN)", required=False, max_length=200)
    body_en = forms.CharField(label="Text (EN)", required=False, widget=forms.Textarea(attrs={"rows": 8}))

    def clean(self):
        data = super().clean()
        if not (data.get("body_de", "").strip() or data.get("body_en", "").strip()):
            raise forms.ValidationError("Bitte mindestens eine Sprachfassung ausfüllen.")
        if data.get("target") == "one" and not data.get("person"):
            self.add_error("person", "Bitte einen Gast wählen.")
        return data


def _persons(data):
    if data["target"] == "one":
        return [data["person"]]
    return services.eligible_persons()


def _compose(request):
    if not can_manage_guests(request.user):
        raise PermissionDenied
    initial = {}
    news_id = request.GET.get("news")
    if news_id:
        from apps.content.models import News

        news = get_object_or_404(News, pk=news_id)
        initial = {
            "subject_de": getattr(news, "title_de", ""), "body_de": getattr(news, "body_de", ""),
            "subject_en": getattr(news, "title_en", ""), "body_en": getattr(news, "body_en", ""),
        }
    form = ComposeForm(request.POST or None, initial=initial)
    preview = excluded = None
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        message = Message(
            kind=Message.Kind.NEWS if news_id else Message.Kind.MANUAL, channel=data["channel"],
            subject_de=data["subject_de"], body_de=data["body_de"], subject_en=data["subject_en"], body_en=data["body_en"],
            created_by=request.user,
        )
        persons = _persons(data)
        if data["target"] == "one":
            reason = services.exclusion_reason(data["person"])
            if reason:
                messages.warning(request, f"Hinweis: Diese Person wäre bei Rundnachrichten ausgeschlossen ({reason}).")
        if "send" in request.POST:
            message.save()
            created, info = services.queue_message(message, persons)
            messages.success(request, f"{len(created)} Zustellung(en) eingeplant. Der Versand läuft im Hintergrund.")
            return redirect("admin:messaging_message_change", message.pk)
        preview = services.preview(message, persons)
        if data["target"] == "all":
            excluded = [(p, services.exclusion_reason(p)) for p in Person.objects.all() if services.exclusion_reason(p)]
    context = {
        **admin.site.each_context(request),
        "title": "Nachricht verfassen",
        "form": form,
        "preview": preview,
        "excluded": excluded,
        "whatsapp_enabled": services.adapter("whatsapp").available(),
    }
    return render(request, "admin/messaging/compose.html", context)


compose = admin.site.admin_view(_compose)
