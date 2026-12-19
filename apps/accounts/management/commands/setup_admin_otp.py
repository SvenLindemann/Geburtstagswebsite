import qrcode
from django.core.management.base import BaseCommand, CommandError
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Richtet die Zwei-Faktor-Anmeldung (Authenticator-App) für ein Adminkonto ein und erzeugt Notfallcodes."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, email, **options):
        user = User.objects.filter(email=email.lower(), is_staff=True).first()
        if user is None:
            raise CommandError("Kein Adminkonto mit dieser E-Mail.")
        TOTPDevice.objects.filter(user=user).delete()
        device = TOTPDevice.objects.create(user=user, name="Authenticator", confirmed=True)
        qr = qrcode.QRCode()
        qr.add_data(device.config_url)
        qr.print_ascii(out=self.stdout, invert=True)
        self.stdout.write(f"\nOder manuell in der Authenticator-App: {device.config_url}\n")
        static, _ = StaticDevice.objects.get_or_create(user=user, name="Notfallcodes")
        static.token_set.all().delete()
        codes = [StaticToken.random_token() for _ in range(6)]
        for code in codes:
            static.token_set.create(token=code)
        self.stdout.write("Notfallcodes (je einmal nutzbar, sicher aufbewahren): " + " ".join(codes))
