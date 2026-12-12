from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from datetime import timedelta

from website import channel
from website.models import BroadcastState, ChannelPost, Prediction, Report
from silver_bot.quiet_hours import sending_allowed

MODELS = (("report", Report), ("prediction", Prediction))


class Command(BaseCommand):
    help = "Post newly published reports and predictions to the Bale channel."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Scan once and exit (default).")
        parser.add_argument("--loop", action="store_true", help="Keep scanning.")
        parser.add_argument("--interval", type=int, default=60, help="Seconds between scans in loop mode.")
        parser.add_argument("--dry-run", action="store_true", help="Print captions and render cards without sending or writing state.")

    def handle(self, *args, **options):
        if options["loop"]:
            import time

            while True:
                self.scan(options["dry_run"])
                time.sleep(max(5, options["interval"]))
        else:
            self.scan(options["dry_run"])

    def _watermark(self):
        state = BroadcastState.objects.filter(pk=1).first()
        if state:
            return state.started_at
        latest = None
        for _, model in MODELS:
            value = model.objects.filter(status="published", published_at__isnull=False).order_by("-published_at").values_list("published_at", flat=True).first()
            if value and (latest is None or value > latest):
                latest = value
        return latest or timezone.now()

    def _candidates(self, watermark):
        items = []
        for kind, model in MODELS:
            for obj in model.objects.filter(status="published", published_at__gt=watermark).order_by("published_at"):
                items.append((kind, obj))
        items.sort(key=lambda item: item[1].published_at or timezone.now())
        return items

    def _initialize(self):
        with transaction.atomic():
            state, created = BroadcastState.objects.get_or_create(pk=1, defaults={"started_at": self._watermark()})
            if not created:
                return state
            skipped = 0
            for kind, model in MODELS:
                for obj in model.objects.filter(status="published"):
                    _, made = ChannelPost.objects.get_or_create(
                        kind=kind,
                        object_id=obj.pk,
                        defaults={"status": "skipped", "error": "historical: published before broadcaster was enabled"},
                    )
                    skipped += int(made)
            self.stdout.write(f"watermark initialized at {state.started_at.isoformat()}; {skipped} historical items skipped")
            return state

    def scan(self, dry_run=False):
        if dry_run:
            watermark = self._watermark()
            candidates = self._candidates(watermark)
            self.stdout.write(f"dry run: watermark {watermark.isoformat()}, {len(candidates)} candidate(s)")
            for kind, obj in candidates:
                self.stdout.write(f"--- {kind} {obj.pk} ---")
                self.stdout.write(channel.caption(kind, obj))
                path = channel.render_card(kind, obj)
                self.stdout.write(f"card: {path}")
            return

        state = self._initialize()
        candidates = self._candidates(state.started_at)
        for kind, obj in candidates:
            self._publish(kind, obj)
        state.last_scan_at = timezone.now()
        state.save(update_fields=["last_scan_at"])

    def _publish(self, kind, obj):
        if not sending_allowed():
            return
        now = timezone.now()
        post, _ = ChannelPost.objects.get_or_create(kind=kind, object_id=obj.pk)
        if post.status in ("sent", "skipped"):
            return
        if post.status == "sending" and post.sending_at and now - post.sending_at < timedelta(minutes=10):
            return
        if post.attempts >= 5:
            return
        fields = (obj.title, obj.summary, obj.content_markdown) if kind == "report" else (obj.summary, obj.horizon)
        if any("\ufffd" in field or (field.count("?") >= 3 and field.count("?") > len(field) / 2) for field in fields):
            self.stderr.write(f"{kind} {obj.pk}: source text appears corrupted; waiting for a correction")
            return
        post.status = "sending"
        post.sending_at = now
        post.attempts += 1
        post.save(update_fields=["status", "sending_at", "attempts"])
        text = channel.caption(kind, obj)
        try:
            path = channel.render_card(kind, obj)
            try:
                message = channel.send_photo(settings.BALE_CHANNEL_ID, path, text)
            except Exception as photo_error:
                self.stderr.write(f"{kind} {obj.pk}: photo failed ({photo_error}); sending text")
                message = channel.send_text(settings.BALE_CHANNEL_ID, text)
            post.status = "sent"
            post.bale_message_id = message.get("message_id")
            post.sent_at = timezone.now()
            post.error = ""
            self.stdout.write(f"sent {kind} {obj.pk}")
        except Exception as exc:
            post.status = "failed"
            post.error = str(exc)[:500]
            self.stderr.write(f"failed {kind} {obj.pk}: {exc}")
        post.save(update_fields=["status", "bale_message_id", "sent_at", "error"])
