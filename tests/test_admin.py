from io import BytesIO

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.models import User
from apps.guests import reporting, services
from apps.guests.models import Event, Person

from .helpers import full_yes_data, make_guest


def staff(email, group):
    user = User.objects.create_user(email=email, password="x", is_staff=True)
    user.groups.add(Group.objects.get(name=group))
    return user


@override_settings(ADMIN_REQUIRE_OTP=False)
class AdminTests(TestCase):
    def setUp(self):
        self.host = staff("lena@example.com", "Gastgeber")
        self.manager = staff("em@example.com", "Eventmanager")
        self.photographer = staff("foto@example.com", "Fotograf")
        _, self.p1 = make_guest()
        services.submit(self.p1, full_yes_data(self.p1, allergy_status="some", allergy_text="Laktose"), None, self.p1.version)
        self.companion = services.add_companion(self.p1, "Bert", "Begleiter")
        events = {e.code: "no" for e in Event.objects.all()}
        events["EV_SAT_DAY"] = "yes"
        services.submit(self.companion, full_yes_data(self.companion, contact_email="anna@example.com", events=events), None, self.companion.version)
        _, self.p2 = make_guest(email="no@example.com", first="Nein", last="Sager")
        services.submit(self.p2, {"first_name": "Nein", "last_name": "Sager", "overall_answer": "no", "contact_email": "no@example.com"}, None, self.p2.version)

    def test_dashboard_counts_only_explicit_yes(self):
        n = reporting.dashboard_numbers()
        self.assertEqual(n["guests_yes"], 2)
        self.assertEqual(n["guests_no"], 1)
        sun = next(r for r in n["per_event"] if r["event"].code == "EV_SUN")
        self.assertEqual(sun["yes"], 1)

    def test_meal_list_contains_only_confirmed_people_and_no_address(self):
        label, header, rows = reporting.build_rows("meal:EV_SUN", ["last_name", "address", "allergy"])
        self.assertNotIn("Anschrift", header)  # PD27
        self.assertEqual(len(rows), 1)
        label, header, rows = reporting.build_rows("meal:EV_SAT_DAY", [])
        self.assertEqual(len(rows), 2)

    def test_photographer_has_no_guest_data(self):
        self.client.force_login(self.photographer)
        self.assertEqual(self.client.get(reverse("admin_export")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)
        self.assertNotEqual(self.client.get(reverse("admin:guests_person_changelist")).status_code, 200)

    def test_manager_can_export_excel_in_german(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("admin_export"), {"list": "guests", "download": "1"})
        self.assertEqual(response.status_code, 200)
        ws = load_workbook(BytesIO(response.content)).active
        header = [c.value for c in ws[1]]
        self.assertIn("Nachname", header)
        self.assertEqual(ws.max_row, 4)

    def test_manager_cannot_approve_registrations(self):
        pending = User.objects.create_user(email="new@example.com", password="x")
        self.client.force_login(self.manager)
        self.client.post(
            reverse("admin:accounts_user_changelist"),
            {"action": "approve_selected", "_selected_action": [pending.pk]},
        )
        pending.refresh_from_db()
        self.assertEqual(pending.access_status, User.AccessStatus.PENDING)

    def test_host_can_approve_with_person(self):
        person = Person.objects.create(first_name="Neu", last_name="Gast")
        pending = User.objects.create_user(email="new@example.com", password="x", person=person)
        self.client.force_login(self.host)
        self.client.post(
            reverse("admin:accounts_user_changelist"),
            {"action": "approve_selected", "_selected_action": [pending.pk]},
        )
        pending.refresh_from_db()
        self.assertEqual(pending.access_status, User.AccessStatus.APPROVED)


class OtpRequiredTests(TestCase):
    @override_settings(ADMIN_REQUIRE_OTP=True)
    def test_admin_requires_second_factor(self):
        host = staff("sven@example.com", "Gastgeber")
        self.client.force_login(host)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 302)
