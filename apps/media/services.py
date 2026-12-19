"""Gallery logic: file checks, processing, access rules, reports, withdrawal cases and download packages."""

import datetime
import hashlib
import io
import os
import struct
import zipfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile, File
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.accounts.roles import EVENT_MANAGER, HOSTS, PHOTOGRAPHER, can_manage_guests, in_group

from .models import VIENNA, DownloadPackage, EventDay, GallerySettings, MediaItem, MediaReport, UploadBatch, WithdrawalCase

try:  # HEIC from iPhones (F04)
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF = True
except ImportError:  # pragma: no cover
    HEIF = False

MB = 1024 * 1024
MAX_PHOTO = 20 * MB
MAX_VIDEO = 200 * MB
MAX_VIDEO_SECONDS = 120

PHOTO_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "HEIF": ".jpg", "WEBP": ".webp"}
VIDEO_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/mp4"}
EVENT_DATES = {
    datetime.date(2027, 4, 30): EventDay.FRI,
    datetime.date(2027, 5, 1): EventDay.SAT,
    datetime.date(2027, 5, 2): EventDay.SUN,
}
UPLOAD_CONFIRMATION_DE = (
    "Ich darf diese Dateien bereitstellen. Erkennbar abgebildete Personen sind mit der Veröffentlichung in der "
    "geschützten Galerie einverstanden. Zweifelhafte Aufnahmen lade ich nicht hoch."
)


class UploadError(Exception):
    pass


# --- access ------------------------------------------------------------------


def is_media_admin(user):
    """PD03: Lena/Sven/Eventmanager and the photographer manage media and reports."""
    return user.is_authenticated and user.is_staff and (can_manage_guests(user) or in_group(user, PHOTOGRAPHER))


def guest_access_open(now=None):
    return (now or timezone.now()) < GallerySettings.get().guest_access_end


def can_view_gallery(user):
    """TK23/F09: checked again on every request, including old direct links."""
    if not user.is_authenticated:
        return False
    if is_media_admin(user):
        return True
    return user.has_event_access and guest_access_open()


def can_upload(user):
    if is_media_admin(user):
        return True
    return can_view_gallery(user) and GallerySettings.get().uploads_open


def visible_items():
    return MediaItem.objects.filter(status=MediaItem.Status.VISIBLE)


def can_view_item(user, item):
    if not can_view_gallery(user):
        return False
    return item.is_visible or is_media_admin(user)


# --- event day (F01) -----------------------------------------------------------


def suggest_event_day(captured_at):
    """Capture time stays separate; after midnight until 06:00 still counts as the previous day (Jimmy's)."""
    if captured_at is None:
        return EventDay.OTHER
    local = captured_at.astimezone(VIENNA)
    day = local.date() - datetime.timedelta(days=1) if local.hour < 6 else local.date()
    return EVENT_DATES.get(day, EventDay.OTHER)


# --- checks ------------------------------------------------------------------


def mp4_duration(fh):
    """Read the duration from the 'mvhd' box of an MP4/MOV file without external tools."""

    def walk(end):
        while fh.tell() + 8 <= end:
            start = fh.tell()
            header = fh.read(8)
            size, kind = struct.unpack(">I4s", header)
            if size == 1:
                size = struct.unpack(">Q", fh.read(8))[0]
            elif size == 0:
                size = end - start
            if size < 8:
                return None
            if kind == b"moov":
                result = walk(start + size)
                if result is not None:
                    return result
            elif kind == b"mvhd":
                version = fh.read(1)[0]
                fh.read(3)
                if version == 1:
                    fh.read(16)
                    timescale, duration = struct.unpack(">IQ", fh.read(12))
                else:
                    fh.read(8)
                    timescale, duration = struct.unpack(">II", fh.read(8))
                return duration / timescale if timescale else None
            fh.seek(start + size)
        return None

    fh.seek(0, os.SEEK_END)
    end = fh.tell()
    fh.seek(0)
    header = fh.read(12)
    fh.seek(0)
    if len(header) < 12 or header[4:8] != b"ftyp":
        return None
    try:
        return walk(end)
    except (struct.error, IndexError):
        return None


