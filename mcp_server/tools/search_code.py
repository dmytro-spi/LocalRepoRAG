"""search_code tool — Pure vector search, no LLM generation."""

import json

from ..rag import search


def run(repo: str, query: str, top_k: int = 10) -> str:
    results = search(repo, query, top_k=top_k)
    if not results:
        return f"No results found for '{query}' in {repo}."
    return json.dumps(results, indent=2)
