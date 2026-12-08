#!/usr/bin/env python3
"""Prepare an empty database for the real-pipeline evaluation (CI use).

Steps, all through the public API plus one SQL insert:
  1. create a test department (no API endpoint exists for this),
  2. upload the two NileBridge corpus files with explicit language and
     effective-date metadata,
  3. run process-and-push and wait for the active index generation.

Requires a running API (uvicorn) and Celery worker. On success it prints
`PROJECT_ID=<n>` and `DEPARTMENT_ID=<n>` lines for the next CI step.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
import psycopg2

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "golden_real.json"


def _create_department(name: str) -> int:
    conn = psycopg2.connect(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        user=os.environ["POSTGRES_USERNAME"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_MAIN_DATABASE"],
    )
    try:
        with conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO departments (department_uuid, name) "
                "VALUES (gen_random_uuid(), %s) RETURNING department_id",
                (name,),
            )
            return int(cur.fetchone()[0])
    finally:
        conn.close()


def _wait_for_health(client: httpx.Client, timeout: int) -> None:
    """Wait for the API, retaining the last HTTP/connection failure.

    Prefer an explicit /health endpoint when the application provides one.
    FastAPI does not create /health automatically, so fall back to its default
    /openapi.json endpoint only when /health returns 404.
    """
    deadline = time.monotonic() + timeout
    last_problem = "no response received"

    while time.monotonic() < deadline:
        try:
            response = client.get("/health")
            if response.status_code == 200:
                return
            if response.status_code == 404:
                # /health is not registered. Use FastAPI's default schema route
                # as a process-readiness check instead of waiting on a missing route.
                response = client.get("/openapi.json")
                if response.status_code == 200:
                    return
            body = " ".join(response.text.split())[:300]
            last_problem = (
                f"GET {response.request.url.path} returned HTTP "
                f"{response.status_code}; body={body!r}"
            )
        except httpx.HTTPError as exc:
            last_problem = f"{type(exc).__name__}: {exc}"

        time.sleep(2)

    raise RuntimeError(
        f"API did not become healthy within {timeout}s. Last probe: {last_problem}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--project-id", type=int, default=1)
    parser.add_argument("--index-timeout", type=int, default=600)
    args = parser.parse_args()

    headers = {"X-API-Key": os.environ.get("API_KEY", "")}
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))

    with httpx.Client(base_url=args.base_url, headers=headers, timeout=60) as client:
        _wait_for_health(client, timeout=120)

        # Do not write to PostgreSQL until the API is ready. This also avoids
        # creating an orphaned duplicate department when readiness fails/retries.
        department_id = _create_department("CI Eval")

        for document in dataset["corpus_documents"]:
            path = ROOT / document["path"]
            with path.open("rb") as handle:
                response = client.post(
                    f"/api/v1/data/upload/{args.project_id}",
                    files={"file": (path.name, handle, "text/plain")},
                    data={
                        "department_id": str(department_id),
                        "language": document["language"],
                        "effective_date": document["effective_date"],
                    },
                )
            if response.status_code != 200:
                raise RuntimeError(f"Upload failed for {path.name}: {response.text}")

        response = client.post(
            f"/api/v1/data/process-and-push/{args.project_id}",
            json={"do_reset": 0},
        )
        if response.status_code != 200:
            raise RuntimeError(f"process-and-push failed: {response.text}")

        # The info endpoint returns 400 until an active generation exists.
        deadline = time.monotonic() + args.index_timeout
        while time.monotonic() < deadline:
            info = client.get(f"/api/v1/nlp/index/info/{args.project_id}")
            if info.status_code == 200:
                break
            time.sleep(5)
        else:
            raise RuntimeError("Indexing did not finish before the timeout")

    print(f"PROJECT_ID={args.project_id}")
    print(f"DEPARTMENT_ID={department_id}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"Bootstrap failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
