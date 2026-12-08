#!/usr/bin/env python3
"""Prepare the real-evaluation corpus and emit bounded, live CI diagnostics."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg2

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "golden_real.json"


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    print(f"[{stamp}] {message}", flush=True)


def _create_department(name: str) -> int:
    log("Connecting to PostgreSQL to create the CI department...")
    conn = psycopg2.connect(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        user=os.environ["POSTGRES_USERNAME"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_MAIN_DATABASE"],
        connect_timeout=10,
        application_name="ci_bootstrap",
    )
    try:
        with conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO departments (department_uuid, name) "
                "VALUES (gen_random_uuid(), %s) RETURNING department_id",
                (name,),
            )
            department_id = int(cur.fetchone()[0])
        log(f"Created CI department with id={department_id}.")
        return department_id
    finally:
        conn.close()


def _wait_for_health(client: httpx.Client, timeout: int) -> None:
    log(f"Waiting up to {timeout}s for API readiness at {client.base_url}...")
    deadline = time.monotonic() + timeout
    last_problem = "no response received"
    last_log = 0.0

    while time.monotonic() < deadline:
        try:
            response = client.get("/health")
            if response.status_code == 200:
                log("API readiness confirmed by /health (HTTP 200).")
                return
            if response.status_code == 404:
                response = client.get("/openapi.json")
                if response.status_code == 200:
                    log("API readiness confirmed by /openapi.json (HTTP 200).")
                    return
            body = " ".join(response.text.split())[:300]
            last_problem = (
                f"GET {response.request.url.path} returned HTTP "
                f"{response.status_code}; body={body!r}"
            )
        except httpx.HTTPError as exc:
            last_problem = f"{type(exc).__name__}: {exc}"

        now = time.monotonic()
        if now - last_log >= 15:
            log(f"API not ready yet: {last_problem}")
            last_log = now
        time.sleep(2)

    raise RuntimeError(f"API not ready within {timeout}s. Last probe: {last_problem}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--project-id", type=int, default=1)
    parser.add_argument("--health-timeout", type=int, default=120)
    parser.add_argument("--index-timeout", type=int, default=600)
    args = parser.parse_args()

    if args.health_timeout <= 0 or args.index_timeout <= 0:
        parser.error("timeouts must be positive")

    log("Loading real-evaluation corpus metadata...")
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    documents = dataset.get("corpus_documents")
    if not isinstance(documents, list) or not documents:
        raise ValueError("golden_real.json has no corpus_documents list")
    for document in documents:
        path = ROOT / document["path"]
        if not path.is_file():
            raise FileNotFoundError(f"Corpus document not found: {path}")

    headers = {"X-API-Key": os.environ.get("API_KEY", "")}
    timeout = httpx.Timeout(connect=5.0, read=20.0, write=60.0, pool=5.0)

    with httpx.Client(base_url=args.base_url, headers=headers, timeout=timeout) as client:
        _wait_for_health(client, timeout=args.health_timeout)
        department_id = _create_department("CI Eval")

        for index, document in enumerate(documents, start=1):
            path = ROOT / document["path"]
            log(f"Uploading corpus file {index}/{len(documents)}: {path.name}...")
            started = time.monotonic()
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
                raise RuntimeError(
                    f"Upload failed for {path.name}: HTTP {response.status_code}: "
                    f"{response.text[:1000]}"
                )
            log(f"Uploaded {path.name} in {time.monotonic() - started:.1f}s.")

        log("Submitting process-and-push request (HTTP timeout: 60s)...")
        started = time.monotonic()
        response = client.post(
            f"/api/v1/data/process-and-push/{args.project_id}",
            json={"do_reset": 0},
            timeout=httpx.Timeout(connect=5.0, read=60.0, write=60.0, pool=5.0),
        )
        log(f"process-and-push returned HTTP {response.status_code} after "
            f"{time.monotonic() - started:.1f}s.")
        if response.status_code != 200:
            raise RuntimeError(
                f"process-and-push failed: HTTP {response.status_code}: "
                f"{response.text[:1000]}"
            )

        log(f"Waiting up to {args.index_timeout}s for project {args.project_id} "
            "to report an active index generation...")
        deadline = time.monotonic() + args.index_timeout
        last_status = "no response received"
        last_log = 0.0
        polls = 0
        while time.monotonic() < deadline:
            polls += 1
            info = client.get(
                f"/api/v1/nlp/index/info/{args.project_id}",
                timeout=httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0),
            )
            if info.status_code == 200:
                log(f"Index is active (HTTP 200; polls={polls}).")
                break
            body = " ".join(info.text.split())[:250]
            last_status = f"HTTP {info.status_code}: {body}"
            now = time.monotonic()
            if now - last_log >= 20:
                elapsed = args.index_timeout - max(0, int(deadline - now))
                log(f"Index not active yet after {elapsed}s: {last_status}")
                last_log = now
            if info.status_code in (401, 403, 404, 500, 502, 503, 504):
                raise RuntimeError(
                    "Index-info endpoint returned a non-retryable status: " + last_status
                )
            time.sleep(5)
        else:
            raise RuntimeError(
                f"Indexing did not finish within {args.index_timeout}s after "
                f"{polls} polls. Last response: {last_status}"
            )

    print(f"PROJECT_ID={args.project_id}", flush=True)
    print(f"DEPARTMENT_ID={department_id}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        log(f"BOOTSTRAP FAILED: {type(exc).__name__}: {exc}")
        raise SystemExit(1)
