import re

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.guests.models import Person

PW = "Sehr-sicheres-Passwort-1"


class RegistrationTests(TestCase):
    def register(self, first="Anna", last="Muster", email="anna@example.com"):
        return self.client.post(
            reverse("accounts:register"),
            {"first_name": first, "last_name": last, "email": email, "language": "de", "password1": PW, "password2": PW},
        )

    def verify_link(self):
        body = mail.outbox[-1].body
        return re.search(r"https?://\S+/konto/bestaetigen/\S+/", body).group(0)

    def test_auto_approval_with_unique_name_and_stored_email(self):
        person = Person.objects.create(first_name="Anna", last_name="Muster", contact_email="anna@example.com", invited=True)
        self.register()
        user = User.objects.get(email="anna@example.com")
        self.assertFalse(user.has_event_access)  # Z09: not before verification
        self.client.get(self.verify_link())
        user.refresh_from_db()
        self.assertTrue(user.email_verified)
        self.assertEqual(user.access_status, User.AccessStatus.APPROVED)
        self.assertEqual(user.person, person)
        self.assertTrue(user.auto_approved)

    def test_different_email_goes_to_manual_review(self):
        Person.objects.create(first_name="Anna", last_name="Muster", contact_email="anna@other.com", invited=True)
        self.register()
        self.client.get(self.verify_link())
        user = User.objects.get(email="anna@example.com")
        self.assertEqual(user.access_status, User.AccessStatus.PENDING)
        self.assertIsNone(user.person)

    def test_ambiguous_name_goes_to_manual_review(self):
        Person.objects.create(first_name="Anna", last_name="Muster", contact_email="anna@example.com", invited=True)
        Person.objects.create(first_name="Anna", last_name="Muster", contact_email="", invited=True)
        self.register()
        self.client.get(self.verify_link())
        self.assertEqual(User.objects.get(email="anna@example.com").access_status, User.AccessStatus.PENDING)

    def test_verified_email_alone_does_not_claim_foreign_record(self):
        Person.objects.create(first_name="Berta", last_name="Beispiel", contact_email="anna@example.com", invited=True)
        self.register(first="Anna", last="Muster")
        self.client.get(self.verify_link())
        user = User.objects.get(email="anna@example.com")
        self.assertIsNone(user.person)
        self.assertEqual(user.access_status, User.AccessStatus.PENDING)

    def test_duplicate_registration_does_not_reveal_account(self):
        self.register()
        response = self.register(first="X", last="Y")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.filter(email="anna@example.com").count(), 1)
        self.assertIn("bereits ein Konto", mail.outbox[-1].subject)

    def test_invalid_token(self):
        response = self.client.get(reverse("accounts:verify", args=["kaputt"]))
        self.assertEqual(response.status_code, 400)

    def test_pending_page_shows_no_other_guest_names(self):
        Person.objects.create(first_name="Geheim", last_name="Gast", contact_email="g@example.com", invited=True)
        self.register()
        self.client.get(self.verify_link())
        self.client.post(reverse("accounts:login"), {"username": "anna@example.com", "password": PW})
        response = self.client.get(reverse("accounts:status"))
        self.assertNotContains(response, "Geheim")
