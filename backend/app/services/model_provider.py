import hashlib
import math
import re
from typing import List, Optional, Type, TypeVar, Any
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

class ModelProvider:
    """Pluggable model provider supporting offline deterministic mock mode and live providers."""

    def __init__(self, mode: str = "mock", dimension: int = 384):
        self.mode = mode
        self.dimension = dimension

    def get_embedding(self, text: str) -> List[float]:
        """Generate a 384-dimensional normalized vector.
        In mock mode, constructs a deterministic pseudo-semantic vector based on token hashes
        so that texts sharing key terms have higher cosine similarity."""
        if not text:
            vec = [0.0] * self.dimension
            vec[0] = 1.0
            return vec

        # Tokenize words
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        if not tokens:
            vec = [0.0] * self.dimension
            vec[0] = 1.0
            return vec

        vec = [0.0] * self.dimension
        for token in tokens:
            # Deterministic token projection using SHA-256
            h = hashlib.sha256(token.encode("utf-8")).digest()
            # Spread across dimension
            for i in range(0, min(len(h), 32)):
                idx = (h[i] * 31 + i) % self.dimension
                val = ((h[i] % 25) - 12) / 12.0
                vec[idx] += val

        # L2 normalize
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 1e-9:
            vec = [round(x / norm, 6) for x in vec]
        else:
            vec = [0.0] * self.dimension
            vec[0] = 1.0

        return vec

    def cosine_similarity(self, v1: List[float], v2: List[float]) -> float:
        """Compute cosine similarity between two vectors."""
        if len(v1) != len(v2) or not v1:
            return 0.0
        dot = sum(a * b for a, b in zip(v1, v2))
        norm1 = math.sqrt(sum(a * a for a in v1))
        norm2 = math.sqrt(sum(b * b for b in v2))
        if norm1 < 1e-9 or norm2 < 1e-9:
            return 0.0
        return dot / (norm1 * norm2)

_default_provider: Optional[ModelProvider] = None

def get_model_provider() -> ModelProvider:
    global _default_provider
    if _default_provider is None:
        _default_provider = ModelProvider(mode="mock", dimension=384)
    return _default_provider
