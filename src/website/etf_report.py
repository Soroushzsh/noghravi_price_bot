"""Silver ETF market snapshots. Unverifiable data must not produce signals."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo("Asia/Tehran")
SYMBOLS = ("نقرسا", "نقرابی", "نقرا", "نقرین", "ماه", "آرژان", "سیمین", "سیان", "سیلور", "سیلوا", "پلاتا", "نقراط", "نقراتی", "نقران", "نقرآمد", "نقرفام", "یاس", "سیگلو")
SOURCE = "https://cdn.tsetmc.com/api/ClosingPrice/"
NAV_URL = "https://bourseeye.com/funds/silver"


def normalize(value):
    return str(value).strip().replace("ي", "ی").replace("ك", "ک").replace("‌", "")


def get_json(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(request, timeout=15) as response:
        return json.load(response, parse_float=Decimal)


def market_watch():
    params = {"market": 0, "withBestLimits": "true", "hEven": 0, "RefID": 0}
    params.update({f"paperTypes[{i}]": i + 1 for i in range(9)})
    data = get_json(SOURCE + "GetMarketWatch?" + urlencode(params)).get("marketwatch")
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
    bid: Decimal | None = None
    ask: Decimal | None = None

    @property
    def change(self):
        return (self.last / self.previous - 1) * 100


def positive(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() and n > 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def read_quote(row, detail, now):
    info = detail.get("closingPriceInfo") or {}
    state = info.get("instrumentState") or {}
    if str(state.get("cEtaval", "")).strip() != "A":
        return None
    last, previous = positive(info.get("pDrCotVal")), positive(info.get("priceYesterday"))
    try:
        timestamp = datetime.strptime(f"{int(info['dEven']):08d}{int(info['hEven']):06d}", "%Y%m%d%H%M%S").replace(tzinfo=TEHRAN)
        volume = int(info["qTotTran5J"])
    except (KeyError, ValueError, TypeError):
        return None
    if not last or not previous or volume <= 0 or not timedelta(0) <= now - timestamp <= timedelta(minutes=10):
        return None
    levels = [x for x in row.get("blDs", []) if x.get("n") == 1]
    book = levels[0] if len(levels) == 1 else {}
    return Quote(normalize(row["lva"]), last, previous, volume, timestamp,
                 positive(book.get("pmd")) if positive(book.get("qmd")) else None,
                 positive(book.get("pmo")) if positive(book.get("qmo")) else None)


def fetch_quotes(now):
    quotes = []
    for row in market_watch():
        try:
            code = str(row["insCode"])
            if not code.isdigit():
                continue
            detail = get_json(SOURCE + "GetClosingPriceInfo/" + code)
            quote = read_quote(row, detail, datetime.now(TEHRAN))
            if quote:
                quotes.append(quote)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return quotes


class NavTable(HTMLParser):
    """Read the first fund table; fail closed if its structure changes."""
    def __init__(self):
        super().__init__()
        self.in_body = False
        self.finished = False
        self.in_cell = False
        self.row = None
        self.cell = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tbody" and not self.finished:
            self.in_body = True
        elif self.in_body and tag == "tr":
            self.row = []
        elif self.in_body and self.row is not None and tag in ("td", "th"):
            self.in_cell = True
            self.cell = []

    def handle_data(self, data):
        if self.in_cell:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.in_body and tag in ("td", "th") and self.in_cell:
            self.row.append(" ".join(self.cell))
            self.in_cell = False
        elif self.in_body and tag == "tr" and self.row:
            self.rows.append(self.row)
            self.row = None
        elif tag == "tbody" and self.in_body:
            self.in_body = False
            self.finished = True


def parse_nav(html):
    parser = NavTable()
    parser.feed(html)
    result = {}
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    for row in parser.rows:
        if len(row) < 4 or "امروز" not in row[3]:
            continue
        # Match complete words; e.g. نقرا must not match نقرابی.
        words = normalize(row[0]).split()
        matches = [symbol for symbol in SYMBOLS if symbol in words]
        if len(matches) != 1:
            continue
        value = row[3].translate(digits).replace("٬", "").split()[0]
        nav_toman = positive(value)
        if nav_toman:
            result[matches[0]] = nav_toman * 10  # page values are in toman
    return result


def fetch_nav():
    request = Request(NAV_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=15) as response:
        return parse_nav(response.read(2_000_000).decode("utf-8"))


def render_report(quotes, now, navs=None):
    if len(quotes) < 3:
        raise ValueError("Fewer than three fresh, open silver funds")
    lines = ["📊 گزارش صندوق‌های نقره", now.astimezone(TEHRAN).strftime("%Y/%m/%d | %H:%M تهران"), "", "نماد | آخرین معامله (ریال) | تغییر"]
    for quote in sorted(quotes, key=lambda x: x.volume, reverse=True):
        lines.append(f"{quote.symbol} | {quote.last:,.0f} | {quote.change:+.2f}٪")
    navs = navs or {}
    comparable = [(q, (q.last / navs[q.symbol] - 1) * 100) for q in quotes if q.symbol in navs]
    lines.append("")
    if len(comparable) >= 2:
        low = min(comparable, key=lambda x: x[1])
        high = max(comparable, key=lambda x: x[1])
        spread = high[1] - low[1]
        lines += [f"🔎 اختلاف تقریبی حباب: {low[0].symbol} {low[1]:+.2f}٪ تا {high[0].symbol} {high[1]:+.2f}٪؛ فاصله {spread:.2f} واحد درصد.",
                  "این مقایسه فقط برای بررسی است؛ NAV روزانه و گرد شده است و معامله بدون ریسک یا سود تضمین‌شده نیست."]
    else:
        lines.append("🔎 داده کافی NAV روز برای مقایسه صندوق‌ها در دسترس نیست.")
    lines += ["کارمزد، عمق سفارش و امکان پوشش بررسی نشده؛ سیگنال معاملاتی قابل اتکا صادر نشد.",
              "قیمت واحدها به‌تنهایی معیار آربیتراژ نیست. آخرین معامله هر نماد حداکثر ۱۰ دقیقه پیش ثبت شده است.",
              "منابع: tsetmc.com و bourseeye.com/funds/silver | صرفاً اطلاع‌رسانی"]
    return "\n".join(lines)
