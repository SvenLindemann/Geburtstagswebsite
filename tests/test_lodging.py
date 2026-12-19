import datetime
import re
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.guests import reporting
from apps.guests.models import Person
from apps.lodging import extensions, services
from apps.lodging.models import (
    Booking,
    CategoryNight,
    ExtensionConsent,
    ExtensionRequest,
    Hotel,
    Occupancy,
    PaymentEntry,
    PaymentReport,
    UnitCategory,
)

from .helpers import make_guest

D = datetime.date


def setup_hotel(units=1, price=Decimal("120.00"), nights=(D(2027, 4, 29), D(2027, 4, 30), D(2027, 5, 1), D(2027, 5, 2))):
    hotel = Hotel.objects.create(name="Hotel Test", bank_account_holder="Hotel Test GmbH", iban="AT00 0000")
    cat = UnitCategory.objects.create(hotel=hotel, name="Doppelzimmer Standard", unit_type="double", max_occupancy=2, extra_night_price=price)
    for n in nights:
        CategoryNight.objects.create(category=cat, night=n, total_units=units)
    return hotel, cat


def book(cat, persons=(), **kw):
    with transaction.atomic():
        b = services.save_booking(Booking(category=cat, **kw))
    for p in persons:
        Occupancy.objects.create(booking=b, person=p)
    return b


class ContingentTests(TestCase):
    def test_host_period_and_nights(self):
        _, cat = setup_hotel()
        b = book(cat)
        self.assertEqual(b.nights, [D(2027, 4, 30), D(2027, 5, 1)])  # departure day is not a night
        self.assertEqual(b.extra_nights, [])
        self.assertTrue(b.booking_number.startswith("LS-"))

    def test_no_overbooking(self):
        _, cat = setup_hotel(units=1)
        book(cat)
        with self.assertRaises(ValidationError):
            book(cat)

    def test_cancelled_booking_frees_contingent(self):
        _, cat = setup_hotel(units=1)
        b = book(cat)
        b.status = Booking.Status.CANCELLED
        b.save()
        book(cat)

    def test_missing_contingent_blocks(self):
        _, cat = setup_hotel(nights=(D(2027, 4, 30),))
        with self.assertRaises(ValidationError):
            book(cat)

    def test_stay_must_include_host_period(self):
        _, cat = setup_hotel()
        with self.assertRaises(ValidationError):
            book(cat, check_in=D(2027, 5, 1))

    def test_dashboard_counts_unit_once_and_open_need_as_persons(self):
        _, cat = setup_hotel(units=2)
        _, a = make_guest(email="a@example.com", first="A", last="A")
        _, b_ = make_guest(email="b@example.com", first="B", last="B")
        _, c = make_guest(email="c@example.com", first="C", last="C")
        for p in (a, b_, c):
            p.overall_answer = "yes"
            p.overnight = "yes"
            p.save()
        book(cat, persons=[a, b_], status=Booking.Status.CONFIRMED)
        n = reporting.dashboard_numbers()
        self.assertEqual(n["units_confirmed"], 1)
        self.assertEqual(n["open_overnight_need_persons"], 1)


class PaymentTests(TestCase):
    def test_balance_and_overpayment(self):
        _, cat = setup_hotel()
        b = book(cat, confirmed_extra_amount=Decimal("240.00"))
        self.assertEqual(b.balance, Decimal("240.00"))
        PaymentEntry.objects.create(booking=b, amount=Decimal("300.00"), received_on=D(2027, 3, 1))
        self.assertEqual(b.balance, Decimal("-60.00"))

    def test_due_date_14_days_before_arrival_or_immediately(self):
        _, cat = setup_hotel()
        b = book(cat, check_in=D(2027, 4, 29), confirmed_extra_amount=Decimal("120"), extra_confirmed_at=D(2027, 3, 1))
        self.assertEqual(b.payment_due_date, D(2027, 4, 15))
        b.extra_confirmed_at = D(2027, 4, 20)
        self.assertIsNone(b.payment_due_date)  # immediately

    def test_guest_report_does_not_mark_paid(self):
        _, cat = setup_hotel()
        user, person = make_guest()
        b = book(cat, persons=[person], confirmed_extra_amount=Decimal("120"))
        self.client.force_login(user)
        self.client.post(reverse("lodging:report_payment", args=[b.pk]), {"amount": "120", "note": ""})
        self.assertEqual(PaymentReport.objects.count(), 1)
        self.assertEqual(b.balance, Decimal("120"))

    def test_guest_sees_own_booking_and_roommate(self):
        _, cat = setup_hotel()
        user, person = make_guest()
        _, mate = make_guest(email="m@example.com", first="Max", last="Mitbewohner")
        book(cat, persons=[person, mate], status=Booking.Status.CONFIRMED)
        self.client.force_login(user)
        response = self.client.get(reverse("lodging:overview"))
        self.assertContains(response, "Hotel Test")
        self.assertContains(response, "Max Mitbewohner")

    def test_open_status_without_assignment(self):
        user, person = make_guest(overnight="yes")
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("lodging:overview")), "Offen")

    def test_cannot_report_for_foreign_booking(self):
        _, cat = setup_hotel()
        _, other = make_guest(email="o@example.com", first="O", last="O")
        b = book(cat, persons=[other], confirmed_extra_amount=Decimal("1"))
        user, _ = make_guest()
        self.client.force_login(user)
        response = self.client.post(reverse("lodging:report_payment", args=[b.pk]), {})
        self.assertEqual(response.status_code, 404)


