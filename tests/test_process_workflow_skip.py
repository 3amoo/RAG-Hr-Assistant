import pytest

from tasks.process_workflow import push_after_process_task


def test_none_predecessor_result_is_skipped_without_retry(monkeypatch):
    def unexpected_retry(*args, **kwargs):
        raise AssertionError("a None predecessor must not be retried")

    monkeypatch.setattr(push_after_process_task, "retry", unexpected_retry)

    result = push_after_process_task._orig_run(None, run_id="run-1")

    assert result["skipped"] is True
    assert result["reason"] == "process task returned no result"
    assert result["run_id"] == "run-1"


def test_malformed_predecessor_result_still_raises(monkeypatch):
    def unexpected_retry(*args, **kwargs):
        raise AssertionError("this test only checks validation, not retries")

    monkeypatch.setattr(push_after_process_task, "retry", unexpected_retry)

    with pytest.raises(ValueError):
        push_after_process_task._orig_run("not-a-dict")
