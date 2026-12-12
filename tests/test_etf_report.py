from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from website.etf_report import TEHRAN, Quote, enrich_quote, opportunity, read_quote, render_report
from website.management.commands.broadcast_etf import Command
from website.models import BroadcastState, ChannelPost, Report


NOW = datetime(2026, 12, 9, 15, 0, tzinfo=TEHRAN)


def detail(when, state="A"):
    return {"closingPriceInfo": {"instrumentState": {"cEtaval": state}, "dEven": int(when.strftime("%Y%m%d")), "hEven": int(when.strftime("%H%M%S")), "pDrCotVal": 1000, "priceYesterday": 990, "qTotTran5J": 100}}


def test_quote_requires_recent_open_market_and_valid_volume():
    row = {"lva": "نقران", "blDs": [{"n": 1, "pmd": 999, "qmd": 10, "pmo": 1001, "qmo": 5}]}
    quote = read_quote(row, detail(NOW - timedelta(minutes=2)), NOW)
    assert quote.symbol == "نقران"
    assert read_quote(row, detail(NOW - timedelta(minutes=11)), NOW) is None
    assert read_quote(row, detail(NOW, "S"), NOW) is None


def enriched(symbol, code, nav, bid, ask, at=NOW):
    quote = Quote(symbol, Decimal(1000), Decimal(1000), 100, NOW, code)
    nav_data = {"etf": {"insCode": code, "deven": int(at.strftime("%Y%m%d")), "hEven": int(at.strftime("%H%M%S")), "pRedTran": nav}}
    book = {"bestLimits": [{"number": 1, "pMeDem": bid, "qTitMeDem": 100, "pMeOf": ask, "qTitMeOf": 200}]}
    return enrich_quote(quote, nav_data, book, NOW)


def test_nav_timestamp_and_order_book_guards():
    q = enriched("نقران", "1", 1000, 1000, 1001)
    assert q.nav == Decimal(1000) and q.ask == Decimal(1001)
    assert enriched("نقران", "1", 1000, 1000, 1001, NOW - timedelta(minutes=11)).nav is None
    assert enriched("نقران", "1", 1000, 1001, 1000).bid is None


def test_tehran_stocks_client_maps_fresh_quote_nav_and_book(monkeypatch):
    from types import SimpleNamespace
    from website import etf_report
    from tehran_stocks.types.price import Quote as StockQuote, OrderBook, OrderBookLevel
    from tehran_stocks.types.disclosure import ETFInfo
    now = datetime.now(TEHRAN)
    code = "123456789"
    raw = StockQuote(ins_code=code, date=now.date(), time=now.strftime("%H:%M:%S"),
                     last=1000, yesterday=990, volume=10, state="A")
    fund = ETFInfo(ins_code=code, date=now.date(), time=now.strftime("%H:%M:%S"), redemption_nav=1010)
    book = OrderBook(ins_code=code, levels=(OrderBookLevel(row=1, bid_price=999, bid_volume=10,
                                                          ask_price=1001, ask_volume=20),))
    class Client:
        def __init__(self, **kwargs):
            self.prices = SimpleNamespace(quote=lambda value: raw, order_book=lambda value: book)
            self.funds = SimpleNamespace(etf=lambda value: fund)
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def resolve(self, symbol): return code
    monkeypatch.setattr(etf_report.ts, "Client", Client)
    monkeypatch.setattr(etf_report, "SYMBOLS", ("نقران",))
    result = etf_report.fetch_quotes(now)
    assert len(result) == 1
    assert result[0].last == Decimal("1000")
    assert result[0].nav == Decimal("1010")
    assert result[0].bid == Decimal("999") and result[0].ask_size == 20


def test_tehran_stocks_http_forbidden_stops_collection(monkeypatch):
    from website import etf_report
    from tehran_stocks.exceptions import TSETMCError
    class Client:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def resolve(self, symbol): raise TSETMCError("Forbidden", status_code=403)
    monkeypatch.setattr(etf_report.ts, "Client", Client)
    with pytest.raises(TSETMCError) as error:
        etf_report.fetch_quotes(NOW)
    assert error.value.status_code == 403


