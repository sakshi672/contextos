"""Narrow model-provider boundary. No memory leaves the server without account opt-in.

The provider is selected by CONTEXT_OS_AI_PROVIDER (default "openai"). Model names come
from settings: CONTEXT_OS_AI_EMBEDDING_MODEL (default text-embedding-3-small) and
CONTEXT_OS_AI_ANSWER_MODEL, which deliberately has no default. Without an answer model,
answer tasks report AI as unavailable while embedding-based search can still work.
Settings are read at call time so a restart is the only deployment step.
"""

import json
import os
from typing import Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
# Stored vectors (memory and passage embeddings) and the HNSW index use this width.
# A model with a different width needs a migration, not just a setting change.
EMBEDDING_DIMENSIONS = 1536
MAX_EMBED_BATCH = 64

Task = Literal["embedding", "answer"]


class ProviderError(Exception):
    pass


class Provider(Protocol):
    name: str

    def available(self) -> bool: ...

    def embed_many(self, model: str, texts: list[str]) -> tuple[list[list[float]], int]: ...

    def generate(self, model: str, instructions: str, prompt: str, schema: dict,
                 max_output_tokens: int) -> tuple[dict, int, int]: ...


class OpenAIProvider:
    name = "openai"

    @staticmethod
    def _key() -> str:
        return os.environ.get("CONTEXT_OS_OPENAI_API_KEY", "").strip()

    def available(self) -> bool:
        return bool(self._key())

    def _post(self, path: str, payload: dict) -> dict:
        key = self._key()
        if not key:
            raise ProviderError("AI provider is not configured on this server")
        request = Request("https://api.openai.com/v1/" + path,
                          data=json.dumps(payload).encode("utf-8"), method="POST",
                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=40) as response:
                return json.load(response)
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            raise ProviderError("AI provider request failed") from exc

    def embed_many(self, model: str, texts: list[str]) -> tuple[list[list[float]], int]:
        data = self._post("embeddings", {"model": model, "input": texts,
                                         "encoding_format": "float", "dimensions": EMBEDDING_DIMENSIONS})
        try:
            rows = sorted(data["data"], key=lambda row: row["index"])
            vectors = [row["embedding"] for row in rows]
            return vectors, data["usage"]["total_tokens"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("AI provider returned an invalid embedding") from exc

    def generate(self, model: str, instructions: str, prompt: str, schema: dict,
                 max_output_tokens: int) -> tuple[dict, int, int]:
        data = self._post("responses", {"model": model, "instructions": instructions,
                                        "input": prompt, "store": False, "max_output_tokens": max_output_tokens,
                                        "text": {"format": {"type": "json_schema", "name": "grounded_answer",
                                                            "schema": schema, "strict": True}}})
        try:
            if data["status"] != "completed":
                raise ValueError("Incomplete response")
            parts = [part["text"] for item in data["output"] if item.get("type") == "message"
                     for part in item.get("content", []) if part.get("type") == "output_text"]
            result = json.loads("".join(parts))
            return result, data["usage"]["input_tokens"], data["usage"]["output_tokens"]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("AI provider returned an invalid answer") from exc


# Add a local or second cloud provider here; it must implement Provider.
PROVIDERS: dict[str, type] = {"openai": OpenAIProvider}


def provider_name() -> str:
    return os.environ.get("CONTEXT_OS_AI_PROVIDER", "openai").strip().lower() or "openai"


def provider() -> Provider | None:
    factory = PROVIDERS.get(provider_name())
    return factory() if factory else None


def embedding_model() -> str:
    return os.environ.get("CONTEXT_OS_AI_EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL


def answer_model() -> str | None:
    return os.environ.get("CONTEXT_OS_AI_ANSWER_MODEL", "").strip() or None


def configured(task: Task = "embedding") -> bool:
    selected = provider()
    if selected is None or not selected.available():
        return False
    return task == "embedding" or answer_model() is not None


def embed_many(texts: list[str]) -> tuple[list[list[float]], int]:
    if not texts:
        return [], 0
    if len(texts) > MAX_EMBED_BATCH:
        raise ValueError("Embedding batch is too large")
    selected = provider()
    if selected is None:
        raise ProviderError("AI provider is not configured on this server")
    # Defence in depth: callers already redact, but nothing with a likely secret leaves here.
    from .secret_scan import redact
    vectors, tokens = selected.embed_many(embedding_model(), [redact(text) for text in texts])
    if len(vectors) != len(texts) or any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
        raise ProviderError("AI provider returned an invalid embedding")
    return vectors, tokens


def embed(text: str) -> tuple[list[float], int]:
    vectors, tokens = embed_many([text])
    return vectors[0], tokens


def generate(instructions: str, prompt: str, schema: dict, max_output_tokens: int = 1200) -> tuple[dict, int, int]:
    selected, model = provider(), answer_model()
    if selected is None or model is None:
        raise ProviderError("AI answers are not configured on this server")
    from .secret_scan import redact
    return selected.generate(model, instructions, redact(prompt), schema, max_output_tokens)


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(str(value) for value in vector) + "]"
