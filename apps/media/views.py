import re
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import services
from .models import DownloadPackage, EventDay, GallerySettings, MediaItem, UploadBatch

PER_PAGE = 48
SESSION_BATCH = "media_upload_batch"


def gallery_access_required(view):
    """F06/F09/TK23: checked on every request – also for direct file links issued earlier."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not services.can_view_gallery(request.user):
            if request.user.is_authenticated and request.user.has_event_access:
                return render(request, "media/closed.html", status=403)
            return redirect("accounts:status")
        return view(request, *args, **kwargs)

    return wrapper


@gallery_access_required
def gallery(request):
    day = request.GET.get("tag", "")
    qs = services.visible_items()
    if day in EventDay.values:
        qs = qs.filter(event_day=day)
    page = Paginator(qs, PER_PAGE).get_page(request.GET.get("seite"))
    gs = GallerySettings.get()
    note = gs.hashtag_note_en if get_language() == "en" and gs.hashtag_note_en else gs.hashtag_note_de
    return render(
        request,
        "media/gallery.html",
        {
            "page": page,
            "day": day,
            "days": EventDay.choices,
            "settings": gs,
            "hashtag_note": note,
            "can_upload": services.can_upload(request.user),
        },
    )


@gallery_access_required
def item_detail(request, pk):
    item = get_object_or_404(MediaItem, pk=pk)
    if not services.can_view_item(request.user, item):
        raise Http404
    return render(
        request,
        "media/item.html",
        {"item": item, "days": EventDay.choices, "is_owner": item.uploader_id == request.user.pk},
    )


RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _ranged_file(request, field, content_type):
    """Serve a protected file; supports HTTP Range so iPhone/Safari can play videos."""
    try:
        fh = field.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404 from None
    size = field.size
    match = RANGE_RE.match(request.headers.get("Range", ""))
    if match and (match.group(1) or match.group(2)):
        start_s, end_s = match.groups()
        if start_s:
            start = int(start_s)
            end = min(int(end_s), size - 1) if end_s else size - 1
        else:
            start = max(size - int(end_s), 0)
            end = size - 1
        if start > end or start >= size:
            fh.close()
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        fh.seek(start)
        length = end - start + 1

        def chunks(remaining=length):
            try:
                while remaining > 0:
                    data = fh.read(min(65536, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data
            finally:
                fh.close()

        resp = StreamingHttpResponse(chunks(), status=206, content_type=content_type)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
        resp["Content-Length"] = str(length)
    else:
        resp = FileResponse(fh, content_type=content_type)
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@gallery_access_required
def item_file(request, pk, variant):
    item = get_object_or_404(MediaItem, pk=pk)
    if not services.can_view_item(request.user, item) or item.status == MediaItem.Status.DELETED:
        raise Http404
    if variant == "vorschau":
        if not item.thumbnail:
            raise Http404
        return _ranged_file(request, item.thumbnail, "image/jpeg")
    if variant == "anzeige":
        field = item.display if item.display else item.file
        return _ranged_file(request, field, "image/jpeg" if item.display else item.content_type)
    if variant == "original":
        resp = _ranged_file(request, item.file, item.content_type)
        if request.GET.get("download"):
            resp["Content-Disposition"] = f'attachment; filename="{item.pk.hex[:12]}{item.extension}"'
        return resp
    raise Http404


@gallery_access_required
def upload(request):
    if not services.can_upload(request.user):
        messages.error(request, _("Uploads sind derzeit nicht möglich."))
        return redirect("media:gallery")
    batch = None
    batch_id = request.session.get(SESSION_BATCH)
    if batch_id:
        batch = UploadBatch.objects.filter(pk=batch_id, user=request.user).first()
    if request.method == "POST" and "confirm" in request.POST:
        if request.POST.get("confirm") == "on":
            batch = services.create_batch(request.user)
            request.session[SESSION_BATCH] = batch.pk
        else:
            messages.error(request, _("Bitte bestätige zuerst, dass du die Dateien bereitstellen darfst."))
        return redirect("media:upload")
    return render(
        request,
        "media/upload.html",
        {
            "batch": batch,
            "days": EventDay.choices,
            "confirmation": services.UPLOAD_CONFIRMATION_DE,
            "max_photo_mb": services.MAX_PHOTO // services.MB,
            "max_video_mb": services.MAX_VIDEO // services.MB,
        },
    )


@require_POST
@gallery_access_required
def upload_file(request):
    """One request per file so every file has its own progress and error (F03/F10)."""
    if not services.can_upload(request.user):
        return JsonResponse({"ok": False, "error": _("Uploads sind derzeit nicht möglich.")}, status=403)
    batch = UploadBatch.objects.filter(pk=request.session.get(SESSION_BATCH), user=request.user).first()
    upload_obj = request.FILES.get("file")
    if upload_obj is None:
        return JsonResponse({"ok": False, "error": _("Keine Datei empfangen.")}, status=400)
    try:
        item, created = services.ingest(request.user, batch, upload_obj, request.POST.get("event_day", ""))
    except services.UploadError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, "id": str(item.pk), "duplicate": not created, "event_day": item.get_event_day_display()})


@require_POST
@gallery_access_required
def change_day(request, pk):
    item = get_object_or_404(MediaItem, pk=pk)
    if not (item.uploader_id == request.user.pk or services.is_media_admin(request.user)):
        raise Http404
    day = request.POST.get("event_day")
    if day in EventDay.values and day != item.event_day:
        old = item.event_day
        item.event_day = day
        item.save(update_fields=["event_day"])
        services.mark_packages_stale(old)
        services.mark_packages_stale(day)
        messages.success(request, _("Eventtag geändert."))
    return redirect("media:item", pk=pk)


@gallery_access_required
def report(request, pk):
    item = get_object_or_404(MediaItem, pk=pk)
    if not services.can_view_item(request.user, item):
        raise Http404
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, _("Bitte einen Grund angeben."))
        else:
            services.report_item(request.user, item, reason)
            messages.success(request, _("Danke. Deine Meldung wurde an Lena & Sven weitergegeben."))
            return redirect("media:gallery")
    return render(request, "media/report.html", {"item": item})


@gallery_access_required
def downloads(request):
    if request.method == "POST":
        day = request.POST.get("day")
        if day in EventDay.values:
            services.request_packages(day)
            messages.success(request, _("Die Pakete werden vorbereitet. Das kann einige Minuten dauern."))
        return redirect("media:downloads")
    rows = []
    for day, label in EventDay.choices:
        count = services.visible_items().filter(event_day=day).count()
        if not count:
            continue
        pkgs = list(DownloadPackage.objects.filter(day=day))
        for p in pkgs:
            if p.status == DownloadPackage.Status.READY and not services.package_is_current(p):
                p.status = DownloadPackage.Status.STALE
                p.save(update_fields=["status"])
        rows.append({"day": day, "label": label, "count": count, "packages": pkgs})
    return render(request, "media/downloads.html", {"rows": rows})


@gallery_access_required
def package_file(request, pk):
    pkg = get_object_or_404(DownloadPackage, pk=pk)
    if not services.package_is_current(pkg):
        messages.error(request, _("Dieses Paket ist nicht mehr aktuell. Bitte neu anfordern."))
        return redirect("media:downloads")
    resp = _ranged_file(request, pkg.file, "application/zip")
    resp["Content-Disposition"] = f'attachment; filename="Lena-Sven-{pkg.day}-Teil{pkg.part}.zip"'
    return resp
