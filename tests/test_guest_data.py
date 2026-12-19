from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.guests import services
from apps.guests.models import Attendance, ChangeRequest, CompanionLink, Event, Person

from .helpers import form_post, full_yes_data, make_guest


class ValidationTests(TestCase):
    def setUp(self):
        _, self.person = make_guest()

    def test_complete_yes_is_valid(self):
        self.assertEqual(services.validate_complete(services.normalize(full_yes_data(self.person))), {})

    def test_overall_answer_required(self):
        errors = services.validate_complete(services.normalize(full_yes_data(self.person, overall_answer="open")))
        self.assertIn("overall_answer", errors)

    def test_overall_no_needs_no_event_data(self):
        data = {"first_name": "Anna", "last_name": "Muster", "overall_answer": "no", "contact_email": "a@example.com"}
        norm = services.normalize(data)
        self.assertEqual(services.validate_complete(norm), {})
        self.assertTrue(all(v == "no" for v in norm["events"].values()))

    def test_four_single_noes_ask_instead_of_reinterpreting(self):
        data = full_yes_data(self.person, events={e.code: "no" for e in Event.objects.all()})
        errors = services.validate_complete(services.normalize(data))
        self.assertIn("Gesamtabsage", errors["events"])

    def test_open_event_answer_blocks(self):
        events = {e.code: "yes" for e in Event.objects.all()}
        events["EV_SUN"] = "open"
        self.assertIn("events", services.validate_complete(services.normalize(full_yes_data(self.person, events=events))))

    def test_allergy_must_be_answered_explicitly_when_food(self):
        errors = services.validate_complete(services.normalize(full_yes_data(self.person, allergy_status="open")))
        self.assertIn("allergy_status", errors)

    def test_address_and_birthdate_only_for_overnight(self):
        day_guest = services.validate_complete(services.normalize(full_yes_data(self.person, overnight="no")))
        self.assertEqual(day_guest, {})
        overnight = services.validate_complete(services.normalize(full_yes_data(self.person, overnight="yes")))
        for f in ["street", "postal_code", "city", "country", "birth_date"]:
            self.assertIn(f, overnight)

    def test_parking_question_when_car(self):
        errors = services.validate_complete(services.normalize(full_yes_data(self.person, has_car="yes")))
        self.assertIn("parking_needed", errors)


