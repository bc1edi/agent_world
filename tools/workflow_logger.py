#!/usr/bin/env python3
"""Append structured entries to docs/v0.1-build-log/WORKFLOW_LOG.jsonl for YouTube tutorial production."""
import json
import sys
import time
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parent.parent / "docs" / "v0.1-build-log" / "WORKFLOW_LOG.jsonl"


def log_event(phase, step, actor, model_tier, difficulty, summary, files=None, metrics=None, visual=None):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "version": "0.1.0",
        "phase": phase,
        "step": step,
        "actor": actor,
        "model_tier": model_tier,
        "difficulty": difficulty,
        "summary": summary,
        "files": files or [],
    }
    if metrics:
        entry["metrics"] = metrics
    if visual:
        entry["visual"] = visual
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


if __name__ == "__main__":
    if len(sys.argv) >= 7:
        files = sys.argv[7].split(",") if len(sys.argv) > 7 and sys.argv[7] else []
        log_event(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6], files)
