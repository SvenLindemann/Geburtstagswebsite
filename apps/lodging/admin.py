from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from apps.accounts.roles import can_manage_guests
from apps.guests.admin import GuestDataPermissionMixin

from . import extensions, services
from .models import (
    Booking,
    CategoryNight,
    ExtensionConsent,
    ExtensionRequest,
    Hotel,
    Occupancy,
    PaymentEntry,
    PaymentReport,
    UnitCategory,
    Vehicle,
)


class CategoryInline(admin.TabularInline):
    model = UnitCategory
    extra = 0


@admin.register(Hotel)
class HotelAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["name", "address", "bank_ok", "payment_reference_confirmed"]
    inlines = [CategoryInline]

    @admin.display(boolean=True, description=_("Bankdaten vollständig"))
    def bank_ok(self, obj):
        return obj.bank_details_complete


class CategoryNightInline(admin.TabularInline):
    model = CategoryNight
    extra = 0
    fields = ["night", "total_units", "usage"]
    readonly_fields = ["usage"]

    @admin.display(description=_("Belegt / frei"))
    def usage(self, obj):
        if not obj.pk:
            return "-"
        used = services.used_units(obj.category, obj.night)
        return f"{used} / {obj.total_units - used}"


@admin.register(UnitCategory)
class UnitCategoryAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["name", "hotel", "unit_type", "max_occupancy", "extra_night_price", "currency"]
    list_filter = ["hotel", "unit_type"]
    inlines = [CategoryNightInline]


class OccupancyFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        persons = [f.cleaned_data["person"] for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE") and f.cleaned_data.get("person")]
        category = getattr(self.instance, "category", None)
        if category and len(persons) > category.max_occupancy:
            raise ValidationError(f"Höchstens {category.max_occupancy} Personen für diese Kategorie.")


class OccupancyInline(admin.TabularInline):
    model = Occupancy
    formset = OccupancyFormSet
    extra = 0
    autocomplete_fields = ["person"]


class PaymentInline(admin.TabularInline):
    model = PaymentEntry
    extra = 0
    fields = ["amount", "received_on", "paid_by", "note", "recorded_by", "recorded_at"]
    readonly_fields = ["recorded_by", "recorded_at"]
    autocomplete_fields = ["paid_by"]


class ReportInline(admin.TabularInline):
    model = PaymentReport
    extra = 0
    fields = ["reported_at", "person", "amount", "note", "status"]
    readonly_fields = ["reported_at", "person", "amount", "note"]
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class BookingForm(forms.ModelForm):
    class Meta:
        model = Booking
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        instance = self.instance
        for f in ["category", "status", "check_in", "check_out", "host_check_in", "host_check_out"]:
            if f in cleaned:
                setattr(instance, f, cleaned[f])
        # TK14: contingent check with row locks inside the admin request transaction.
        try:
            with transaction.atomic():
                services.check_and_lock(instance)
        except ValidationError as exc:
            raise ValidationError(exc.messages)
        return cleaned


@admin.register(Booking)
class BookingAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    form = BookingForm
    list_display = ["booking_number", "hotel_name", "category", "status", "check_in", "check_out", "occupants", "amount_due", "balance_display"]
    list_filter = ["status", "category__hotel", "category__unit_type"]
    search_fields = ["booking_number", "occupancies__person__first_name", "occupancies__person__last_name"]
    readonly_fields = ["booking_number", "balance_display", "payment_due", "created_at", "updated_at"]
    inlines = [OccupancyInline, PaymentInline, ReportInline]
    fieldsets = (
        (None, {"fields": ("booking_number", "category", "unit_label", "status")}),
        (_("Zeitraum"), {"fields": ("host_check_in", "host_check_out", "check_in", "check_out", "free_cancellation_until")}),
        (_("Kosten (pro Einheit)"), {"fields": ("confirmed_extra_amount", "fees_amount", "fees_note", "extra_confirmed_at", "balance_display", "payment_due")}),
        (_("Intern"), {"fields": ("admin_note", "created_at", "updated_at")}),
    )

    @admin.display(description=_("Hotel"))
    def hotel_name(self, obj):
        return obj.category.hotel.name

    @admin.display(description=_("Personen"))
    def occupants(self, obj):
        return ", ".join(o.person.full_name for o in obj.occupancies.select_related("person"))

    @admin.display(description=_("Restbetrag"))
    def balance_display(self, obj):
        if not obj.pk:
            return "-"
        bal = obj.balance
        if bal < 0:
            return format_html('<strong style="color:#b3261e">{} (Überzahlung/Erstattung)</strong>', bal)
        return bal

    @admin.display(description=_("Zahlung fällig"))
    def payment_due(self, obj):
        if not obj.pk or obj.amount_due <= 0:
            return "-"
        return obj.payment_due_date.strftime("%d.%m.%Y") if obj.payment_due_date else "sofort"

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for inst in instances:
            if isinstance(inst, PaymentEntry) and not inst.recorded_by_id:
                inst.recorded_by = request.user
            inst.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()


class ConsentInline(admin.TabularInline):
    model = ExtensionConsent
    extra = 0
    fields = ["person", "offer_version", "decision", "decided_at", "via"]
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class NewOfferForm(forms.Form):
    total_price = forms.DecimalField(label="Neuer Gesamtpreis (Einheit)", max_digits=9, decimal_places=2)
    terms = forms.CharField(label="Bedingungen", widget=forms.Textarea, required=False)


@admin.register(ExtensionRequest)
class ExtensionRequestAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["booking", "requested_by", "new_check_in", "new_check_out", "offer_version", "total_price", "status", "assignee", "follow_up_on", "consents_summary"]
    list_filter = ["status"]
    readonly_fields = [
        "booking", "requested_by", "requested_at", "new_check_in", "new_check_out", "offer_version",
        "price_per_night", "total_price", "offer_terms", "requires_room_change", "room_change_details", "status", "decided_at",
    ]
    fields = readonly_fields + ["assignee", "last_hotel_contact", "follow_up_on", "decision_note"]
    inlines = [ConsentInline]
    actions = ["confirm_selected", "reject_selected"]
    change_form_template = "admin/lodging/extensionrequest/change_form.html"

    def has_add_permission(self, request):
        return False

    @admin.display(description=_("Zustimmungen"))
    def consents_summary(self, obj):
        cs = list(obj.current_consents())
        yes = sum(1 for c in cs if c.decision == "yes")
        return f"{yes}/{len(cs)}"

    @admin.action(description=_("Hotel hat bestätigt: verbindlich bestätigen"))
    def confirm_selected(self, request, queryset):
        for req in queryset:
            try:
                extensions.confirm(req, request.user)
                messages.success(request, f"{req}: bestätigt.")
            except ValidationError as exc:
                messages.error(request, f"{req}: {' '.join(exc.messages)}")

    @admin.action(description=_("Ablehnen und Nächte freigeben"))
    def reject_selected(self, request, queryset):
        for req in queryset:
            try:
                extensions.reject(req, request.user, req.decision_note)
                messages.success(request, f"{req}: abgelehnt, Nächte freigegeben.")
            except ValidationError as exc:
                messages.error(request, f"{req}: {' '.join(exc.messages)}")

    def change_view(self, request, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, object_id)
        offer_form = NewOfferForm(request.POST if "_new_offer" in request.POST else None)
        if request.method == "POST" and "_new_offer" in request.POST and obj is not None:
            if offer_form.is_valid():
                try:
                    extensions.new_offer_version(
                        obj, offer_form.cleaned_data["total_price"], offer_form.cleaned_data["terms"], request.build_absolute_uri("/")
                    )
                    messages.success(request, "Neue Angebotsversion erstellt. Alle Mitbewohner wurden erneut um Zustimmung gebeten.")
                except ValidationError as exc:
                    messages.error(request, " ".join(exc.messages))
                from django.shortcuts import redirect

                return redirect(request.path)
        extra_context = {**(extra_context or {}), "offer_form": offer_form}
        return super().change_view(request, object_id, form_url, extra_context)


@admin.register(PaymentReport)
class PaymentReportAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["booking", "person", "reported_at", "amount", "status"]
    list_filter = ["status"]
    readonly_fields = ["booking", "person", "reported_by", "reported_at", "amount", "note"]

    def has_add_permission(self, request):
        return False


@admin.register(Vehicle)
class VehicleAdmin(GuestDataPermissionMixin, admin.ModelAdmin):
    list_display = ["__str__", "people", "booking", "parking_location", "date_from", "date_to", "status"]
    list_filter = ["status"]
    autocomplete_fields = ["persons", "booking"]
    search_fields = ["plate", "description"]

    @admin.display(description=_("Personen"))
    def people(self, obj):
        return ", ".join(p.full_name for p in obj.persons.all())
