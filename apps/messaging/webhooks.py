"""Authenticated provider callbacks (TK28): Brevo (e-mail) and WhatsApp Cloud API."""

import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import inbound, services
from .models import Channel

log = logging.getLogger(__name__)

BREVO_FAILED = {"hard_bounce", "blocked", "invalid_email", "error", "spam"}


def _token_ok(token):
    return bool(settings.BREVO_WEBHOOK_TOKEN) and hmac.compare_digest(token, settings.BREVO_WEBHOOK_TOKEN)


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return None


@csrf_exempt
@require_http_methods(["POST"])
def brevo_events(request, token):
    if not _token_ok(token):
        return HttpResponseForbidden()
    data = _json(request)
    if data is None:
        return HttpResponse(status=400)
    events = data if isinstance(data, list) else [data]
    for ev in events:
        msg_id = (ev.get("message-id") or "").strip("<>")
        kind = ev.get("event", "")
        if kind == "delivered":
            services.apply_status(msg_id, "delivered")
        elif kind in BREVO_FAILED:
            services.apply_status(msg_id, "failed", f"E-Mail: {kind} {ev.get('reason', '')}".strip())
    return JsonResponse({"ok": True})


@csrf_exempt
@require_http_methods(["POST"])
def brevo_inbound(request, token):
    if not _token_ok(token):
        return HttpResponseForbidden()
    data = _json(request)
    if data is None:
        return HttpResponse(status=400)
    for item in data.get("items", []):
        sender = (item.get("From") or {}).get("Address", "")
        if not sender:
            continue
        inbound.receive(
            Channel.EMAIL,
            sender,
            item.get("MessageId") or item.get("Uuid", [""])[0],
            item.get("ExtractedMarkdownMessage") or item.get("RawTextBody") or "",
            subject=item.get("Subject", ""),
            reply_to_id=item.get("InReplyTo") or "",
        )
    return JsonResponse({"ok": True})


@csrf_exempt
@require_http_methods(["GET", "POST"])
def whatsapp(request):
    if request.method == "GET":
        if (
            settings.WHATSAPP_VERIFY_TOKEN
            and request.GET.get("hub.mode") == "subscribe"
            and hmac.compare_digest(request.GET.get("hub.verify_token", ""), settings.WHATSAPP_VERIFY_TOKEN)
        ):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponseForbidden()
    if not settings.WHATSAPP_APP_SECRET:
        return HttpResponseForbidden()
    expected = "sha256=" + hmac.new(settings.WHATSAPP_APP_SECRET.encode(), request.body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(request.headers.get("X-Hub-Signature-256", ""), expected):
        return HttpResponseForbidden()
    data = _json(request) or {}
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for st in value.get("statuses", []):
                errors = st.get("errors") or [{}]
                services.apply_status(st.get("id", ""), st.get("status", ""), f"WhatsApp: {errors[0].get('title', '')}")
            for m in value.get("messages", []):
                text = (m.get("text") or {}).get("body") or f"[{m.get('type', 'Nachricht')}]"
                inbound.receive(Channel.WHATSAPP, m.get("from", ""), m.get("id", ""), text, reply_to_id=(m.get("context") or {}).get("id", ""))
    return JsonResponse({"ok": True})
