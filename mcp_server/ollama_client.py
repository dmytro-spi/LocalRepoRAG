"""Ollama API client for chat completions and embeddings."""

import httpx

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from indexer.utils import OLLAMA_HOST, DEFAULT_MODEL, DEFAULT_EMBEDDING_MODEL, setup_logging

log = setup_logging("ollama_client")


def chat(messages: list[dict], model: str = DEFAULT_MODEL, temperature: float = 0.3) -> str:
    """Send a chat completion request to Ollama and return the response text."""
    try:
        resp = httpx.post(
            f"{OLLAMA_HOST}/api/chat",
            json={
                "model": model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": temperature},
            },
            timeout=300.0,
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"]
    except httpx.ConnectError:
        raise RuntimeError(
            f"Cannot connect to Ollama at {OLLAMA_HOST}. Start it with: ollama serve"
        )
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            raise RuntimeError(
                f"Model '{model}' not found in Ollama. Pull it with: ollama pull {model}"
            )
        raise


def embed(texts: list[str], model: str = DEFAULT_EMBEDDING_MODEL) -> list[list[float]]:
    """Embed texts via Ollama. Thin wrapper around indexer.embedder for MCP server use."""
    from indexer.embedder import embed_texts
    return embed_texts(texts, model=model)


def check_model(model: str = DEFAULT_MODEL) -> bool:
    """Check if a model is available in Ollama."""
    try:
        resp = httpx.get(f"{OLLAMA_HOST}/api/tags", timeout=10.0)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", [])]
        return any(model in m for m in models)
    except Exception:
        return False
