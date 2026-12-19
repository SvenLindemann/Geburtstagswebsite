from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.content.models import InfoPage
from apps.guests.models import Person

from .helpers import make_guest

PROTECTED = ["portal:home", "portal:weekend", "portal:invitation", "portal:photos", "portal:my_data"]


class AccessTests(TestCase):
    def test_public_landing_shows_only_basics(self):
        response = self.client.get(reverse("portal:landing"))
        self.assertContains(response, "Kitzbühel")
        self.assertNotContains(response, "Mocking")

    def test_anonymous_redirected_to_login(self):
        for name in PROTECTED:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn(reverse("accounts:login"), response["Location"])

    def test_pending_user_cannot_see_details(self):
        User.objects.create_user(email="p@example.com", password="x", email_verified_at=timezone.now())
        self.client.force_login(User.objects.get(email="p@example.com"))
        for name in PROTECTED:
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse("accounts:status"), fetch_redirect_response=False)

    def test_blocked_user_loses_access(self):
        user, _ = make_guest()
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("portal:weekend")).status_code, 200)
        user.access_status = User.AccessStatus.BLOCKED
        user.save()
        self.assertEqual(self.client.get(reverse("portal:weekend")).status_code, 302)

    def test_approved_guest_sees_program(self):
        user, _ = make_guest()
        self.client.force_login(user)
        response = self.client.get(reverse("portal:weekend"))
        self.assertContains(response, "Mocking")
        self.assertContains(response, "Kitzhof")

    def test_cannot_open_foreign_person(self):
        user, _ = make_guest()
        other = Person.objects.create(first_name="Fremd", last_name="Person", invited=True)
        self.client.force_login(user)
        response = self.client.get(reverse("portal:edit_person", args=[other.pk]))
        self.assertEqual(response.status_code, 404)

    def test_local_variant_hides_travel_page(self):
        user, person = make_guest(invitation_variant=Person.InvitationVariant.LOCAL)
        InfoPage.objects.filter(section="anreise").update(body_de="Anreise-Geheimtext")
        self.client.force_login(user)
        response = self.client.get(reverse("portal:info", args=["anreise"]))
        self.assertNotContains(response, "Anreise-Geheimtext")

    def test_invitation_image_requires_access(self):
        response = self.client.get(reverse("portal:invitation_image"))
        self.assertEqual(response.status_code, 302)

    def test_login_with_email(self):
        make_guest()
        ok = self.client.post(reverse("accounts:login"), {"username": "Anna@Example.com", "password": "Sehr-sicheres-Passwort-1"})
        self.assertEqual(ok.status_code, 302)
