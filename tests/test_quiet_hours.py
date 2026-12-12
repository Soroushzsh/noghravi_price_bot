from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from silver_bot.quiet_hours import sending_allowed


@pytest.mark.parametrize("hour,minute,allowed", [
    (9, 59, False), (10, 0, True), (20, 59, True),
    (21, 0, False), (0, 0, False),
])
def test_tehran_boundaries(hour, minute, allowed):
    local = datetime(2026, 12, 12, hour, minute, tzinfo=ZoneInfo("Asia/Tehran"))
    assert sending_allowed(local.astimezone(timezone.utc)) is allowed


def test_naive_datetime_is_rejected():
    with pytest.raises(ValueError):
        sending_allowed(datetime(2026, 12, 12, 12))


def test_bale_send_is_blocked_before_network(monkeypatch):
    from silver_bot import quiet_hours
    from silver_bot.bale import Bale

    monkeypatch.setattr(quiet_hours, "sending_allowed", lambda: False)
    client = Bale("unused")
    monkeypatch.setattr(client, "call", lambda *a, **k: pytest.fail("network call attempted"))
    with pytest.raises(RuntimeError, match="quiet hours"):
        client.send("channel", "message")
