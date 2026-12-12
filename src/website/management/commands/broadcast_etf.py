import os
import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from website import etf_report
from website.models import Report


class Command(BaseCommand):
    help = "Publish hourly silver ETF snapshots to the website."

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
        published_at = timezone.now()
        report_time = published_at.astimezone(etf_report.TEHRAN)
        # A long collection must not turn old prices into a current report.
        quotes = [q for q in quotes if etf_report.is_fresh(q.timestamp, report_time)]
        text = etf_report.render_report(quotes, report_time)
        if dry_run:
            self.stdout.write(text)
            return
        slot = now.strftime("%Y%m%d-%H")
        title = f"نبض صندوق‌های نقره | {etf_report.fa(now.strftime('%Y/%m/%d %H:%M'))}"
        summary = "گزارش قیمت و حباب صندوق‌های نقره بر پایه داده‌های تازه بازار."
        report, created = Report.objects.get_or_create(
            slug=f"silver-etf-{slot}",
            defaults={"title": title, "summary": summary,
                      "content_markdown": text.replace("\n", "  \n"),
                      "category": "iran_market", "status": "published",
                      "published_at": published_at},
        )
        if created:
            self.stdout.write(f"Published ETF report: {report.slug}")
