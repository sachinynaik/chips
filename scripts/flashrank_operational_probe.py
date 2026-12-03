"""Exercise FlashRank cold-cache, cache-reuse, concurrency, and warm latency paths.

This is an opt-in operational probe, not part of the regular unit-test suite:
it downloads model weights into a disposable workspace-local cache on first run.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from chips.compiler.models import RankedSignal, SoftContextItem
from chips.compiler.reranker import RerankerConfig, rerank


QUERY = "Where is bearer-token authentication validated?"
ITEMS = [
    SoftContextItem(
        "auth",
        "file",
        "Authentication validates bearer tokens before serving requests.",
        0.30,
    ),
    SoftContextItem("css", "file", "The stylesheet sets button colors and spacing.", 0.90),
]


def _run_rerank(cache_dir: Path) -> list[float | str]:
    signals = [RankedSignal(item.item_id, "file", item.score, {}) for item in ITEMS]
    ranked_signals, ranked_items = rerank(
        QUERY,
        signals,
        ITEMS,
        config=RerankerConfig(cache_dir=str(cache_dir)),
    )
    if ranked_items[0].item_id != "auth":
        raise RuntimeError(f"reranker returned unexpected top item: {ranked_items[0].item_id}")
    auth_signal = next(signal for signal in ranked_signals if signal.item_id == "auth")
    rerank_score = auth_signal.signal_breakdown.get("rerank_score")
    if rerank_score is None:
        raise RuntimeError("reranker returned an unavailable or error fallback")
    return [ranked_items[0].item_id, ranked_items[0].score, rerank_score]


def _child(cache_dir: Path, *, offline: bool) -> dict[str, float | str]:
    environment = os.environ.copy()
    if offline:
        environment.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, __file__, "--single", str(cache_dir)],
        capture_output=True,
        text=True,
        env=environment,
    )
    if result.returncode:
        raise RuntimeError(
            "FlashRank child process failed: "
            f"stdout={result.stdout!r}, stderr={result.stderr!r}"
        )
    payload = json.loads(result.stdout)
    payload["stderr"] = result.stderr.strip()
    payload["elapsed_ms"] = round((time.perf_counter() - started) * 1_000, 2)
    return payload


def _workspace_probe_cache() -> Path:
    root = Path.cwd().resolve()
    cache = (root / ".pytest_tmp" / f"flashrank-operational-{uuid.uuid4().hex}").resolve()
    if root not in cache.parents or not cache.name.startswith("flashrank-operational-"):
        raise RuntimeError("refusing to create a probe cache outside the workspace")
    cache.mkdir(parents=True)
    return cache


def _remove_probe_cache(cache: Path) -> None:
    root = Path.cwd().resolve()
    if root not in cache.resolve().parents or not cache.name.startswith("flashrank-operational-"):
        raise RuntimeError("refusing to remove a cache outside the workspace")
    shutil.rmtree(cache)


def run_probe() -> dict[str, object]:
    cache = _workspace_probe_cache()
    try:
        cold = _child(cache, offline=False)
        cached_files = sum(1 for path in cache.rglob("*") if path.is_file())
        if cached_files == 0:
            entries = [path.name for path in cache.iterdir()]
            raise RuntimeError(
                "cold start returned successfully but left no model cache: "
                f"cache={cache!s}, entries={entries!r}, child={cold!r}"
            )

        reused_offline = _child(cache, offline=True)

        with ThreadPoolExecutor(max_workers=8) as executor:
            concurrent_results = list(executor.map(lambda _: _run_rerank(cache), range(8)))
        if any(result[0] != "auth" for result in concurrent_results):
            raise RuntimeError("a concurrent rerank returned an incorrect top item")

        warm_ms: list[float] = []
        for _ in range(30):
            started = time.perf_counter()
            _run_rerank(cache)
            warm_ms.append((time.perf_counter() - started) * 1_000)

        ordered = sorted(warm_ms)
        return {
            "model": RerankerConfig().model_name,
            "cold_start_ms": cold["elapsed_ms"],
            "offline_cache_reuse_ms": reused_offline["elapsed_ms"],
            "cached_files": cached_files,
            "concurrent_calls": len(concurrent_results),
            "warm_p50_ms": round(median(warm_ms), 2),
            "warm_p95_ms": round(ordered[round((len(ordered) - 1) * 0.95)], 2),
        }
    finally:
        _remove_probe_cache(cache)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--single", type=Path)
    arguments = parser.parse_args()
    if arguments.single:
        top_item, top_score, rerank_score = _run_rerank(arguments.single)
        print(
            json.dumps(
                {
                    "top_item": top_item,
                    "top_score": top_score,
                    "rerank_score": rerank_score,
                }
            )
        )
        return
    print(json.dumps(run_probe(), indent=2))


if __name__ == "__main__":
    main()