def _hash(upload):
    h = hashlib.sha256()
    for chunk in upload.chunks():
        h.update(chunk)
    upload.seek(0)
    return h.hexdigest()


def _exif_datetime(img):
    try:
        exif = img.getexif()
        raw = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)
    except Exception:  # noqa: BLE001 - broken EXIF must not block the upload
        return None
    if not raw:
        return None
    try:
        return datetime.datetime.strptime(str(raw).strip("\x00"), "%Y:%m:%d %H:%M:%S").replace(tzinfo=VIENNA)
    except ValueError:
        return None


def _jpeg(img, max_side, quality=85):
    copy = img.copy()
    copy.thumbnail((max_side, max_side))
    if copy.mode not in ("RGB", "L"):
        copy = copy.convert("RGB")
    out = io.BytesIO()
    copy.save(out, "JPEG", quality=quality, optimize=False)
    return ContentFile(out.getvalue())


def _prepare_photo(upload):
    if upload.size > MAX_PHOTO:
        raise UploadError(_("Das Foto ist größer als 20 MB."))
    try:
        img = Image.open(upload)
        img.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise UploadError(_("Die Datei ist kein gültiges Foto oder beschädigt.")) from None
    fmt = img.format
    if fmt not in PHOTO_FORMATS:
        raise UploadError(_("Dieses Bildformat wird nicht unterstützt (JPEG, PNG, HEIC, WebP)."))
    captured = _exif_datetime(img)
    oriented = ImageOps.exif_transpose(img)
    # F07: store the original without location data. JPEG keeps its quality; HEIC becomes a JPEG copy.
    exif = img.getexif()
    if 0x8825 in exif:
        del exif[0x8825]
    out = io.BytesIO()
    if fmt == "JPEG":
        img.save(out, "JPEG", quality="keep", exif=exif.tobytes())
        ext, ctype = ".jpg", "image/jpeg"
    elif fmt == "HEIF":
        rgb = oriented.convert("RGB")
        exif[0x0112] = 1
        rgb.save(out, "JPEG", quality=92, exif=exif.tobytes())
        ext, ctype = ".jpg", "image/jpeg"
    elif fmt == "PNG":
        img.save(out, "PNG")
        ext, ctype = ".png", "image/png"
    else:
        img.save(out, "WEBP", quality=90)
        ext, ctype = ".webp", "image/webp"
    return {
        "kind": MediaItem.Kind.PHOTO,
        "extension": ext,
        "content_type": ctype,
        "content": ContentFile(out.getvalue()),
        "captured_at": captured,
        "thumbnail": _jpeg(oriented, 480, 80),
        "display": _jpeg(oriented, 1600, 85),
        "duration": None,
    }


def _prepare_video(upload, ext):
    if upload.size > MAX_VIDEO:
        raise UploadError(_("Das Video ist größer als 200 MB."))
    duration = mp4_duration(upload.file if hasattr(upload, "file") else upload)
    upload.seek(0)
    if duration is None:
        raise UploadError(_("Das Video konnte nicht gelesen werden (unterstützt: MP4, MOV)."))
    if duration > MAX_VIDEO_SECONDS + 0.5:
        raise UploadError(_("Das Video ist länger als zwei Minuten."))
    return {
        "kind": MediaItem.Kind.VIDEO,
        "extension": ext,
        "content_type": VIDEO_TYPES[ext],
        "content": upload,
        "captured_at": None,
        "thumbnail": None,
        "display": None,
        "duration": duration,
    }


def create_batch(user):
    return UploadBatch.objects.create(user=user, confirmation_text=UPLOAD_CONFIRMATION_DE)


