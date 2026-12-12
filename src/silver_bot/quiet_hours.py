from datetime import datetime, timezone
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo("Asia/Tehran")


def sending_allowed(now=None):
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("An aware datetime is required")
    return 10 <= now.astimezone(TEHRAN).hour < 21


def require_sending_allowed():
    if not sending_allowed():
        raise RuntimeError("Channel quiet hours: sending is allowed 10:00-21:00 Tehran time")
