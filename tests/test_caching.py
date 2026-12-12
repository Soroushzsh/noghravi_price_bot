import itertools

import pytest
from django.db import connection
from django.test import Client

from silver_bot.database import Database
from website import views as website_views


@pytest.fixture
def bot_database(db):
    connection.ensure_connection()
    path = connection.connection.execute("PRAGMA database_list").fetchone()[2]
    db = Database(path)
    yield db
    db.close()


def test_price_page_uses_short_cache_and_serves_cached_copy(bot_database, monkeypatch):
    client = Client(HTTP_HOST="localhost")
    first = client.get("/price/")

    assert first.status_code == 200
    assert f"max-age={website_views.PRICE_PAGE_CACHE_SECONDS}" in first["Cache-Control"]

    def fail():
        raise AssertionError("price page should be served from cache within its lifetime")

    monkeypatch.setattr(website_views, "market_latest", fail)
    second = client.get("/price/")

    assert second.status_code == 200
    assert second.content == first.content


def test_editorial_pages_use_content_cache(bot_database):
    response = Client(HTTP_HOST="localhost").get("/reports/")

    assert response.status_code == 200
    assert f"max-age={website_views.CONTENT_PAGE_CACHE_SECONDS}" in response["Cache-Control"]


def test_about_page_uses_static_cache(bot_database):
    response = Client(HTTP_HOST="localhost").get("/about/")

    assert response.status_code == 200
    assert f"max-age={website_views.STATIC_PAGE_CACHE_SECONDS}" in response["Cache-Control"]


def test_live_market_api_is_never_cached(bot_database, monkeypatch):
    calls = itertools.count(1)

    def fake_latest():
        return {
            "data": {"reference_price_toman": 400 + next(calls)},
            "freshness": {"state": "fresh", "label": "now", "age_seconds": 0},
        }

    monkeypatch.setattr(website_views, "market_latest", fake_latest)
    client = Client(HTTP_HOST="localhost")
    first = client.get("/api/v1/market/latest")
    second = client.get("/api/v1/market/latest")

    assert first.status_code == 200
    assert first.json()["data"]["reference_price_toman"] == 401
    assert second.json()["data"]["reference_price_toman"] == 402
    assert "no-cache" in second["Cache-Control"]


def test_unpublished_report_404_is_not_cached(bot_database):
    from django.utils import timezone

    from website.models import Report

    report = Report.objects.create(
        slug="cache-check",
        title="Draft",
        summary="Summary",
        content_markdown="# Draft",
        category="analysis",
    )
    client = Client(HTTP_HOST="localhost")
    assert client.get(f"/reports/{report.slug}/").status_code == 404

    report.status = "published"
    report.published_at = timezone.now()
    report.save()

    assert client.get(f"/reports/{report.slug}/").status_code == 200
