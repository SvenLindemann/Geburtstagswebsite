from django import forms
from django.utils.translation import gettext_lazy as _


class ExtensionForm(forms.Form):
    new_check_in = forms.DateField(label=_("Gewünschte Anreise"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    new_check_out = forms.DateField(label=_("Gewünschte Abreise"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


class PaymentReportForm(forms.Form):
    amount = forms.DecimalField(label=_("Überwiesener Betrag (optional)"), max_digits=9, decimal_places=2, required=False)
    note = forms.CharField(label=_("Hinweis (optional)"), max_length=255, required=False)
