from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings

VIENNA = ZoneInfo("Europe/Vienna")


def event_start():
    """H04: countdown target, always Europe/Vienna regardless of the guest's location."""
    return datetime.fromisoformat(settings.EVENT_START).replace(tzinfo=VIENNA)


def event_meta(request):
    return {
        "EVENT_START_ISO": event_start().isoformat(),
        "EVENT_TITLE": "Lena & Sven – 100. Geburtstag",
    }
