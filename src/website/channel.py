from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.utils import timezone

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path(settings.BASE_DIR) / "static" / "fonts" / "ttf"
LOGO_PATH = Path(settings.BASE_DIR) / "static" / "images" / "logo.png"

BRAND = "#71171c"
INK = "#2b2523"
MUTED = "#7a6f68"
PAPER = "#f6f3ee"
CARD_W, CARD_H = 1200, 630

_FA_DIGITS = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")


def _fa_number(value):
    number = Decimal(str(value))
    if number == number.to_integral_value():
        text = f"{int(number):,}"
    else:
        text = f"{number.normalize():f}"
    return text.replace(",", "٬").translate(_FA_DIGITS)


def _shape(text):
    return get_display(arabic_reshaper.reshape(str(text)))


def _font(bold, size):
    name = "Vazirmatn-Bold.ttf" if bold else "Vazirmatn-Regular.ttf"
    return ImageFont.truetype(str(FONT_DIR / name), size)


def _wrap(draw, text, font, max_width):
    lines, current = [], ""
    for word in str(text).split():
        trial = f"{current} {word}".strip()
        if draw.textlength(_shape(trial), font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _trim(text, limit):
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return f"{cut}…"


def report_url(report):
    return f"{settings.SITE_URL.rstrip('/')}/reports/{report.slug}/"


def prediction_url(prediction):
    return f"{settings.SITE_URL.rstrip('/')}/predictions/#prediction-{prediction.id}"


def report_caption(report):
    return "\n".join(
        [
            "📄 گزارش تازه نقره تایم",
            "",
            report.title,
            "",
            _trim(report.summary, 350),
            "",
            f"🔗 {report_url(report)}",
        ]
    )


def prediction_caption(prediction):
    lines = [
        "📈 چشم‌انداز تازه نقره تایم",
        "",
        _trim(prediction.summary, 350),
        "",
        f"جهت: {prediction.get_direction_display()} | احتمال: {_fa_number(prediction.confidence)}٪ | افق: {prediction.horizon}",
    ]
    if prediction.target_low and prediction.target_high:
        lines.append(f"بازه هدف: {_fa_number(prediction.target_low)} تا {_fa_number(prediction.target_high)} تومان")
    lines += ["", f"🔗 {prediction_url(prediction)}"]
    return "\n".join(lines)


def caption(kind, obj):
    return report_caption(obj) if kind == "report" else prediction_caption(obj)


def _base_card():
    image = Image.new("RGB", (CARD_W, CARD_H), PAPER)
    draw = ImageDraw.Draw(image)
    draw.rectangle([CARD_W - 18, 0, CARD_W, CARD_H], fill=BRAND)
    if LOGO_PATH.exists():
        logo = Image.open(LOGO_PATH).convert("RGBA")
        height = 74
        width = int(logo.width * height / logo.height)
        logo = logo.resize((width, height))
        image.paste(logo, (64, 52), logo)
    draw.text((CARD_W - 64, 596), _shape("noghretime.ir"), font=_font(False, 26), fill=MUTED, anchor="ra")
    draw.text((64, 596), _shape("نقره تایم"), font=_font(True, 26), fill=BRAND, anchor="la")
    return image, draw


def _tag(draw, text):
    font = _font(True, 26)
    width = draw.textlength(_shape(text), font=font)
    x1 = CARD_W - 64
    x0 = x1 - width - 40
    draw.rounded_rectangle([x0, 48, x1, 100], radius=26, fill=BRAND)
    draw.text(((x0 + x1) / 2, 74), _shape(text), font=font, fill="#ffffff", anchor="mm")


def render_report_card(report, path):
    image, draw = _base_card()
    _tag(draw, report.get_category_display())
    y = 210
    for line in _wrap(draw, report.title, _font(True, 54), CARD_W - 180)[:3]:
        draw.text((CARD_W - 80, y), _shape(line), font=_font(True, 54), fill=INK, anchor="ra")
        y += 72
    summary_lines = _wrap(draw, report.summary, _font(False, 30), CARD_W - 180)[:2]
    y += 24
    for line in summary_lines:
        draw.text((CARD_W - 80, y), _shape(line), font=_font(False, 30), fill=MUTED, anchor="ra")
        y += 44
    date = timezone.localtime(report.published_at or timezone.now()).strftime("%Y/%m/%d")
    draw.text((CARD_W - 80, 520), _shape(date.translate(_FA_DIGITS)), font=_font(False, 26), fill=MUTED, anchor="ra")
    image.save(path, "PNG", optimize=True)
    return path


def render_prediction_card(prediction, path):
    image, draw = _base_card()
    _tag(draw, "پیش‌بینی نقره")
    draw.text((CARD_W - 80, 190), _shape(prediction.get_direction_display()), font=_font(True, 96), fill=BRAND, anchor="ra")
    draw.text((CARD_W - 80, 300), _shape(prediction.horizon), font=_font(False, 34), fill=INK, anchor="ra")
    if prediction.target_low and prediction.target_high:
        target = f"{_fa_number(prediction.target_low)} تا {_fa_number(prediction.target_high)} تومان"
        draw.text((CARD_W - 80, 356), _shape(target), font=_font(False, 30), fill=MUTED, anchor="ra")
    draw.text((80, 250), _shape(f"{_fa_number(prediction.confidence)}٪"), font=_font(True, 120), fill=BRAND, anchor="la")
    draw.text((84, 392), _shape("احتمال"), font=_font(False, 28), fill=MUTED, anchor="la")
    date = timezone.localtime(prediction.published_at or timezone.now()).strftime("%Y/%m/%d")
    draw.text((CARD_W - 80, 520), _shape(date.translate(_FA_DIGITS)), font=_font(False, 26), fill=MUTED, anchor="ra")
    image.save(path, "PNG", optimize=True)
    return path


def render_card(kind, obj, directory=None):
    directory = Path(directory or settings.BROADCAST_SHARE_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{kind}-{obj.pk}.png"
    if kind == "report":
        return render_report_card(obj, path)
    return render_prediction_card(obj, path)


def send_photo(chat_id, photo_path, caption_text):
    from silver_bot.quiet_hours import require_sending_allowed
    require_sending_allowed()
    import io
    import json
    import uuid
    from urllib.request import Request, urlopen

    token = settings.BALE_BOT_TOKEN
    if not token:
        raise RuntimeError("BALE_BOT_TOKEN is not configured")
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for name, value in (("chat_id", chat_id), ("caption", caption_text)):
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n'.encode("ascii"))
        if name == "caption":
            body.write(b"Content-Type: text/plain; charset=UTF-8\r\n")
        body.write(b"\r\n")
        body.write(str(value).encode("utf-8", errors="strict"))
        body.write(b"\r\n")
    data = Path(photo_path).read_bytes()
    body.write(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{Path(photo_path).name}\"\r\nContent-Type: image/png\r\n\r\n".encode("utf-8")
    )
    body.write(data)
    body.write(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    request = Request(
        f"https://tapi.bale.ai/bot{token}/sendPhoto",
        data=body.getvalue(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urlopen(request, timeout=30) as response:
        result = json.loads(response.read())
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Bale API error"))
    return result.get("result") or {}


def send_text(chat_id, text):
    from silver_bot.bale import Bale

    return Bale(settings.BALE_BOT_TOKEN).send(chat_id, text)
