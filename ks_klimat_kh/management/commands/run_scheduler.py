import logging
import signal
import threading
import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections

logger = logging.getLogger(__name__)

MINUTE = 60
HOUR = 60 * MINUTE
TICK_SECONDS = 30
RETRY_SECONDS = 15 * MINUTE
# command name -> seconds between successful runs
SCHEDULE = {
    "send_order_reminders": 15 * MINUTE,
    "update_exchange_rates": 6 * HOUR,
    "cleanup_personal_data": 24 * HOUR,
}


class Command(BaseCommand):
    help = "Run the periodic maintenance commands until SIGTERM or SIGINT."

    def handle(self, *args, **options):
        stop = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
        next_run = dict.fromkeys(SCHEDULE, 0.0)
        while not stop.is_set():
            self.run_due(next_run, time.monotonic())
            stop.wait(TICK_SECONDS)

    def run_due(self, next_run, now):
        for name, interval in SCHEDULE.items():
            if next_run[name] > now:
                continue
            close_old_connections()
            try:
                call_command(name, stdout=self.stdout, stderr=self.stderr)
            except Exception:
                # One failing task must not stop the others.
                logger.exception("Scheduled command %s failed", name)
                next_run[name] = now + min(RETRY_SECONDS, interval)
            else:
                next_run[name] = now + interval
