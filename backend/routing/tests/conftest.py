import httpx
import pytest

from routing.clients import geocoding, osrm, weather

from .fakes import FakeUpstream


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    """No real network, no sleeping, fresh caches for every test."""

    def _blocked(*args, **kwargs):
        raise AssertionError("Real HTTP is not allowed in tests; use the fake_upstream fixture")

    monkeypatch.setattr("routing.clients.http.httpx.get", _blocked)
    monkeypatch.setattr("routing.clients.http.time.sleep", lambda s: None)
    weather.clear_cache()
    osrm.clear_cache()
    geocoding._cache.clear()
    yield


@pytest.fixture
def fake_upstream(monkeypatch):
    def install(**kwargs) -> FakeUpstream:
        fake = FakeUpstream(**kwargs)
        monkeypatch.setattr("routing.clients.http.httpx.get", fake)
        return fake

    return install


@pytest.fixture
def respond(monkeypatch):
    """Install a single canned httpx response (or a sequence of them)."""

    def install(*responses):
        queue = list(responses)
        calls = []

        def _get(url, params=None, headers=None, timeout=None):
            calls.append((url, params, headers))
            status, body = queue.pop(0) if len(queue) > 1 else queue[0]
            return httpx.Response(status, json=body, request=httpx.Request("GET", url))

        monkeypatch.setattr("routing.clients.http.httpx.get", _get)
        return calls

    return install
