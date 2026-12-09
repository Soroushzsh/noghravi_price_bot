import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from website import channel, etf_report
from website.models import ChannelPost


class Command(BaseCommand):
    help = "Publish hourly silver ETF snapshots to Bale."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        while True:
            try:
                self.scan(options["dry_run"])
            except Exception as exc:
                self.stderr.write(f"ETF report unavailable: {type(exc).__name__}")
            if not options["loop"]:
                break
            time.sleep(60)

    def scan(self, dry_run=False):
        now = timezone.now().astimezone(etf_report.TEHRAN)
        if not dry_run and os.getenv("ETF_REPORT_ENABLED", "false").lower() != "true":
            return
        # Saturday through Wednesday, at each full hour, including closing.
        if not dry_run and (now.weekday() not in (5, 6, 0, 1, 2) or now.hour not in range(12, 19) or now.minute > 2):
            return
        quotes = etf_report.fetch_quotes(now)
        try:
            navs = etf_report.fetch_nav()
        except (OSError, ValueError):
            navs = {}
        text = etf_report.render_report(quotes, now, navs)
        if dry_run:
            self.stdout.write(text)
            return
        if not settings.BALE_BOT_TOKEN or not settings.BALE_CHANNEL_ID:
            raise ValueError("Bale channel is not configured")
        slot = int(now.strftime("%Y%m%d%H"))
        post, created = ChannelPost.objects.get_or_create(kind="etf", object_id=slot)
        if not created:
            return
        # Claim before sending. A crash or uncertain network result requires manual
        # inspection, not an automatic retry that could duplicate a public post.
        post.status = "sending"
        post.sending_at = timezone.now()
        post.attempts = 1
        post.save(update_fields=["status", "sending_at", "attempts"])
        try:
            message = channel.send_text(settings.BALE_CHANNEL_ID, text)
            if not isinstance(message, dict) or not message.get("message_id"):
                raise ValueError("Unconfirmed Bale delivery")
            post.status = "sent"
            post.bale_message_id = message["message_id"]
            post.sent_at = timezone.now()
            post.save(update_fields=["status", "bale_message_id", "sent_at"])
        except Exception:
            post.status = "failed"
            post.error = "Delivery unconfirmed; inspect channel before retrying."
            post.save(update_fields=["status", "error"])
            raise
