from pathlib import Path

from dotenv import dotenv_values

from helpers.config import Settings


ROOT = Path(__file__).resolve().parents[1]

SRC_EXAMPLE = ROOT / "src" / ".env.example"
DOCKER_EXAMPLE = ROOT / "docker" / "env" / ".env.example.app"


# Keys whose values differ between the two examples on purpose.
DIFFERENT_ON_PURPOSE = {
    "CELERY_BROKER_URL",
    "CELERY_RESULT_BACKEND",
    "POSTGRES_HOST",
    "EMBEDDING_BACKEND",
    "EMBEDDING_MODEL_ID",
    "GENERATION_MODEL_ID",
    "GENERATION_MODEL_ID_LITERAL",
    "OPENAI_API_URL",
    "NVIDIA_API_KEY",
}


def _values(path):
    return dotenv_values(path)


def test_both_examples_define_the_same_keys():
    assert set(_values(SRC_EXAMPLE)) == set(_values(DOCKER_EXAMPLE))


def test_values_match_except_for_the_documented_differences():
    src = _values(SRC_EXAMPLE)
    docker = _values(DOCKER_EXAMPLE)

    different = {
        key
        for key in src
        if key in docker and src[key] != docker[key]
    }

    assert different <= DIFFERENT_ON_PURPOSE, sorted(
        different - DIFFERENT_ON_PURPOSE
    )


def test_every_required_setting_is_present_in_both_examples():
    required = []

    for name, field in Settings.model_fields.items():
        if field.is_required():
            alias = getattr(field.validation_alias, "choices", None) or []
            required.append({name, *alias})

    for path in (SRC_EXAMPLE, DOCKER_EXAMPLE):
        keys = set(_values(path))

        missing = [
            sorted(names)[0]
            for names in required
            if not names & keys
        ]

        assert not missing, (
            f"{path.name} lacks required settings: {missing}"
        )