@override_settings(ADMIN_REQUIRE_OTP=False)
class ExtensionTests(TestCase):
    def setUp(self):
        _, self.cat = setup_hotel(units=1)
        self.user, self.anna = make_guest()
        # roommate without own login (H04)
        self.bert = Person.objects.create(first_name="Bert", last_name="Ohnekonto", contact_email="bert@example.com")
        self.booking = book(self.cat, persons=[self.anna, self.bert], status=Booking.Status.CONFIRMED)

    def request(self, new_in=D(2027, 4, 29), new_out=D(2027, 5, 2)):
        return extensions.create_request(self.booking, self.anna, new_in, new_out, "http://testserver/")

    def test_request_holds_contingent_and_needs_all_consents(self):
        req = self.request()
        self.assertEqual(req.total_price, Decimal("120.00"))  # once per unit, not per person
        self.assertEqual(req.status, ExtensionRequest.Status.CONSENTS)
        # the held night blocks another booking on 29.04.
        with self.assertRaises(ValidationError):
            book(self.cat, check_in=D(2027, 4, 29)) if False else services.save_booking(
                Booking(category=self.cat, check_in=D(2027, 4, 29), check_out=D(2027, 5, 2))
            )
        # consent link for Bert
        link = re.search(r"http://testserver/unterkunft/zustimmen/\S+/", mail.outbox[-1].body).group(0)
        self.client.post(link, {"decision": "yes"})
        req.refresh_from_db()
        self.assertEqual(req.status, ExtensionRequest.Status.HOTEL)
        admin = User.objects.create_user(email="lena@example.com", password="x", is_staff=True)
        extensions.confirm(req, admin)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.check_in, D(2027, 4, 29))
        self.assertEqual(self.booking.confirmed_extra_amount, Decimal("120.00"))
        # the confirmed conversion does not count the unit twice
        self.assertEqual(services.used_units(self.cat, D(2027, 4, 29)), 1)

    def test_second_request_is_conflict(self):
        self.request()
        with self.assertRaises(ValidationError):
            self.request(new_in=D(2027, 4, 30), new_out=D(2027, 5, 3))

    def test_only_adjacent_extension(self):
        with self.assertRaises(ValidationError):
            self.request(new_in=D(2027, 5, 1), new_out=D(2027, 5, 3))

    def test_no_contingent_no_request(self):
        with self.assertRaises(ValidationError):
            self.request(new_in=D(2027, 4, 28), new_out=D(2027, 5, 2))

    def test_new_offer_version_invalidates_old_consents(self):
        req = self.request()
        consent = req.current_consents().get(person=self.bert)
        old_token = extensions.consent_token(consent)
        extensions.decide_consent(consent, "yes", "link")
        extensions.new_offer_version(req, Decimal("150.00"), "Neuer Preis", "http://testserver/")
        req.refresh_from_db()
        self.assertEqual(req.status, ExtensionRequest.Status.CONSENTS)
        self.assertIsNone(extensions.read_consent_token(old_token))
        with self.assertRaises(ValidationError):
            extensions.confirm(req, None)

    def test_refusal_does_not_release_automatically(self):
        req = self.request()
        consent = req.current_consents().get(person=self.bert)
        extensions.decide_consent(consent, "no", "link")
        req.refresh_from_db()
        self.assertTrue(req.is_active)
        self.assertEqual(services.used_units(self.cat, D(2027, 4, 29)), 1)

    def test_withdraw_frees_nights(self):
        req = self.request()
        extensions.withdraw(req, self.anna)
        self.assertEqual(services.used_units(self.cat, D(2027, 4, 29)), 0)

    def test_only_requester_can_withdraw(self):
        req = self.request()
        with self.assertRaises(ValidationError):
            extensions.withdraw(req, self.bert)

    def test_guest_cannot_consent_for_someone_else(self):
        req = self.request()
        bert_consent = req.current_consents().get(person=self.bert)
        self.client.force_login(self.user)
        response = self.client.post(reverse("lodging:consent_logged_in", args=[bert_consent.pk]), {"decision": "yes"})
        self.assertEqual(response.status_code, 404)

    def test_hotel_export(self):
        staff = User.objects.create_user(email="em@example.com", password="x", is_staff=True)
        staff.groups.add(Group.objects.get(name="Eventmanager"))
        self.client.force_login(staff)
        key = f"hotel:{self.cat.hotel.pk}"
        response = self.client.get(reverse("admin_export"), {"list": key, "download": "1"})
        self.assertEqual(response.status_code, 200)
