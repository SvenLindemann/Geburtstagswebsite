import datetime
import io
import shutil
import struct
import tempfile
import zipfile

from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import User
from apps.media import services
from apps.media.models import DownloadPackage, GallerySettings, MediaItem, MediaReport

from .helpers import make_guest

TMP = tempfile.mkdtemp()


def jpeg_bytes(gps=True, when="2027:05:02 01:30:00"):
    img = Image.new("RGB", (800, 600), (40, 90, 60))
    exif = Image.Exif()
    exif[0x0132] = when
    if gps:
        exif[0x8825] = {1: "N", 2: (47.0, 26.0, 0.0)}
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif.tobytes())
    return out.getvalue()


def mp4_bytes(seconds):
    ftyp = struct.pack(">I4s4sI", 16, b"ftyp", b"isom", 0)
    mvhd = struct.pack(">I4sB3sIIII", 28, b"mvhd", 0, b"\0\0\0", 0, 0, 1000, int(seconds * 1000))
    moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
    return ftyp + moov


def staff(email, group):
    user = User.objects.create_user(email=email, password="x", is_staff=True)
    user.groups.add(Group.objects.get(name=group))
    return user


@override_settings(MEDIA_ROOT=TMP, ADMIN_REQUIRE_OTP=False)
class MediaTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user, self.person = make_guest()
        self.client.force_login(self.user)

    def confirm(self):
        self.client.post(reverse("media:upload"), {"confirm": "on"})

    def upload(self, name, content):
        return self.client.post(reverse("media:upload_file"), {"file": SimpleUploadedFile(name, content)})

    def test_upload_requires_rights_confirmation(self):
        resp = self.upload("a.jpg", jpeg_bytes())
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(MediaItem.objects.exists())

    def test_photo_upload_strips_gps_and_assigns_event_day(self):
        self.confirm()
        resp = self.upload("a.jpg", jpeg_bytes())
        self.assertTrue(resp.json()["ok"])
        item = MediaItem.objects.get()
        # 01:30 on Sunday counts as Saturday night (Jimmy's), capture time stays separate.
        self.assertEqual(item.event_day, "sat")
        self.assertEqual(timezone.localtime(item.captured_at).date(), datetime.date(2027, 5, 2))
        with item.file.open("rb") as fh:
            self.assertNotIn(0x8825, Image.open(fh).getexif())
        self.assertTrue(item.thumbnail)
        self.assertIsNotNone(item.batch.confirmation_text)

    def test_retry_does_not_duplicate(self):
        self.confirm()
        data = jpeg_bytes()
        self.upload("a.jpg", data)
        resp = self.upload("a.jpg", data)
        self.assertTrue(resp.json()["duplicate"])
        self.assertEqual(MediaItem.objects.count(), 1)

    def test_rejects_fake_and_too_long_video(self):
        self.confirm()
        self.assertEqual(self.upload("x.jpg", b"not an image").status_code, 400)
        resp = self.upload("long.mp4", mp4_bytes(121))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("zwei Minuten", resp.json()["error"])
        self.assertTrue(self.upload("ok.mov", mp4_bytes(90)).json()["ok"])
        self.assertEqual(MediaItem.objects.get().duration, 90)

    def test_photo_size_limit(self):
        self.confirm()
        big = SimpleUploadedFile("big.jpg", b"0" * (services.MAX_PHOTO + 1))
        resp = self.client.post(reverse("media:upload_file"), {"file": big})
        self.assertEqual(resp.status_code, 400)

    def test_files_protected_and_hidden_items_not_served(self):
        self.confirm()
        self.upload("a.jpg", jpeg_bytes())
        item = MediaItem.objects.get()
        url = reverse("media:file", args=[item.pk, "anzeige"])
        self.assertEqual(self.client.get(url).status_code, 200)
        services.set_item_status(item, MediaItem.Status.HIDDEN)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_access_ends_for_guests_also_on_old_links(self):
        self.confirm()
        self.upload("a.jpg", jpeg_bytes())
        item = MediaItem.objects.get()
        gs = GallerySettings.get()
        gs.guest_access_end = timezone.now() - datetime.timedelta(minutes=1)
        gs.save()
        self.assertEqual(self.client.get(reverse("media:file", args=[item.pk, "original"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("portal:home")).status_code, 403)
        photographer = staff("foto@example.com", "Fotograf")
        self.client.force_login(photographer)
        self.assertEqual(self.client.get(reverse("media:file", args=[item.pk, "original"])).status_code, 200)

    def test_video_range_request(self):
        self.confirm()
        self.upload("clip.mp4", mp4_bytes(10))
        item = MediaItem.objects.get()
        resp = self.client.get(reverse("media:file", args=[item.pk, "original"]), HTTP_RANGE="bytes=0-9")
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(b"".join(resp.streaming_content), mp4_bytes(10)[:10])

    def test_report_notifies_and_does_not_hide_automatically(self):
        staff("foto@example.com", "Fotograf")
        self.confirm()
        self.upload("a.jpg", jpeg_bytes())
        item = MediaItem.objects.get()
        self.client.post(reverse("media:report", args=[item.pk]), {"reason": "Bin ich, bitte entfernen"})
        report = MediaReport.objects.get()
        self.assertEqual(report.reporter, self.user)
        self.assertIn("foto@example.com", mail.outbox[-1].to)
        item.refresh_from_db()
        self.assertEqual(item.status, MediaItem.Status.VISIBLE)

    def test_photographer_sees_media_admin_but_no_guest_data(self):
        photographer = staff("foto@example.com", "Fotograf")
        self.client.force_login(photographer)
        self.assertEqual(self.client.get(reverse("admin:media_mediaitem_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:media_mediareport_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:guests_person_changelist")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:messaging_message_changelist")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:media_gallerysettings_changelist")).status_code, 403)

    def test_download_packages_split_reuse_and_go_stale(self):
        self.confirm()
        for i in range(3):
            self.upload(f"{i}.jpg", jpeg_bytes(when=f"2027:05:01 1{i}:00:00"))
        gs = GallerySettings.get()
        gs.package_max_mb = 0  # force one file per part
        gs.save()
        pkgs = services.request_packages("sat")
        self.assertEqual(len(pkgs), 3)
        services.build_pending_packages(limit=10)
        pkg = DownloadPackage.objects.get(day="sat", part=1)
        self.assertEqual(pkg.status, "ready")
        resp = self.client.get(reverse("media:package_file", args=[pkg.pk]))
        self.assertEqual(resp.status_code, 200)
        names = zipfile.ZipFile(io.BytesIO(b"".join(resp.streaming_content))).namelist()
        self.assertEqual(len(names), 1)
        built_at = pkg.built_at
        services.request_packages("sat")  # unchanged content -> not rebuilt
        pkg.refresh_from_db()
        self.assertEqual(pkg.built_at, built_at)
        services.set_item_status(MediaItem.objects.first(), MediaItem.Status.HIDDEN)
        pkg.refresh_from_db()
        self.assertEqual(pkg.status, "stale")
        self.assertEqual(self.client.get(reverse("media:package_file", args=[pkg.pk])).status_code, 302)

    def test_pages_render_in_both_languages(self):
        self.confirm()
        self.upload("a.jpg", jpeg_bytes())
        item = MediaItem.objects.get()
        GallerySettings.objects.filter(pk=1).update(hashtag="#LenaSven100")
        for lang in ("de", "en"):
            self.user.language = lang
            self.user.save()
            for url in (reverse("media:gallery"), reverse("media:upload"), reverse("media:downloads"),
                        reverse("media:item", args=[item.pk]), reverse("media:report", args=[item.pk]),
                        reverse("portal:personal_settings"), reverse("portal:my_data")):
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse("media:gallery")), "#LenaSven100")
        self.assertContains(self.client.get(reverse("media:upload")), "Upload photos")
