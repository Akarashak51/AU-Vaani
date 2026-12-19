"""Lightweight async concurrency smoke test for AU Vaani (NFR-03: 10–15 sessions).

Usage:
    python infra/scripts/load_smoke_test.py --base-url http://localhost:8000 --concurrency 12
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
import urllib.request
from typing import Any


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> tuple[int, dict[str, Any], float]:
    t0 = time.perf_counter_ns()
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        return resp.status, body, ms


async def _run_one(base_url: str, idx: int) -> dict[str, Any]:
    s1, created, ms1 = await asyncio.to_thread(
        _post_json,
        f"{base_url}/api/v1/sessions",
        {"preferred_language": "hinglish", "provider_stack": "aws", "consent_acknowledged": True},
    )
    sid = created["session_id"]
    tok = created["ws_token"]
    s2, msg, ms2 = await asyncio.to_thread(
        _post_json,
        f"{base_url}/api/v1/sessions/{sid}/message",
        {"text": "Senior citizen FD interest rate kya hai?"},
        {"X-Session-Token": tok},
    )
    s3, _end, ms3 = await asyncio.to_thread(
        _post_json,
        f"{base_url}/api/v1/sessions/{sid}/end",
        {},
        {"X-Session-Token": tok},
    )
    return {
        "worker": idx,
        "ok": (s1 == 200 and s2 == 200 and s3 == 200 and "2026-04-23" in msg.get("reply_text", "")),
        "session_id": sid,
        "create_ms": round(ms1, 1),
        "turn_ms": round(ms2, 1),
        "end_ms": round(ms3, 1),
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description="AU Vaani concurrency smoke test")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--concurrency", type=int, default=12)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    t0 = time.perf_counter_ns()
    results = await asyncio.gather(*(_run_one(base, i) for i in range(args.concurrency)), return_exceptions=True)
    wall_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 1)

    passed = sum(1 for r in results if isinstance(r, dict) and r.get("ok"))
    turn_times = sorted(r["turn_ms"] for r in results if isinstance(r, dict))
    p50 = turn_times[len(turn_times) // 2] if turn_times else 0.0
    p95 = turn_times[max(0, int(0.95 * len(turn_times)) - 1)] if turn_times else 0.0
    print(f"[LOAD SMOKE] {passed}/{args.concurrency} passed in {wall_ms} ms | turn p50={p50} ms | p95={p95} ms")
    for r in results:
        if not (isinstance(r, dict) and r.get("ok")):
            print("  [FAIL]", r)
    return 0 if passed == args.concurrency else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
