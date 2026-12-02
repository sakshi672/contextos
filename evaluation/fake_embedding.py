"""Deterministic hashed bag-of-words vectors for exercising the hybrid code path.

NOT a semantic model: two texts are similar only when they share words. Use it to test
plumbing (fusion, passages, filters, labels), never to measure retrieval quality.
"""

import hashlib
import math
import re

DIMENSIONS = 1536


def fake_embedding(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        vector[int(hashlib.sha1(word.encode()).hexdigest(), 16) % (DIMENSIONS - 1)] += 1.0
    vector[-1] = 0.01  # keeps every vector nonzero so cosine distance is defined
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


def fake_embed(text: str) -> tuple[list[float], int]:
    return fake_embedding(text), max(1, len(text) // 4)


def fake_embed_many(texts: list[str]) -> tuple[list[list[float]], int]:
    return [fake_embedding(text) for text in texts], sum(max(1, len(text) // 4) for text in texts)
