import json
import pytest

from evals.run_eval import FakeGeneration


@pytest.mark.asyncio
async def test_fake_generation_extracts_chunk_ids():
    generator = FakeGeneration()

    result = await generator.generate_text(
        prompt=(
            "SOURCE CHUNK ID: 17\n"
            "Policy text A\n"
            "SOURCE CHUNK ID: 29\n"
            "Policy text B"
        )
    )

    payload = json.loads(result.text)

    assert payload["citation_chunk_ids"] == [17]
    assert payload["answer"]
    assert result.truncated is False