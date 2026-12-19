"""Background jobs independent of any browser (R02/TK37): reminders, message queue, download packages."""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.media.services import build_pending_packages
from apps.messaging import reminders, services

log = logging.getLogger("scheduler")


class Command(BaseCommand):
    help = "Führt Hintergrundaufgaben aus (Erinnerungen, Nachrichtenversand, Downloadpakete)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Nur einen Durchlauf ausführen")
        parser.add_argument("--interval", type=int, default=60)

    def tick(self):
        result = reminders.run_all()
        sent = services.process_queue()
        packages = build_pending_packages()
        if any(result.values()) or sent or packages:
            self.stdout.write(f"Erinnerungen {result}, Zustellungen {sent}, Pakete {packages}")

    def handle(self, *args, **opts):
        while True:
            close_old_connections()
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep the scheduler alive, log the error (TK41)
                log.exception("Scheduler-Durchlauf fehlgeschlagen")
                if opts["once"]:
                    raise
            if opts["once"]:
                return
            time.sleep(opts["interval"])
