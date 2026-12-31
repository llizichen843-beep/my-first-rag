"""Hybrid BM25 + TF-IDF retrieval with rank fusion and diversification.

An optional embedding provider adds a third ranking signal, fused with the
other two by the same Reciprocal Rank Fusion.  With no provider configured
(the default) the search path is exactly the original two-signal one: same
candidates, same scores, same ordering, and ``SearchResult.as_dict()``
carries no embedding field.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from .chunking import Chunk
from .embedding import EmbeddingProvider, validate_embedding_vectors
from .tokenizer import meaningful_tokens, tokenize


@dataclass(frozen=True)
class SearchResult:
    chunk: Chunk
    score: float
    bm25: float
    tfidf: float
    matched_terms: tuple[str, ...]
    coverage: float
    # Cosine similarity from the embedding signal; None when no embedding
    # provider is configured, so unconfigured results are unchanged.
    embedding: float | None = None

    def as_dict(self) -> dict:
        result = {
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
        if self.embedding is not None:
            result["embedding"] = round(self.embedding, 4)
        return result


class HybridRetriever:
    """An in-memory index rebuilt from the SQLite store.

    BM25 is strong on exact terms and names; TF-IDF cosine is strong on
    overall topical similarity.  Reciprocal Rank Fusion combines the two
    rankings without needing their raw scores to share a scale, then Maximal
    Marginal Relevance keeps the final list from being five near-duplicates.

    Passing ``embedding_provider`` adds a third, vector-cosine ranking to
    the fusion (weight ``embedding_weight`` relative to 1.0 for each lexical
    signal; only cosines above ``embedding_min_score`` count).  Unlike the
    lexical signals, the embedding signal scores every chunk, so a chunk
    with no shared query terms can still be retrieved — that is the point
    of a semantic provider, and also why it costs O(chunks x dimensions)
    per query at personal-knowledge-base scale.  Chunk vectors are computed
    once when the retriever is built (in memory only, never persisted) and
    recomputed whenever the engine refreshes its index.  With no provider,
    behaviour is identical to the original two-signal retriever.
    """

    def __init__(
        self,
        chunks: list[Chunk],
        *,
        embedding_provider: EmbeddingProvider | None = None,
        embedding_weight: float = 1.0,
        embedding_min_score: float = 0.0,
    ):
        if (
            isinstance(embedding_weight, bool)
            or not isinstance(embedding_weight, (int, float))
            or not math.isfinite(embedding_weight)
            or embedding_weight <= 0
        ):
            raise ValueError("embedding_weight must be a positive finite number")
        if (
            isinstance(embedding_min_score, bool)
            or not isinstance(embedding_min_score, (int, float))
            or not math.isfinite(embedding_min_score)
            or not 0.0 <= embedding_min_score < 1.0
        ):
            raise ValueError("embedding_min_score must satisfy 0 <= score < 1")
        self.embedding_provider = embedding_provider
        self.embedding_weight = float(embedding_weight)
        self.embedding_min_score = float(embedding_min_score)
        self._embedding_vectors: list[tuple[float, ...]] = []
        self._embedding_norms: list[float] = []
        self._embedding_dimension: int | None = None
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
        if embedding_provider is not None and chunks:
            texts = [
                f"{chunk.title} {chunk.heading} {chunk.heading} {chunk.text}"
                for chunk in chunks
            ]
            vectors = self._embed(texts, context="embedding provider (indexing)")
            self._embedding_vectors = vectors
            self._embedding_dimension = len(vectors[0])
            self._embedding_norms = [
                math.sqrt(sum(value * value for value in vector))
                for vector in vectors
            ]

    @property
    def has_embedding(self) -> bool:
        return self.embedding_provider is not None

    def _embed(
        self, texts: list[str], *, context: str
    ) -> list[tuple[float, ...]]:
        assert self.embedding_provider is not None
        try:
            raw = self.embedding_provider.embed(texts)
        except Exception as exc:
            raise RuntimeError(f"{context} failed: {exc}") from exc
        return validate_embedding_vectors(
            raw,
            expected_count=len(texts),
            expected_dimension=self._embedding_dimension,
            context=context,
        )

    def _embedding_scores(self, query: str) -> dict[int, float]:
        if self.embedding_provider is None or not self._embedding_vectors:
            return {}
        query_vector = self._embed([query], context="embedding provider (query)")[0]
        query_norm = math.sqrt(sum(value * value for value in query_vector))
        if not query_norm:
            return {}
        scores: dict[int, float] = {}
        for index, vector in enumerate(self._embedding_vectors):
            norm = self._embedding_norms[index]
            if not norm:
                continue
            cosine = (
                sum(q * v for q, v in zip(query_vector, vector))
                / (query_norm * norm)
            )
            if cosine > self.embedding_min_score:
                scores[index] = cosine
        return scores

    def _tf_weight(self, term: str, count: int) -> float:
        return (1.0 + math.log(count)) * self._tfidf_idf.get(term, 0.0)

    def search(self, query: str, *, top_k: int = 5) -> list[SearchResult]:
        # Mirror evaluate(): bool silently acted as 1, a float such as
        # 2.5 returned 3 results (len(selected) < 2.5) while 5.5 crashed
        # slicing the pool, and nan/inf/str/None raised a bare TypeError
        # from the comparison or the slice instead of a clear ValueError.
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
            raise ValueError(f"top_k must be a positive integer: {top_k!r}")
        query_tokens = tokenize(query)
        if not self.chunks or not query.strip():
            return []
        if not query_tokens and self.embedding_provider is None:
            return []
        query_counts = Counter(query_tokens)
        candidates: set[int] = set()
        for term in query_counts:
            candidates.update(self._postings.get(term, ()))
        embedding_scores = self._embedding_scores(query)
        if not candidates and not embedding_scores:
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
        signals: list[tuple[dict[int, float], float]] = [
            (bm25_scores, 1.0),
            (tfidf_scores, 1.0),
        ]
        if self.embedding_provider is not None:
            signals.append((embedding_scores, self.embedding_weight))
        for scores, weight in signals:
            ranked = sorted(scores, key=scores.get, reverse=True)
            for rank, index in enumerate(ranked, start=1):
                fused[index] += weight / (60 + rank)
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
                    embedding=(
                        embedding_scores.get(index, 0.0)
                        if self.embedding_provider is not None
                        else None
                    ),
                )
            )
        return results

    def _similarity(self, left: int, right: int) -> float:
        a, b = set(self._counts[left]), set(self._counts[right])
        if not a or not b:
            return 0.0
        return len(a & b) / len(a | b)
