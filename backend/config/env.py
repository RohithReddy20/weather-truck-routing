"""Environment parsing helpers, kept out of settings.py so they can be unit-tested."""

from __future__ import annotations

import os
from collections.abc import Mapping


def env_bool(name: str, default: bool = False, environ: Mapping[str, str] = os.environ) -> bool:
    return environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "", environ: Mapping[str, str] = os.environ) -> list[str]:
    return [item.strip() for item in environ.get(name, default).split(",") if item.strip()]


def _hostname(value: str) -> str:
    """``https://app.vercel.app/`` -> ``app.vercel.app`` (Vercel URL vars carry no scheme, but be lenient)."""
    value = value.strip()
    for scheme in ("https://", "http://"):
        value = value.removeprefix(scheme)
    return value.split("/", 1)[0].lower()


def platform_hosts(environ: Mapping[str, str] = os.environ) -> list[str]:
    """Hostnames the hosting platform serves this app on, for ``ALLOWED_HOSTS``.

    Render exposes ``RENDER_EXTERNAL_HOSTNAME``. On Vercel (``VERCEL`` is set) the
    deployment, branch and production URLs are allowed, plus ``.vercel.app`` so
    every generated deployment URL of the project works.
    """
    hosts: list[str] = []
    if environ.get("RENDER_EXTERNAL_HOSTNAME"):
        hosts.append(_hostname(environ["RENDER_EXTERNAL_HOSTNAME"]))
    if environ.get("VERCEL"):
        for key in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
            if environ.get(key, "").strip():
                hosts.append(_hostname(environ[key]))
        hosts.append(".vercel.app")
    return list(dict.fromkeys(h for h in hosts if h))
