"""Shared HTTP session with retries, timeouts and a polite User-Agent."""
from __future__ import annotations

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class ProviderError(Exception):
    """An upstream API failed in a way the user should hear about."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        # Quick retries for transient 5xx only. 429 (rate limit) is NOT retried here:
        # honouring a provider's Retry-After can stall a request for a minute, so the
        # caller falls back to the next provider instead.
        retry = Retry(
            total=1,
            backoff_factor=0.3,
            status_forcelist=(500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
            respect_retry_after_header=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=20)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        s.headers["User-Agent"] = settings.HTTP_USER_AGENT
        _session = s
    return _session
