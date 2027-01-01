"""Citation-first answer synthesis.

The default mode is extractive: every sentence in the answer is copied from a
retrieved chunk and carries a citation, so it cannot invent facts.  When the
evidence is weak the engine abstains instead of guessing.  An optional
OpenAI-compatible chat endpoint can rewrite the same evidence more fluently.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from .retrieval import SearchResult
from .tokenizer import meaningful_tokens, tokenize

_SENTENCE_RE = re.compile(r"[^。！？!?\n]+[。！？!?]?")


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    confidence: str  # high | medium | low | insufficient
    citations: tuple[dict, ...]
    mode: str = "extractive"

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.text,
            "confidence": self.confidence,
            "mode": self.mode,
            "citations": list(self.citations),
        }


def _sentences(text: str) -> list[str]:
    cleaned = re.sub(r"^\s*[-*+>]\s*", "", text, flags=re.MULTILINE)
    return [s.strip(" \t") for s in _SENTENCE_RE.findall(cleaned) if len(s.strip()) >= 6]


def _confidence(results: list[SearchResult]) -> str:
    if not results:
        return "insufficient"
    top = results[0]
    if top.coverage >= 0.55 and top.bm25 >= 1.0:
        return "high"
    if top.coverage >= 0.3:
        return "medium"
    if top.coverage >= 0.15:
        return "low"
    # A chunk found only through the embedding signal has zero lexical
    # coverage by construction.  A very high cosine is enough to answer
    # cautiously ("low") instead of abstaining; the threshold is a
    # heuristic, since cosine scales differ between providers, so it is
    # deliberately conservative and never raises confidence above "low"
    # on embedding evidence alone.
    if top.embedding is not None and top.embedding >= 0.6:
        return "low"
    return "insufficient"


def extractive_answer(question: str, results: list[SearchResult], *, max_sentences: int = 5) -> Answer:
    # max_sentences=0/-1 used to return one sentence anyway (the
    # length check runs after appending), and bool/float slipped
    # through as 1/2.5; require a positive int.
    if isinstance(max_sentences, bool) or not isinstance(max_sentences, int) or max_sentences < 1:
        raise ValueError("max_sentences 必须是大于等于 1 的整数")
    confidence = _confidence(results)
    if confidence == "insufficient":
        return Answer(
            question=question,
            text="我在现有资料里没有找到足够证据回答这个问题。可以换个说法再问，或先把相关文档加入知识库。",
            confidence=confidence,
            citations=(),
        )

    query_terms = meaningful_tokens(question)
    scored: list[tuple[float, int, int, str]] = []
    for result_index, result in enumerate(results):
        for sentence_index, sentence in enumerate(_sentences(result.chunk.text)):
            sentence_terms = set(tokenize(sentence))
            overlap = query_terms & sentence_terms
            if not overlap and result_index > 0:
                continue
            phrase_bonus = sum(2.0 for term in overlap if len(term) >= 2)
            score = phrase_bonus + len(overlap) + result.coverage * 3
            score -= min(len(sentence) / 220.0, 1.0)
            score -= sentence_index * 0.03
            scored.append((score, result_index, sentence_index, sentence))

    scored.sort(key=lambda item: item[0], reverse=True)
    chosen: list[tuple[int, str]] = []
    chosen_term_sets: list[set[str]] = []
    for _, result_index, _, sentence in scored:
        terms = set(tokenize(sentence))
        if any(
            terms and chosen_terms and len(terms & chosen_terms) / len(terms | chosen_terms) > 0.82
            for chosen_terms in chosen_term_sets
        ):
            continue
        chosen.append((result_index, sentence))
        chosen_term_sets.append(terms)
        if len(chosen) >= max_sentences:
            break

    if not chosen:  # fall back to the top chunk itself
        snippet = results[0].chunk.text.strip().replace("\n", " ")[:360]
        chosen = [(0, snippet)]

    lines = ["根据知识库中的资料："]
    for result_index, sentence in chosen:
        lines.append(f"- {sentence} [{result_index + 1}]")
    cited = sorted({result_index for result_index, _ in chosen})
    citations = tuple(
        {"index": i + 1, **results[i].as_dict()} for i in cited
    )
    return Answer(question, "\n".join(lines), confidence, citations)


def llm_answer(question: str, results: list[SearchResult]) -> Answer:
    """Rewrite retrieved evidence with an OpenAI-compatible endpoint.

    Configuration comes only from environment variables, never from code:
    ``ZHISUO_LLM_API_KEY``, ``ZHISUO_LLM_MODEL`` and optionally
    ``ZHISUO_LLM_BASE_URL`` (default ``https://api.openai.com/v1``).
    Any failure falls back to the extractive answer.
    """
    fallback = extractive_answer(question, results)
    api_key = os.environ.get("ZHISUO_LLM_API_KEY", "").strip()
    model = os.environ.get("ZHISUO_LLM_MODEL", "").strip()
    if not api_key or not model or fallback.confidence == "insufficient":
        return fallback
    base_url = os.environ.get("ZHISUO_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    evidence = "\n\n".join(
        f"[{i + 1}] {result.chunk.citation()}\n{result.chunk.text}"
        for i, result in enumerate(results)
    )
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是一个严谨的知识库问答助手。只能使用用户提供的证据回答；"
                    "每个关键结论后标注 [编号] 引用；证据不足时明确说明，不要编造。"
                ),
            },
            {"role": "user", "content": f"问题：{question}\n\n证据：\n{evidence}"},
        ],
    }
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
        # OpenAI-compatible endpoints do not all fail politely: some return
        # HTTP 200 with content=null (e.g. a refusal / tool-call-only reply),
        # a list of content parts, or an error-shaped body.  Indexing blindly
        # raised TypeError/AttributeError for those, breaking the documented
        # "any failure falls back" contract, so validate the shape first.
        content = data["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            return fallback
        text = content.strip()
    except (
        urllib.error.URLError,
        TimeoutError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
    ):
        return fallback
    if not text:
        return fallback
    return Answer(question, text, fallback.confidence, fallback.citations, mode="llm")