def ingest(user, batch, upload, event_day=""):
    """TK20/TK21: validate type, real content and limits server-side; never report a failed file as uploaded.

    Returns (item, created). A retry of the same file by the same person does not create a duplicate.
    """
    if batch is None or batch.user_id != user.pk:
        raise UploadError(_("Bitte zuerst die Bestätigung zum Hochladen abgeben."))
    digest = _hash(upload)
    existing = MediaItem.objects.filter(uploader=user, sha256=digest).first()
    if existing:
        return existing, False
    ext = os.path.splitext(upload.name or "")[1].lower()
    if ext in VIDEO_TYPES:
        data = _prepare_video(upload, ext)
    else:
        data = _prepare_photo(upload)
    item = MediaItem(
        batch=batch,
        uploader=user,
        kind=data["kind"],
        extension=data["extension"],
        original_name=(upload.name or "")[:255],
        content_type=data["content_type"],
        size=upload.size,
        sha256=digest,
        duration=data["duration"],
        captured_at=data["captured_at"],
    )
    item.event_day = event_day if event_day in EventDay.values else suggest_event_day(item.captured_at)
    content = data["content"]
    item.file.save("x", content if isinstance(content, ContentFile) else File(content), save=False)
    if data["thumbnail"]:
        item.thumbnail.save("x", data["thumbnail"], save=False)
        item.display.save("x", data["display"], save=False)
    item.save()
    mark_packages_stale(item.event_day)
    return item, True


# --- moderation (F11/F13/PD29) --------------------------------------------------


def media_admin_emails():
    User = get_user_model()
    users = User.objects.filter(is_active=True, is_staff=True, groups__name__in=[HOSTS, EVENT_MANAGER, PHOTOGRAPHER]).distinct()
    emails = {u.email for u in users} | set(settings.HOST_NOTIFICATION_EMAILS)
    return sorted(e for e in emails if e)


def report_item(user, item, reason):
    report = MediaReport.objects.create(item=item, reporter=user, reason=reason.strip())
    recipients = media_admin_emails()
    if recipients:
        # Only case-related data (F13): no general guest data for the photographer.
        send_mail(
            f"Medienmeldung #{report.pk}",
            f"Eine Aufnahme wurde gemeldet.\n\nGrund: {report.reason}\n\nBitte im Adminbereich unter „Medienmeldungen“ bearbeiten.",
            settings.DEFAULT_FROM_EMAIL,
            recipients,
        )
    return report


def set_item_status(item, status, note=""):
    item.status = status
    item.status_note = note[:255]
    if status == MediaItem.Status.DELETED:
        for f in (item.file, item.thumbnail, item.display):
            if f:
                f.delete(save=False)
    item.save()
    mark_packages_stale(item.event_day)


def send_report_response(report):
    reporter = report.reporter
    if not (reporter and reporter.email and report.response):
        return False
    send_mail(_("Rückmeldung zu deiner Meldung"), report.response, settings.DEFAULT_FROM_EMAIL, [reporter.email])
    report.response_sent_at = timezone.now()
    report.save(update_fields=["response_sent_at"])
    return True


def open_withdrawal_case(person, scope):
    """PD44: called when a person withdraws an image consent."""
    case, created = WithdrawalCase.objects.get_or_create(
        person=person, scope=scope, status__in=[WithdrawalCase.Status.OPEN, WithdrawalCase.Status.IN_PROGRESS],
        defaults={"scope": scope, "person": person},
    )
    if created:
        recipients = media_admin_emails()
        if recipients:
            send_mail(
                f"Bildfreigabe zurückgenommen: {person.full_name}",
                f"{person.full_name} hat die Freigabe „{case.get_scope_display()}“ zurückgenommen.\n"
                "Bitte vorhandene Aufnahmen prüfen und gegebenenfalls ausblenden oder löschen (Rücknahme-Vorgänge im Adminbereich).",
                settings.DEFAULT_FROM_EMAIL,
                recipients,
            )
    return case


# --- download packages (F08/PD30) ---------------------------------------------------


