"""Exchangeable channel adapters (TK25). Credentials only from protected configuration (env)."""

import json
import urllib.error
import urllib.request
import uuid

from django.conf import settings
from django.core.mail import EmailMessage


class TransientError(Exception):
    """Temporary problem (network, rate limit) – retry later."""


class PermanentError(Exception):
    """Proven delivery failure – may switch to the other channel once (K07)."""


class EmailAdapter:
    channel = "email"

    def available(self):
        return True

    def send(self, delivery):
        msg_id = f"<{uuid.uuid4().hex}@{settings.SITE_URL.split('//')[-1].split('/')[0] or 'localhost'}>"
        headers = {"Message-ID": msg_id, "X-Mailin-custom": f"delivery:{delivery.pk}"}
        reply_to = [settings.EVENT_REPLY_TO] if settings.EVENT_REPLY_TO else None
        email = EmailMessage(delivery.subject, delivery.body, settings.DEFAULT_FROM_EMAIL, [delivery.address], headers=headers, reply_to=reply_to)
        try:
            email.send(fail_silently=False)
        except (ConnectionError, TimeoutError, OSError) as exc:
            raise TransientError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - SMTP rejects recipient etc.
            raise PermanentError(str(exc)) from exc
        return msg_id.strip("<>")


class WhatsAppAdapter:
    """WhatsApp Cloud API (Meta). Messages outside the 24h window need an approved template (TK27)."""

    channel = "whatsapp"

    def available(self):
        return settings.WHATSAPP_ENABLED

    def template_for(self, language):
        return settings.WHATSAPP_TEMPLATE_EN if language == "en" and settings.WHATSAPP_TEMPLATE_EN else settings.WHATSAPP_TEMPLATE_DE

    def send(self, delivery):
        if not self.available():
            raise PermanentError("WhatsApp ist nicht eingerichtet.")
        template = self.template_for(delivery.language)
        if not template:
            raise PermanentError("Keine freigegebene WhatsApp-Vorlage hinterlegt.")
        text = (f"{delivery.subject}\n\n" if delivery.subject else "") + delivery.body
        payload = {
            "messaging_product": "whatsapp",
            "to": delivery.address.lstrip("+"),
            "type": "template",
            "template": {
                "name": template,
                "language": {"code": "en" if delivery.language == "en" and settings.WHATSAPP_TEMPLATE_EN else "de"},
                # Template variables must not contain newlines/tabs or more than 4 consecutive spaces.
                "components": [{"type": "body", "parameters": [{"type": "text", "text": " · ".join(p.strip() for p in text.splitlines() if p.strip())[:1000]}]}],
            },
        }
        url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:200]
            if exc.code == 429 or exc.code >= 500:
                raise TransientError(f"HTTP {exc.code}: {body}") from exc
            raise PermanentError(f"HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TransientError(str(exc)) from exc
        try:
            return data["messages"][0]["id"]
        except (KeyError, IndexError):
            raise PermanentError("Unerwartete Antwort von WhatsApp.") from None


ADAPTERS = {"email": EmailAdapter(), "whatsapp": WhatsAppAdapter()}


def adapter(channel):
    return ADAPTERS[channel]
