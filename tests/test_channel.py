from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.utils import timezone

from website import channel
from website.models import BroadcastState, ChannelPost, Prediction, Report


def make_report(**overrides):
    data = {
        "slug": "test-report",
        "title": "قیمت نقره امروز",
        "summary": "خلاصه گزارش",
        "content_markdown": "# body",
        "category": "analysis",
        "status": "published",
        "published_at": timezone.now(),
    }
    data.update(overrides)
    return Report.objects.create(**data)


def make_prediction(**overrides):
    data = {
        "horizon": "۷ روز",
        "direction": "up",
        "confidence": Decimal("62.00"),
        "target_low": 100000,
        "target_high": 120000,
        "summary": "چشم‌انداز صعودی",
        "status": "published",
        "published_at": timezone.now(),
    }
    data.update(overrides)
    return Prediction.objects.create(**data)


@pytest.mark.django_db
def test_report_caption_has_title_and_public_link(settings):
    settings.SITE_URL = "https://noghretime.ir"
    report = make_report(slug="daily-2026-12-09")
    text = channel.report_caption(report)
    assert "قیمت نقره امروز" in text
    assert "https://noghretime.ir/reports/daily-2026-12-09/" in text
    assert len(text) <= 1024


@pytest.mark.django_db
def test_prediction_caption_has_anchor_and_fields(settings):
    settings.SITE_URL = "https://noghretime.ir"
    prediction = make_prediction()
    text = channel.prediction_caption(prediction)
    assert f"/predictions/#prediction-{prediction.id}" in text
    assert "صعودی" in text
    assert "احتمال: ۶۲٪" in text
    assert "۱۰۰٬۰۰۰ تا ۱۲۰٬۰۰۰ تومان" in text


@pytest.mark.django_db
def test_long_summary_is_trimmed(settings):
    settings.SITE_URL = "https://noghretime.ir"
    report = make_report(summary="کلمه " * 400)
    text = channel.report_caption(report)
    assert len(text) <= 1024
    assert text.count("کلمه") < 400


@pytest.mark.django_db
def test_first_run_skips_history(settings):
    settings.SITE_URL = "https://noghretime.ir"
    make_report(slug="old-report")
    make_prediction()
    call_command("broadcast_posts", "--once")
    assert ChannelPost.objects.filter(status="skipped").count() == 2
    assert ChannelPost.objects.filter(status="sent").count() == 0
    assert BroadcastState.objects.count() == 1


@pytest.mark.django_db
def test_new_item_posts_once(settings, monkeypatch, tmp_path):
    settings.SITE_URL = "https://noghretime.ir"
    settings.BALE_CHANNEL_ID = "@noghre_time"
    settings.BROADCAST_SHARE_DIR = str(tmp_path)
    call_command("broadcast_posts", "--once")

    sent = []
    monkeypatch.setattr(channel, "send_photo", lambda chat_id, path, text: sent.append((chat_id, str(path), text)) or {"message_id": 42})

    report = make_report(slug="fresh-report", published_at=timezone.now() + timedelta(seconds=5))
    call_command("broadcast_posts", "--once")
    call_command("broadcast_posts", "--once")

    assert len(sent) == 1
    post = ChannelPost.objects.get(kind="report", object_id=report.pk)
    assert post.status == "sent"
    assert post.bale_message_id == 42
    assert post.attempts == 1


@pytest.mark.django_db
def test_failed_send_is_retried(settings, monkeypatch, tmp_path):
    settings.SITE_URL = "https://noghretime.ir"
    settings.BALE_CHANNEL_ID = "@noghre_time"
    settings.BROADCAST_SHARE_DIR = str(tmp_path)
    call_command("broadcast_posts", "--once")

    calls = []

    def boom(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("network down")

    monkeypatch.setattr(channel, "send_photo", boom)
    monkeypatch.setattr(channel, "send_text", boom)
    report = make_report(slug="retry-report", published_at=timezone.now() + timedelta(seconds=5))
    call_command("broadcast_posts", "--once")
    post = ChannelPost.objects.get(kind="report", object_id=report.pk)
    assert post.status == "failed"
    assert post.attempts == 1

    monkeypatch.setattr(channel, "send_photo", lambda *a, **k: {"message_id": 7})
    call_command("broadcast_posts", "--once")
    post.refresh_from_db()
    assert post.status == "sent"
    assert post.bale_message_id == 7


@pytest.mark.django_db
def test_unique_target_constraint():
    ChannelPost.objects.create(kind="report", object_id=1)
    from django.db import IntegrityError

    with pytest.raises(IntegrityError):
        ChannelPost.objects.create(kind="report", object_id=1)


@pytest.mark.django_db
def test_dry_run_sends_nothing(settings, monkeypatch, tmp_path):
    settings.SITE_URL = "https://noghretime.ir"
    settings.BROADCAST_SHARE_DIR = str(tmp_path)
    called = []
    monkeypatch.setattr(channel, "send_photo", lambda *a, **k: called.append(1))
    make_report(slug="dry-report")
    call_command("broadcast_posts", "--once", "--dry-run")
    assert called == []
    assert ChannelPost.objects.count() == 0
    assert BroadcastState.objects.count() == 0


def test_send_photo_preserves_persian_utf8(settings, monkeypatch, tmp_path):
    import io
    from email import policy
    from email.parser import BytesParser

    settings.BALE_BOT_TOKEN = "test-token"
    photo = tmp_path / "report.png"
    photo.write_bytes(b"\x89PNG\r\n\x1a\n")
    caption = "📄 چشم‌انداز نقره\nقیمت امروز ۴۴٫۹ دلار است."

    def accept(request, timeout):
        assert request.get_method() == "POST"
        assert request.full_url.endswith("/sendPhoto")
        header = f'Content-Type: {request.get_header("Content-type")}\r\n\r\n'
        multipart = BytesParser(policy=policy.default).parsebytes(header.encode("ascii") + request.data)
        fields = {part.get_param("name", header="Content-Disposition"): part for part in multipart.iter_parts()}
        assert fields["chat_id"].get_payload(decode=True) == b"@noghre_time"
        assert fields["caption"].get_content_charset() == "utf-8"
        assert fields["caption"].get_payload(decode=True) == caption.encode("utf-8")
        assert fields["caption"].get_content() == caption
        assert fields["photo"].get_payload(decode=True) == photo.read_bytes()
        return io.BytesIO(b'{"ok": true, "result": {"message_id": 42}}')

    monkeypatch.setattr("urllib.request.urlopen", accept)
    assert channel.send_photo("@noghre_time", photo, caption) == {"message_id": 42}


@pytest.mark.django_db
def test_corrupt_report_waits_for_corrected_text(settings, monkeypatch, tmp_path):
    settings.BROADCAST_SHARE_DIR = str(tmp_path)
    call_command("broadcast_posts", "--once")
    sent = []
    monkeypatch.setattr(channel, "send_photo", lambda _chat, _path, text: sent.append(text) or {"message_id": 42})
    report = make_report(content_markdown="????? ????? ????", published_at=timezone.now() + timedelta(seconds=5))

    call_command("broadcast_posts", "--once")
    assert sent == []
    assert ChannelPost.objects.get(object_id=report.pk, kind="report").attempts == 0

    report.content_markdown = "## چشم‌انداز بازار نقره"
    report.save(update_fields=["content_markdown"])
    call_command("broadcast_posts", "--once")
    call_command("broadcast_posts", "--once")
    assert len(sent) == 1
