import datetime
import hashlib
import hmac
import json
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.guests import personal, services as guest_services
from apps.guests.models import Person
from apps.lodging.models import Booking, PaymentEntry, PaymentReport
from apps.messaging import reminders, services
from apps.messaging.adapters import PermanentError
from apps.messaging.models import VIENNA, Delivery, InboundMessage, Message, ReminderHold, ReminderLog, ReminderSettings

from .helpers import full_yes_data, make_guest
from .test_admin import staff
from .test_lodging import book, setup_hotel


def at(y, m, d, h=11):
    return datetime.datetime(y, m, d, h, 0, tzinfo=VIENNA)


@override_settings(ADMIN_REQUIRE_OTP=False, HOST_NOTIFICATION_EMAILS=["host@example.com"])
class RecipientTests(TestCase):
    def setUp(self):
        self.user, self.anna = make_guest(language="en")
        self.ben = guest_services.add_companion(self.anna, "Ben", "Begleit")  # no own contact -> Anna's address
        self.no = Person.objects.create(first_name="Nora", last_name="Nein", contact_email="nora@example.com", overall_answer="no")
        self.pre = Person.objects.create(first_name="Paul", last_name="Vorab", contact_email="paul@example.com")
        pending = Person.objects.create(first_name="Pia", last_name="Pending", contact_email="pia@example.com")
        User.objects.create_user(email="pia@example.com", password="x", person=pending, access_status=User.AccessStatus.PENDING)
        self.nocontact = Person.objects.create(first_name="Otto", last_name="Ohne")

    def test_pd21_and_pd22_grouping_with_main_language(self):
        persons = services.eligible_persons()
        names = {p.first_name for p in persons}
        self.assertEqual(names, {"Anna", "Ben", "Paul", "Otto"})
        msg = Message(channel="email", subject_de="Hallo", body_de="Text DE", subject_en="Hello", body_en="Text EN")
        info = services.preview(msg, persons)
        anna_row = next(r for r in info["rows"] if r["address"] == "anna@example.com")
        self.assertEqual({p.first_name for p in anna_row["persons"]}, {"Anna", "Ben"})
        self.assertEqual(anna_row["text_language"], "en")  # H06: main guest's language
        self.assertEqual([p.first_name for p in info["missing"]], ["Otto"])

    def test_single_language_goes_to_everybody(self):
        msg = Message.objects.create(channel="email", subject_de="Nur DE", body_de="Nur deutsch")
        services.queue_message(msg, services.eligible_persons())
        self.assertEqual(set(Delivery.objects.values_list("language", flat=True)), {"de"})
        services.process_queue()
        self.assertEqual(len(mail.outbox), 2)  # anna (+ben) and paul, each separately
        self.assertTrue(all(len(m.to) == 1 for m in mail.outbox))
        self.assertEqual(set(Delivery.objects.values_list("status", flat=True)), {"sent"})

    def test_whatsapp_without_permission_goes_by_email(self):
        self.anna.phone = "+43 660 1111111"
        self.anna.save()
        msg = Message.objects.create(channel="whatsapp", body_de="Hallo")
        services.queue_message(msg, [self.anna])
        d = Delivery.objects.get()
        self.assertEqual(d.channel, "email")

    @override_settings(WHATSAPP_ENABLED=True, WHATSAPP_TEMPLATE_DE="event_info")
    def test_fallback_only_once_then_admin_error(self):
        self.anna.phone = "+43 660 1111111"
        self.anna.save()
        personal.set_whatsapp(self.anna, True, "login")
        msg = Message.objects.create(channel="whatsapp", body_de="Hallo")
        services.queue_message(msg, [self.anna])
        with mock.patch("apps.messaging.adapters.WhatsAppAdapter.send", side_effect=PermanentError("Nummer ungültig")), \
             mock.patch("apps.messaging.adapters.EmailAdapter.send", side_effect=PermanentError("Postfach existiert nicht")):
            services.process_queue()
            services.process_queue()
        self.assertEqual(Delivery.objects.count(), 2)
        self.assertEqual(set(Delivery.objects.values_list("status", flat=True)), {"failed"})
        self.assertTrue(any("nicht zustellbar" in m.subject for m in mail.outbox))

    def test_compose_admin_preview_and_send(self):
        host = staff("lena@example.com", "Gastgeber")
        self.client.force_login(host)
        data = {"target": "all", "channel": "email", "subject_de": "Info", "body_de": "Hallo zusammen"}
        resp = self.client.post(reverse("admin_compose"), data)
        self.assertContains(resp, "anna@example.com")
        self.assertContains(resp, "Gesamtabsage")
        resp = self.client.post(reverse("admin_compose"), {**data, "send": "1"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Delivery.objects.count(), 2)

    def test_photographer_cannot_compose(self):
        self.client.force_login(staff("foto@example.com", "Fotograf"))
        self.assertEqual(self.client.get(reverse("admin_compose")).status_code, 403)


@override_settings(BREVO_WEBHOOK_TOKEN="geheim", WHATSAPP_APP_SECRET="appsecret", HOST_NOTIFICATION_EMAILS=["host@example.com"])
class WebhookTests(TestCase):
    def setUp(self):
        self.user, self.anna = make_guest()
        msg = Message.objects.create(channel="email", body_de="Hallo")
        self.d = services.create_delivery(msg, "email", "anna@example.com", [self.anna], "S", "B", "de")
        services.process_queue()
        self.d.refresh_from_db()

    def test_brevo_requires_token_and_updates_status(self):
        url = reverse("messaging:brevo_events", args=["falsch"])
        self.assertEqual(self.client.post(url, "{}", content_type="application/json").status_code, 403)
        url = reverse("messaging:brevo_events", args=["geheim"])
        self.client.post(url, json.dumps({"event": "delivered", "message-id": f"<{self.d.provider_id}>"}), content_type="application/json")
        self.d.refresh_from_db()
        self.assertEqual(self.d.status, "delivered")

    def test_inbound_email_assigned_to_conversation(self):
        url = reverse("messaging:brevo_inbound", args=["geheim"])
        payload = {"items": [{"MessageId": "m1", "From": {"Address": "Anna@Example.com"}, "Subject": "Re: Hallo", "RawTextBody": "Danke!", "InReplyTo": f"<{self.d.provider_id}>"}]}
        self.client.post(url, json.dumps(payload), content_type="application/json")
        self.client.post(url, json.dumps(payload), content_type="application/json")  # duplicate webhook
        msg = InboundMessage.objects.get()
        self.assertEqual(msg.person, self.anna)
        self.assertEqual(msg.in_reply_to, self.d)

    def test_whatsapp_signature_and_unknown_sender_stays_open(self):
        body = json.dumps({"entry": [{"changes": [{"value": {"messages": [{"from": "4369912345", "id": "wamid.1", "type": "text", "text": {"body": "Hi"}}]}}]}]}).encode()
        url = reverse("messaging:whatsapp")
        self.assertEqual(self.client.post(url, body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256="sha256=bad").status_code, 403)
        sig = "sha256=" + hmac.new(b"appsecret", body, hashlib.sha256).hexdigest()
        self.assertEqual(self.client.post(url, body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=sig).status_code, 200)
        msg = InboundMessage.objects.get()
        self.assertIsNone(msg.person)  # ambiguous/unknown -> manual assignment


@override_settings(SITE_URL="https://fest.example")
class ReminderTests(TestCase):
    def setUp(self):
        self.cfg = ReminderSettings.get()
        self.cfg.data_enabled = True
        self.cfg.data_deadline = datetime.date(2027, 2, 28)
        self.cfg.save()
        self.user, self.anna = make_guest()
        self.anna.allergy_text = "Erdnuss geheim"
        self.anna.save()

    def test_stages(self):
        D = datetime.date(2027, 2, 28)
        self.assertIsNone(reminders.stage_for(D - datetime.timedelta(days=8), D))
        self.assertEqual(reminders.stage_for(D - datetime.timedelta(days=7), D), "D-7")
        self.assertEqual(reminders.stage_for(D, D), "D")
        self.assertEqual(reminders.stage_for(D + datetime.timedelta(days=6), D), "D")
        self.assertEqual(reminders.stage_for(D + datetime.timedelta(days=14), D), "W2")

    def test_data_reminder_once_per_stage_without_details(self):
        now = at(2027, 2, 22)
        self.assertEqual(reminders.run_data_reminders(at(2027, 2, 22, 9)), 0)  # before send time
        self.assertEqual(reminders.run_data_reminders(now), 1)
        self.assertEqual(reminders.run_data_reminders(now), 0)  # no duplicate stage
        d = Delivery.objects.get()
        self.assertIn("Anna Muster", d.body)
        self.assertIn("https://fest.example/meine-angaben/", d.body)
        self.assertNotIn("Erdnuss", d.body)

    def test_late_person_gets_only_current_stage_and_complete_stops(self):
        self.assertEqual(reminders.run_data_reminders(at(2027, 3, 15)), 1)
        self.assertEqual(ReminderLog.objects.get().stage, "W2")
        guest_services.submit(self.anna, full_yes_data(self.anna), self.user, self.anna.version)
        self.assertEqual(reminders.run_data_reminders(at(2027, 3, 22)), 0)

    def test_recheck_before_send_and_end_time(self):
        reminders.run_data_reminders(at(2027, 2, 22))
        guest_services.submit(self.anna, full_yes_data(self.anna), self.user, self.anna.version)
        services.process_queue()
        self.assertEqual(Delivery.objects.get().status, "skipped")
        self.assertEqual(reminders.run_data_reminders(at(2027, 4, 30, 18)), 0)

    def test_hold_and_decline(self):
        ReminderHold.objects.create(person=self.anna, kind="data")
        self.assertEqual(reminders.run_data_reminders(at(2027, 2, 22)), 0)
        ReminderHold.objects.all().delete()
        self.anna.overall_answer = "no"
        self.anna.submitted_at = timezone.now()
        self.anna.save()
        self.assertEqual(reminders.run_data_reminders(at(2027, 2, 22)), 0)


@override_settings(HOST_NOTIFICATION_EMAILS=["host@example.com"])
class PaymentReminderTests(TestCase):
    def setUp(self):
        cfg = ReminderSettings.get()
        cfg.payment_enabled = True
        cfg.payment_check_days = 5
        cfg.save()
        _, cat = setup_hotel()
        self.user, self.anna = make_guest()
        self.bert = Person.objects.create(first_name="Bert", last_name="Ohnekonto", contact_email="anna@example.com")
        self.booking = book(cat, persons=[self.anna, self.bert], status=Booking.Status.CONFIRMED,
                            check_in=datetime.date(2027, 4, 29), confirmed_extra_amount=Decimal("120.00"),
                            extra_confirmed_at=datetime.date(2027, 3, 1))

    def test_shared_contact_one_message_amount_once(self):
        self.assertEqual(reminders.run_payment_reminders(at(2027, 4, 8)), 1)  # due 15.04 -> D-7
        d = Delivery.objects.get()
        self.assertEqual(d.persons.count(), 2)
        self.assertEqual(d.body.count("120.00"), 1)

    def test_report_pauses_then_follow_up_and_full_payment_stops(self):
        PaymentReport.objects.create(booking=self.booking, person=self.anna, reported_by=self.user)
        PaymentReport.objects.update(reported_at=at(2027, 4, 6))
        self.assertEqual(reminders.run_payment_reminders(at(2027, 4, 8)), 0)  # within check period
        self.assertEqual(reminders.run_payment_reminders(at(2027, 4, 15)), 1)  # resumed
        self.assertTrue(any("Wiedervorlage" in m.subject for m in mail.outbox))
        PaymentEntry.objects.create(booking=self.booking, amount=Decimal("120.00"), received_on=datetime.date(2027, 4, 16))
        self.assertEqual(reminders.run_payment_reminders(at(2027, 4, 22)), 0)
