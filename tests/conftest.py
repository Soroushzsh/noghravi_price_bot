import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_page_cache():
    """Keep cached pages from leaking between tests."""
    cache.clear()
    yield
    cache.clear()
