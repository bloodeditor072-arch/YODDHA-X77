"""Keep GitHub Actions production settings out of unit tests.

The production job intentionally exports short-mode and provider settings.
Tests must opt into those settings explicitly instead of inheriting them.
"""
import pytest


@pytest.fixture(autouse=True)
def isolate_production_environment(monkeypatch):
    for name in (
        "YODDHA_SHORT_MODE",
        "YODDHA_KAGGLE_TIMEOUT_SECONDS",
        "PUBLISH",
        "STORY_PROVIDER",
        "VIDEO_PROVIDER",
        "IMAGE_PROVIDER",
        "KAGGLE_USERNAME",
        "KAGGLE_KEY",
        "KAGGLE_API_TOKEN",
        "KAGGLE_STORY_FILE",
        "YOUTUBE_CLIENT_SECRETS",
        "YOUTUBE_TOKEN",
        "YOUTUBE_PRIVACY_STATUS",
        "GITHUB_ACTIONS",
        "CI",
    ):
        monkeypatch.delenv(name, raising=False)
