import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Type, TypeVar

import httpx
from pydantic import BaseModel

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    provider: str = "mock"
    model: str = "mock-deterministic"


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    text = text.strip()
    if text and not text.startswith("{") and "{" in text and "}" in text:
        start = text.find("{")
        end = text.rfind("}")
        if start < end:
            text = text[start : end + 1]
    return text.strip()


def _fit_dimension(vec: List[float], target_dim: int) -> List[float]:
    """Deterministically fit any embedding vector into target_dim (384) and L2-normalize."""
    if not vec:
        out = [0.0] * target_dim
        out[0] = 1.0
        return out

    if len(vec) == target_dim:
        out = [float(x) for x in vec]
    elif len(vec) > target_dim:
        # Fold excess dimensions evenly to preserve signal across full vector
        out = [0.0] * target_dim
        for i, val in enumerate(vec):
            out[i % target_dim] += float(val)
    else:
        out = [float(x) for x in vec] + [0.0] * (target_dim - len(vec))

    norm = math.sqrt(sum(x * x for x in out))
    if norm > 1e-9:
        return [round(x / norm, 6) for x in out]
    out = [0.0] * target_dim
    out[0] = 1.0
    return out


class ModelProvider:
    """Pluggable LLM & embedding provider supporting:
    - mock: deterministic offline mode (default in CI/tests)
    - ollama: local Ollama server (e.g. gemma4 + bge-small-en-v1.5 on 16GB Mac)
    - litellm: OpenAI-compatible LiteLLM Proxy gateway (routes to Ollama or GCP Vertex AI)
    """

    def __init__(
        self,
        mode: str = "mock",
        base_url: str = "http://localhost:11434",
        api_key: str = "",
        llm_model: str = "gemma4",
        embedding_model: str = "bge-small-en-v1.5",
        dimension: int = 384,
        timeout_seconds: float = 60.0,
        sync_transport: Optional[httpx.BaseTransport] = None,
        async_transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.mode = mode.lower().strip()
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.llm_model = llm_model
        self.embedding_model = embedding_model
        self.dimension = dimension
        self.timeout_seconds = timeout_seconds
        self._sync_transport = sync_transport
        self._async_transport = async_transport

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _mock_embedding(self, text: str) -> List[float]:
        if not text:
            vec = [0.0] * self.dimension
            vec[0] = 1.0
            return vec

        tokens = re.findall(r"[a-z0-9]+", text.lower())
        if not tokens:
            vec = [0.0] * self.dimension
            vec[0] = 1.0
            return vec

        vec = [0.0] * self.dimension
        for token in tokens:
            h = hashlib.sha256(token.encode("utf-8")).digest()
            for i in range(0, min(len(h), 32)):
                idx = (h[i] * 31 + i) % self.dimension
                val = ((h[i] % 25) - 12) / 12.0
                vec[idx] += val

        return _fit_dimension(vec, self.dimension)

    def get_embedding(self, text: str) -> List[float]:
        """Generate a 384-dimensional normalized vector (sync for CorpusService/RetrievalService)."""
        if self.mode == "mock":
            return self._mock_embedding(text)

        if self.mode in {"ollama", "litellm"}:
            with httpx.Client(timeout=self.timeout_seconds, transport=self._sync_transport) as client:
                # OpenAI-compatible endpoint supported by both Ollama and LiteLLM Proxy
                resp = client.post(
                    f"{self.base_url}/v1/embeddings",
                    headers=self._headers(),
                    json={"model": self.embedding_model, "input": text},
                )
                if resp.status_code == 404 and self.mode == "ollama":
                    # Fallback to Ollama native /api/embed endpoint
                    resp = client.post(
                        f"{self.base_url}/api/embed",
                        headers=self._headers(),
                        json={"model": self.embedding_model, "input": text},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    raw_vec = data["embeddings"][0]
                    return _fit_dimension(raw_vec, self.dimension)

                resp.raise_for_status()
                data = resp.json()
                raw_vec = data["data"][0]["embedding"]
                return _fit_dimension(raw_vec, self.dimension)

        raise ValueError(f"Unsupported llm_provider mode: {self.mode}")

    async def aget_embedding(self, text: str) -> List[float]:
        """Async embedding call for Ollama / LiteLLM."""
        if self.mode == "mock":
            return self._mock_embedding(text)

        if self.mode in {"ollama", "litellm"}:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.post(
                    f"{self.base_url}/v1/embeddings",
                    headers=self._headers(),
                    json={"model": self.embedding_model, "input": text},
                )
                if resp.status_code == 404 and self.mode == "ollama":
                    resp = await client.post(
                        f"{self.base_url}/api/embed",
                        headers=self._headers(),
                        json={"model": self.embedding_model, "input": text},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    return _fit_dimension(data["embeddings"][0], self.dimension)

                resp.raise_for_status()
                data = resp.json()
                return _fit_dimension(data["data"][0]["embedding"], self.dimension)

        raise ValueError(f"Unsupported llm_provider mode: {self.mode}")

    async def agenerate_chat(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: Optional[Type[T]] = None,
        temperature: float = 0.0,
    ) -> Tuple[Any, TokenUsage]:
        """Call local Ollama / LiteLLM chat completions with optional Pydantic JSON validation
        and token/cost accounting."""
        if self.mode == "mock":
            usage = TokenUsage(provider="mock", model="mock-deterministic", estimated_cost_usd=0.0)
            if response_schema is not None:
                return response_schema.model_construct(), usage
            return "Mock deterministic response.", usage

        if self.mode in {"ollama", "litellm"}:
            payload: Dict[str, Any] = {
                "model": self.llm_model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            if response_schema is not None:
                payload["response_format"] = {"type": "json_object"}

            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.post(
                    f"{self.base_url}/v1/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
                if resp.status_code in {400, 501} and "response_format" in payload:
                    # Some local runners (e.g. Ollama gemma4) return 501 "structured output is unavailable"
                    # when response_format is set; retry relying on prompt + Pydantic JSON validation.
                    fallback_payload = {k: v for k, v in payload.items() if k != "response_format"}
                    resp = await client.post(
                        f"{self.base_url}/v1/chat/completions",
                        headers=self._headers(),
                        json=fallback_payload,
                    )
                if resp.status_code == 404 and self.mode == "ollama":
                    native_payload: Dict[str, Any] = {
                        "model": self.llm_model,
                        "stream": False,
                        "options": {"temperature": temperature},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    resp = await client.post(
                        f"{self.base_url}/api/chat",
                        headers=self._headers(),
                        json=native_payload,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    content = data["message"]["content"]
                    prompt_toks = int(data.get("prompt_eval_count", 0))
                    comp_toks = int(data.get("eval_count", 0))
                    total_toks = prompt_toks + comp_toks
                else:
                    resp.raise_for_status()
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    raw_usage = data.get("usage") or {}
                    prompt_toks = int(raw_usage.get("prompt_tokens", 0))
                    comp_toks = int(raw_usage.get("completion_tokens", 0))
                    total_toks = int(raw_usage.get("total_tokens", prompt_toks + comp_toks))

            # Local Ollama costs $0.00; LiteLLM can return x-litellm-response-cost header
            cost_header = resp.headers.get("x-litellm-response-cost")
            est_cost = float(cost_header) if cost_header else 0.0

            usage = TokenUsage(
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                total_tokens=total_toks,
                estimated_cost_usd=round(est_cost, 6),
                provider=self.mode,
                model=self.llm_model,
            )

            if response_schema is not None:
                cleaned = _strip_json_fences(content)
                parsed = response_schema.model_validate(json.loads(cleaned))
                return parsed, usage
            return content, usage

        raise ValueError(f"Unsupported llm_provider mode: {self.mode}")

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


def get_model_provider(force_reload: bool = False) -> ModelProvider:
    global _default_provider
    if _default_provider is None or force_reload:
        s = get_settings()
        _default_provider = ModelProvider(
            mode=s.llm_provider,
            base_url=s.llm_base_url,
            api_key=s.llm_api_key,
            llm_model=s.llm_model,
            embedding_model=s.embedding_model,
            dimension=384,
            timeout_seconds=s.llm_timeout_seconds,
        )
    return _default_provider
