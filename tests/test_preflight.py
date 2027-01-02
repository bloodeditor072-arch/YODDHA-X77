import sys
import types

from scripts import lightning_preflight
from scripts import kaggle_preflight


def test_kaggle_preflight_requires_credentials_without_exposing_values(
    monkeypatch, capsys
):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)

    assert kaggle_preflight.main() == 1

    error = capsys.readouterr().err
    assert "KAGGLE_USERNAME, KAGGLE_KEY" in error
    assert "KAGGLE_API_TOKEN" in error
    assert "private" not in error


def test_kaggle_preflight_does_not_claim_remote_auth_or_video_success(
    monkeypatch, capsys
):
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")

    assert kaggle_preflight.main() == 0

    output = capsys.readouterr().out
    assert "Account authentication" in output
    assert "video generation were not tested" in output
    assert "test-key" not in output


def test_kaggle_preflight_accepts_modern_token_without_legacy_credentials(
    monkeypatch, capsys
):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "test-kaggle-api-token")

    assert kaggle_preflight.main() == 0

    output = capsys.readouterr().out
    assert "credential values are present" in output
    assert "test-kaggle-api-token" not in output


def test_lightning_preflight_reports_missing_api_key_without_printing_values(
    monkeypatch, capsys
):
    monkeypatch.delenv("LIGHTNING_API_KEY", raising=False)
    monkeypatch.setenv("LIGHTNING_TEAMSPACE", "private-teamspace")
    monkeypatch.setenv("LIGHTNING_STUDIO", "private-studio")

    assert lightning_preflight.main([]) == 2

    error = capsys.readouterr().err
    assert "LIGHTNING_API_KEY is missing" in error
    assert "private-teamspace" not in error
    assert "private-studio" not in error


def test_lightning_preflight_requires_explicit_resource_names(monkeypatch, capsys):
    monkeypatch.setenv("LIGHTNING_API_KEY", "test-key")
    monkeypatch.delenv("LIGHTNING_TEAMSPACE", raising=False)
    monkeypatch.delenv("LIGHTNING_STUDIO", raising=False)

    assert lightning_preflight.main([]) == 2

    error = capsys.readouterr().err
    assert "LIGHTNING_TEAMSPACE, LIGHTNING_STUDIO" in error
    assert "test-key" not in error


def test_lightning_preflight_reports_no_visible_teamspaces_without_enumerating(
    monkeypatch, capsys
):
    class Organization:
        def __init__(self, name):
            self.name = name
            self.teamspaces = []

    class Teamspace:
        @staticmethod
        def list():
            return []

    monkeypatch.setitem(
        sys.modules,
        "lightning_sdk",
        types.SimpleNamespace(Organization=Organization, Teamspace=Teamspace),
    )
    monkeypatch.setenv("LIGHTNING_API_KEY", "test-key")
    monkeypatch.setenv("LIGHTNING_ORG", "example-org")
    monkeypatch.setenv("LIGHTNING_TEAMSPACE", "configured-teamspace")
    monkeypatch.setenv("LIGHTNING_STUDIO", "configured-studio")

    assert lightning_preflight.main([]) == 1

    captured = capsys.readouterr()
    assert "No Lightning Teamspaces are visible" in captured.err
    assert "configured-teamspace" not in captured.err
    assert "test-key" not in captured.out + captured.err