def _signature(ids):
    return hashlib.sha256(",".join(sorted(ids)).encode()).hexdigest()


def plan_packages(day):
    """Split the visible items of one day into parts of at most package_max_mb."""
    limit = GallerySettings.get().package_max_mb * MB
    parts, current, size = [], [], 0
    for item in visible_items().filter(event_day=day).order_by("captured_at", "created_at"):
        if current and size + item.size > limit:
            parts.append(current)
            current, size = [], 0
        current.append(str(item.pk))
        size += item.size
    if current:
        parts.append(current)
    return parts


@transaction.atomic
def request_packages(day):
    """Repeated requests reuse ready packages with unchanged content instead of rebuilding them."""
    parts = plan_packages(day)
    wanted = {}
    for no, ids in enumerate(parts, start=1):
        wanted[no] = (ids, _signature(ids))
    existing = {p.part: p for p in DownloadPackage.objects.select_for_update().filter(day=day)}
    for no, pkg in existing.items():
        if no not in wanted:
            if pkg.file:
                pkg.file.delete(save=False)
            pkg.delete()
    result = []
    for no, (ids, sig) in wanted.items():
        pkg = existing.get(no)
        if pkg and pkg.signature == sig and pkg.status in (DownloadPackage.Status.READY, DownloadPackage.Status.REQUESTED, DownloadPackage.Status.BUILDING):
            result.append(pkg)
            continue
        if pkg is None:
            pkg = DownloadPackage(day=day, part=no)
        elif pkg.file:
            pkg.file.delete(save=False)
        pkg.item_ids, pkg.signature, pkg.status, pkg.error, pkg.size = ids, sig, DownloadPackage.Status.REQUESTED, "", 0
        pkg.save()
        result.append(pkg)
    return result


def mark_packages_stale(day):
    DownloadPackage.objects.filter(day=day).exclude(status=DownloadPackage.Status.STALE).update(status=DownloadPackage.Status.STALE)


def package_is_current(pkg):
    """TK23: a package may only be served if every item in it is still visible."""
    if pkg.status != DownloadPackage.Status.READY:
        return False
    count = visible_items().filter(pk__in=pkg.item_ids).count()
    return count == len(pkg.item_ids)


def build_package(pkg):
    pkg.status = DownloadPackage.Status.BUILDING
    pkg.save(update_fields=["status"])
    items = {str(i.pk): i for i in visible_items().filter(pk__in=pkg.item_ids)}
    if len(items) != len(pkg.item_ids):
        pkg.status = DownloadPackage.Status.STALE
        pkg.save(update_fields=["status"])
        return pkg
    buf_path = None
    try:
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
            buf_path = tmp.name
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
                for n, pk in enumerate(pkg.item_ids, start=1):
                    item = items[pk]
                    stamp = item.captured_at.astimezone(VIENNA).strftime("%Y%m%d_%H%M%S_") if item.captured_at else ""
                    with item.file.open("rb") as fh:
                        zf.writestr(f"{n:04d}_{stamp}{item.pk.hex[:8]}{item.extension}", fh.read())
        with open(buf_path, "rb") as fh:
            if pkg.file:
                pkg.file.delete(save=False)
            pkg.file.save(f"{pkg.day}-{pkg.part}-{pkg.signature[:12]}.zip", File(fh), save=False)
        pkg.size = pkg.file.size
        pkg.status = DownloadPackage.Status.READY
        pkg.built_at = timezone.now()
        pkg.error = ""
    except Exception as exc:  # noqa: BLE001 - shown to admins/guests as a failed package
        pkg.status = DownloadPackage.Status.FAILED
        pkg.error = str(exc)[:255]
    finally:
        if buf_path and os.path.exists(buf_path):
            os.unlink(buf_path)
    pkg.save()
    return pkg


def build_pending_packages(limit=3):
    built = 0
    for pkg in DownloadPackage.objects.filter(status=DownloadPackage.Status.REQUESTED)[:limit]:
        build_package(pkg)
        built += 1
    return built
