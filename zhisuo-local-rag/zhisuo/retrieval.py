"""Hybrid BM25 + TF-IDF retrieval with rank fusion and diversification."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from .chunking import Chunk
from .tokenizer import meaningful_tokens, tokenize


@dataclass(frozen=True)
class SearchResult:
    chunk: Chunk
    score: float
    bm25: float
    tfidf: float
    matched_terms: tuple[str, ...]
    coverage: float

    def as_dict(self) -> dict:
        return {
            "source": self.chunk.source,
            "title": self.chunk.title,
            "heading": self.chunk.heading,
            "text": self.chunk.text,
            "start_line": self.chunk.start_line,
            "end_line": self.chunk.end_line,
            "page": self.chunk.page,
            "citation": self.chunk.citation(),
            "score": round(self.score, 6),
            "bm25": round(self.bm25, 4),
            "tfidf": round(self.tfidf, 4),
            "matched_terms": list(self.matched_terms),
            "coverage": round(self.coverage, 3),
        }


class HybridRetriever:
    """An in-memory index rebuilt from the SQLite store.

    BM25 is strong on exact terms and names; TF-IDF cosine is strong on
    overall topical similarity.  Reciprocal Rank Fusion combines the two
    rankings without needing their raw scores to share a scale, then Maximal
    Marginal Relevance keeps the final list from being five near-duplicates.
    """

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self._counts: list[Counter[str]] = []
        self._lengths: list[int] = []
        document_frequency: Counter[str] = Counter()
        for chunk in chunks:
            # Headings and titles are high-signal, so weight them by repetition.
            weighted = f"{chunk.title} {chunk.heading} {chunk.heading} {chunk.text}"
            counts = Counter(tokenize(weighted))
            self._counts.append(counts)
            self._lengths.append(sum(counts.values()))
            document_frequency.update(counts.keys())
        self._avg_length = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        total = len(chunks)
        self._bm25_idf = {
            term: math.log(1 + (total - df + 0.5) / (df + 0.5))
            for term, df in document_frequency.items()
        }
        self._tfidf_idf = {
            term: math.log((1 + total) / (1 + df)) + 1.0
            for term, df in document_frequency.items()
        }
        self._norms = [
            math.sqrt(sum((self._tf_weight(term, count) ** 2) for term, count in counts.items()))
            or 1.0
            for counts in self._counts
        ]
        self._postings: dict[str, list[int]] = defaultdict(list)
        for index, counts in enumerate(self._counts):
            for term in counts:
                self._postings[term].append(index)

    def _tf_weight(self, term: str, count: int) -> float:
        return (1.0 + math.log(count)) * self._tfidf_idf.get(term, 0.0)

    def search(self, query: str, *, top_k: int = 5) -> list[SearchResult]:
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        query_tokens = tokenize(query)
        if not query_tokens or not self.chunks:
            return []
        query_counts = Counter(query_tokens)
        candidates: set[int] = set()
        for term in query_counts:
            candidates.update(self._postings.get(term, ()))
        if not candidates:
            return []

        query_vector = {
            term: self._tf_weight(term, count) for term, count in query_counts.items()
        }
        query_norm = math.sqrt(sum(value * value for value in query_vector.values())) or 1.0
        meaningful = meaningful_tokens(query)

        bm25_scores: dict[int, float] = {}
        tfidf_scores: dict[int, float] = {}
        k1, b = 1.5, 0.75
        for index in candidates:
            counts = self._counts[index]
            length = self._lengths[index] or 1
            bm25 = 0.0
            dot = 0.0
            for term, query_weight in query_vector.items():
                frequency = counts.get(term, 0)
                if not frequency:
                    continue
                denominator = frequency + k1 * (1 - b + b * length / (self._avg_length or 1))
                bm25 += self._bm25_idf.get(term, 0.0) * frequency * (k1 + 1) / denominator
                dot += query_weight * self._tf_weight(term, frequency)
            if bm25 > 0:
                bm25_scores[index] = bm25
            cosine = dot / (query_norm * self._norms[index])
            if cosine > 0:
                tfidf_scores[index] = cosine

        fused: dict[int, float] = defaultdict(float)
        for scores in (bm25_scores, tfidf_scores):
            ranked = sorted(scores, key=scores.get, reverse=True)
            for rank, index in enumerate(ranked, start=1):
                fused[index] += 1.0 / (60 + rank)
        if not fused:
            return []

        pool = sorted(fused, key=fused.get, reverse=True)[: max(top_k * 8, 30)]
        max_score = max(fused[index] for index in pool) or 1.0
        selected: list[int] = []
        while pool and len(selected) < top_k:
            best_index = None
            best_value = -math.inf
            for index in pool:
                relevance = fused[index] / max_score
                redundancy = max(
                    (self._similarity(index, chosen) for chosen in selected),
                    default=0.0,
                )
                value = 0.78 * relevance - 0.22 * redundancy
                if value > best_value:
                    best_value, best_index = value, index
            assert best_index is not None
            selected.append(best_index)
            pool.remove(best_index)

        results: list[SearchResult] = []
        for index in selected:
            chunk = self.chunks[index]
            present = set(self._counts[index])
            matched = tuple(sorted(meaningful & present, key=len, reverse=True))
            coverage = (len(meaningful & present) / len(meaningful)) if meaningful else 0.0
            results.append(
                SearchResult(
                    chunk=chunk,
                    score=fused[index],
                    bm25=bm25_scores.get(index, 0.0),
                    tfidf=tfidf_scores.get(index, 0.0),
                    matched_terms=matched,
                    coverage=coverage,
                )
            )
        return results

    def _similarity(self, left: int, right: int) -> float:
        a, b = set(self._counts[left]), set(self._counts[right])
        if not a or not b:
            return 0.0
        return len(a & b) / len(a | b)
