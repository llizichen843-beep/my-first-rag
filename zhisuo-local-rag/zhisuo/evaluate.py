"""Offline retrieval evaluation: Recall@k, MRR and keyword coverage."""

from __future__ import annotations

import json
from pathlib import Path

from .engine import ZhisuoEngine


def load_cases(path: str | Path) -> list[dict]:
    cases: list[dict] = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
        if not case.get("question"):
            raise ValueError(f"{path}:{line_number}: missing 'question'")
        cases.append(case)
    return cases


def evaluate(engine: ZhisuoEngine, cases: list[dict], *, top_k: int = 5) -> dict:
    if not cases:
        return {"cases": 0, "recall_at_k": 0.0, "mrr": 0.0, "keyword_hit_rate": 0.0, "details": []}
    hits = 0
    reciprocal_rank_sum = 0.0
    keyword_cases = keyword_hits = 0
    details: list[dict] = []
    for case in cases:
        results = engine.search(case["question"], top_k=top_k)
        sources = [result.chunk.source for result in results]
        expected = [str(item) for item in case.get("expected_sources", [])]
        rank = None
        for position, source in enumerate(sources, start=1):
            if any(expected_source in source for expected_source in expected):
                rank = position
                break
        if rank is not None:
            hits += 1
            reciprocal_rank_sum += 1.0 / rank
        keywords = [str(item) for item in case.get("expected_keywords", [])]
        keyword_hit = None
        if keywords:
            keyword_cases += 1
            joined = "\n".join(result.chunk.text for result in results)
            keyword_hit = any(keyword in joined for keyword in keywords)
            keyword_hits += int(keyword_hit)
        details.append(
            {
                "question": case["question"],
                "expected_sources": expected,
                "retrieved_sources": sources,
                "rank": rank,
                "keyword_hit": keyword_hit,
            }
        )
    return {
        "cases": len(cases),
        "top_k": top_k,
        "recall_at_k": round(hits / len(cases), 4),
        "mrr": round(reciprocal_rank_sum / len(cases), 4),
        "keyword_hit_rate": round(keyword_hits / keyword_cases, 4) if keyword_cases else None,
        "details": details,
    }
