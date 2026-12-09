"""TSETMC silver-fund snapshots and indicative relative-value alerts."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo("Asia/Tehran")
SYMBOLS = ("نقرسا", "نقرابی", "نقرا", "نقرین", "ماه", "آرژان", "سیمین", "سیان", "سیلور", "سیلوا", "پلاتا", "نقراط", "نقراتی", "نقران", "نقرآمد", "نقرفام", "یاس", "سیگلو")
API = "https://cdn.tsetmc.com/api/"
MAX_AGE = timedelta(minutes=10)
MIN_GROSS_GAP = Decimal("1.0")  # percentage points; a watchlist threshold, not expected profit


def normalize(value):
    return str(value).strip().replace("ي", "ی").replace("ك", "ک").replace("‌", "")


def get_json(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(request, timeout=15) as response:
        return json.load(response, parse_float=Decimal)


def market_watch():
    params = {"market": 0, "withBestLimits": "false", "hEven": 0, "RefID": 0}
    params.update({f"paperTypes[{i}]": i + 1 for i in range(9)})
    data = get_json(API + "ClosingPrice/GetMarketWatch?" + urlencode(params)).get("marketwatch")
    if not isinstance(data, list):
        raise ValueError("Invalid market watch response")
    return [x for x in data if normalize(x.get("lva", "")) in SYMBOLS]


@dataclass(frozen=True)
class Quote:
    symbol: str
    last: Decimal
    previous: Decimal
    volume: int
    timestamp: datetime
    code: str = ""
    nav: Decimal | None = None
    nav_time: datetime | None = None
    bid: Decimal | None = None
    bid_size: int = 0
    ask: Decimal | None = None
    ask_size: int = 0
    book_received: datetime | None = None

    @property
    def change(self):
        return (self.last / self.previous - 1) * 100


def positive(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() and n > 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def timestamp(date, time):
    try:
        return datetime.strptime(f"{int(date):08d}{int(time):06d}", "%Y%m%d%H%M%S").replace(tzinfo=TEHRAN)
    except (ValueError, TypeError, OverflowError):
        return None


def is_fresh(at, now):
    return at is not None and timedelta(0) <= now - at <= MAX_AGE


def read_quote(row, detail, now):
    info = detail.get("closingPriceInfo") or {}
    state = info.get("instrumentState") or {}
    if str(state.get("cEtaval", "")).strip() != "A":
        return None
    last, previous = positive(info.get("pDrCotVal")), positive(info.get("priceYesterday"))
    at = timestamp(info.get("dEven"), info.get("hEven"))
    try:
        volume = int(info["qTotTran5J"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    if not last or not previous or volume <= 0 or not is_fresh(at, now):
        return None
    return Quote(normalize(row["lva"]), last, previous, volume, at, str(row.get("insCode", "")))


def enrich_quote(quote, nav_data, book_data, received):
    """NAV carries an exchange timestamp; order book only has a retrieval time."""
    nav = nav_data.get("etf") or {}
    at = timestamp(nav.get("deven"), nav.get("hEven"))
    nav_value = positive(nav.get("pRedTran"))
    if str(nav.get("insCode", "")) != quote.code or not is_fresh(at, received):
        nav_value = None
    levels = book_data.get("bestLimits") or []
    levels = [x for x in levels if x.get("number") == 1]
    book = levels[0] if len(levels) == 1 else {}
    bid, ask = positive(book.get("pMeDem")), positive(book.get("pMeOf"))
    try:
        bid_size = int(book.get("qTitMeDem", 0))
        ask_size = int(book.get("qTitMeOf", 0))
    except (ValueError, TypeError, OverflowError):
        bid_size = ask_size = 0
    if not bid or not ask or bid > ask or bid_size <= 0 or ask_size <= 0:
        bid = ask = None
        bid_size = ask_size = 0
    return Quote(quote.symbol, quote.last, quote.previous, quote.volume, quote.timestamp, quote.code,
                 nav_value, at if nav_value else None, bid, bid_size, ask, ask_size, received if bid else None)


def fetch_quotes(now):
    quotes = []
    for row in market_watch():
        try:
            code = str(row["insCode"])
            if not code.isdigit():
                continue
            detail = get_json(API + "ClosingPrice/GetClosingPriceInfo/" + code)
            quote = read_quote(row, detail, datetime.now(TEHRAN))
            if not quote:
                continue
            try:
                nav = get_json(API + "Fund/GetETFByInsCode/" + code)
                book = get_json(API + "BestLimits/" + code)
                quote = enrich_quote(quote, nav, book, datetime.now(TEHRAN))
            except (OSError, ValueError, KeyError, TypeError):
                pass
            quotes.append(quote)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return quotes


def opportunity(quotes, now):
    eligible = [q for q in quotes if q.nav and q.bid and q.ask and q.bid_size and q.ask_size
                and is_fresh(q.timestamp, now) and is_fresh(q.nav_time, now)
                and is_fresh(q.book_received, now)]
    candidates = [(high.bid / high.nav * 100 - low.ask / low.nav * 100, low, high)
                  for low in eligible for high in eligible if low.symbol != high.symbol]
    if not candidates:
        return None
    gap, low, high = max(candidates, key=lambda x: x[0])
    return (gap, low, high) if gap >= MIN_GROSS_GAP else None


def fa(value):
    return str(value).translate(str.maketrans("0123456789,.", "۰۱۲۳۴۵۶۷۸۹٬٫"))


def render_report(quotes, now):
    if len(quotes) < 3:
        raise ValueError("Fewer than three fresh, open silver funds")
    lines = ["🥈 نبض صندوق‌های نقره", f"🕒 {fa(now.astimezone(TEHRAN).strftime('%Y/%m/%d | %H:%M'))} تهران", "", "💰 آخرین معامله | تغییر روزانه (ریال)"]
    for q in sorted(quotes, key=lambda x: x.volume, reverse=True):
        lines.append(f"🔸 {q.symbol}: {fa(f'{q.last:,.0f}')} | {fa(f'{q.change:+.2f}')}٪")
    navs = [q for q in quotes if q.nav and is_fresh(q.nav_time, now)]
    if navs:
        lines += ["", "🔹 حباب نسبت به NAV ابطال"]
        for q in sorted(navs, key=lambda x: (x.last / x.nav - 1)):
            premium = (q.last / q.nav - 1) * 100
            lines.append(f"▫️ {q.symbol}: {fa(f'{premium:+.2f}')}٪")
        lines.append("NAV تازه حداکثر مربوط به ۱۰ دقیقه پیش است؛ حباب بر پایه آخرین معامله محاسبه شده است.")
    lines.append("")
    signal = opportunity(quotes, now)
    if signal:
        gap, low, high = signal
        lines += [f"🔎 هشدار اختلاف ارزش نسبی: {low.symbol} در برابر {high.symbol}",
                  f"🔸 {low.symbol}: عرضه {fa(f'{low.ask:,.0f}')} ریال ({fa(f'{low.ask_size:,}')} واحد) | NAV: {fa(f'{low.nav:,.0f}')} ریال، ساعت {fa(low.nav_time.strftime('%H:%M:%S'))}",
                  f"🔸 {high.symbol}: تقاضا {fa(f'{high.bid:,.0f}')} ریال ({fa(f'{high.bid_size:,}')} واحد) | NAV: {fa(f'{high.nav:,.0f}')} ریال، ساعت {fa(high.nav_time.strftime('%H:%M:%S'))}",
                  f"📏 اختلاف نسبت قیمت به NAV: {fa(f'{gap:.2f}')} واحد درصد پیش از هزینه‌ها.",
                  f"🕒 دریافت سفارش‌ها: {fa(low.book_received.strftime('%H:%M:%S'))} و {fa(high.book_received.strftime('%H:%M:%S'))}؛ زمان ثبت سفارش در داده مشخص نیست.",
                  f"تابلوها: https://www.tsetmc.com/instInfo/{low.code} | https://www.tsetmc.com/instInfo/{high.code}"]
    else:
        lines.append("🔎 اختلاف قابل بررسی با داده تازه و آستانه ۱ واحد درصد یافت نشد؛ نبود داده نیز ممکن است علت باشد.")
    lines += ["این هشدار آربیتراژ بدون ریسک یا سود تضمینی نیست: ترکیب دارایی‌ها، کارمزد، لغزش و امکان فروش/پوشش می‌تواند متفاوت باشد.",
              "برای جابه‌جایی، فروش صندوق دوم به داشتن واحد یا امکان فروش مجاز نیاز دارد. نرخ‌ها ممکن است تغییر کنند.",
              "منبع: tsetmc.com | صرفاً اطلاع‌رسانی"]
    return "\n".join(lines)
