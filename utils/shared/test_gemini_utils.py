#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "pytest",
# ]
# ///

"""Tests for Gemini client creation (Developer API vs Vertex AI opt-in)."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared import gemini_utils


def _install_fake_genai(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """Install a stub `google.genai` module that records `Client(...)` kwargs."""
    calls: list[dict[str, object]] = []

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            calls.append(kwargs)

    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = FakeClient  # ty: ignore[missing-attribute]

    fake_google = types.ModuleType("google")
    fake_google.genai = fake_genai  # ty: ignore[missing-attribute]

    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    return calls


def test_default_uses_developer_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fake_genai(monkeypatch)
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    monkeypatch.setattr(gemini_utils, "get_gemini_api_key", lambda: "test-api-key")

    gemini_utils.create_gemini_client()

    assert calls == [{"api_key": "test-api-key"}]


def test_false_env_var_uses_developer_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fake_genai(monkeypatch)
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "false")
    monkeypatch.setattr(gemini_utils, "get_gemini_api_key", lambda: "test-api-key")

    gemini_utils.create_gemini_client()

    assert calls == [{"api_key": "test-api-key"}]


def test_vertex_ai_uses_service_account_and_global_location(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _install_fake_genai(monkeypatch)
    creds_file = tmp_path / "gcloud_account.json"
    creds_file.write_text(json.dumps({"project_id": "my-gcp-project"}))

    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.setattr(gemini_utils, "GOOGLE_CREDENTIALS_PATH", creds_file)
    monkeypatch.setattr(
        gemini_utils,
        "setup_google_credentials",
        lambda: monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(creds_file)),
    )

    gemini_utils.create_gemini_client()

    assert calls == [{"vertexai": True, "project": "my-gcp-project", "location": "global"}]


def test_vertex_ai_respects_project_and_location_env_vars(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _install_fake_genai(monkeypatch)
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "override-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    monkeypatch.setattr(gemini_utils, "GOOGLE_CREDENTIALS_PATH", tmp_path / "missing.json")

    gemini_utils.create_gemini_client()

    assert calls == [{"vertexai": True, "project": "override-project", "location": "us-central1"}]


def test_vertex_ai_raises_when_project_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _install_fake_genai(monkeypatch)
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.setattr(gemini_utils, "GOOGLE_CREDENTIALS_PATH", tmp_path / "missing.json")

    with pytest.raises(ValueError, match="GOOGLE_CLOUD_PROJECT"):
        gemini_utils.create_gemini_client()


def test_explicit_api_key_overrides_vertex_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fake_genai(monkeypatch)
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")

    gemini_utils.create_gemini_client(api_key="explicit-key")

    assert calls == [{"api_key": "explicit-key"}]


def test_generate_content_endpoint_defaults_to_developer_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    monkeypatch.setattr(gemini_utils, "get_gemini_api_key", lambda: "test-api-key")

    url, headers = gemini_utils.get_gemini_generate_content_endpoint("gemini-3.8-flash-tts")

    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash-tts:generateContent"
    assert headers == {"x-goog-api-key": "test-api-key"}


def test_generate_content_endpoint_vertex_global(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    creds_file = tmp_path / "gcloud_account.json"
    creds_file.write_text(json.dumps({"project_id": "my-gcp-project"}))

    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.setattr(gemini_utils, "GOOGLE_CREDENTIALS_PATH", creds_file)
    monkeypatch.setattr(
        gemini_utils,
        "setup_google_credentials",
        lambda: monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(creds_file)),
    )
    monkeypatch.setattr(gemini_utils, "_get_vertex_access_token", lambda: "fake-oauth-token")

    url, headers = gemini_utils.get_gemini_generate_content_endpoint("gemini-3.8-flash-tts")

    assert (
        url
        == "https://aiplatform.googleapis.com/v1/projects/my-gcp-project/locations/global/publishers/google/models/gemini-3.8-flash-tts:generateContent"
    )
    assert headers == {"Authorization": "Bearer fake-oauth-token"}


def test_generate_content_endpoint_vertex_regional(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "override-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    monkeypatch.setattr(gemini_utils, "GOOGLE_CREDENTIALS_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(gemini_utils, "_get_vertex_access_token", lambda: "fake-oauth-token")

    url, headers = gemini_utils.get_gemini_generate_content_endpoint("gemini-3.8-flash-tts")

    assert (
        url
        == "https://us-central1-aiplatform.googleapis.com/v1/projects/override-project/locations/us-central1/publishers/google/models/gemini-3.8-flash-tts:generateContent"
    )
    assert headers == {"Authorization": "Bearer fake-oauth-token"}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
