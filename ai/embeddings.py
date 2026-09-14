"""Local Ollama embeddings for semantic document similarity."""
import math
import os

import ollama
from dotenv import load_dotenv

from .paths import PROJECT_ROOT
from .telemetry import tracked_model_call

load_dotenv(PROJECT_ROOT / ".env")

EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "qwen3-embedding:0.6b")


def embed_text(text: str) -> list[float] | None:
    """
    Return an embedding vector, or None for empty text or an invalid vector.
    """
    text = (text or "").strip()
    if not text:
        return None

    response = tracked_model_call(lambda: ollama.embed(model=EMBEDDING_MODEL, input=text))
    vector = response["embeddings"][0]

    if any(math.isnan(x) for x in vector):
        return None

    return vector


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Pure Python, no numpy needed -- fast enough at the document
    counts this project deals with (dozens, not millions)."""
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)
