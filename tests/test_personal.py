from django.core import mail
from django.test import TestCase
from django.urls import reverse

from apps.guests import personal, services
from apps.guests.models import ConsentEvent, ConsentText, ImageConsent, Person
from apps.media.models import WithdrawalCase

from .helpers import full_yes_data, make_guest


class PersonalDecisionTests(TestCase):
    def setUp(self):
        self.user, self.person = make_guest()
        self.client.force_login(self.user)
        self.text = ConsentText.objects.create(scope="gallery", version=1, text_de="Galerie-Text", is_active=True)

    def test_consents_start_open_and_are_separate(self):
        self.assertEqual(personal.consent_for(self.person, "gallery").status, ImageConsent.Status.OPEN)
        self.client.post(reverse("portal:personal_settings"), {"consent_gallery": "grant"})
        self.assertEqual(personal.consent_for(self.person, "gallery").status, "granted")
        self.assertEqual(personal.consent_for(self.person, "public").status, "open")
        self.assertEqual(personal.consent_for(self.person, "gallery").text, self.text)

    def test_cannot_grant_without_approved_text(self):
        with self.assertRaises(ValueError):
            personal.set_image_consent(self.person, "public", True, "login")

    def test_withdrawal_opens_case_and_logs_history(self):
        personal.set_image_consent(self.person, "gallery", True, "login")
        personal.set_image_consent(self.person, "gallery", False, "login")
        self.assertEqual(personal.consent_for(self.person, "gallery").status, "withdrawn")
        self.assertTrue(WithdrawalCase.objects.filter(person=self.person, scope="gallery", status="open").exists())
        self.assertEqual(ConsentEvent.objects.filter(person=self.person, kind="image:gallery").count(), 2)

    def test_companion_link_only_for_that_person(self):
        companion = services.add_companion(self.person, "Ben", "Begleit")
        companion.contact_email = "ben@example.com"
        companion.save()
        resp = self.client.post(reverse("portal:send_companion_link"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(mail.outbox[-1].to, ["ben@example.com"])
        token = personal.make_link_token(companion)
        self.client.logout()
        resp = self.client.post(reverse("portal:personal_link", args=[token]), {"consent_gallery": "grant"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(personal.consent_for(companion, "gallery").status, "granted")
        self.assertEqual(personal.consent_for(self.person, "gallery").status, "open")  # main untouched
        self.assertEqual(self.client.get(reverse("portal:personal_link", args=["kaputt"])).status_code, 400)

    def test_main_person_cannot_decide_for_companion(self):
        companion = services.add_companion(self.person, "Ben", "Begleit")
        self.client.post(reverse("portal:personal_settings"), {"consent_gallery": "grant"})
        self.assertEqual(personal.consent_for(companion, "gallery").status, "open")

    def test_directory_only_attending_and_opted_in(self):
        services.submit(self.person, full_yes_data(self.person), self.user, self.person.version)
        self.person.refresh_from_db()
        other = Person.objects.create(first_name="Nina", last_name="Nein", overall_answer="no")
        personal.set_directory(other, True, True, True, "login")
        self.assertEqual(personal.directory_entries(), [])
        self.client.post(reverse("portal:personal_settings"), {"directory_form": "1", "show_in_directory": "on"})
        entries = personal.directory_entries()
        self.assertEqual([e["name"] for e in entries], ["Anna Muster"])
        self.assertEqual(entries[0]["phone"], "")
        resp = self.client.get(reverse("portal:info", args=["gaesteinfo"]))
        self.assertContains(resp, "Anna Muster")
        self.assertNotContains(resp, "Nina")

    def test_whatsapp_permission_logged_with_contact(self):
        self.person.phone = "+43 660 1234567"
        self.person.save()
        self.client.post(reverse("portal:personal_settings"), {"directory_form": "1", "whatsapp_allowed": "on"})
        self.assertTrue(personal.settings_for(self.person).whatsapp_allowed)
        ev = ConsentEvent.objects.get(kind="whatsapp")
        self.assertEqual(ev.contact, "+43 660 1234567")
        self.assertEqual(ev.source, "login")
