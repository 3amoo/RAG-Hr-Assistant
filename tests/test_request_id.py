from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from helpers.request_id import RequestIdMiddleware, sanitize_request_id


def _client():
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/")
    def read_request_id(request: Request):
        return {"request_id": request.state.request_id}

    return TestClient(app)


def test_request_id():
    assert sanitize_request_id("abc-123_x.y") == "abc-123_x.y"
    for bad in (None, "", "a" * 101, "bad\nid", "x y", "<script>"):
        out = sanitize_request_id(bad)
        assert out != bad and len(out) == 36


def test_middleware_echoes_valid_request_id():
    response = _client().get("/", headers={"X-Request-ID": "trace-42"})

    assert response.headers["X-Request-ID"] == "trace-42"
    assert response.json() == {"request_id": "trace-42"}


def test_middleware_replaces_invalid_request_id():
    response = _client().get("/", headers={"X-Request-ID": "bad id"})

    assert response.headers["X-Request-ID"] != "bad id"
    assert len(response.headers["X-Request-ID"]) == 36
