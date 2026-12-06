import pytest

from helpers.config import Settings


BASE = {
    "APP_NAME": "RAG-HR-Assistant",
    "APP_VERSION": "test",
    "FILE_ALLOWED_TYPES": '["text/plain", "application/pdf"]',
    "FILE_MAX_SIZE": "10",
    "POSTGRES_USERNAME": "test",
    "POSTGRES_PASSWORD": "test",
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5432",
    "POSTGRES_MAIN_DATABASE": "test",
    "GENERATION_BACKEND": "OPENAI",
    "EMBEDDING_BACKEND": "COHERE",
}


@pytest.fixture
def clean_env(monkeypatch):
    for name in (
        "FILE_UPLOAD_READ_BYTES",
        "FILE_DEFAULT_CHUNK_SIZE",
    ):
        monkeypatch.delenv(name, raising=False)

    return monkeypatch


def _settings(monkeypatch, **extra):
    for key, value in {**BASE, **extra}.items():
        monkeypatch.setenv(key, value)

    return Settings(_env_file=None)


def test_new_name_is_accepted(clean_env):
    settings = _settings(
        clean_env,
        FILE_UPLOAD_READ_BYTES="2048",
    )

    assert settings.FILE_UPLOAD_READ_BYTES == 2048


def test_old_name_still_works_for_existing_env_files(clean_env):
    settings = _settings(
        clean_env,
        FILE_DEFAULT_CHUNK_SIZE="4096",
    )

    assert settings.FILE_UPLOAD_READ_BYTES == 4096