def test_tehran_stocks_parses_tsetmc_responses(monkeypatch):
    import httpx2
    import tehran_stocks
    from website import etf_report
    now = datetime.now(TEHRAN)
    code = "123456789"
    def respond(request):
        path = request.url.path
        if "GetClosingPriceInfo" in path:
            data = detail(now)
        elif "GetETFByInsCode" in path:
            data = {"etf": {"insCode": code, "deven": int(now.strftime("%Y%m%d")),
                            "hEven": int(now.strftime("%H%M%S")), "pRedTran": 1010}}
        elif "BestLimits" in path:
            data = {"bestLimits": [{"number": 1, "pMeDem": 999, "qTitMeDem": 10,
                                    "pMeOf": 1001, "qTitMeOf": 20}]}
        else:
            raise AssertionError(f"Unexpected request: {path}")
        return httpx2.Response(200, json=data)
    client = tehran_stocks.Client(transport=httpx2.MockTransport(respond), max_retries=0)
    monkeypatch.setattr(client, "resolve", lambda symbol: code)
    monkeypatch.setattr(etf_report.ts, "Client", lambda **kwargs: client)
    monkeypatch.setattr(etf_report, "SYMBOLS", ("نقران",))
    result = etf_report.fetch_quotes(now)
    assert len(result) == 1
    assert result[0].last == Decimal("1000") and result[0].nav == Decimal("1010")
    assert result[0].ask == Decimal("1001") and result[0].bid_size == 10


def test_report_compares_premiums_not_absolute_prices():
    quotes = [enriched("نقران", "1", 1000, 1080, 1090), enriched("سیلور", "2", 2000, 1890, 1900), Quote("سیمین", Decimal(100), Decimal(100), 10, NOW)]
    report = render_report(quotes, NOW)
    assert "۱۳٫۰۰" in report
    assert "هشدار اختلاف ارزش نسبی" in report
    assert "زمان ثبت سفارش در داده مشخص نیست" in report
    assert opportunity(quotes, NOW + timedelta(minutes=11)) is None
    assert opportunity([enriched("نقران", "1", 1000, 999, 1000), enriched("سیلور", "2", 1000, 1000, 1001)], NOW) is None
    with pytest.raises(ValueError):
        render_report(quotes[:2], NOW)


@pytest.mark.django_db
def test_publisher_creates_one_website_report_and_uses_broadcaster(monkeypatch, settings, tmp_path):
    from website import channel
    from website.management.commands.broadcast_posts import Command as Broadcaster
    monkeypatch.setenv("ETF_REPORT_ENABLED", "true")
    monkeypatch.setattr("website.management.commands.broadcast_etf.timezone.now", lambda: NOW)
    monkeypatch.setattr("website.etf_report.fetch_quotes", lambda now: [Quote(s, Decimal(100), Decimal(100), 10, NOW) for s in ("نقران", "سیلور", "سیمین")])
    sent = []
    settings.BALE_CHANNEL_ID = "test"
    settings.BROADCAST_SHARE_DIR = str(tmp_path)
    settings.SITE_URL = "https://noghretime.ir"
    BroadcastState.objects.create(started_at=NOW - timedelta(hours=1))
    monkeypatch.setattr(channel, "send_photo", lambda chat_id, path, text: sent.append(text) or {"message_id": 42})
    Command().scan()
    Command().scan()
    report = Report.objects.get(slug="silver-etf-20261209-15")
    assert report.status == "published"
    assert "نقران" in report.content_markdown
    assert len(sent) == 0
    Broadcaster().scan()
    Broadcaster().scan()
    assert len(sent) == 1
    assert "/reports/silver-etf-20261209-15/" in sent[0]
    assert ChannelPost.objects.get(kind="report", object_id=report.id).status == "sent"


@pytest.mark.django_db
def test_stale_data_is_not_published(monkeypatch):
    monkeypatch.setenv("ETF_REPORT_ENABLED", "true")
    monkeypatch.setattr("website.management.commands.broadcast_etf.timezone.now", lambda: NOW)
    monkeypatch.setattr("website.etf_report.fetch_quotes", lambda now: [Quote(s, Decimal(100), Decimal(100), 10, NOW - timedelta(minutes=11)) for s in ("نقران", "سیلور", "سیمین")])
    with pytest.raises(ValueError):
        Command().scan()
    assert not Report.objects.exists()
