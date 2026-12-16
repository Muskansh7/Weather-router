"""Test settings: offline mock providers, insecure key is fine."""
import os

os.environ.setdefault("DEBUG", "1")
os.environ.setdefault("DJANGO_SECRET_KEY", "test-only")

from .settings import *  # noqa: E402,F401,F403

PROVIDER_MODE = "mock"
ORS_API_KEY = ""
OPENWEATHER_API_KEY = ""
