from pathlib import Path

import pytest
from pydantic import ValidationError

from doc_agent.config import DEFAULT_DATABASE_URL, Settings
from tests.conftest import make_settings

_REQUIRED_ENV = {
    "LLM_BASE_URL": "https://gateway.test/v1",
    "LLM_API_KEY": "secret",
    "LLM_CHAT_MODEL": "chat",
    "LLM_IMAGE_MODEL": "image",
}


def test_reads_required_values_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in _REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("LLM_AUTH_HEADER", "api-key")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://a.test, http://b.test,")

    settings = Settings(_env_file=None)

    assert settings.llm_base_url == "https://gateway.test/v1"
    assert settings.llm_api_key.get_secret_value() == "secret"
    assert settings.llm_auth_header == "api-key"
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


@pytest.mark.parametrize("missing", sorted(_REQUIRED_ENV))
def test_missing_required_value_fails_fast(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    for key, value in _REQUIRED_ENV.items():
        if key != missing:
            monkeypatch.setenv(key, value)
    monkeypatch.delenv(missing, raising=False)

    with pytest.raises(ValidationError, match=missing.lower()):
        Settings(_env_file=None)


def test_blank_api_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="must not be blank"):
        make_settings(tmp_path, llm_api_key="   ")


def test_api_key_is_not_exposed_in_repr(tmp_path: Path) -> None:
    assert "sk-test" not in repr(make_settings(tmp_path))


def test_derived_values(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, max_upload_mb=2)

    assert settings.max_upload_bytes == 2 * 1024 * 1024


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_database_url_falls_back_to_local_sqlite(tmp_path: Path, value: str) -> None:
    settings = make_settings(tmp_path, database_url=value)

    assert settings.database_url == DEFAULT_DATABASE_URL
    assert settings.uses_default_database is True


def test_database_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in _REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)
    url = "mssql+mssqlpython://app@db.test:1433/doc_agent?Encrypt=yes"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATABASE_PASSWORD", "s3cret")

    settings = Settings(_env_file=None)

    assert settings.database_url == url
    assert settings.uses_default_database is False
    assert settings.database_password.get_secret_value() == "s3cret"
    assert "s3cret" not in repr(settings)


def test_api_version_is_optional_and_trimmed(tmp_path: Path) -> None:
    assert make_settings(tmp_path).llm_api_version == ""
    assert make_settings(tmp_path, llm_api_version=" 2024-12-01 ").llm_api_version == "2024-12-01"
