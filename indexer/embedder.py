"""Embed text chunks via Ollama's nomic-embed-text model."""

import httpx

from .utils import OLLAMA_HOST, DEFAULT_EMBEDDING_MODEL, setup_logging

log = setup_logging("embedder")

BATCH_SIZE = 16
MAX_CHARS = 2000  # nomic-embed-text 8192 token limit; code tokenizes at ~2-3 chars/token


def _truncate(text: str) -> str:
    """Truncate text to fit within the embedding model's context window."""
    if len(text) <= MAX_CHARS:
        return text
    return text[:MAX_CHARS]


def embed_texts(texts: list[str], model: str = DEFAULT_EMBEDDING_MODEL) -> list[list[float]]:
    """Embed a list of texts via Ollama /api/embed endpoint.

    Processes in batches and returns one embedding vector per input text.
    """
    all_embeddings = []

    for i in range(0, len(texts), BATCH_SIZE):
        batch = [_truncate(t) for t in texts[i : i + BATCH_SIZE]]
        try:
            resp = httpx.post(
                f"{OLLAMA_HOST}/api/embed",
                json={"model": model, "input": batch},
                timeout=120.0,
            )
            resp.raise_for_status()
            data = resp.json()
            all_embeddings.extend(data["embeddings"])
        except httpx.ConnectError:
            raise SystemExit(
                f"Cannot connect to Ollama at {OLLAMA_HOST}. "
                "Start it with: ollama serve"
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                raise SystemExit(
                    f"Embedding model '{model}' not found. "
                    f"Pull it with: ollama pull {model}"
                )
            log.error("Embedding failed (batch %d-%d): %s", i, i + len(batch), e.response.text[:200])
            raise

        if i + BATCH_SIZE < len(texts):
            log.info("Embedded %d / %d chunks", i + BATCH_SIZE, len(texts))

    return all_embeddings
