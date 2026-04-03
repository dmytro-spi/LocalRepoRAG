"""RAG pipeline: retrieve relevant chunks from ChromaDB, generate answer via Ollama."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chromadb

from indexer.utils import CHROMA_DATA_DIR, setup_logging
from .ollama_client import chat, embed

log = setup_logging("rag")


def _get_client() -> chromadb.PersistentClient:
    return chromadb.PersistentClient(path=str(CHROMA_DATA_DIR))


def _collection_name(repo_name: str) -> str:
    return f"repo_{repo_name}"


def retrieve(repo_name: str, query: str, top_k: int = 10) -> list[dict]:
    """Embed query and search ChromaDB for relevant chunks.

    Returns a list of dicts with keys: content, metadata, distance.
    """
    client = _get_client()

    try:
        collection = client.get_collection(_collection_name(repo_name))
    except ValueError:
        raise RuntimeError(
            f"No index found for repo '{repo_name}'. "
            f"Run: python -m indexer.index --repo-name {repo_name} --full"
        )

    embedding_model = (collection.metadata or {}).get("embedding_model", "nomic-embed-text")
    query_embedding = embed([query], model=embedding_model)[0]

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(top_k, collection.count()),
        include=["documents", "metadatas", "distances"],
    )

    chunks = []
    for i in range(len(results["ids"][0])):
        chunks.append({
            "content": results["documents"][0][i],
            "metadata": results["metadatas"][0][i],
            "distance": results["distances"][0][i],
        })

    return chunks


def _format_context(chunks: list[dict]) -> str:
    """Format retrieved chunks into a context string for the LLM prompt."""
    parts = []
    for chunk in chunks:
        meta = chunk["metadata"]
        if meta.get("source_type") == "code":
            header = f"[File: {meta['file_path']}, Lines {meta['start_line']}-{meta['end_line']}, {meta['chunk_type']}: {meta['symbol_name']}]"
        else:
            page = meta.get("page_title", "")
            section = meta.get("section_heading", "")
            header = f"[Confluence: {page}" + (f" > {section}]" if section else "]")
        parts.append(f"{header}\n{chunk['content']}")

    return "\n\n---\n\n".join(parts)


def generate(repo_name: str, query: str, top_k: int = 10, model: str | None = None) -> str:
    """Full RAG pipeline: retrieve context, then generate an answer."""
    chunks = retrieve(repo_name, query, top_k=top_k)

    if not chunks:
        return f"No relevant content found in the index for '{repo_name}'."

    context = _format_context(chunks)

    messages = [
        {
            "role": "system",
            "content": (
                f"You are an expert on the {repo_name} codebase and its documentation. "
                "Use the following context from the repository and Confluence docs to answer the question. "
                "Reference specific files and line numbers when applicable. "
                "If the context doesn't contain enough information, say so."
            ),
        },
        {
            "role": "user",
            "content": f"Context:\n\n{context}\n\n---\n\nQuestion: {query}",
        },
    ]

    return chat(messages, model=model or "qwen3-coder:30b")


def search(repo_name: str, query: str, top_k: int = 10) -> list[dict]:
    """Pure vector search — returns chunks without LLM generation."""
    chunks = retrieve(repo_name, query, top_k=top_k)
    results = []
    for chunk in chunks:
        meta = chunk["metadata"]
        result = {
            "distance": round(chunk["distance"], 4),
            "source_type": meta.get("source_type", "code"),
        }
        if meta.get("source_type") == "code":
            result["file_path"] = meta.get("file_path", "")
            result["lines"] = f"{meta.get('start_line', '')}-{meta.get('end_line', '')}"
            result["symbol"] = meta.get("symbol_name", "")
            result["language"] = meta.get("language", "")
        else:
            result["page_title"] = meta.get("page_title", "")
            result["section"] = meta.get("section_heading", "")
            result["url"] = meta.get("url", "")
        result["content"] = chunk["content"][:500]  # truncate for preview
        results.append(result)
    return results
