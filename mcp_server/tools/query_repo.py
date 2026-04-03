"""query_repo tool — Ask a question about a repo using RAG."""

from ..rag import generate


def run(repo: str, question: str) -> str:
    return generate(repo, question)
