"""知索 Zhisuo — a local-first, citation-first Chinese knowledge engine."""

from .answer import Answer
from .embedding import EmbeddingProvider, HashingFeatureEmbedder
from .engine import ZhisuoEngine
from .retrieval import HybridRetriever, SearchResult
from .store import KnowledgeStore

__all__ = [
    "Answer",
    "EmbeddingProvider",
    "HashingFeatureEmbedder",
    "HybridRetriever",
    "KnowledgeStore",
    "SearchResult",
    "ZhisuoEngine",
]
__version__ = "0.1.0"
