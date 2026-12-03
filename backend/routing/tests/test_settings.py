"""Hosting-platform settings: allowed hosts and HTTPS handling behind a proxy."""

import pytest
from django.http.request import validate_host
from rest_framework.test import APIClient

from config.env import env_bool, env_list, platform_hosts

VERCEL_ENV = {
    "VERCEL": "1",
    "VERCEL_URL": "weather-truck-routing-abc123-team.vercel.app",
    "VERCEL_BRANCH_URL": "weather-truck-routing-git-main-team.vercel.app",
    "VERCEL_PROJECT_PRODUCTION_URL": "weather-truck-routing.vercel.app",
}


def test_vercel_hosts_are_allowed():
    hosts = platform_hosts(VERCEL_ENV)
    assert hosts == [
        "weather-truck-routing-abc123-team.vercel.app",
        "weather-truck-routing-git-main-team.vercel.app",
        "weather-truck-routing.vercel.app",
        ".vercel.app",
    ]
    assert validate_host("weather-truck-routing.vercel.app", hosts)
    assert validate_host("weather-truck-routing-xyz-team.vercel.app", hosts)
    assert not validate_host("evil.example.com", hosts)


def test_vercel_vars_ignored_off_vercel_and_render_supported():
    assert platform_hosts({"VERCEL_URL": "x.vercel.app"}) == []
    assert platform_hosts({"RENDER_EXTERNAL_HOSTNAME": "wtr.onrender.com"}) == ["wtr.onrender.com"]


def test_vercel_host_values_are_normalized():
    env = {"VERCEL": "1", "VERCEL_PROJECT_PRODUCTION_URL": "https://App.vercel.app/", "VERCEL_URL": "app.vercel.app"}
    assert platform_hosts(env) == ["app.vercel.app", ".vercel.app"]


def test_env_helpers():
    assert env_bool("X", environ={"X": "false"}) is False and env_bool("X", True, environ={}) is True
    assert env_list("L", environ={"L": "a, b,,c"}) == ["a", "b", "c"]


@pytest.fixture
def https_redirect(settings):
    settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_REDIRECT_EXEMPT = []


def test_proxy_https_header_prevents_redirect_loop(https_redirect):
    # Behind Vercel/Render the proxy forwards X-Forwarded-Proto: https, so Django
    # must treat the request as secure instead of redirecting it again.
    res = APIClient().get("/api/geocode/", HTTP_X_FORWARDED_PROTO="https")
    assert res.status_code == 400  # reached the view (missing ?q), no redirect


def test_plain_http_is_redirected_when_enabled(https_redirect):
    res = APIClient().get("/api/geocode/", HTTP_X_FORWARDED_PROTO="http")
    assert res.status_code == 301 and res["Location"].startswith("https://")
