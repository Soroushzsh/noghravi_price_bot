from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from website.etf_report import TEHRAN, Quote, parse_nav, read_quote, render_report
from website.management.commands.broadcast_etf import Command
from website.models import ChannelPost


NOW = datetime(2026, 12, 9, 15, 0, tzinfo=TEHRAN)


def detail(when, state="A"):
    return {"closingPriceInfo": {"instrumentState": {"cEtaval": state}, "dEven": int(when.strftime("%Y%m%d")), "hEven": int(when.strftime("%H%M%S")), "pDrCotVal": 1000, "priceYesterday": 990, "qTotTran5J": 100}}


def test_quote_requires_recent_open_market_and_valid_volume():
    row = {"lva": "نقران", "blDs": [{"n": 1, "pmd": 999, "qmd": 10, "pmo": 1001, "qmo": 5}]}
    quote = read_quote(row, detail(NOW - timedelta(minutes=2)), NOW)
    assert quote.bid == Decimal("999") and quote.ask == Decimal("1001")
    assert read_quote(row, detail(NOW - timedelta(minutes=11)), NOW) is None
    assert read_quote(row, detail(NOW, "S"), NOW) is None


def test_nav_uses_only_today_and_matches_whole_symbols():
    html = "<table><tbody><tr><th>صندوق نقرابی فیروزه</th><td>۱۰۰</td><td>۱٪</td><td>۱٬۰۰۰ امروز</td></tr><tr><th>صندوق نقرا زاگرس</th><td>۱۰۰</td><td>۱٪</td><td>۸۰۰ دیروز</td></tr></tbody></table>"
    assert parse_nav(html) == {"نقرابی": Decimal("10000")}


def test_report_compares_premiums_not_absolute_prices():
    quotes = [Quote("نقران", Decimal(110), Decimal(100), 200, NOW), Quote("سیلور", Decimal(190), Decimal(200), 100, NOW), Quote("سیمین", Decimal(100), Decimal(100), 10, NOW)]
    report = render_report(quotes, NOW, {"نقران": Decimal(100), "سیلور": Decimal(200)})
    assert "15.00" in report
    assert "سیگنال معاملاتی قابل اتکا صادر نشد" in report
    with pytest.raises(ValueError):
        render_report(quotes[:2], NOW)


@pytest.mark.django_db
def test_publisher_deduplicates_an_hour(monkeypatch, settings):
    monkeypatch.setenv("ETF_REPORT_ENABLED", "true")
    monkeypatch.setattr("website.management.commands.broadcast_etf.timezone.now", lambda: NOW)
    monkeypatch.setattr("website.etf_report.fetch_quotes", lambda now: [Quote(s, Decimal(100), Decimal(100), 10, NOW) for s in ("نقران", "سیلور", "سیمین")])
    monkeypatch.setattr("website.etf_report.fetch_nav", lambda: {})
    sent = []
    monkeypatch.setattr("website.channel.send_text", lambda chat_id, text: sent.append(text) or {"message_id": 42})
    settings.BALE_BOT_TOKEN, settings.BALE_CHANNEL_ID = "test", "test"
    Command().scan()
    Command().scan()
    assert len(sent) == 1
    assert ChannelPost.objects.get(kind="etf").status == "sent"


@pytest.mark.django_db
def test_uncertain_send_does_not_retry(monkeypatch, settings):
    monkeypatch.setenv("ETF_REPORT_ENABLED", "true")
    monkeypatch.setattr("website.management.commands.broadcast_etf.timezone.now", lambda: NOW)
    monkeypatch.setattr("website.etf_report.fetch_quotes", lambda now: [Quote(s, Decimal(100), Decimal(100), 10, NOW) for s in ("نقران", "سیلور", "سیمین")])
    monkeypatch.setattr("website.etf_report.fetch_nav", lambda: {})
    calls = []
    def fail(chat_id, text):
        calls.append(text)
        raise TimeoutError()
    monkeypatch.setattr("website.channel.send_text", fail)
    settings.BALE_BOT_TOKEN, settings.BALE_CHANNEL_ID = "test", "test"
    with pytest.raises(TimeoutError):
        Command().scan()
    Command().scan()
    assert len(calls) == 1
    assert ChannelPost.objects.get(kind="etf").status == "failed"