class SubmissionFlowTests(TestCase):
    def setUp(self):
        self.user, self.person = make_guest()
        self.client.force_login(self.user)
        self.url = reverse("portal:edit_person", args=[self.person.pk])

    def test_draft_saves_incomplete_without_changing_valid_state(self):
        data = full_yes_data(self.person, phone="")
        self.client.post(self.url, form_post(data, self.person.version, "draft"))
        self.person.refresh_from_db()
        self.assertTrue(hasattr(self.person, "draft"))
        self.assertEqual(self.person.overall_answer, "open")
        self.assertIsNone(self.person.submitted_at)
        # The form shows the draft afterwards
        response = self.client.get(self.url)
        self.assertContains(response, "Entwurf")

    def test_incomplete_submission_is_rejected(self):
        data = full_yes_data(self.person, phone="")
        response = self.client.post(self.url, form_post(data, self.person.version))
        self.assertEqual(response.status_code, 200)
        self.person.refresh_from_db()
        self.assertIsNone(self.person.submitted_at)

    def test_first_submission_applies_directly(self):
        self.client.post(self.url, form_post(full_yes_data(self.person), self.person.version))
        self.person.refresh_from_db()
        self.assertIsNotNone(self.person.submitted_at)
        self.assertEqual(self.person.overall_answer, "yes")
        self.assertEqual(Attendance.objects.filter(person=self.person, answer="yes").count(), 4)
        self.assertFalse(hasattr(self.person, "draft"))

    def submit_first(self):
        self.client.post(self.url, form_post(full_yes_data(self.person), self.person.version))
        self.person.refresh_from_db()

    def test_later_attendance_change_needs_approval(self):
        self.submit_first()
        events = {e.code: "yes" for e in Event.objects.all()}
        events["EV_SUN"] = "no"
        self.client.post(self.url, form_post(full_yes_data(self.person, events=events), self.person.version))
        self.assertEqual(Attendance.objects.get(person=self.person, event__code="EV_SUN").answer, "yes")
        cr = ChangeRequest.objects.get(person=self.person, status="pending")
        admin, _ = make_guest(email="host@example.com", first="Lena", last="Host")
        services.decide_change_request(cr, True, admin)
        self.assertEqual(Attendance.objects.get(person=self.person, event__code="EV_SUN").answer, "no")
        self.assertTrue(any("bearbeitet" in m.subject for m in mail.outbox))

    @override_settings(HOST_NOTIFICATION_EMAILS=["hosts@example.com"])
    def test_allergy_change_applies_immediately_and_notifies(self):
        self.submit_first()
        mail.outbox.clear()
        data = full_yes_data(self.person, allergy_status="some", allergy_text="Nüsse")
        self.client.post(self.url, form_post(data, self.person.version))
        self.person.refresh_from_db()
        self.assertEqual(self.person.allergy_text, "Nüsse")
        self.assertFalse(ChangeRequest.objects.filter(person=self.person).exists())
        self.assertTrue(any("Allergie" in m.subject for m in mail.outbox))

    def test_version_conflict_does_not_overwrite(self):
        stale_version = self.person.version
        Person.objects.filter(pk=self.person.pk).update(version=stale_version + 1, phone="+43 1")
        self.client.post(self.url, form_post(full_yes_data(self.person), stale_version))
        self.person.refresh_from_db()
        self.assertIsNone(self.person.submitted_at)
        self.assertEqual(self.person.phone, "+43 1")


class CompanionTests(TestCase):
    def setUp(self):
        self.user, self.main = make_guest()
        self.client.force_login(self.user)

    def test_add_exactly_one_companion(self):
        self.client.post(reverse("portal:companion_add"), {"first_name": "Bert", "last_name": "Begleiter"})
        self.client.post(reverse("portal:companion_add"), {"first_name": "Carl", "last_name": "Zweit"})
        self.assertEqual(CompanionLink.objects.filter(main=self.main).count(), 1)
        self.assertFalse(Person.objects.filter(first_name="Carl").exists())

    def test_companion_needs_full_name(self):
        self.client.post(reverse("portal:companion_add"), {"first_name": "Bert", "last_name": ""})
        self.assertFalse(CompanionLink.objects.exists())

    def test_no_companion_chains(self):
        companion = services.add_companion(self.main, "Bert", "Begleiter")
        with self.assertRaises(ValueError):
            services.add_companion(companion, "Dora", "Kette")

    def test_companion_answers_are_separate(self):
        companion = services.add_companion(self.main, "Bert", "Begleiter")
        url = reverse("portal:edit_person", args=[companion.pk])
        data = full_yes_data(companion, overall_answer="no", contact_email="anna@example.com")
        self.client.post(url, form_post(data, companion.version))
        companion.refresh_from_db()
        self.main.refresh_from_db()
        self.assertEqual(companion.overall_answer, "no")
        self.assertEqual(self.main.overall_answer, "open")  # P01: open stays open, no derived answer

    def test_remove_only_before_submission(self):
        services.add_companion(self.main, "Bert", "Begleiter")
        self.main.submitted_at = self.main.created_at
        self.main.save()
        self.client.post(reverse("portal:companion_remove"))
        self.assertTrue(CompanionLink.objects.filter(main=self.main).exists())

    def test_companion_language_defaults_to_main(self):
        self.main.language = "en"
        self.main.save()
        companion = services.add_companion(self.main, "Bert", "Begleiter")
        self.assertEqual(companion.language, "en")
